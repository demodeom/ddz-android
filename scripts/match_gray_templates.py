#!/usr/bin/env python3
"""Check configured grayscale thresholds against labeled screenshots."""

import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from adb_match_and_tap_gray import DEFAULT_CONFIG, DEFAULT_TEMPLATE_DIR, Candidate, Template, evaluate, load_templates
from screen_images import DEFAULT_INPUT, SUPPORTED_EXTENSIONS


def opencv_candidates(image: Image.Image, templates: list[tuple[Template, Image.Image]]) -> list[Candidate]:
    # Keep the same grayscale conversion and matching metric as TemplateMatcher.java.
    import cv2
    import numpy as np

    screen = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2GRAY)
    candidates = []
    for template, template_image in templates:
        width, height = template.width, template.height
        if width > image.width or height > image.height:
            continue
        pixels = np.asarray(template_image)
        scores = cv2.matchTemplate(screen, pixels, cv2.TM_CCOEFF_NORMED)
        _, ncc, _, (x, y) = cv2.minMaxLoc(scores)
        crop = screen[y:y + height, x:x + width]
        error = cv2.norm(crop, pixels, cv2.NORM_L2) / (255 * (width * height) ** 0.5)
        candidates.append(Candidate(ncc, error, template, x, y))
    return candidates


def main() -> int:
    parser = argparse.ArgumentParser(description="测试逐模板灰度阈值，批量模式按截图所在的动作目录验证命中。")
    parser.add_argument("screenshot", nargs="?", type=Path,
                        help="单张截图路径；省略时验证 --screens 下全部截图")
    parser.add_argument("--screens", type=Path, default=DEFAULT_INPUT, help="带动作子目录的截图根目录")
    parser.add_argument("--templates", type=Path, default=DEFAULT_TEMPLATE_DIR, help="灰度模板目录")
    parser.add_argument("--config", type=Path,
                        help="逐模板阈值配置 JSON；内置模板默认使用 match_gray_config.json")
    parser.add_argument("--backend", choices=("magick", "opencv"), default="magick",
                        help="magick 对应 ADB；opencv 对应 Android（需要 opencv-python-headless）")
    args = parser.parse_args()

    config_path = args.config
    if config_path is None and args.templates.resolve() == DEFAULT_TEMPLATE_DIR:
        config_path = DEFAULT_CONFIG
    config = json.loads(config_path.read_text(encoding="utf-8")) if config_path else {}
    templates = load_templates(args.templates, config)
    manifest = {}
    if args.screenshot:
        sources = [args.screenshot]
    else:
        manifest = json.loads((args.templates / "manifest.json").read_text(encoding="utf-8"))
        sources = sorted(path for path in args.screens.rglob("*")
                         if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS)
    if not sources:
        parser.error("没有找到可测试的截图")

    prepared = []
    if args.backend == "opencv":
        for template in templates:
            with Image.open(template.path) as image:
                prepared.append((template, image.convert("L")))

    print(f"{args.backend}: {len(sources)} 张截图 × {len(templates)} 张模板", flush=True)
    passed = 0
    with TemporaryDirectory(prefix="ddz-gray-match-") as directory:
        screen = Path(directory) / "screen.png"
        crop = Path(directory) / "crop.png"
        for source in sources:
            with Image.open(source) as image:
                if args.backend == "opencv":
                    candidates = opencv_candidates(image, prepared)
                else:
                    image.convert("L").save(screen)
                    candidates = [candidate for template in templates
                                  if (candidate := evaluate(screen, image.size, template, crop)) is not None]

            candidates.sort(key=lambda candidate: (-candidate.ncc, candidate.error))
            qualified = [candidate for candidate in candidates if candidate.qualified()]
            expected = manifest.get(source.parent.name)
            if args.screenshot:
                correct = bool(qualified)
            elif source.parent.name == "negative":
                correct = not qualified
            elif expected is None:
                raise ValueError(f"截图目录没有对应模板：{source.parent.name}（负样本放入 negative）")
            else:
                correct = len(qualified) == 1 and qualified[0].template.path.name == expected["file"]
            passed += correct

            status = "通过" if correct else "失败"
            hits = ", ".join(candidate.template.name for candidate in qualified) or "无"
            print(f"{source}：{status}，过阈值={hits}", flush=True)
            for candidate in candidates[:2]:
                template = candidate.template
                x = candidate.x + template.width // 2
                y = candidate.y + template.height // 2
                print(f"  {template.name} | NCC={candidate.ncc:.6f}（≥{template.min_ncc:.3f}）"
                      f" | RMSE={candidate.error:.6f}（≤{template.max_rmse:.3f}） | 中心=({x},{y})", flush=True)
    print(f"通过 {passed}/{len(sources)} 张截图")
    return 0 if passed == len(sources) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ImportError, OSError, RuntimeError, ValueError, KeyError) as error:
        print(f"匹配失败：{error}", file=sys.stderr)
        raise SystemExit(2)
