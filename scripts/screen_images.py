"""Shared directory processing for screenshot conversions."""

import sys
from collections.abc import Callable
from pathlib import Path

from PIL import Image


IMAGE_DIR = Path(__file__).resolve().parent.parent / "image"
DEFAULT_INPUT = IMAGE_DIR / "screen"
SUPPORTED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}


def convert_screens(
    input_dir: Path,
    output_dir: Path,
    convert: Callable[[Image.Image], tuple[Image.Image, str]],
) -> int:
    if not input_dir.is_dir():
        raise SystemExit(f"输入目录不存在：{input_dir}")
    input_root = input_dir.resolve()
    if output_dir.resolve().is_relative_to(input_root):
        raise SystemExit("输出目录不能位于输入目录内部")

    sources = sorted(
        path
        for path in input_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS
    )
    if not sources:
        print(f"未在 {input_dir} 中找到支持的图片。")
        return 0

    failures = 0
    for source in sources:
        relative_path = source.relative_to(input_dir)
        destination = output_dir / relative_path
        try:
            if destination.resolve().is_relative_to(input_root):
                raise ValueError(f"输出路径指向输入目录：{destination}")
            destination.parent.mkdir(parents=True, exist_ok=True)
            with Image.open(source) as image:
                converted, method = convert(image.convert("L"))
                save_options = {"quality": 100, "subsampling": 0} if image.format == "JPEG" else {}
                converted.save(destination, format=image.format, **save_options)
            print(f"{relative_path} -> {destination} ({method})")
        except (OSError, ValueError) as error:
            failures += 1
            print(f"处理失败：{source}: {error}", file=sys.stderr)

    print(f"完成：成功 {len(sources) - failures} 张，失败 {failures} 张。")
    return 1 if failures else 0
