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
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties

from .quant import ImageResult

FONT = "宋体"
THIN = Side(style="thin", color="FF000000")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
FILL_LABEL = PatternFill("solid", fgColor="FFBCF1FE")
FILL_DATA = PatternFill("solid", fgColor="FFFFFF00")
RED = "FFFF0000"

COL_W = {"A": 20.38, "B": 13.37, "C": 13.14, "D": 13.91,
         "E": 13.26, "F": 12.06, "G": 14.03, "H": 8.05}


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
        for row in ws[rng]:
            for c in row:
                c.border = BORDER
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
    ws = wb.active
    ws.title = "Sheet1"
    ws.sheet_view.showGridLines = False
    ws.sheet_view.zoomScale = 85

    ncol = len(groups) * repeats
    last_col = get_column_letter(1 + ncol)
    for i, letter in enumerate([get_column_letter(c) for c in range(1, 1 + ncol)],
                              start=1):
        ws.column_dimensions[letter].width = COL_W.get(letter, 12.5)

    # ---------- 行布局（单目标时与厂家模板逐行一致） ----------
    R_T1, R_H1, R_L1 = 6, 7, 8
    r_gray0 = 9
    r_ref = r_gray0 + k                     # 单目标 = 10
    R_T2 = r_ref + 1                        # 11
    R_H2, R_L2 = R_T2 + 1, R_T2 + 2         # 12, 13
    r_ratio0 = R_L2 + 1                     # 14
    r_ratio_last = r_ratio0 + k - 1
    fig_top = r_ratio_last + 3              # 图区起始行（表格紧下方）

    # 图区要占多少行：按图片真实比例算（行高 15pt ≈ 20px），上样量表跟着下移
    ngroups = len(groups)
    panel_w = 300 if ngroups <= 2 else 300 + (ngroups - 2) * 110
    chart_w = 250
    panel_rows = chart_rows = chart_step = 0
    charts: list = []
    panel = None
    if figures:
        if isinstance(figures, dict):
            panel = figures.get("panel")
            charts = [c for c in (figures.get("charts") or []) if c]
        else:                               # 旧格式：[{panel, chart}, ...]
            panel = figures[0].get("panel") if figures else None
            charts = [f.get("chart") for f in figures if f.get("chart")]
        panel_rows = _img_rows(panel, panel_w)
        chart_rows = max([_img_rows(c, chart_w) for c in charts] or [0])
        chart_step = chart_rows + 3 if charts else 0
        n_band = (len(charts) + 1) // 2
        chart_rows = n_band * chart_step
    R_SAMPLE = max(31, fig_top + max(panel_rows, chart_rows) + 2)
    R_T3 = R_SAMPLE
    R_T4 = R_SAMPLE + 5                     # 36
    r_cond0 = R_T4 + 2                      # 38
    r_cond_last = r_cond0 + k               # 39（含内参）

    ws.row_dimensions[1].height = 28.2
    for r in (R_T1, R_H1, R_H2):
        ws.row_dimensions[r].height = 25.8
    for r in (R_L1, R_L2):
        ws.row_dimensions[r].height = 19.0
    ws.row_dimensions[R_T4].height = 43.2

    # ---------- 抬头 ----------
    _merge(ws, f"A1:{last_col}1", "WB检测报告", size=22, bold=True, color=RED)

    _merge(ws, "A2:A2", "*客户姓名", bold=True, fill=FILL_LABEL)
    _merge(ws, "B2:C2", meta.get("客户姓名", ""), fill=FILL_DATA)
    _merge(ws, "D2:D2", "标本来源", bold=True, fill=FILL_LABEL)
    _merge(ws, "E2:E2", meta.get("标本来源", ""), fill=FILL_DATA)
    _merge(ws, "F2:F2", "标本类型", bold=True, fill=FILL_LABEL)
    _merge(ws, f"G2:{last_col}2", meta.get("标本类型", ""), fill=FILL_DATA)

    _merge(ws, "A3:A3", "*标本数量", bold=True, fill=FILL_LABEL)
    _merge(ws, "B3:C3", meta.get("标本数量", ""), fill=FILL_DATA)
    _merge(ws, "D3:D3", "*指标数量", bold=True, fill=FILL_LABEL)
    _merge(ws, "E3:E3", meta.get("指标数量", k + 1), fill=FILL_DATA)
    _merge(ws, "F3:F3", "报告日期", bold=True, fill=FILL_LABEL)
    _merge(ws, f"G3:{last_col}3",
           meta.get("报告日期") or "", fill=FILL_DATA)

    names = [t["name"] for t in targets] + [reference_name]
    _merge(ws, "A4:A4", "*检测指标", bold=True, fill=FILL_LABEL)
    _merge(ws, f"B4:{last_col}4",
           meta.get("检测指标") or "、".join(names), fill=FILL_DATA)

    _merge(ws, f"A5:{last_col}5",
           "*标本灰度值（以ImageJ软件取值。灰度值取值误差较大，以下数据仅供参考！）",
           size=11, bold=False, color=RED, align="left", fill=None)

    # ---------- 区块标题 ----------
    def block_title(row, text):
        rng = f"A{row}:{last_col}{row}"
        ws.merge_cells(rng)
        c = ws[rng.split(":")[0]]
        c.value = text
        _style(c, size=20, bold=True, fill=FILL_DATA, border=False)

    ngroups = len(groups)

    def header_rows(r_title, r_lane):
        for rep in range(1, repeats + 1):
            c1 = 2 + (rep - 1) * ngroups
            c2 = c1 + ngroups - 1
            rng = f"{get_column_letter(c1)}{r_title}:{get_column_letter(c2)}{r_title}"
            if c2 > c1:
                ws.merge_cells(rng)
            cell = ws[f"{get_column_letter(c1)}{r_title}"]
            cell.value = f"第{'一二三四五六七八九十'[rep - 1]}次重复"
            _style(cell, size=10, bold=True, fill=FILL_DATA, fmt="@")
            for row in ws[rng]:
                for cc in row:
                    cc.border = BORDER
                    cc.fill = FILL_DATA
        _style(ws[f"A{r_lane}"], bold=True, fill=FILL_DATA)
        ws[f"A{r_lane}"] = "检测指标/样品编号"
        for i, g in enumerate(groups * repeats):
            c = ws.cell(row=r_lane, column=2 + i)
            c.value = g
            _style(c, size=10, bold=True, fill=FILL_DATA, fmt="@")

    block_title(R_T1, "条带灰度值")
    header_rows(R_H1, R_L1)

    def gray_row(row, name, result: ImageResult):
        _style(ws.cell(row=row, column=1), bold=True, fill=FILL_DATA).value = name
        by = {(b.repeat, b.group): b for b in result.bands}
        for i, g in enumerate(groups * repeats):
            rep = i // ngroups + 1
            c = ws.cell(row=row, column=2 + i)
            band = by.get((rep, g))
            c.value = band.gray if band else 0
            _style(c, fill=FILL_DATA, fmt="0.00")

    for i, t in enumerate(targets):
        gray_row(r_gray0 + i, t["name"], t["result"])
    gray_row(r_ref, reference_name, reference)

    # ---------- 比值 ----------
    block_title(R_T2, "内参灰度值和条带灰度值比值")
    header_rows(R_H2, R_L2)
    cache: dict[tuple[int, int], float] = {}
    for j, t in enumerate(targets):
        row = r_ratio0 + j
        _style(ws.cell(row=row, column=1), bold=True, fill=FILL_DATA)
        ws.cell(row=row, column=1).value = f"{t['name']}/{reference_name}"
        r = t.get("ratio") or {}
        for i in range(ncol):
            col = get_column_letter(2 + i)
            rep = i // ngroups + 1
            g = groups[i % ngroups]
            c = ws.cell(row=row, column=2 + i)
            c.value = f"={col}{r_gray0 + j}/{col}{r_ref}"
            _style(c, fill=FILL_DATA, fmt="0.00")
            v = r.get((rep, g))
            if isinstance(v, (int, float)) and v == v:
                cache[(row, 2 + i)] = float(v)

    # ---------- 上样量 ----------
    block_title(R_T3, "上样量")
    _style(ws[f"A{R_T3 + 1}"], bold=True, fill=FILL_DATA).value = "样品编号"
    _style(ws[f"A{R_T3 + 2}"], bold=True, fill=FILL_DATA).value = "上样体积（uL）"
    for i, g in enumerate(groups):
        _style(ws.cell(row=R_T3 + 1, column=2 + i), bold=True, fill=FILL_DATA, fmt="@").value = g
        vol = meta.get("上样体积", 10)
        try:
            vol = int(vol) if float(vol) == int(float(vol)) else float(vol)
        except (TypeError, ValueError):
            pass
        _style(ws.cell(row=R_T3 + 2, column=2 + i), fill=FILL_DATA, fmt="0").value = vol

    # ---------- 电泳及转膜条件 ----------
    block_title(R_T4, "电泳及转膜条件")
    heads = ["一抗名称", "分子量（kDa）", "胶浓度", "浓缩胶\n电泳电压（V）",
             "分离胶\n电泳电压（V）", "转膜时间\n（恒流400mA）"]
    for i, h in enumerate(heads):
        _style(ws.cell(row=R_T4 + 1, column=1 + i), fill=FILL_DATA, wrap=True, fmt="@").value = h

    def _gel_text(v) -> str:
        """分离胶浓度按"10%"这种写法显示（配置里 0.1 / 10 都认）。"""
        if v is None or v == "":
            return ""
        try:
            f = float(str(v).replace("%", "").strip())
        except ValueError:
            return str(v)
        pct = f * 100 if f <= 1 else f
        return f"{pct:g}%"

    def cond_row(row, name, info: dict):
        _style(ws.cell(row=row, column=1), bold=False).value = name
        vals = [info.get("mw", ""), _gel_text(info.get("gel", 0.1)),
                info.get("stack_v", 80), info.get("sep_v", 120),
                info.get("transfer", "40min")]
        for i, v in enumerate(vals):
            # 分子量/胶浓度/转膜时间是文本；两个电压写整数（80 / 120）
            fmt = "@" if i in (0, 1, 4) else "0"
            _style(ws.cell(row=row, column=2 + i), bold=False, fmt=fmt).value = v

    for i, t in enumerate(targets):
        cond_row(r_cond0 + i, t["name"], (t.get("cond") or {}))
    cond_row(r_cond0 + k, reference_name, (meta.get("reference_cond") or {}))

    # ---------- 配图：一张条带总图（左边）+ 柱状图两两并排（右边） ----------
    if figures:
        from openpyxl.drawing.image import Image as XLImage

        def _place(path, anchor, width_px):
            if not path or not Path(path).exists():
                return
            im = XLImage(str(path))
            w0, h0 = im.width, im.height
            im.width = width_px
            im.height = int(h0 * width_px / max(w0, 1))
            ws.add_image(im, anchor)

        _place(panel, f"A{fig_top}", panel_w)
        base_col = _col_after_px(panel_w)
        pos = (get_column_letter(base_col), get_column_letter(base_col + 4))
        for i, ch in enumerate(charts):
            band = i // 2
            _place(ch, f"{pos[i % 2]}{fig_top + band * chart_step}", chart_w)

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

    # ---------- 页面设置：保证别人打开/打印时整张表都在视野内 ----------
    ws.print_area = f"A1:{last_col}{r_cond_last}"
    ws.page_setup.orientation = "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.print_options.horizontalCentered = True
    ws.freeze_panes = None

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
