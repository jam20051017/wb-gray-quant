"""生成与"WB-结果分析.xlsx"版式一致的报告工作簿。

支持**多个目标蛋白**（每个目标蛋白一行灰度值 + 一行比值 + 一行电泳条件），
版式在单目标时与厂家模板逐行一致；多目标时把下方的"上样量/电泳条件"整体下移。
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import column_index_from_string, get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties

from .quant import ImageResult

FONT = "宋体"
THIN = Side(style="thin", color="FF000000")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
FILL_LABEL = PatternFill("solid", fgColor="FFBCF1FE")
FILL_DATA = PatternFill("solid", fgColor="FFFFFF00")
RED = "FFFF0000"

# A 列放"检测指标/样品编号"，其余数据列统一宽度：
# 早期版本 H 列固定 8.05（为了标题合并到 H），列数一多数字就被压成 ######。
COL_A_W = 20.38
COL_W_DEFAULT = 11.6


def _style(cell, *, size=11, bold=False, color=None, fill=None,
           align="center", valign="center", border=True, wrap=False, fmt=None):
    cell.font = Font(name=FONT, size=size, bold=bold, color=color)
    cell.alignment = Alignment(horizontal=align, vertical=valign, wrap_text=wrap)
    if fill is not None:
        cell.fill = fill
    if border:
        cell.border = BORDER
    if fmt:
        cell.number_format = fmt
    return cell


def _merge(ws, rng, value, **kw):
    if ":" in rng and rng.split(":")[0] != rng.split(":")[1]:
        ws.merge_cells(rng)
    first = rng.split(":")[0]
    cell = _style(ws[first], **kw)
    cell.value = value
    if kw.get("border", True):
        if ":" in rng:
            for row in ws[rng]:
                for c in row:
                    c.border = BORDER
        else:
            cell.border = BORDER
    return cell


def _col_after_px(px: float) -> int:
    """表格里放下一张 px 宽的图后，下一张图该从第几列开始（按实际列宽估算）。"""
    acc, c = 0.0, 1
    while acc < px and c < 60:
        acc += 148.0 if c == 1 else (92.0 if c in (2, 3) else 64.0)
        c += 1
    return c


def _img_rows(path, width_px: int) -> int:
    """图片按给定宽度放进表格后大约占多少行（行高按 20px 估）。"""
    if not path or not Path(path).exists():
        return 0
    try:
        from PIL import Image as _PIL
        with _PIL.open(path) as im:
            w0, h0 = im.size
    except Exception:
        return 0
    return int(round(h0 * width_px / max(w0, 1) / 20.0)) + 2


def _inject_cache(path: Path, values: dict[tuple[int, int], float]) -> bool:
    """把公式单元格的计算结果写进 <v>。

    openpyxl 只会写出 `<f>`，不写缓存值；Excel 打开会自动重算，但一些查看器
    （手机版 WPS、在线预览、Numbers）不重算，就会显示空白或同一个值。
    这里把结果一并写进去，两种查看器都能看到正确数字。
    """
    if not values:
        return True
    tmp = path.with_name(path.stem + ".tmp" + path.suffix)
    try:
        with zipfile.ZipFile(path) as zin, \
                zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == "xl/worksheets/sheet1.xml":
                    txt = data.decode("utf-8")
                    for (r, c), v in values.items():
                        ref = f"{get_column_letter(c)}{r}"
                        # openpyxl 会写成 <f>..</f><v></v>，空的 <v> 要替换掉
                        pat = re.compile(
                            r'(<c r="%s"[^>]*>)(<f>[^<]*</f>)'
                            r'(?:<v>[^<]*</v>|<v\s*/>)?(</c>)' % ref)
                        txt = pat.sub(
                            lambda m, _v=v: f"{m.group(1)}{m.group(2)}<v>{_v:.10g}</v>{m.group(3)}",
                            txt, count=1)
                    data = txt.encode("utf-8")
                zout.writestr(item, data)
        tmp.replace(path)
        return True
    except Exception:
        try:
            tmp.unlink()
        except Exception:
            pass
        return False


def build_report(out_path: str | Path, *,
                 targets: list[dict] | None = None,
                 reference: ImageResult,
                 reference_name: str,
                 groups: list[str],
                 repeats: int,
                 meta: dict | None = None,
                 params: dict | None = None,
                 extra_sheets: bool = False,
                 figures: list[dict] | None = None,
                 # —— 兼容旧调用（单目标）——
                 target: ImageResult | None = None,
                 ratio: dict | None = None,
                 target_name: str = "",
                 stats: dict | None = None) -> Path:
    """targets: [{"name": str, "result": ImageResult, "ratio": dict, "stats": dict}, ...]"""
    meta = meta or {}
    if targets is None:
        if target is None:
            raise ValueError("build_report 需要 targets（或旧的 target 参数）")
        targets = [{"name": target_name, "result": target,
                    "ratio": ratio or {}, "stats": stats or {}}]
    figures = figures or []
    k = len(targets)

    wb = Workbook()
    # 默认字体也设成宋体，否则没显式设置的空单元格是 Calibri（跟厂家文件不一致）
    try:
        wb._named_styles["Normal"].font = Font(name=FONT, size=11)
    except Exception:
        pass
    ws = wb.active
    ws.title = "Sheet1"
    # 版式照厂家文件：默认列宽、100% 缩放、网格线保持显示

    ncol = len(groups) * repeats
    last_col = get_column_letter(1 + ncol)
    ws.sheet_format.defaultColWidth = 11.0
    ws.column_dimensions["A"].width = 14.5      # 放得下"检测指标/样品编号"，别被裁掉

    # ---------- 行布局（与厂家「WB-结果分析.xlsx」逐行一致） ----------
    R_T1, R_H1, R_L1 = 6, 7, 8
    r_gray0 = 9
    r_ref = r_gray0 + k
    R_T2 = r_ref + 1
    R_H2, R_L2 = R_T2 + 1, R_T2 + 2
    r_ratio0 = R_L2 + 1
    r_ratio_last = r_ratio0 + k - 1

    panel_w = 560
    panel = None
    if figures:
        if isinstance(figures, dict):
            panel = figures.get("panel")
        elif figures:
            panel = figures[0].get("panel")
    img_rows = _img_rows(panel, panel_w)
    img_top = r_ratio_last + 6

    R_SAMPLE = max(31, img_top + img_rows + 2)
    R_T3 = R_SAMPLE
    R_T4 = R_SAMPLE + 5
    r_cond0 = R_T4 + 2
    r_cond_last = r_cond0 + k

    last_merge_col = max(last_col, "H")
    ws.row_dimensions[1].height = 28.2
    for r in (R_T1, R_T2):
        ws.row_dimensions[r].height = 25.8
    ws.row_dimensions[R_T4 + 1].height = 43.2

    # ---------- 抬头 ----------
    _merge(ws, f"A1:{last_merge_col}1", "WB检测报告", size=22, bold=True, color=RED)

    _merge(ws, "A2", "*客户姓名", bold=True, fill=FILL_LABEL)
    _merge(ws, "B2:C2", meta.get("客户姓名", ""))
    _merge(ws, "D2", "标本来源", bold=True, fill=FILL_LABEL)
    _merge(ws, "E2", meta.get("标本来源", ""))
    _merge(ws, "F2", "标本类型", bold=True, fill=FILL_LABEL)
    _merge(ws, f"G2:{last_merge_col}2", meta.get("标本类型", ""))

    _merge(ws, "A3", "*标本数量", bold=True, fill=FILL_LABEL)
    _merge(ws, "B3:C3", meta.get("标本数量", ""))
    _merge(ws, "D3", "*指标数量", bold=True, fill=FILL_LABEL)
    _merge(ws, "E3", meta.get("指标数量", ""))
    _merge(ws, "F3", "报告日期", bold=True, fill=FILL_LABEL)
    _merge(ws, f"G3:{last_merge_col}3", meta.get("报告日期") or "")

    names = [t["name"] for t in targets] + [reference_name]
    _merge(ws, "A4", "*检测指标", bold=True, fill=FILL_LABEL)
    _merge(ws, f"B4:{last_merge_col}4", meta.get("检测指标") or "")

    _merge(ws, f"A5:{last_merge_col}5",
           "*标本灰度值（以Image软件取值。灰度值取值误差较大，以下数据仅供参考！）",
           size=11, bold=False, color=RED, align="left", border=False)

    # ---------- 区块标题（20 号加粗、无底色） ----------
    def block_title(row, text, span="E"):
        rng = f"A{row}:{span}{row}"
        ws.merge_cells(rng)
        c = ws[rng.split(":")[0]]
        c.value = text
        _style(c, size=20, bold=True, border=False, align="left", wrap=True)

    ngroups = len(groups)

    def _label(cell, value, **kw):
        kw.setdefault("bold", True)
        _style(cell, fill=FILL_LABEL, **kw)
        cell.value = value

    def header_rows(r_title, r_lane):
        for rep in range(1, repeats + 1):
            c1 = 2 + (rep - 1) * ngroups
            c2 = c1 + ngroups - 1
            rng = f"{get_column_letter(c1)}{r_title}:{get_column_letter(c2)}{r_title}"
            if c2 > c1:
                ws.merge_cells(rng)
            cell = ws[f"{get_column_letter(c1)}{r_title}"]
            cell.value = f"第{'一二三四五六七八九十'[rep - 1]}次重复"
            _style(cell, size=10, bold=True, border=False, fmt="@")
        _label(ws[f"A{r_lane}"], "检测指标/样品编号")
        ws[f"A{r_lane}"].font = Font(name="Times New Roman", size=11, bold=True)
        ws[f"A{r_lane}"].fill = PatternFill("solid", fgColor="FF00B0F0")
        for i, g in enumerate(groups * repeats):
            rep = i // ngroups + 1
            cell = ws.cell(row=r_lane, column=2 + i)
            cell.value = g
            _style(cell, bold=True, fmt="@")
            cell.fill = PatternFill("solid",
                                    fgColor=FILL_LABEL.fgColor.rgb if rep % 2 else "FFFFFF00")

    block_title(R_T1, "条带灰度值")
    header_rows(R_H1, R_L1)

    def gray_row(row, name, result: ImageResult):
        _label(ws.cell(row=row, column=1), name)
        by = {(b.repeat, b.group): b for b in result.bands}
        for i, g in enumerate(groups * repeats):
            rep = i // ngroups + 1
            c = ws.cell(row=row, column=2 + i)
            band = by.get((rep, g))
            c.value = band.gray if band else 0
            _style(c, border=False, fmt="0")      # 灰度值取整，不留小数点

    for i, t in enumerate(targets):
        gray_row(r_gray0 + i, t["name"], t["result"])
    gray_row(r_ref, reference_name, reference)

    # ---------- 比值 ----------
    block_title(R_T2, "目的条带和内参条带比值")
    header_rows(R_H2, R_L2)
    cache: dict[tuple[int, int], float] = {}
    for j, t in enumerate(targets):
        row = r_ratio0 + j
        _label(ws.cell(row=row, column=1), f"{t['name']} /{reference_name}")
        r = t.get("ratio") or {}
        for i in range(ncol):
            col = get_column_letter(2 + i)
            rep = i // ngroups + 1
            g = groups[i % ngroups]
            c = ws.cell(row=row, column=2 + i)
            c.value = f"={col}{r_gray0 + j}/{col}{r_ref}"
            _style(c, border=False, fmt="0.00_ ")
            v = r.get((rep, g))
            if isinstance(v, (int, float)) and v == v:
                cache[(row, 2 + i)] = float(v)

    # ---------- 上样量 ----------
    _label(ws[f"A{R_T3}"], "上样量")
    _label(ws[f"A{R_T3 + 1}"], "样品编号")
    _label(ws[f"A{R_T3 + 2}"], "体积（uL)")
    for i, g in enumerate(groups):
        _label(ws.cell(row=R_T3 + 1, column=2 + i), g, fmt="@")
        vol = meta.get("上样体积", 10)
        try:
            vol = int(vol) if float(vol) == int(float(vol)) else float(vol)
        except (TypeError, ValueError):
            pass
        c = ws.cell(row=R_T3 + 2, column=2 + i)
        c.value = vol
        _style(c, fmt="General")

    # ---------- 电泳及转膜条件 ----------
    rng = f"A{R_T4}:F{R_T4}"
    ws.merge_cells(rng)
    c = ws[f"A{R_T4}"]
    c.value = "电泳及转膜条件"
    _style(c, bold=True, fill=FILL_LABEL)
    heads = ["一抗名称", "分子量（kDa）", "分离胶浓度", "浓缩胶\n电泳电压（V）",
             "分离胶\n电泳电压（V）", "转膜时间\n（恒流400mA）"]
    for i, h in enumerate(heads):
        _style(ws.cell(row=R_T4 + 1, column=1 + i), wrap=True, fmt="@").value = h

    def cond_row(row, name, info: dict):
        _label(ws.cell(row=row, column=1), name, bold=False)
        gel = info.get("gel", 0.1)
        try:
            gel = float(str(gel).replace("%", "").strip())
            if gel > 1:
                gel = gel / 100.0
        except (TypeError, ValueError):
            gel = 0.1
        vals = [info.get("mw", ""), gel, info.get("stack_v", 80),
                info.get("sep_v", 120), info.get("transfer", "40min")]
        fmts = ["@", "0%", "General", "General", "@"]
        for i, (v, fmt) in enumerate(zip(vals, fmts)):
            _style(ws.cell(row=row, column=2 + i), fmt=fmt).value = v

    for i, t in enumerate(targets):
        cond_row(r_cond0 + i, t["name"], (t.get("cond") or {}))
    cond_row(r_cond0 + k, reference_name, (meta.get("reference_cond") or {}))

    # ---------- 配图：一张连续膜片图（不切开） ----------
    if panel and Path(panel).exists():
        from openpyxl.drawing.image import Image as XLImage

        im = XLImage(str(panel))
        w0, h0 = im.width, im.height
        im.width = panel_w
        im.height = int(h0 * panel_w / max(w0, 1))
        ws.add_image(im, f"A{img_top}")

    # ---------- 附加明细页 ----------
    if extra_sheets:
        detail = wb.create_sheet("ImageJ测量明细")
        cols = ["图片", "指标", "泳道", "分组", "重复", "Selection X", "Selection Y",
                "Width", "Height", "Area", "Mean", "Min", "Max",
                "IntDen", "RawIntDen", "背景Mean", "净IntDen(灰度值)", "比值"]
        detail.append(cols)
        for c in detail[1]:
            c.font = Font(name=FONT, bold=True)
            c.fill = FILL_LABEL
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for t in targets:
            res, name = t["result"], t["name"]
            for im in res.images:
                for b in res.bands:
                    if b.image_index != res.images.index(im):
                        continue
                    detail.append([
                        Path(im.path).name, name, b.lane + 1, b.group, b.repeat,
                        b.roi.x, b.roi.y, b.roi.w, b.roi.h,
                        b.area, round(b.mean, 3), b.min, b.max,
                        round(b.intden, 1), int(b.intden),
                        round(b.bg_mean, 3), round(b.net_intden, 1),
                        round((t.get("ratio") or {}).get((b.repeat, b.group), float("nan")), 6),
                    ])
        for im in reference.images:
            for b in reference.bands:
                if b.image_index != reference.images.index(im):
                    continue
                detail.append([
                    Path(im.path).name, reference_name, b.lane + 1, b.group, b.repeat,
                    b.roi.x, b.roi.y, b.roi.w, b.roi.h,
                    b.area, round(b.mean, 3), b.min, b.max,
                    round(b.intden, 1), int(b.intden),
                    round(b.bg_mean, 3), round(b.net_intden, 1), None,
                ])
        widths = [16, 9, 6, 6, 6, 10, 10, 7, 7, 8, 9, 6, 6, 12, 12, 10, 15, 9]
        for i, w in enumerate(widths, start=1):
            detail.column_dimensions[get_column_letter(i)].width = w
        detail.freeze_panes = "A2"

        sm = wb.create_sheet("分组汇总")
        heads = ["指标", "分组", "n", "平均比值", "SD", "SEM", "相对表达量"]
        sm.append(heads)
        for c in sm[1]:
            c.font = Font(name=FONT, bold=True)
            c.fill = FILL_LABEL
            c.alignment = Alignment(horizontal="center", vertical="center")
        for t in targets:
            st = t.get("stats") or {}
            for g in groups:
                s = st.get(g)
                if not s:
                    continue
                sm.append([t["name"], g, s["n"], round(s["mean"], 4), round(s["sd"], 4),
                           round(s["sem"], 4), round(s["relative"], 3)])
        for row in sm.iter_rows(min_row=2, max_row=sm.max_row, max_col=len(heads)):
            for c in row:
                c.font = Font(name=FONT)
                c.alignment = Alignment(horizontal="center", vertical="center")
                if isinstance(c.value, float):
                    c.number_format = "0.0000"
        for i, w in enumerate([12, 10, 6, 12, 12, 12, 12], start=1):
            sm.column_dimensions[get_column_letter(i)].width = w
        sm.cell(row=sm.max_row + 2, column=1,
                value=f"相对表达量 = 各组平均比值 / {groups[0]} 组平均比值").font = Font(
            name=FONT, size=9, italic=True)

        par = wb.create_sheet("测量参数")
        par.append(["项目", "值"])
        for c in par[1]:
            c.font = Font(name=FONT, bold=True)
            c.fill = FILL_LABEL
        for key, v in (params or {}).items():
            par.append([key, str(v)])
        par.column_dimensions["A"].width = 34
        par.column_dimensions["B"].width = 70

    # 空单元格默认字体是 Calibri，厂家文件里是宋体 11；
    # 统一刷一遍（只改字体名/字号，不动加粗和颜色）
    for row in ws.iter_rows(min_row=1, max_row=max(ws.max_row, r_cond_last + 2),
                            max_col=column_index_from_string(last_merge_col)):
        for c in row:
            f = c.font
            if f.name != FONT:
                c.font = Font(name=FONT, size=f.sz or 11, bold=f.bold,
                              color=f.color, italic=f.italic)

    try:
        wb.calculation.fullCalcOnLoad = True
    except Exception:
        pass

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    if cache and not _inject_cache(out_path, cache):
        print("[提示] 比值缓存值写入失败（公式仍然有效，Excel/WPS 打开会自动重算）")
    return out_path
