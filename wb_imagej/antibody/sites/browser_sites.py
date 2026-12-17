# -*- coding: utf-8 -*-
"""国际品牌中文站适配器：CST、Invitrogen（赛默飞）、abcam。

这三家的搜索结果页均由前端框架动态渲染，必须用无头浏览器取回渲染后的内容；
CST 与 abcam 的产品详情页是服务端直出，可直接 HTTP 读取，Invitrogen 详情页同样需要渲染。
"""

import json
import re

from .. import textutil as tu
from ..browser import browser
from .base import BaseSite, Candidate, looks_primary

CST_SPECIES = {
    "H": "Human", "M": "Mouse", "R": "Rat", "Hm": "Hamster", "Mk": "Monkey", "Vir": "Virus",
    "Mi": "Mink", "C": "Chicken", "Dm": "Drosophila", "Z": "Zebrafish", "X": "Xenopus",
    "B": "Bovine", "P": "Pig", "D": "Dog", "Sc": "S. cerevisiae", "Ce": "C. elegans",
    "Gp": "Guinea pig", "Rb": "Rabbit", "Sh": "Sheep", "Hr": "Horse", "All": "All Species",
}

CST_APP = {
    "Western Blotting": "WB", "Immunoprecipitation": "IP",
    "Immunohistochemistry (Paraffin)": "IHC-P", "Immunohistochemistry (Frozen)": "IHC-F",
    "Immunofluorescence (Immunocytochemistry)": "IF-IC", "Immunofluorescence (Frozen)": "IF-F",
    "Immunofluorescence (Paraffin)": "IF-P", "Flow Cytometry (Fixed/Permeabilized)": "F",
    "Flow Cytometry (Live)": "F", "Chromatin IP": "ChIP", "ELISA": "ELISA",
}

THERMO_APP = {
    "免疫印迹": "WB", "免疫组化": "IHC", "免疫沉淀": "IP", "免疫荧光": "IF",
    "酶联免疫吸附实验": "ELISA", "流式细胞术": "FC", "免疫细胞化学": "ICC",
}


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (t or "").lower())


def _relevant(query: str, *texts) -> bool:
    q = _norm(query)
    if not q:
        return True
    return any(q in _norm(t) for t in texts)


def _block_after(lines, marker, offset=0, span=400):
    """标记行之后的片段，用于在固定区块内取值，避免命中导航栏同名文字。"""
    for i, line in enumerate(lines):
        if line.strip() == marker:
            return lines[i + offset:i + offset + span]
    return lines


class CstSite(BaseSite):
    key = "cst"
    engine = "browser"

    def search(self, query):
        url = f"https://www.cellsignal.cn/browse?tab=product&search={query}"
        html, _ = browser().fetch(url, wait_ms=11000)
        raw, seen = [], set()
        for mm in re.finditer(r'/products/([a-z0-9\-]+)/([a-z0-9\-]+)/(\d+)', html):
            cat_slug, slug, num = mm.group(1), mm.group(2), mm.group(3)
            if cat_slug != "primary-antibodies" or num in seen:
                continue
            seen.add(num)
            raw.append(Candidate(
                site=self.key, name=slug.replace("-", " "), catalog=num,
                url=f"https://www.cellsignal.cn/products/{cat_slug}/{slug}/{num}",
            ))
        hit = [c for c in raw if _relevant(query, c.name)]
        if hit:
            return hit
        # 回退条件：极短缩写（≤3 个字母，如 MLC）或磷酸化形式（如 p-MLC）；
        # 其余情况（如带数字的基因名 PARD3、4 个字母以上的缩写 MLCK）宁可报“未检索到”，不猜。
        letters = re.sub(r"[^A-Za-z]", "", query)
        is_phos = bool(re.match(r"^[pP][-\s][A-Za-z]", query))
        if any(ch.isdigit() for ch in query) or (len(letters) > 3 and not is_phos):
            return []
        # 站方按缩略词/别称命中时，名称里未必出现检索词：保留前几条并标注需人工确认
        for c in raw[:5]:
            c.note = "名称与检索词未直接对应，需人工确认是否为目标抗体"
        return raw[:5]

    def detail(self, cand):
        html = tu.get_text(cand.url)
        cand.extra["_raw"] = html
        lines = tu.to_lines(html)
        title = re.search(r"<title>(.*?)</title>", html, re.S)
        name = tu.clean(re.split(r"\s*[|｜]\s*", title.group(1))[0]) if title else None

        host_raw = tu.value_after(lines, "Source/Isotype")
        mw = tu.value_after(lines, "MW (kDa)")
        if mw and re.fullmatch(r"[\d.\s\-–]+", mw):
            mw = f"{mw} kDa"

        reactivity = None
        for i, line in enumerate(lines):
            if line == "REACTIVITY":
                nxt = lines[i + 1] if i + 1 < len(lines) else ""
                codes = [c for c in re.findall(r"[A-Z][a-z]?", nxt) if c in CST_SPECIES]
                if codes:
                    reactivity = ", ".join(CST_SPECIES[c] for c in codes)
                break
        if not reactivity:
            reactivity = tu.value_after(lines, "Species Reactivity:")

        apps, dil = [], []
        for i, line in enumerate(lines[:-1]):
            if line in CST_APP and re.match(r"^1[:\s/]\s*\d", lines[i + 1].strip()):
                code = CST_APP[line]
                apps.append(code)
                dil.append(f"{code} {lines[i + 1].strip()}")
        return {
            "name": name or cand.name,
            "catalog": cand.catalog,
            "host": tu.clean(host_raw.split()[0]) if host_raw else None,
            "reactivity": tu.clean(reactivity),
            "applications": tu.clean(", ".join(dict.fromkeys(apps))),
            "mw": tu.clean(mw),
            "dilution": tu.clean("；".join(dict.fromkeys(dil))),
        }

    def snapshot(self, cand):
        return cand.extra.get("_raw") or tu.get_text(cand.url)


class ThermoSite(BaseSite):
    key = "thermo"
    engine = "browser"

    def search(self, query):
        url = f"https://www.thermofisher.cn/search/results?query={query}"
        html, _ = browser().fetch(url, wait_ms=12000)
        out, seen = [], set()
        for m in re.finditer(r"/order/genome-database/details/antibody/([A-Za-z0-9\-]+)", html):
            cat = m.group(1).upper()
            if cat in seen:
                continue
            seen.add(cat)
            out.append(Candidate(
                site=self.key, name=cat, catalog=cat,
                url=f"https://www.thermofisher.cn/order/genome-database/details/antibody/{cat}",
            ))
        return out

    def detail(self, cand):
        html, text = browser().fetch(cand.url, wait_ms=13000)
        cand.extra["_raw"] = text
        lines = [l.strip() for l in text.split("\n") if l.strip()]
        name = None
        h1 = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S)
        if h1:
            name = tu.clean(re.sub(r"<[^>]+>", " ", h1.group(1)))
        for i, line in enumerate(lines):
            if name:
                break
            if re.match(r"^货号\s+\S+", line):
                for back in range(1, 14):
                    j = i - back
                    if j < 0:
                        break
                    if re.search(r"^(Invitrogen|Thermo Scientific|eBioscience|Applied Biosystems|Gibco)", lines[j]):
                        name = lines[j + 1]
                        break
                if not name and i > 0:
                    name = lines[i - 1]
                break
        cat = cand.catalog
        for line in lines:
            m = re.match(r"^货号\s+(\S+)", line)
            if m:
                cat = m.group(1)
                break
        host_raw = tu.value_after(lines, "宿主/亚型")
        reactivity = tu.value_after(lines, "种属反应")
        mw = tu.value_after(lines, "分子量")

        apps, dil = [], []
        for i, line in enumerate(lines[:-1]):
            m = re.match(r"^(.+?)\s*\(([A-Za-z0-9\s\-/()]+)\)$", line)
            if not m:
                continue
            label, code = m.group(1), m.group(2).strip()
            nxt = lines[i + 1].strip()
            if re.match(r"^(1\s*[:/]\s*[\d,.]+|[\d.]+\s*(µg|ug|mg)/mL)", nxt, re.I):
                apps.append(code)
                dil.append(f"{code} {nxt}")
        return {
            "name": tu.clean(name or cand.name),
            "catalog": tu.clean(cat),
            "host": tu.clean(host_raw.split("/")[0]) if host_raw else None,
            "reactivity": tu.clean(reactivity),
            "applications": tu.clean(", ".join(dict.fromkeys(apps))),
            "mw": tu.clean(mw),
            "dilution": tu.clean("；".join(dict.fromkeys(dil))),
        }

    def snapshot(self, cand):
        return cand.extra.get("_raw", "")


class AbcamSite(BaseSite):
    key = "abcam"

    def search(self, query):
        url = f"https://www.abcam.cn/search#q={query}"
        html, _ = browser().fetch(url, wait_ms=10000)
        out, seen = [], set()
        for m in re.finditer(r"/products/([a-z0-9\-]+)/([a-z0-9\-]+?)-ab(\d+)", html):
            cat_slug, slug, num = m.group(1), m.group(2), m.group(3)
            if cat_slug != "primary-antibodies" or num in seen:
                continue
            seen.add(num)
            cat = f"ab{num}"
            name = slug.replace("-", " ")
            if not looks_primary(name, cat):
                continue
            cand = Candidate(
                site=self.key, name=name, catalog=cat,
                url=f"https://www.abcam.cn/products/{cat_slug}/{slug}-ab{num}",
            )
            if not _relevant(query, slug):
                continue
            out.append(cand)
        return out

    def detail(self, cand):
        html = tu.get_text(cand.url)
        cand.extra["_raw"] = html
        lines = tu.to_lines(html)
        title = re.search(r"<title>(.*?)</title>", html, re.S)
        name = None
        for line in lines:
            if re.match(r"^Anti-.+? antibody", line):
                name = line
                break
        if not name and title:
            name = tu.clean(re.split(r"\s*[|｜]\s*", title.group(1))[0])

        block = _block_after(lines, "关键信息")
        host = tu.value_after(block, "宿主种属")
        reactivity = tu.value_after(block, "反应种属")
        apps = tu.value_after(block, "应用")

        mw = None
        m = re.search(r"Predicted band size:\s*([\d.]+)\s*kDa", html, re.I)
        m2 = re.search(r"Observed band size:\s*([\d.]+)\s*kDa", html, re.I)
        if m or m2:
            parts = []
            if m2:
                parts.append(f"实测 {m2.group(1)} kDa")
            if m:
                parts.append(f"预测 {m.group(1)} kDa")
            mw = "；".join(parts) + "（取自WB图注的条带大小）"
        return {
            "name": name or cand.name,
            "catalog": cand.catalog,
            "host": tu.clean(host),
            "reactivity": tu.clean(reactivity),
            "applications": tu.clean(apps),
            "mw": tu.clean(mw),
            "dilution": None,
        }

    def snapshot(self, cand):
        return cand.extra.get("_raw") or tu.get_text(cand.url)
