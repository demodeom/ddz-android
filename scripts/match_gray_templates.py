#!/usr/bin/env python3
"""Report the two best grayscale template candidates for each screenshot."""

import argparse
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from screen_images import IMAGE_DIR, SUPPORTED_EXTENSIONS

MATCH_RE = re.compile(r"@\s*(\d+)\s*,\s*(\d+)\s*\[([0-9.]+)\]")


def locate_template(screen: Path, template: Path) -> tuple[int, int, float, float] | None:
    result = subprocess.run(
        ["magick", "compare", "-metric", "NCC", "-subimage-search", str(screen), str(template), "null:"],
        capture_output=True,
        text=True,
    )
    output = f"{result.stdout}\n{result.stderr}"
    match = MATCH_RE.search(output)
    if match is None:
        if result.returncode not in (0, 1):
            raise RuntimeError(f"NCC 匹配失败：{output.strip()}")
        return None

    x, y, ncc = match.groups()
    width, height = Image.open(template).size
    with TemporaryDirectory(prefix="ddz-gray-candidate-") as directory:
        crop = Path(directory) / "crop.png"
        crop_result = subprocess.run(
            ["magick", str(screen), "-crop", f"{width}x{height}+{x}+{y}", "+repage", str(crop)],
            capture_output=True,
            text=True,
        )
        if crop_result.returncode:
            raise RuntimeError(crop_result.stderr.strip() or "无法裁剪 NCC 匹配区域")
        error_result = subprocess.run(
            ["magick", "compare", "-metric", "RMSE", str(template), str(crop), "null:"],
            capture_output=True,
            text=True,
        )
        error = re.search(r"\(([0-9.]+)\)", f"{error_result.stdout}\n{error_result.stderr}")
    rmse = float(error.group(1)) if error else 1.0
    return int(x), int(y), float(ncc), rmse


def main() -> int:
    parser = argparse.ArgumentParser(description="用全部灰度模板测试截图，只输出 NCC 相似度最高的两个候选。")
    parser.add_argument("screenshot", nargs="?", type=Path,
                        help="单张截图路径；省略时递归测试 image/screen_gray 下的全部截图")
    parser.add_argument("--templates", type=Path, default=IMAGE_DIR / "templates_gray", help="灰度模板目录")
    args = parser.parse_args()

    templates = sorted(path for path in args.templates.glob("*.png")
                       if path.is_file() and path.name != "preview.png")
    if not templates:
        parser.error(f"没有找到 PNG 模板：{args.templates}")

    sources = [args.screenshot] if args.screenshot else sorted(
        path for path in (IMAGE_DIR / "screen_gray").rglob("*")
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS
    )
    if not sources:
        parser.error("没有找到可测试的截图")

    print(f"共 {len(sources)} 张截图，每张比对 {len(templates)} 个模板。", flush=True)
    unscored = 0
    with TemporaryDirectory(prefix="ddz-gray-match-") as directory:
        workspace = Path(directory)
        screenshot = workspace / "screen.png"
        prepared = []
        for index, template in enumerate(templates):
            with Image.open(template) as image:
                width, height = image.size
                gray_template = workspace / f"template-{index}.png"
                image.convert("L").save(gray_template)
            prepared.append((template.name, gray_template, width, height))

        for source in sources:
            try:
                with Image.open(source) as image:
                    screen_width, screen_height = image.size
                    image.convert("L").save(screenshot)
            except OSError as error:
                print(f"{source}：无法读取截图：{error}", file=sys.stderr, flush=True)
                unscored += 1
                continue

            matches = []
            for name, gray_template, width, height in prepared:
                if width > screen_width or height > screen_height:
                    continue
                location = locate_template(screenshot, gray_template)
                if location is None:
                    continue
                x, y, ncc, rmse = location
                if 0 <= x <= screen_width - width and 0 <= y <= screen_height - height:
                    matches.append((-ncc, rmse, name, x + width // 2, y + height // 2))

            lines = [str(source)]
            for rank, (negative_ncc, rmse, name, x, y) in enumerate(sorted(matches)[:2], start=1):
                lines.append(f"  {rank}. {name} | NCC={-negative_ncc:.6f} | RMSE={rmse:.6f} | 中心=({x},{y})")
            if not matches:
                lines.append("  无可用候选")
                unscored += 1
            print("\n".join(lines), flush=True)
    return 1 if unscored else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        print(f"匹配失败：{error}", file=sys.stderr)
        raise SystemExit(2)
