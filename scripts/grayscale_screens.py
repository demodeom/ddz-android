#!/usr/bin/env python3
"""Convert screenshots to grayscale while preserving subdirectories."""

import argparse
from pathlib import Path

from screen_images import DEFAULT_INPUT, IMAGE_DIR, convert_screens


def main() -> int:
    parser = argparse.ArgumentParser(description="将 screen 目录下的图片转为灰度图，并保留子目录结构。")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="源图片目录")
    parser.add_argument("--output", type=Path, default=IMAGE_DIR / "screen_gray", help="灰度图输出目录")
    args = parser.parse_args()
    return convert_screens(args.input, args.output, lambda image: (image, "灰度"))


if __name__ == "__main__":
    raise SystemExit(main())
