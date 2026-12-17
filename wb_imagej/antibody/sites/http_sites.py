# -*- coding: utf-8 -*-
"""国内三家站点适配器：Proteintech（三鹰）、Affinity（亲科）、Bioss（博奥森）。

三家站点均可用普通 HTTP 请求直接取到数据：
- Proteintech：站内 JSON 检索接口 + 产品详情页
- Affinity：搜索结果页 HTML + 产品详情页
- Bioss：站内 JSON 检索/详情接口
"""

import re

from .. import textutil as tu
from .base import BaseSite, Candidate, looks_primary


class PtgSite(BaseSite):
    key = "ptg"

    API = "https://www.ptgcn.com/api/search"

    def search(self, query):
        data = tu.post_json(self.API, {
            "keyWord": query, "category": "", "skip": 0,
            "sort": "", "filter": "", "mode": "",
        }, referer="https://www.ptgcn.com/")
        items = (data.get("data") or {}).get("resultDtos") or []
        out = []
        for it in items:
            if it.get("category") not in ("PolyAb", "RecAb", "McAb"):
                continue
            if not it.get("parentCat") or not it.get("permalink"):
                continue
            if not looks_primary(it.get("groupName", ""), it.get("parentCat", "")):
                continue
            hdr = {h.get("name"): h.get("value") for h in (it.get("headers") or [])}
            out.append(Candidate(
                site=self.key,
                name=tu.clean(it.get("groupName")),
                catalog=it.get("parentCat", ""),
                url=self.home + it.get("permalink", ""),
                product_type=it.get("productType", ""),
                citation=int(it.get("citation") or 0),
                extra={"宿主/亚型": hdr.get("宿主/亚型"), "反应性": hdr.get("反应性"), "应用": hdr.get("应用")},
            ))
        return out

    def detail(self, cand):
        lines = tu.to_lines(tu.get_text(cand.url))
        host_raw = tu.value_after(lines, "宿主/亚型")
        reaction = tu.value_after(lines, "经测试反应性") or tu.value_after(lines, "种属反应性")
        apps = tu.value_after(lines, "经测试应用") or tu.value_after(lines, "应用")
        mw_obs = tu.value_after(lines, "观测分子量")
        mw_calc = tu.value_after(lines, "计算分子量")
        dil = []
        for line in lines:
            m = re.match(r"^(WB|IP|IHC|IF/ICC|IF-P|IF|ICC|FC \(INTRA\)|FC|CoIP|ELISA)\s*[：:]\s*(.+)$", line)
            if m and re.search(r"\d", m.group(2)):
                dil.append(f"{m.group(1)} {m.group(2)}")
        mw = []
        if mw_obs:
            mw.append(f"观测 {mw_obs}")
        if mw_calc and (not mw_obs or mw_calc.split()[0] != mw_obs.split()[0]):
            mw.append(f"计算 {mw_calc}")
        return {
            "name": tu.clean(cand.name),
            "catalog": tu.clean(cand.catalog),
            "host": tu.clean(host_raw.split("/")[0]) if host_raw else None,
            "reactivity": tu.fmt_species(reaction),
            "applications": tu.tidy_apps(apps),
            "mw": tu.clean("；".join(mw)),
            "dilution": tu.clean("；".join(dil)),
        }

    def snapshot(self, cand):
        return tu.get_text(cand.url)


class AffSite(BaseSite):
    key = "aff"

    def search(self, query):
        html = tu.get_text(f"https://www.affbiotech.cn/search?q={query}")
        out, seen = [], set()
        for chunk in html.split('pro-item')[1:]:
            href = re.search(r'href="(/goods-\d+-[^"]+?\.html)"', chunk)
            if not href:
                continue
            path = href.group(1)
            if path in seen:
                continue
            seen.add(path)
            block = re.search(r'<h4 class="title">(.*?)</h4>', chunk, re.S)
            raw = block.group(1) if block else ""
            raw = re.sub(r"(?s)<!--.*?-->", " ", raw)
            name = tu.clean(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw)))
            if name:
                name = re.sub(r"\s*-\s*\(#\w+\)\s*$", "", name)
                name = tu.clean(name)
            cat = re.search(r"/goods-\d+-([A-Za-z0-9]+)-", path)
            cat = cat.group(1) if cat else ""
            if not name or not cat:
                continue
            if not looks_primary(name, cat):
                continue
            out.append(Candidate(
                site=self.key, name=name, catalog=cat,
                url="https://www.affbiotech.cn" + path,
            ))
        return out

    def detail(self, cand):
        lines = tu.to_lines(tu.get_text(cand.url))
        # 定位“货号:”所在的基本信息块，避免命中导航栏里的同名文字
        idx = None
        for i, line in enumerate(lines):
            if line.startswith("货号") and i + 1 < len(lines) and lines[i + 1].strip().upper() == cand.catalog.upper():
                idx = i
                break
        if idx is None:
            for i, line in enumerate(lines):
                if line.startswith("货号"):
                    idx = i
                    break
        idx = idx or 0
        block = lines[max(0, idx - 2): idx + 14]
        name = tu.value_after(block, "产品:")
        appl = tu.value_after(block, "应用:")
        reactivity = tu.value_after(block, "反应:")
        mw = tu.value_after(block, "分子量:")

        # 说明区：来源（宿主）+ 各应用推荐稀释比
        tail = lines[idx + 8:]
        host = tu.value_after(tail, "来源:")
        dil = tu.value_after(tail, "应用:")
        dilution = dil if (dil and re.search(r"\d", dil)) else None
        return {
            "name": tu.clean(name or cand.name),
            "catalog": tu.clean(cand.catalog),
            "host": tu.clean(re.sub(r"\s*(IgG\d?|IgM|IgA)\b.*$", "", host, flags=re.I)) if host else None,
            "reactivity": tu.fmt_species(reactivity),
            "applications": tu.tidy_apps(appl),
            "mw": tu.clean(mw),
            "dilution": tu.clean(dilution),
        }

    def snapshot(self, cand):
        return tu.get_text(cand.url)


class BiossSite(BaseSite):
    key = "bioss"

    API = "https://admin.biosschina.com/api/api/"

    def search(self, query):
        payload = {"p": 1, "keyword": query, "cate_ids": "", "compound_ids": "", "application_ids": "",
                   "clonetype_ids": "", "goodslabel_ids": "", "research_area_menu": "", "decorate_ids": "",
                   "crossreaction_ids": "", "antibodysource_ids": "", "proteinSpecies_ids": "",
                   "expressionsystem_ids": "", "proteinTags_ids": "", "polypeptideActivity_ids": "",
                   "activity_ids": "", "is_new": 0}
        data = tu.post_json(self.API + "goodsList", payload, referer="https://www.biosschina.com/")
        items = (data.get("data") or {}).get("list") or []
        out = []
        for it in items:
            if it.get("cate_name") != "一抗":
                continue
            name = it.get("en_full_name") or it.get("en_name") or ""
            if not looks_primary(name, it.get("sn", "")):
                continue
            out.append(Candidate(
                site=self.key,
                name=tu.clean(name),
                catalog=it.get("sn", ""),
                url=f"https://www.biosschina.com/productDetail?goods_id={it.get('id')}",
                product_type=it.get("clonetype_name", ""),
                citation=int(it.get("literature_count") or 0),
                extra={"id": it.get("id")},
            ))
        return out

    def detail(self, cand):
        gid = cand.extra.get("id")
        data = tu.post_json(self.API + "goodsDetail", {"goods_id": str(gid)},
                            referer="https://www.biosschina.com/")
        d = data.get("data") or {}
        if not d:
            return {}
        mw = []
        theory = tu.clean(d.get("theory_molecule"))
        actual = tu.clean(d.get("actual_molecule"))
        if theory:
            mw.append(f"理论 {theory}")
        if actual and actual != theory:
            mw.append(f"实测 {actual}")
        dil = []
        app_from_list = []
        for a in (d.get("app_list") or []):
            app = a.get("name1") or ""
            rng = tu.clean(a.get("dilution_range"))
            if app:
                app_from_list.append(app)
                if rng:
                    dil.append(f"{app} {rng}")
        apps = (d.get("application_names") or "").replace(",", ", ")
        if not apps and app_from_list:
            # 部分产品 application_names 为空，但结构化的 app_list 里仍有应用与稀释比
            apps = ", ".join(dict.fromkeys(app_from_list))
        return {
            "name": tu.clean(d.get("en_full_name") or cand.name),
            "catalog": tu.clean(d.get("sn") or cand.catalog),
            "host": tu.clean(d.get("antibody_source_name")),
            "reactivity": tu.fmt_species(d.get("overlapping_reaction") or d.get("species")),
            "applications": tu.tidy_apps(apps),
            "mw": tu.clean("；".join(mw)),
            "dilution": tu.clean("；".join(dil)),
        }

    def snapshot(self, cand):
        gid = cand.extra.get("id")
        data = tu.post_json(self.API + "goodsDetail", {"goods_id": str(gid)},
                            referer="https://www.biosschina.com/")
        return str(data.get("data") or {})
