# -*- coding: utf-8 -*-
"""二抗检索：碧云天（Beyotime）官网站内搜索 + 产品页读取。

二抗只有两类常备：HRP 标记山羊抗兔 IgG、HRP 标记山羊抗小鼠 IgG。
碧云天站点为老站（列表页服务端渲染，正文需渲染后读取），货号形如 A0208。
"""

import re
import urllib.parse

from .. import textutil as tu
from ..browser import browser
from .base import BaseSite, Candidate

BAD_WORDS = ("驴", "非变性", "多种属", "Streptavidin", "链霉", "IgM", "IgG2", "IgG1", "荧光", "FITC", "Cy3", "Alexa")


class BeyotimeSite(BaseSite):
    key = "beyotime"
    engine = "browser"
    label_cn = "碧云天 Beyotime"

    def search(self, query, keyword=""):
        url = "https://www.beyotime.com/goods.do?method=search&q=" + urllib.parse.quote(query)
        html, _ = browser().fetch(url, wait_ms=5000)
        out, seen = [], set()
        for m in re.finditer(r'<tr[^>]*searchproduct[^>]*>(.*?)</tr>', html, re.S):
            row = m.group(1)
            a = re.search(r'<a href="(/product/[^"]+)"[^>]*>(.*?)</a>', row, re.S)
            c = re.search(r'<td id="([^"]+)"', row)
            if not a or not c:
                continue
            name = tu.clean(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", a.group(2))))
            cat = c.group(1).strip()
            if not name or not cat or cat in seen:
                continue
            seen.add(cat)
            if not self._plausible(name, keyword):
                continue
            out.append(Candidate(
                site=self.key, name=name, catalog=cat,
                url="https://www.beyotime.com" + a.group(1),
            ))
        return out

    @staticmethod
    def _plausible(name, keyword):
        if keyword and keyword not in name:
            return False
        if not re.search(r"(HRP|辣根过氧化物酶)", name, re.I):
            return False
        return not any(b in name for b in BAD_WORDS)

    @staticmethod
    def score(cand, keyword=""):
        """越接近“经典款 HRP 标记山羊抗兔/小鼠 IgG”分越高。"""
        s = 0.0
        name = cand.name or ""
        if keyword and keyword in name:
            s += 10
        if "辣根过氧化物酶标记" in name:
            s += 6
        if re.search(r"IgG\s*\(H\+L\)", name, re.I):
            s += 4
        if "™" in name or "Beyo" in name:
            s -= 3
        if "-" not in cand.catalog:
            s += 2          # 纯货号（无规格后缀）优先
        s -= len(name) / 100.0
        return s

    def detail(self, cand):
        html, text = browser().fetch(cand.url, wait_ms=4000)
        cand.extra["_raw"] = text
        flat = re.sub(r"\s+", " ", text)

        cat = None
        m = re.search(r"产品编号[:：]\s*([A-Za-z0-9\-]+)", flat)
        if m:
            cat = m.group(1)

        host = None
        m = re.search(r"来源\s+.*?\b(Goat|Rabbit|Mouse|Donkey)\b", flat)
        if m:
            host = m.group(1)
        if not host:
            if "山羊抗" in (cand.name or ""):
                host = "Goat"

        dilution = None
        m = re.search(r"1\s*[:：]\s*(\d+)\s*[-–~]\s*(?:1\s*[:：]\s*)?(\d+)", flat)
        if m:
            dilution = f"1:{m.group(1)}-{m.group(2)}"
        else:
            m = re.search(r"1\s*[:：]\s*(\d+)", flat)
            if m:
                dilution = f"1:{m.group(1)}"

        return {
            "name": tu.clean(cand.name),
            "catalog": tu.clean(cat or cand.catalog),
            "host": host,
            "dilution": dilution,
        }

    def snapshot(self, cand):
        return cand.extra.get("_raw", "")
