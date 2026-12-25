#!/usr/bin/env python3
"""Extract one grayscale template per action directory using local OCR."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from screen_images import IMAGE_DIR, SUPPORTED_EXTENSIONS


# Reference text boxes for the 2340x1080 screenshots. These restrict OCR to
# the clickable occurrence of a label (for example, 不抢 also appears as chat).
TEXT_REGIONS = {
    "不加倍": ("no_double", (1511, 559, 186, 76)),
    "不叫": ("no_call", (1327, 544, 166, 101)),
    "不抢": ("no_grab", (1331, 550, 152, 82)),
    "出战": ("go_battle", (1178, 539, 158, 77)),
    "开始匹配": ("start_match", (1854, 942, 268, 80)),
    "开始游戏": ("start_game", (1276, 586, 239, 71)),
    "我知道了": ("got_it", (793, 801, 194, 59)),
    "技能排位": ("skill_rank", (1716, 567, 224, 67)),
    "点击宝箱开启": ("tap_chest_open", (1028, 822, 285, 60)),
    "确定": ("confirm", (868, 913, 124, 64)),
    "结束本轮": ("end_round", (1505, 876, 165, 60)),
    "继续对局": ("continue_match", (1853, 940, 267, 82)),
    "继续游戏": ("continue_game", (1730, 869, 213, 66)),
    "要不起": ("cannot_beat", (1162, 552, 187, 76)),
}
AD_ICON_BOXES = {
    "广告关闭图标1.png": (1905, 112, 71, 70),
    "广告关闭图标2.png": (1891, 149, 70, 70),
    "广告关闭图标3.png": (1889, 150, 71, 70),
}


def crop_bounds(image, box, pad_x=0, pad_y=0):
    x, y, width, height = box
    return (
        max(0, x - pad_x), max(0, y - pad_y),
        min(image.width, x + width + pad_x), min(image.height, y + height + pad_y),
    )


def locate_text(image, target, reference, tile_path):
    ref_x, ref_y, ref_w, ref_h = reference
    for padding, scale in ((16, 1), (20, 2), (24, 3)):
        left, top, right, bottom = crop_bounds(image, reference, padding, padding)
        tile = image.crop((left, top, right, bottom))
        if scale != 1:
            tile = tile.resize((tile.width * scale, tile.height * scale), Image.Resampling.LANCZOS)
        tile.save(tile_path)
        result = subprocess.run(
            [os.environ.get("FILENS_CLI", "filens"), "layout", str(tile_path), "--json",
             "--ocr-min-confidence", "0.1"],
            capture_output=True, text=True, timeout=60, check=True,
        )
        content = json.loads(result.stdout)["content"]
        text = content["text"].encode("utf-8")
        for block in content["layout"]["blocks"]:
            label = text[block["startByte"]:block["endByte"]].decode("utf-8", errors="replace")
            if "".join(label.split()) != target or not block.get("bounds"):
                continue
            bounds = block["bounds"]
            x = round(left + bounds["x"] / scale)
            y = round(top + bounds["y"] / scale)
            width = round(bounds["width"] / scale)
            height = round(bounds["height"] / scale)
            overlap_width = max(0, min(ref_x + ref_w, x + width) - max(ref_x, x))
            overlap_height = max(0, min(ref_y + ref_h, y + height) - max(ref_y, y))
            overlap = overlap_width * overlap_height
            if overlap / (ref_w * ref_h + width * height - overlap) >= 0.65:
                return x, y, width, height
    raise ValueError(f"局部 OCR 未在预期位置识别到「{target}」")


def main():
    source_dir = IMAGE_DIR / "screen_gray"
    output_dir = IMAGE_DIR / "templates_gray"
    manifest = {}
    # Generate the entire set before publishing it, so an OCR failure does not
    # replace any existing template with an unchecked crop.
    with TemporaryDirectory(prefix="ddz-gray-") as temp:
        stage = Path(temp)
        for group in sorted(path for path in source_dir.iterdir() if path.is_dir()):
            sources = sorted(path for path in group.iterdir()
                             if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS)
            if not sources:
                continue
            source = sources[0]
            with Image.open(source) as image:
                if image.mode != "L" or image.size != (2340, 1080):
                    raise ValueError(f"预期 2340×1080 单通道灰度截图：{source}")
                if group.name == "关闭广告":
                    name = "ad_close_icon"
                    text_box = None
                    bounds = crop_bounds(image, AD_ICON_BOXES[source.name])
                else:
                    name, reference = TEXT_REGIONS[group.name]
                    text_box = locate_text(image, group.name, reference, stage / "ocr.png")
                    height = text_box[3]
                    bounds = crop_bounds(image, text_box, round(height * 0.40), round(height * 0.25))
                filename = f"{name}.png"
                image.crop(bounds).save(stage / filename)
            left, top, right, bottom = bounds
            manifest[group.name] = {
                "file": filename,
                "source": source.relative_to(IMAGE_DIR.parent).as_posix(),
                "box": [left, top, right - left, bottom - top],
                "text_box": text_box,
                "method": "ocr" if text_box else "icon_crop",
            }
        if not manifest:
            raise ValueError(f"没有可处理的截图：{source_dir}")
        output_dir.mkdir(exist_ok=True)
        for entry in manifest.values():
            filename = entry["file"]
            (output_dir / filename).write_bytes((stage / filename).read_bytes())
        (output_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
        )
    print(f"已生成 {len(manifest)} 张灰度模板：{output_dir}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f"生成失败：{error}", file=sys.stderr)
        raise SystemExit(1)
