# -*- coding: utf-8 -*-
"""默认导出：版式与用户示例《抗体信息表》保持一致。

表1「抗体信息」——与示例表同构，一行一个靶标：
    行1    一抗信息（A:F 合并，绿底、宋体 14 加粗，行高 17.5）
    行2    表头：一抗名称 / 一抗来源种属 / 生产商 / 货号 / 稀释方法 / 稀释比例
    行3..  每个靶标一行（取该靶标检索到的抗体，优先三鹰，依次顺延）
    行N    二抗信息（同款标题）
    行N+1  表头：二抗名称(A:B合并) / 生产商 / 货号 / 稀释方法 / 稀释比例
    行N+2  二抗行（A:B 合并，留空待填）
    行N+3  二抗行

表2「各厂商对照」——同一靶标在各厂商的结果，附产品页链接，便于换选与核对。
"""

import math
import re
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .config import (DILUENT_PRIMARY, MISSING, OUTPUT_DIR,
                     SECONDARY_FIXED, SITE_SHORT, SITES)

RATIO = r"1\s*[:：]\s*\d+(?:,\d{3})*\s*[-–]\s*(?:1\s*[:：]\s*)?\d+(?:,\d{3})*"
WB_RATIO = re.compile(r"WB\s*[：:]?\s*(" + RATIO + r")", re.I)


def _wb_only(dil):
    """取 WB 的推荐稀释比（无 WB 则取第一段），返回原始区间文本。"""
    if not dil or str(dil).strip() == MISSING:
        return None
    text = str(dil)
    m = WB_RATIO.search(text)
    if m:
        return m.group(1).strip()
    parts = [p.strip() for p in re.split(r"[；;]", text) if p.strip()]
    if not parts:
        return None
    inner = [p.strip() for p in parts[0].split(",") if p.strip()]
    return inner[0] if inner else parts[0]


def median_ratio(dil):
    """把“1:1000-1:6000”这类区间折算成中位数“1:3500”；单值直接返回。"""
    seg = _wb_only(dil)
    if not seg:
        return None
    mid = None
    m = re.search(r"1\s*[:：]\s*(\d[\d,]*)\s*[-–~]\s*(?:1\s*[:：]\s*)?(\d[\d,]*)", seg)
    if m:
        a = int(m.group(1).replace(",", ""))
        b = int(m.group(2).replace(",", ""))
        mid = (a + b) / 2
    else:
        m = re.search(r"1\s*[:：]\s*(\d[\d,]*)", seg)
        if m:
            mid = float(m.group(1).replace(",", ""))
    if mid is None:
        return None
    # 取最接近中位数的“整数”：保留 1 位有效数字（27500 -> 30000，22500 -> 20000，1250 -> 1000）
    if mid < 1000:
        step = max(500, int(round(mid / 500.0)) * 500)
    else:
        unit = 10 ** int(math.floor(math.log10(mid)))
        step = int(round(mid / unit) * unit)
    return f"1:{step}"


def build_workbook(records, logs, targets, out_path=None, filters=None, with_detail=False):
    """filters: {"species": [...], "apps": [...]}；有筛选时在主表增加反应性/应用两列，便于核对。"""
    show_extra = False        # 严格按模板 6 列，任何情况下都不加列
    heads = ["一抗名称", "一抗来源种属"]
    if show_extra:
        heads += ["种属反应性", "应用"]
    heads += ["生产商", "货号", "稀释方法", "稀释比例"]
    ncol = len(heads)
    thin = Side(style="thin")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left_wrap = Alignment(horizontal="left", vertical="center", wrap_text=True)

    title_font = Font(name="宋体", size=14, bold=True)
    head_font = Font(name="宋体", size=11, bold=True)
    body_font = Font(name="宋体", size=11)
    body_bold = Font(name="宋体", size=11, bold=True)
    sec_font = Font(name="Times New Roman", size=11, bold=True)
    link_font = Font(name="宋体", size=10, color="0563C1", underline="single")
    title_fill = PatternFill("solid", fgColor="E2EFD9")
    miss_font = Font(name="宋体", size=11, color="9A9A9A", italic=True)

    wb = Workbook()
    ws = wb.active
    ws.title = "抗体信息"

    def title_row(sheet, row, text):
        for c in range(1, ncol + 1):
            cell = sheet.cell(row=row, column=c)
            cell.fill = title_fill
            cell.border = Border()
        sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=ncol)
        cell = sheet.cell(row=row, column=1, value=text)
        cell.font = title_font
        cell.fill = title_fill
        cell.alignment = center
        sheet.row_dimensions[row].height = 17.5

    # ---------- 表1：一抗信息（一行一个靶标） ----------
    title_row(ws, 1, "一抗信息")
    for i, h in enumerate(heads, start=1):
        cell = ws.cell(row=2, column=i, value=h)
        cell.font = head_font
        cell.alignment = center
        cell.border = border

    site_order = {s["key"]: i for i, s in enumerate(SITES)}
    by_target = {}
    for r in records:
        if r.get("status") == "已检索":
            by_target.setdefault(r.get("target"), []).append(r)
    for k in by_target:
        by_target[k].sort(key=lambda r: site_order.get(r.get("site"), 99))

    row = 3
    for t in targets:
        hits = by_target.get(t) or []
        best = hits[0] if hits else None
        base = [
            t,
            (best.get("host") if best and best.get("host") != MISSING else MISSING),
        ]
        if show_extra:
            base += [
                (best.get("reactivity") if best and best.get("reactivity") != MISSING else MISSING),
                (best.get("applications") if best and best.get("applications") != MISSING else MISSING),
            ]
        vals = base + [
            (SITE_SHORT.get(best.get("site")) if best else MISSING),
            (best.get("catalog") if best and best.get("catalog") != MISSING else MISSING),
            DILUENT_PRIMARY,
            (median_ratio(best.get("dilution")) if best else None) or MISSING,
        ]
        for i, v in enumerate(vals, start=1):
            cell = ws.cell(row=row, column=i, value=v)
            cell.font = miss_font if v == MISSING else (body_bold if i == 1 else body_font)
            cell.alignment = center
            cell.border = border
        ws.row_dimensions[row].height = 15
        row += 1

    # ---------- 表1：二抗信息（保留空行待填） ----------
    title_row(ws, row, "二抗信息")
    hr = row + 1

    sec_heads = ["二抗名称", None]
    if show_extra:
        sec_heads += ["种属反应性", "应用"]
    sec_heads += ["生产商", "货号", "稀释方法", "稀释比例"]
    for i, h in enumerate(sec_heads, start=1):
        cell = ws.cell(row=hr, column=i)
        cell.border = border
        cell.alignment = center
        if h:
            cell.value = h
            cell.font = head_font
    ws.merge_cells(start_row=hr, start_column=1, end_row=hr, end_column=2)
    ws.cell(row=hr, column=1).font = head_font
    ws.cell(row=hr, column=1).alignment = center

    for k, item in enumerate(SECONDARY_FIXED):
        rr = hr + 1 + k
        vals = [item["name"], None]
        if show_extra:
            vals += [None, None]
        vals += [item["vendor"], item["catalog"], item["diluent"], item["ratio"]]
        for i, v in enumerate(vals, start=1):
            cell = ws.cell(row=rr, column=i, value=v)
            cell.border = border
            cell.alignment = center
            cell.font = sec_font if i <= 2 else body_font
        ws.merge_cells(start_row=rr, start_column=1, end_row=rr, end_column=2)
        ws.cell(row=rr, column=1).font = sec_font
        ws.row_dimensions[rr].height = 15

    widths = [22.36, 17.18] + ([26.0, 22.0] if show_extra else []) + [25.36, 24.9, 28.0, 25.63]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    # ---------- 表2：各厂商对照 ----------
    s2 = wb.create_sheet("各厂商对照")
    heads = ["靶标", "生产商", "一抗名称", "一抗来源种属", "货号", "稀释比例", "产品页链接"]
    for i, h in enumerate(heads, start=1):
        c = s2.cell(row=1, column=i, value=h)
        c.font = head_font
        c.fill = title_fill
        c.alignment = center
        c.border = border

    target_order = {t: i for i, t in enumerate(targets)}
    rows = [r for r in records if r.get("status") == "已检索" and not r.get("is_secondary")]
    rows.sort(key=lambda r: (target_order.get(r.get("target"), 99), site_order.get(r.get("site"), 99)))

    r2 = 2
    for r in rows:
        vals = [
            r.get("target"),
            SITE_SHORT.get(r.get("site"), r.get("site_label", "")),
            "" if r.get("name") == MISSING else r.get("name"),
            "" if r.get("host") == MISSING else r.get("host"),
            "" if r.get("catalog") == MISSING else r.get("catalog"),
            median_ratio(r.get("dilution")) or "",
            r.get("url") or "",
        ]
        for i, v in enumerate(vals, start=1):
            c = s2.cell(row=r2, column=i, value=v)
            c.font = body_font
            c.alignment = left_wrap if i in (3, 7) else center
            c.border = border
        link = s2.cell(row=r2, column=7)
        if link.value:
            link.hyperlink = link.value
            link.font = link_font
        r2 += 1

    # 未检索到的也列出来，方便判断
    for r in records:
        if r.get("status") == "已检索" or r.get("is_secondary"):
            continue
        vals = [r.get("target"), SITE_SHORT.get(r.get("site"), r.get("site_label", "")),
                r.get("message") or "未检索到", "", "", "", r.get("url") or ""]
        for i, v in enumerate(vals, start=1):
            c = s2.cell(row=r2, column=i, value=v)
            c.font = miss_font
            c.alignment = left_wrap if i in (3, 7) else center
            c.border = border
        r2 += 1

    for i, w in enumerate([14, 14, 52, 15, 18, 26, 56], start=1):
        s2.column_dimensions[get_column_letter(i)].width = w
    s2.freeze_panes = "A2"

    # ---------- 明细表（可选） ----------
    if with_detail:
        d = wb.create_sheet("抗体明细")
        d_heads = ["名称", "别名", "反应种属", "观测分子量", "种属反应性", "货号", "厂家", "稀释方法"]
        for i, h in enumerate(d_heads, start=1):
            cell = d.cell(row=1, column=i, value=h)
            cell.font = Font(name="宋体", size=11, bold=True)
            cell.alignment = center
            cell.border = border
            cell.fill = PatternFill("solid", fgColor="E2EFD9")
        d.row_dimensions[1].height = 20
        r = 2
        for t in targets:
            hits = by_target.get(t) or [None]
            for b in hits:
                vals = [
                    (b.get("name") if b and b.get("name") != MISSING else MISSING),
                    (b.get("aliases") if b and b.get("aliases") not in (None, "", MISSING) else MISSING),
                    (b.get("host") if b and b.get("host") != MISSING else MISSING),
                    (b.get("mw") if b and b.get("mw") != MISSING else MISSING),
                    (b.get("reactivity") if b and b.get("reactivity") != MISSING else MISSING),
                    (b.get("catalog") if b and b.get("catalog") != MISSING else MISSING),
                    (SITE_SHORT.get(b.get("site")) if b else MISSING),
                    DILUENT_PRIMARY if b else "",
                ]
                for i, v in enumerate(vals, start=1):
                    cell = d.cell(row=r, column=i, value=v)
                    cell.font = miss_font if v == MISSING else body_font
                    cell.alignment = left_wrap if i in (1, 2, 5) else center
                    cell.border = border
                d.row_dimensions[r].height = 15
                r += 1
        for i, w in enumerate([42, 40, 12, 16, 34, 16, 12, 20], start=1):
            d.column_dimensions[get_column_letter(i)].width = w
        d.freeze_panes = "A2"

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    if not out_path:
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        out_path = OUTPUT_DIR / f"抗体信息表_{stamp}.xlsx"
    wb.save(out_path)
    return str(out_path)
