# -*- coding: utf-8 -*-
"""国内厂商适配器：Immunoway、Abmart（艾比玛特）、Servicebio（赛维尔）。

三家都以“站内检索接口 / 搜索页”为准：
    Immunoway  —— CMS JSON 接口，直接返回产品列表（含反应性、应用、宿主）
    Abmart     —— 搜索页服务端渲染表格，详情页需渲染
    Servicebio —— 商城 JSON 接口（goodsCate=KT 为抗体）
"""

import json
import re

import requests

from .. import textutil as tu
from ..browser import browser
from ..config import UA, REQUEST_TIMEOUT
from .base import BaseSite, Candidate

# Servicebio 的种属缩写 -> 标准写法
_SP_MAP = {
    "H": "Human", "M": "Mouse", "R": "Rat", "Pg": "Pig", "Ch": "Chicken",
    "Bv": "Bovine", "Sh": "Sheep", "Gt": "Goat", "Mk": "Monkey", "Rb": "Rabbit",
    "Hm": "Hamster", "Dg": "Dog", "Zf": "Zebrafish", "Ta": "Tilapia", "Frog": "Frog",
}


def _sp_norm(raw: str) -> str:
    if not raw:
        return ""
    parts = re.split(r"[,，;；\s|]+", raw)
    out, seen = [], set()
    for p in parts:
        p = (p or "").strip()
        if not p:
            continue
        v = _SP_MAP.get(p, p if len(p) > 3 else p)
        if v.lower() not in seen:
            seen.add(v.lower())
            out.append(v)
    return ",".join(out)


class ImmunowaySite(BaseSite):
    key = "immunoway"
    engine = "http"
    API = "https://www.immunoway.com.cn/cms/index/productSearch"
    SEARCH_PAGE = "https://www.immunoway.com.cn/products?keyword={q}"

    def search(self, query):
        try:
            r = requests.get(self.API, params={"keyword": query, "page": 1},
                             headers={"User-Agent": UA, "Referer": self.SEARCH_PAGE.format(q=query)},
                             timeout=REQUEST_TIMEOUT)
            data = r.json().get("data") or []
        except Exception:  # noqa: BLE001
            return []
        out = []
        for it in data:
            title = tu.clean(it.get("title"))
            cat = tu.clean(it.get("catalog"))
            if not title or not cat:
                continue
            cand = Candidate(site=self.key, name=title, catalog=cat,
                             url=tu.clean(it.get("url") or it.get("zdyurl")) or
                             self.SEARCH_PAGE.format(q=query))
            cand.extra.update({
                "react": tu.clean(it.get("react")),
                "apps": tu.clean(it.get("applicat")),
                "host": tu.clean(it.get("hostspec")),
                "type": tu.clean(it.get("typetext") or it.get("catetype")),
                "aliases": tu.clean(it.get("othername") or ""),
            })
            out.append(cand)
        return out

    def detail(self, cand):
        ex = cand.extra
        out = {
            "name": cand.name,
            "catalog": cand.catalog,
            "host": ex.get("host") or "",
            "reactivity": ex.get("react") or "",
            "applications": tu.tidy_apps(ex.get("apps") or ""),
            "aliases": ex.get("aliases") or "",
            "mw": "",
            "dilution": "",
        }
        try:
            html, text = browser().fetch(cand.url, wait_ms=5000)
        except Exception:  # noqa: BLE001
            return out
        cand.extra["_raw"] = text
        flat = re.sub(r"\s+", " ", text)

        m = re.search(r"推荐稀释比\s*(.{0,220}?)(?:Note|详细信息|储存|理论分子量|$)", flat)
        if m:
            seg = m.group(1)
            parts = []
            for mm in re.finditer(r"(WB|IHC|IF/ICC|IF|ICC|ELISA|IP|FC)\s*(1\s*[:：]\s*[\d,]+(?:\s*[-–]\s*(?:1\s*[:：]\s*)?[\d,]+)?)", seg):
                parts.append(f"{mm.group(1)} {mm.group(2).replace(' ', '')}")
            if parts:
                out["dilution"] = "；".join(parts)

        mw = ""
        m = re.search(r"理论分子量\s*([\d\.]+\s*kD)", flat) or re.search(r"MW\s*([\d\.]+\s*kD)", flat)
        if m:
            mw = m.group(1).replace(" ", "")
        m = re.search(r"实测条带\s*([\d\.]+\s*kD)", flat)
        if m:
            obs = m.group(1).replace(" ", "")
            mw = f"观测 {obs}；计算 {mw}" if mw and mw != obs else (mw or obs)
        out["mw"] = mw
        return out

    def snapshot(self, cand):
        return cand.extra.get("_raw") or json.dumps(cand.extra, ensure_ascii=False)


class AbmartSite(BaseSite):
    key = "abmart"
    engine = "http"
    SEARCH = "https://www.ab-mart.com.cn/product.aspx"

    def search(self, query):
        try:
            r = requests.get(self.SEARCH, params={"keys": query},
                             headers={"User-Agent": UA}, timeout=REQUEST_TIMEOUT)
            r.encoding = "utf-8"
            html = r.text
        except Exception:  # noqa: BLE001
            return []

        out = []
        for m in re.finditer(r"<tr[^>]*>(.*?)</tr>", html, re.S):
            row = m.group(1)
            a = re.search(r'<a href="([^"]*page\.aspx[^"]*)"[^>]*>\s*([A-Z]{1,3}\d{3,}[\w\-]*)\s*</a>', row, re.S)
            if not a:
                continue
            url = re.sub(r"\s+", "", a.group(1))
            cat = a.group(2).strip()
            cells = [tu.clean(re.sub(r"<[^>]+>", "", c)) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            # 表格列：货号 | 产品名 | 来源 | 应用 | 物种反应 |（其后为引用等）
            name = cells[1] if len(cells) > 1 else cat
            host = cells[2] if len(cells) > 2 else ""
            apps = cells[3] if len(cells) > 3 else ""
            react = cells[4] if len(cells) > 4 else ""
            cand = Candidate(site=self.key, name=name or cat, catalog=cat, url=url)
            cand.extra.update({"host": host, "apps": apps, "react": react})
            out.append(cand)
        return out

    def detail(self, cand):
        try:
            _, text = browser().fetch(cand.url, wait_ms=5000)
        except Exception:  # noqa: BLE001
            return {}
        flat = re.sub(r"\s+", " ", text)

        LABELS = ["Alternative Name", "Reactivity", "Application", "Application Image",
                  "Recommended Dilution", "Molecular Weight", "Gene Symbol", "UniProt Accession",
                  "Database Link", "Source", "Clonality", "Isotype", "Specificity",
                  "Research Area", "Buffer", "Storage Conditions", "Background"]

        def field(label):
            m = re.search(label + r"\s*收起\s*", flat)
            if not m:
                return ""
            seg = flat[m.end():m.end() + 200]
            cut = len(seg)
            for lb in LABELS:
                if lb == label:
                    continue
                k = seg.find(" " + lb)
                if 0 <= k < cut:
                    cut = k
            return tu.clean(seg[:cut])

        dilution_parts = []
        m = re.search(r"Recommended Dilution\s*收起\s*(.{0,160}?)\s*Molecular Weight", flat)
        if m:
            seg = m.group(1)
            for mm in re.finditer(r"(WB|IHC|IF|ICC|IP|ELISA|FC)\s*(1\s*[:：]\s*[\d,]+(?:\s*[-–]\s*(?:1\s*[:：]\s*)?[\d,]+)?)", seg):
                dilution_parts.append(f"{mm.group(1)} {mm.group(2).replace(' ', '')}")

        return {
            "name": cand.name,
            "catalog": cand.catalog,
            "host": field("Source") or cand.extra.get("host", ""),
            "reactivity": field("Reactivity") or cand.extra.get("react", ""),
            "applications": tu.tidy_apps(field("Application") or cand.extra.get("apps", "")),
            "aliases": field("Alternative Name"),
            "mw": field("Molecular Weight"),
            "dilution": "；".join(dilution_parts),
        }

    def snapshot(self, cand):
        try:
            _, text = browser().fetch(cand.url, wait_ms=2000)
            return text
        except Exception:  # noqa: BLE001
            return ""


class ServicebioSite(BaseSite):
    key = "servicebio"
    engine = "http"
    API = "https://www.servicebio.cn:5666/servicebio-shop-uapi/online/togoods/searchGoods"
    SEARCH_PAGE = "https://www.servicebio.cn/search-result?search={q}"

    def search(self, query):
        payload = {"titleCate": query, "goodsCate": "KT", "limit": 40, "userId": None}
        try:
            r = requests.post(self.API, json=payload, timeout=REQUEST_TIMEOUT,
                              headers={"User-Agent": UA, "Content-Type": "application/json",
                                       "Origin": "https://www.servicebio.cn",
                                       "Referer": self.SEARCH_PAGE.format(q=query)})
            data = (r.json().get("data") or {}).get("list") or []
        except Exception:  # noqa: BLE001
            return []

        out = []
        for it in data:
            title = tu.clean(it.get("title"))
            cat = tu.clean(it.get("itemno"))
            if not title or not cat:
                continue
            cand = Candidate(site=self.key, name=title, catalog=cat,
                             url=tu.clean(it.get("url") or it.get("zdyurl")) or
                             self.SEARCH_PAGE.format(q=query))
            apps = " ".join(x for x in str(it.get("applications") or "").split("|") if x)
            species = " ".join(x for x in str(it.get("species") or "").split("|") if x)
            host = ""
            m = re.search(r"\b(Rabbit|Mouse|Goat|Rat)\b", title)
            if m:
                host = m.group(1)
            cand.extra.update({"apps": tu.clean(apps), "react": _sp_norm(species), "host": host})
            out.append(cand)
        return out

    def detail(self, cand):
        ex = cand.extra
        return {
            "name": cand.name,
            "catalog": cand.catalog,
            "host": ex.get("host") or "",
            "reactivity": ex.get("react") or "",
            "applications": tu.tidy_apps(ex.get("apps") or ""),
            "mw": "",
            "dilution": "",
        }

    def snapshot(self, cand):
        return json.dumps(cand.extra, ensure_ascii=False)


class HuilanSite(BaseSite):
    """慧蓝生物：搜索结果页为动态渲染，正文以“名称 产品编号 应用 反应种属 宿主物种”的形式成段出现。"""

    key = "huilan"
    engine = "browser"
    SEARCH = ("https://www.huilanbio.cn/search.do?a=s&searchtype=100&psize=20&q={q}"
              "&searchtmp=&t=-1")
    BASE = "https://www.huilanbio.cn"

    ITEM = re.compile(
        r"产品编号\s*[：:]\s*([A-Za-z0-9\-]+)\s*应用\s*[：:]\s*(.*?)\s*"
        r"反应种属\s*[：:]\s*(.*?)\s*宿主物种\s*[：:]\s*([A-Za-z]+)"
    )

    def search(self, query):
        try:
            html, text = browser().fetch(self.SEARCH.format(q=query), wait_ms=7000)
        except Exception:  # noqa: BLE001
            return []
        flat = re.sub(r"\s+", " ", text)
        out, seen, prev = [], set(), 0
        for m in self.ITEM.finditer(flat):
            cat = m.group(1).strip()
            # 产品名位于上一段结尾与“产品编号”之间，去掉筛选区的“更多”等噪音
            pre = re.sub(r"产品编号\s*[：:]\s*[A-Za-z0-9\-]+", " ", flat[prev:m.start()])
            name = re.split(r"更多\s*", pre)[-1]
            name = tu.clean(name)
            # 只保留最后一个产品名片段，剔除混入的上一条尾巴（如试剂盒名称）
            m2 = re.search(r"([A-Za-z][A-Za-z0-9 \-/.\(\)™]*(?:Antibody|mAb|pAb|IgG|抗体))\s*$", name)
            if m2:
                name = m2.group(1).strip()
            if re.search(r"试剂盒|培养基|耗材|Kit|裂解液", name, re.I):
                prev = m.end()
                continue
            prev = m.end()
            if not name or cat in seen:
                continue
            seen.add(cat)
            cand = Candidate(site=self.key, name=name, catalog=cat,
                             url=f"{self.BASE}/product/{cat}")
            cand.extra.update({
                "apps": tu.clean(m.group(2).replace(" ", ",")),
                "react": tu.clean(m.group(3).replace(" ", ",")),
                "host": tu.clean(m.group(4)),
            })
            out.append(cand)
        return out

    def detail(self, cand):
        ex = cand.extra
        return {
            "name": cand.name,
            "catalog": cand.catalog,
            "host": ex.get("host") or "",
            "reactivity": ex.get("react") or "",
            "applications": tu.tidy_apps(ex.get("apps") or ""),
            "mw": "",
            "dilution": "",
        }

    def snapshot(self, cand):
        return json.dumps(cand.extra, ensure_ascii=False)
