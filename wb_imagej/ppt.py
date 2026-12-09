"""生成演示用 PPT：只放一张条带展示图，铺满整页。

用 python-pptx 写标准 pptx（不依赖装了 Office 的机器）。
"""

from __future__ import annotations

from pathlib import Path


def build_ppt(out_path: str | Path, image: str | Path,
              title: str = "演示结果") -> Path:
    """把 image 居中铺到一张 16:9 幻灯片上，文件名给什么就是什么。"""
    from pptx import Presentation
    from pptx.util import Emu

    img = Path(image)
    if not img.exists():
        raise FileNotFoundError(f"找不到图片：{img}")

    prs = Presentation()
    prs.slide_width = Emu(12192000)      # 13.333 in
    prs.slide_height = Emu(6858000)      # 7.5 in
    slide = prs.slides.add_slide(prs.slide_layouts[6])   # 空白版式

    # 几乎铺满整页（只留 2% 边距），按原图比例缩放居中
    max_w = int(prs.slide_width * 0.98)
    max_h = int(prs.slide_height * 0.98)
    from PIL import Image
    with Image.open(img) as im:
        w0, h0 = im.size
    scale = min(max_w / w0, max_h / h0)
    w, h = int(w0 * scale), int(h0 * scale)
    left = int((prs.slide_width - w) / 2)
    top = int((prs.slide_height - h) / 2)
    slide.shapes.add_picture(str(img), left, top, width=w, height=h)

    prs.core_properties.title = title
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out))
    return out
