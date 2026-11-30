"""QC 叠加图：把自动识别到的条带 ROI 画到膜区域上，便于肉眼核对。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image as PILImage, ImageDraw, ImageFont

from .quant import ImageResult


def _font(size: int):
    for name in ("msyh.ttc", "simhei.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue
    return ImageFont.load_default()


def draw(result: ImageResult, out_path: str | Path, max_side: int = 1400,
         image_index: int = 0) -> Path:
    img = result.images[image_index]
    det = result.detections[image_index]
    m = det.band_rect

    # 只裁膜区域（外扩 12%），让条带看得清
    pad_x, pad_y = int(m.w * 0.12), int(m.h * 0.18)
    x0 = max(0, m.x - pad_x)
    y0 = max(0, m.y - pad_y)
    x1 = min(img.width, m.x2 + pad_x)
    y1 = min(img.height, m.y2 + pad_y)

    crop = img.data[y0:y1, x0:x1]
    lo, hi = np.percentile(crop, [1, 99.5])
    if hi > lo:
        crop = np.clip((crop.astype(np.float64) - lo) * 255.0 / (hi - lo), 0, 255)
    pil = PILImage.fromarray(crop.astype(np.uint8)).convert("RGB")

    scale = min(3.0, max_side / max(pil.size))
    pil = pil.resize((max(1, int(pil.width * scale)), max(1, int(pil.height * scale))),
                     PILImage.LANCZOS)
    dr = ImageDraw.Draw(pil)
    fs = max(13, int(pil.width / 55))
    font = _font(fs)

    dr.rectangle([(m.x - x0) * scale, (m.y - y0) * scale,
                  (m.x2 - x0) * scale, (m.y2 - y0) * scale],
                 outline=(0, 170, 255), width=2)

    for k, b in enumerate(result.bands_of(image_index)):
        r = b.roi
        box = [(r.x - x0) * scale, (r.y - y0) * scale,
               (r.x2 - x0) * scale, (r.y2 - y0) * scale]
        if getattr(result, "roi_shape", "rect") == "ellipse":
            dr.ellipse(box, outline=(230, 30, 30), width=max(2, int(scale * 1.6)))
        else:
            dr.rectangle(box, outline=(230, 30, 30), width=max(2, int(scale * 1.6)))
        label = f"{b.repeat}-{b.group}  {b.gray}"
        tw = dr.textlength(label, font=font)
        # 相邻标签错开上下，避免重叠；文字加白描边（不铺白底，免得盖住条带）
        if k % 2 == 0:
            ty = box[1] - fs - 8
            if ty < 0:
                ty = box[3] + 4
        else:
            ty = box[3] + 4
            if ty + fs + 6 > pil.height:
                ty = box[1] - fs - 8
        dr.text((box[0] + 4, ty + 1), label, fill=(190, 0, 0), font=font,
                stroke_width=2, stroke_fill=(255, 255, 255))

    title = f"{Path(img.path).name}   row={det.row_center}  band_h={det.band_height:.0f}px"
    dr.rectangle([0, 0, pil.width, fs + 8], fill=(255, 255, 255))
    dr.text((6, 4), title, fill=(30, 30, 30), font=font)

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    pil.save(out)
    return out
