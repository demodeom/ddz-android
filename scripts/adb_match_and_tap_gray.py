#!/usr/bin/env python3
"""Poll an Android screen, match all grayscale templates, verify, then tap."""

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from PIL import Image

from screen_images import IMAGE_DIR


PROJECT_ROOT = IMAGE_DIR.parent
DEFAULT_TEMPLATE_DIR = IMAGE_DIR / "templates_gray"
DEFAULT_CONFIG = Path(__file__).resolve().parent / "match_gray_config.json"
METRIC_RE = re.compile(r"@\s*(\d+)\s*,\s*(\d+)\s*\[([0-9.]+)\]")
ERROR_RE = re.compile(r"\((\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\)")


def log(message: str) -> None:
    print(f"[{datetime.now().astimezone().isoformat(timespec='seconds')}] {message}", flush=True)


def command_output(command: list[str], *, binary: bool = False) -> subprocess.CompletedProcess:
    result = subprocess.run(command, capture_output=True, text=not binary)
    if result.returncode:
        if binary:
            detail = result.stderr.decode("utf-8", errors="replace").strip()
        else:
            detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"命令失败：{' '.join(command)}: {detail}")
    return result


def adb_command(serial: str | None, *args: str) -> list[str]:
    command = ["adb"]
    if serial:
        command.extend(["-s", serial])
    return command + list(args)


def capture(serial: str | None, destination: Path) -> tuple[int, int]:
    result = command_output(adb_command(serial, "exec-out", "screencap", "-p"), binary=True)
    destination.write_bytes(result.stdout)
    with Image.open(destination) as image:
        size = image.size
        image.convert("L").save(destination.with_suffix(".gray.png"))
    destination.unlink()
    gray_path = destination.with_suffix(".gray.png")
    gray_path.replace(destination)
    return size


def match_ncc(screen: Path, template: Path) -> tuple[int, int, float] | None:
    result = subprocess.run(
        ["magick", "compare", "-metric", "NCC", "-subimage-search", str(screen), str(template), "null:"],
        capture_output=True,
        text=True,
    )
    output = f"{result.stdout}\n{result.stderr}"
    found = METRIC_RE.search(output)
    if found:
        x, y, score = found.groups()
        return int(x), int(y), float(score)
    if result.returncode not in (0, 1):
        raise RuntimeError(f"NCC 模板匹配失败：{output.strip()}")
    return None


def crop_region(screen: Path, destination: Path, x: int, y: int, width: int, height: int) -> None:
    command_output([
        "magick", str(screen), "-crop", f"{width}x{height}+{x}+{y}", "+repage", str(destination)
    ])


def rmse(first: Path, second: Path) -> float:
    result = subprocess.run(
        ["magick", "compare", "-metric", "RMSE", str(first), str(second), "null:"],
        capture_output=True,
        text=True,
    )
    error = ERROR_RE.search(f"{result.stdout}\n{result.stderr}")
    if error is None:
        raise RuntimeError(f"无法计算像素 RMSE：{result.stderr.strip()}")
    return float(error.group(1))


def load_templates(directory: Path, config: dict) -> list[tuple[str, Path, int, int]]:
    entries = config.get("templates")
    if entries:
        rows = [(entry.get("name", Path(entry["file"]).stem), directory / entry["file"])
                for entry in entries]
    else:
        rows = [(path.stem, path) for path in sorted(directory.glob("*.png"))
                if path.name != "preview.png"]
    if not rows:
        raise ValueError(f"模板目录中没有 PNG 文件：{directory}")
    templates = []
    for name, path in rows:
        if not path.is_file():
            raise ValueError(f"模板文件不存在：{path}")
        with Image.open(path) as image:
            templates.append((name, path, image.width, image.height))
    return templates


def tap(serial: str | None, x: int, y: int) -> None:
    command_output(adb_command(serial, "shell", "input", "tap", str(x), str(y)))


def main() -> int:
    parser = argparse.ArgumentParser(
        description="ADB 截图后用灰度模板匹配；新截图确认命中区域像素稳定才点击。"
    )
    parser.add_argument("--serial", help="ADB 设备序列号；多台设备时必填")
    parser.add_argument("--interval", type=float, help="截图间隔秒数，默认取配置值")
    parser.add_argument("--templates", type=Path, default=DEFAULT_TEMPLATE_DIR)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--once", action="store_true", help="只截一张图并测试，不点击、不循环")
    parser.add_argument("--no-tap", action="store_true", help="只匹配和验证，不点击")
    args = parser.parse_args()

    try:
        config = json.loads(args.config.read_text(encoding="utf-8"))
        options = config.get("matching", {})
        threshold = float(options.get("ncc_threshold", 0.93))
        max_rmse = float(options.get("rmse_threshold", 0.15))
        stable_rmse = float(options.get("stable_rmse_threshold", 0.22))
        interval = args.interval if args.interval is not None else float(options.get("interval_seconds", 2))
        if not (0 <= threshold <= 1 and 0 <= max_rmse <= 1 and 0 <= stable_rmse <= 1):
            raise ValueError("相似度和 RMSE 阈值必须在 0 到 1 之间")
        if interval <= 0:
            raise ValueError("截图间隔必须大于 0")
        templates = load_templates(args.templates, config)
        command_output(["adb", "version"])
        command_output(["magick", "-version"])
        devices = command_output(["adb", "devices"]).stdout.splitlines()[1:]
        connected = [line.split()[0] for line in devices if line.strip().endswith("device")]
        if args.serial:
            if args.serial not in connected:
                raise ValueError(f"ADB 设备未连接或未授权：{args.serial}")
        elif len(connected) != 1:
            raise ValueError(f"需要且仅需要一台已授权设备，当前设备数：{len(connected)}；请使用 --serial")
        serial = args.serial or connected[0]
        log(f"启动：设备={serial} 模板={len(templates)} NCC阈值={threshold:.3f} "
            f"RMSE阈值={max_rmse:.3f} 稳定阈值={stable_rmse:.3f} 间隔={interval:.2f}s")

        with tempfile.TemporaryDirectory(prefix="ddz-adb-match-") as temporary:
            work = Path(temporary)
            screen = work / "screen.png"
            confirm_screen = work / "confirm.png"
            candidate_crop = work / "candidate.png"
            confirm_crop = work / "confirm-candidate.png"
            attempt = 0
            last_clicked = None
            while True:
                started = time.monotonic()
                attempt += 1
                width, height = capture(serial, screen)
                log(f"截图 #{attempt} 完成：{width}×{height}")
                candidates = []
                for name, template, template_width, template_height in templates:
                    if template_width > width or template_height > height:
                        continue
                    result = match_ncc(screen, template)
                    if result is None:
                        continue
                    x, y, score = result
                    if 0 <= x <= width - template_width and 0 <= y <= height - template_height:
                        crop_region(screen, candidate_crop, x, y, template_width, template_height)
                        candidates.append((score, rmse(template, candidate_crop), name, template,
                                           x, y, template_width, template_height))

                qualified = [item for item in candidates if item[0] >= threshold and item[1] <= max_rmse]
                qualified.sort(key=lambda item: item[0], reverse=True)
                if not qualified:
                    top = max(candidates, default=None, key=lambda item: item[0])
                    if top:
                        log(f"截图 #{attempt} 未命中：最佳候选={top[2]} NCC={top[0]:.4f} "
                            f"RMSE={top[1]:.4f}（阈值 NCC≥{threshold:.3f}, RMSE≤{max_rmse:.3f}），不点击")
                    else:
                        log(f"截图 #{attempt} 无可用候选，不点击")
                    last_clicked = None
                    if args.once:
                        return 1
                else:
                    score, template_rmse, name, template, x, y, tw, th = qualified[0]
                    center_x, center_y = x + tw // 2, y + th // 2
                    log(f"截图 #{attempt} 最佳匹配：{name} NCC={score:.4f} RMSE={template_rmse:.4f} "
                        f"框=({x},{y},{tw},{th}) 中心=({center_x},{center_y})")
                    if args.once or args.no_tap:
                        log("单次/只匹配模式：不发送点击")
                        return 0

                    current_key = (name, x, y)
                    if current_key == last_clicked:
                        log(f"点击跳过：{name} 仍在相同位置，避免重复点击")
                    else:
                        # The scratch crop holds the last scanned template's area.
                        crop_region(screen, candidate_crop, x, y, tw, th)
                        confirm_width, confirm_height = capture(serial, confirm_screen)
                        if (confirm_width, confirm_height) != (width, height):
                            log("点击取消：复核截图分辨率发生变化")
                        else:
                            crop_region(confirm_screen, confirm_crop, x, y, tw, th)
                            stability = rmse(candidate_crop, confirm_crop)
                            if stability > stable_rmse:
                                log(f"点击取消：命中位置像素已变化，复核RMSE={stability:.4f} "
                                    f"（稳定阈值≤{stable_rmse:.4f}）")
                            else:
                                confirmed_rmse = rmse(template, confirm_crop)
                                if confirmed_rmse > max_rmse:
                                    log(f"点击取消：{name} 在复核截图中不再符合模板，"
                                        f"模板RMSE={confirmed_rmse:.4f}（阈值≤{max_rmse:.4f}）")
                                else:
                                    tap(serial, center_x, center_y)
                                    last_clicked = current_key
                                    log(f"点击成功：{name} 坐标=({center_x},{center_y}) "
                                        f"画面变化RMSE={stability:.4f}，复核模板RMSE={confirmed_rmse:.4f}")

                elapsed = time.monotonic() - started
                time.sleep(max(0, interval - elapsed))
    except KeyboardInterrupt:
        log("收到 Ctrl+C，脚本停止")
        return 0
    except (OSError, RuntimeError, ValueError, KeyError, json.JSONDecodeError) as error:
        log(f"错误：{error}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
