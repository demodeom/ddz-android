#!/usr/bin/env python3
"""Binarize every image under image/screen while preserving subdirectories."""

import argparse
from pathlib import Path

from PIL import Image

from screen_images import DEFAULT_INPUT, IMAGE_DIR, convert_screens


DEFAULT_OUTPUT = IMAGE_DIR / "screen_binary"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="将 screen 目录下的图片转为黑白二值图，并保留子目录结构。"
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="源图片目录")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="二值图输出目录")
    parser.add_argument(
        "--threshold",
        type=int,
        help="手动指定灰度阈值（0-255）；省略时对每张图片使用 Otsu 自动阈值",
    )
    return parser.parse_args()


def otsu_threshold(histogram: list[int]) -> int:
    """Calculate the Otsu between-class variance threshold from a 256-bin histogram."""
    total = sum(histogram)
    if total == 0:
        return 128

    weighted_total = sum(level * count for level, count in enumerate(histogram))
    background_weight = 0
    background_sum = 0
    best_variance = -1.0
    best_threshold = 0

    for threshold, count in enumerate(histogram):
        background_weight += count
        if background_weight == 0:
            continue
        foreground_weight = total - background_weight
        if foreground_weight == 0:
            break

        background_sum += threshold * count
        background_mean = background_sum / background_weight
        foreground_mean = (weighted_total - background_sum) / foreground_weight
        variance = background_weight * foreground_weight * (background_mean - foreground_mean) ** 2
        if variance > best_variance:
            best_variance = variance
            best_threshold = threshold

    return best_threshold


def main() -> int:
    args = parse_args()
    if args.threshold is not None and not 0 <= args.threshold <= 255:
        raise SystemExit("--threshold 必须在 0 到 255 之间")

    def binarize(grayscale: Image.Image) -> tuple[Image.Image, str]:
        threshold = args.threshold
        if threshold is None:
            threshold = otsu_threshold(grayscale.histogram())
            method = f"Otsu 阈值 {threshold}"
        else:
            method = f"固定阈值 {threshold}"
        binary = grayscale.point(lambda value: 255 if value > threshold else 0, mode="1")
        return binary.convert("L"), method

    return convert_screens(args.input, args.output, binarize)


if __name__ == "__main__":
    raise SystemExit(main())
