#!/usr/bin/env python3
"""Poll an Android screen for any image template and tap its center."""

import argparse
from datetime import datetime
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TEMPLATES = PROJECT_ROOT / "image" / "templates"
DEFAULT_CONFIG = DEFAULT_TEMPLATES / "matching.json"
MATCH_RE = re.compile(r"@\s*(\d+)\s*,\s*(\d+)\s*\[([0-9.]+)\]")


def run(command: list[str], *, check: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run(command, capture_output=True, text=True)
    if check and result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"命令执行失败：{' '.join(command)}\n{message}")
    return result


def png_dimensions(path: Path) -> tuple[int, int]:
    with path.open("rb") as image_file:
        header = image_file.read(24)
    if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n":
        raise RuntimeError(f"不是有效的 PNG 图片：{path}")
    return int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")


def capture_screen(serial: str | None, destination: Path) -> None:
    command = ["adb"]
    if serial:
        command.extend(["-s", serial])
    command.extend(["exec-out", "screencap", "-p"])
    result = subprocess.run(command, capture_output=True)
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"adb 截图失败：{message or result.returncode}")
    destination.write_bytes(result.stdout)


def locate_template(screen: Path, template: Path) -> tuple[int, int, float, float] | None:
    ncc_result = run(
        ["magick", "compare", "-metric", "NCC", "-subimage-search", str(screen), str(template), "null:"],
        check=False,
    )
    ncc_output = f"{ncc_result.stdout}\n{ncc_result.stderr}"
    ncc_match = MATCH_RE.search(ncc_output)
    if not ncc_match:
        if ncc_result.returncode not in (0, 1):
            raise RuntimeError(f"模板匹配失败（{template.name}）：{ncc_output.strip()}")
        return None

    x, y, ncc = ncc_match.groups()
    # Verify pixel error at the NCC candidate itself. A separate RMSE
    # subimage search would scan the full screen a second time per template.
    width, height = png_dimensions(template)
    with tempfile.TemporaryDirectory(prefix="ddz-candidate-") as directory:
        candidate = Path(directory) / "candidate.png"
        run(
            [
                "magick",
                str(screen),
                "-crop",
                f"{width}x{height}+{x}+{y}",
                "+repage",
                str(candidate),
            ]
        )
        result = run(
            ["magick", "compare", "-metric", "RMSE", str(template), str(candidate), "null:"],
            check=False,
        )
        output = f"{result.stdout}\n{result.stderr}"
        value_match = re.search(r"\(([0-9.]+)\)", output)
        rmse = value_match.group(1) if value_match else "1"
    return int(x), int(y), float(ncc), float(rmse)


def crop_search_region(screen: Path, destination: Path, region: tuple[int, int, int, int]) -> None:
    x, y, width, height = region
    run(
        [
            "magick",
            str(screen),
            "-crop",
            f"{width}x{height}+{x}+{y}",
            "+repage",
            str(destination),
        ]
    )


def tap(serial: str | None, x: int, y: int) -> None:
    command = ["adb"]
    if serial:
        command.extend(["-s", serial])
    command.extend(["shell", "input", "tap", str(x), str(y)])
    run(command)


def save_match_result(
    screen: Path,
    destination: Path,
    template: Path,
    x: int,
    y: int,
    width: int,
    height: int,
    label: str,
) -> None:
    run(
        [
            "magick",
            str(screen),
            "-stroke",
            "#00ff66",
            "-strokewidth",
            "5",
            "-fill",
            "none",
            "-draw",
            f"rectangle {x},{y} {x + width},{y + height}",
            "-stroke",
            "none",
            "-fill",
            "#00ff66",
            "-pointsize",
            "28",
            "-annotate",
            f"+{x}+{max(30, y - 10)}",
            label,
            str(destination),
        ]
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="每隔指定时间截取手机屏幕，匹配模板目录中的图片并点击命中位置中心。"
    )
    parser.add_argument("--serial", help="ADB 设备序列号；连接多个设备时必填")
    parser.add_argument("--interval", type=float, default=2.0, help="截图间隔秒数，默认 2 秒")
    parser.add_argument("--threshold", type=float, default=0.90, help="最小 NCC 匹配分数，默认 0.90")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="模板与匹配阈值配置 JSON")
    parser.add_argument("--templates", type=Path, default=DEFAULT_TEMPLATES, help="模板目录")
    parser.add_argument(
        "--search-region",
        help="可选搜索区域 x,y,width,height；省略时搜索整个屏幕",
    )
    parser.add_argument("--screenshot", type=Path, help="只匹配指定 PNG 截图，不连接手机")
    parser.add_argument("--no-tap", action="store_true", help="只报告匹配结果，不点击")
    parser.add_argument(
        "--save-screenshots",
        type=Path,
        help="保存每輪原始截图与命中标注图到指定目录",
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        help="同时将运行日志追加写入指定文件",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.interval <= 0:
        print("--interval 必须大于 0", file=sys.stderr)
        return 2
    if not 0 <= args.threshold <= 1:
        print("--threshold 必须在 0 到 1 之间", file=sys.stderr)
        return 2

    config = {}
    if args.config.exists():
        try:
            config = json.loads(args.config.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            print(f"配置文件 JSON 无效：{args.config}: {error}", file=sys.stderr)
            return 2
    match_options = config.get("matching", {})
    ncc_threshold = float(match_options.get("ncc_threshold", args.threshold))
    rmse_threshold = float(match_options.get("rmse_threshold", 0.20))
    entries = config.get("templates", [])
    if entries:
        templates = [args.templates / entry["file"] for entry in entries]
    else:
        templates = sorted(
            template for template in args.templates.glob("*.png") if template.name != "preview.png"
        )
    if not templates:
        print(f"模板目录中没有可匹配的 PNG 模板：{args.templates}", file=sys.stderr)
        return 2
    dimensions = {template: png_dimensions(template) for template in templates}
    if args.save_screenshots:
        args.save_screenshots.mkdir(parents=True, exist_ok=True)
    if args.log_file:
        args.log_file.parent.mkdir(parents=True, exist_ok=True)

    def log(message: str) -> None:
        line = f"[{datetime.now().astimezone().isoformat(timespec='seconds')}] {message}"
        print(line, flush=True)
        if args.log_file:
            with args.log_file.open("a", encoding="utf-8") as log_file:
                log_file.write(line + "\n")

    region = None
    if args.search_region:
        try:
            region = tuple(int(part) for part in args.search_region.split(","))
            if len(region) != 4 or region[0] < 0 or region[1] < 0 or region[2] <= 0 or region[3] <= 0:
                raise ValueError
        except ValueError:
            print("--search-region 格式应为 x,y,width,height，且宽高必须大于 0", file=sys.stderr)
            return 2

    try:
        run(["adb", "version"])
        run(["magick", "-version"])
        if args.screenshot:
            screenshots = [args.screenshot]
        else:
            screenshots = None

        with tempfile.TemporaryDirectory(prefix="ddz-match-") as temp_dir:
            screen_path = Path(temp_dir) / "screen.png"
            search_path = Path(temp_dir) / "search.png"
            attempt = 0
            last_clicked: tuple[str, int, int] | None = None
            while True:
                started = time.monotonic()
                attempt += 1
                if screenshots is None:
                    capture_screen(args.serial, screen_path)
                    current_screen = screen_path
                else:
                    current_screen = screenshots[0]
                screenshot_name = f"{attempt:06d}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
                saved_screen = None
                if args.save_screenshots:
                    saved_screen = args.save_screenshots / f"{screenshot_name}.png"
                    if screenshots is None:
                        saved_screen.write_bytes(current_screen.read_bytes())
                    else:
                        run(["magick", str(current_screen), str(saved_screen)])

                search_region = region
                if search_region:
                    crop_search_region(current_screen, search_path, search_region)
                    match_screen = search_path
                else:
                    match_screen = current_screen

                best = None
                candidates = []
                for template in templates:
                    location = locate_template(match_screen, template)
                    if location is None:
                        continue
                    local_x, local_y, ncc, rmse = location
                    offset_x = search_region[0] if search_region else 0
                    offset_y = search_region[1] if search_region else 0
                    x, y = local_x + offset_x, local_y + offset_y
                    candidates.append((ncc, rmse, template.name))
                    if ncc >= ncc_threshold and rmse <= rmse_threshold:
                        if best is None or ncc > best[0]:
                            width, height = dimensions[template]
                            best = (ncc, rmse, template, x, y, width, height)

                if best:
                    score, rmse, template, x, y, width, height = best
                    center_x = x + width // 2
                    center_y = y + height // 2
                    current_match = (template.name, x, y)
                    top_candidates = ", ".join(
                        f"{name}:NCC={ncc:.3f}/RMSE={rmse:.3f}"
                        for ncc, rmse, name in sorted(candidates, key=lambda item: item[0], reverse=True)[:3]
                    )
                    if current_match == last_clicked and not template.stem.startswith("ad_close_icon"):
                        log(
                            f"截图 #{attempt} {screenshot_name}: 跳过重复点击 {template.name}；"
                            f"命中框=({x},{y},{width},{height}) 中心=({center_x},{center_y})；"
                            f"Top候选 [{top_candidates}]"
                        )
                        if screenshots is not None:
                            return 0
                        time.sleep(max(0.0, args.interval - (time.monotonic() - started)))
                        continue
                    result = "仅匹配，未点击" if args.no_tap else "待点击"
                    if not args.no_tap:
                        tap(args.serial, center_x, center_y)
                        last_clicked = current_match
                        result = "已点击中心点"
                    log(
                        f"截图 #{attempt} {screenshot_name}: 命中 {template.name}，{result}；"
                        f"NCC={score:.4f} RMSE={rmse:.4f} 框=({x},{y},{width},{height}) "
                        f"中心=({center_x},{center_y})；Top候选 [{top_candidates}]；"
                        f"处理耗时={time.monotonic() - started:.2f}s"
                    )
                    if saved_screen:
                        result_path = args.save_screenshots / f"{screenshot_name}_match.png"
                        save_match_result(
                            current_screen,
                            result_path,
                            template,
                            x,
                            y,
                            width,
                            height,
                            f"{template.name} NCC={score:.3f} RMSE={rmse:.3f}",
                        )
                        log(f"匹配标注图已保存：{result_path}")
                    if not args.no_tap:
                        time.sleep(max(0.0, args.interval - (time.monotonic() - started)))
                        continue
                    return 0

                last_clicked = None

                top_candidates = ", ".join(
                    f"{name}:NCC={ncc:.3f}/RMSE={rmse:.3f}"
                    for ncc, rmse, name in sorted(candidates, key=lambda item: item[0], reverse=True)[:3]
                ) or "无候选"
                log(
                    f"截图 #{attempt} {screenshot_name}: 未命中；检查模板 {len(templates)} 张；"
                    f"Top候选 [{top_candidates}]；阈值 NCC>={ncc_threshold:.2f}, RMSE<={rmse_threshold:.2f}；"
                    f"处理耗时={time.monotonic() - started:.2f}s"
                )
                if saved_screen:
                    log(f"原始截图已保存：{saved_screen}")

                if screenshots is not None:
                    return 1
                time.sleep(max(0.0, args.interval - (time.monotonic() - started)))
    except (FileNotFoundError, RuntimeError) as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
