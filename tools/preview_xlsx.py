"""把 xlsx 粗略渲染成 PNG，用来肉眼比对版式（不是精确还原，够看差别）。

用法：python tools/preview_xlsx.py 文件.xlsx 输出.png [最大宽度]
"""
import sys
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from PIL import Image, ImageDraw, ImageFont

PX_PER_CHAR = 7.0
DEFAULT_COL_W = 8.89


def _font(size_pt: float, bold: bool = False):
    px = max(8, int(round(size_pt * 96 / 72)))
    for name in (("msyhbd.ttc", "simhei.ttf") if bold else ("msyh.ttc", "simsun.ttc")):
        try:
            return ImageFont.truetype(name, px)
        except Exception:
            continue
    return ImageFont.load_default()


def _num(v, fmt: str) -> str:
    if isinstance(v, (int, float)):
        if fmt and "%" in fmt:
            return f"{v * 100:.0f}%"
        if fmt and fmt.startswith("0.00"):
            return f"{v:.2f}"
        if float(v) == int(v):
            return str(int(v))
        return f"{v:g}"
    return "" if v is None else str(v)


def render(src: str, dst: str, max_w: int = 1100) -> Path:
    ws = load_workbook(src).active
    max_row = ws.max_row
    max_col = ws.max_column

    widths = {}
    for c in range(1, max_col + 2):
        letter = get_column_letter(c)
        dim = ws.column_dimensions.get(letter)
        w = (dim.width if dim and dim.width else DEFAULT_COL_W)
        widths[c] = int(round(w * PX_PER_CHAR + 5))

    heights = {}
    for r in range(1, max_row + 2):
        dim = ws.row_dimensions.get(r)
        h = dim.height if dim and dim.height else 14.4
        heights[r] = int(round(h * 96 / 72))

    xs = {1: 0}
    for c in range(1, max_col + 2):
        xs[c + 1] = xs[c] + widths[c]
    ys = {1: 0}
    for r in range(1, max_row + 2):
        ys[r + 1] = ys[r] + heights[r]

    W, H = xs[max_col + 1], ys[max_row + 1]
    img = Image.new("RGB", (max(W, 10), max(H, 10)), "white")
    dr = ImageDraw.Draw(img)

    merged = {}
    skip = set()
    for rng in ws.merged_cells.ranges:
        r1, c1, r2, c2 = rng.min_row, rng.min_col, rng.max_row, rng.max_col
        merged[(r1, c1)] = (r2, c2)
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                if (r, c) != (r1, c1):
                    skip.add((r, c))

    for r in range(1, max_row + 1):
        for c in range(1, max_col + 1):
            if (r, c) in skip:
                continue
            cell = ws.cell(r, c)
            r2, c2 = merged.get((r, c), (r, c))
            x0, x1 = xs[c], xs[c2 + 1]
            y0, y1 = ys[r], ys[r2 + 1]

            fl = cell.fill
            if fl is not None and fl.patternType:
                rgb = fl.fgColor.rgb
                if isinstance(rgb, str) and len(rgb) == 8:
                    dr.rectangle([x0, y0, x1 - 1, y1 - 1], fill="#" + rgb[2:])

            b = cell.border
            for side, coords in ((b.left, (x0, y0, x0, y1 - 1)),
                                 (b.right, (x1 - 1, y0, x1 - 1, y1 - 1)),
                                 (b.top, (x0, y0, x1 - 1, y0)),
                                 (b.bottom, (x0, y1 - 1, x1 - 1, y1 - 1))):
                if side and side.style:
                    dr.line(coords, fill="black", width=1)

            text = _num(cell.value, cell.number_format)
            if not text:
                continue
            text = text.splitlines()[0]
            f = cell.font
            font = _font(f.sz or 11, bool(f.bold))
            color = "#000000"
            try:
                if f.color is not None and f.color.rgb and f.color.type == "rgb":
                    color = "#" + f.color.rgb[2:]
            except Exception:
                pass
            al = cell.alignment.horizontal or ("right" if isinstance(cell.value, (int, float)) else "left")
            tw = dr.textlength(text, font=font)
            th = font.size
            if al == "center":
                tx = (x0 + x1 - tw) / 2
            elif al == "right":
                tx = x1 - tw - 3
            else:
                tx = x0 + 3
            ty = (y0 + y1 - th) / 2 - 1
            dr.text((tx, ty), text, font=font, fill=color)

    # 图片
    import io
    from openpyxl.drawing.image import Image as XLImage  # noqa: F401
    for im in getattr(ws, "_images", []):
        try:
            anchor = im.anchor._from
            blob = im._data()
            pic = Image.open(io.BytesIO(blob))
        except Exception:
            continue
        w = 560
        h = int(round(im.height * w / max(im.width, 1)))
        px = xs.get(anchor.col + 1, 0) + (anchor.colOff or 0) / 9525
        py = ys.get(anchor.row + 1, 0) + (anchor.rowOff or 0) / 9525
        img.paste(pic.convert("RGB").resize((max(w, 1), max(h, 1))), (int(px), int(py)))

    if img.width > max_w:
        ratio = max_w / img.width
        img = img.resize((max_w, int(img.height * ratio)), Image.LANCZOS)

    out = Path(dst)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out


if __name__ == "__main__":
    src = sys.argv[1]
    dst = sys.argv[2] if len(sys.argv) > 2 else "preview.png"
    mw = int(sys.argv[3]) if len(sys.argv) > 3 else 1100
    print(render(src, dst, mw))
