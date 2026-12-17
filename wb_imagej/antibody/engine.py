# -*- coding: utf-8 -*-
"""检索引擎：按“站点 × 靶标”执行检索 → 排序候选 → 打开产品页取字段 → 留证。"""

import re
import time
import traceback
from datetime import datetime

from .config import (FIELD_KEYS, MISSING, SECONDARY_QUERIES, SITES, SITE_MAP, SNAPSHOT_DIR)
from .sites import get_site
from .sites.base import looks_primary
from .sites.base import is_phospho, score

FIELD_SOURCE_ORDER = FIELD_KEYS


def _safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "_", name).strip("_") or "target"


def _pass_filter(extra, species=None, apps=None):
    """按种属反应性 / 应用筛选候选（列表级字段，缺失视为通过）。"""
    if not species and not apps:
        return True
    react = str((extra or {}).get("react") or (extra or {}).get("reactivity") or "").lower()
    app_txt = str((extra or {}).get("apps") or (extra or {}).get("applications") or "").lower()
    if species:
        ok = any(sp.lower() in react for sp in species) if react else True
        if not ok:
            return False
    if apps:
        if not app_txt:
            return True
        for want in apps:
            w = want.lower()
            if w in app_txt:
                continue
            if w in ("if", "icc") and ("if" in app_txt or "icc" in app_txt):
                continue
            if w == "wb" and "western" in app_txt:
                continue
            return False
    return True


def _match_fields(fields, species=None, apps=None):
    """按详情页的种属反应性 / 应用判断是否满足条件（官网未标注时视为满足，另行备注）。"""
    if not species and not apps:
        return True
    react = str(fields.get("reactivity") or "").lower()
    app_txt = str(fields.get("applications") or "").lower()
    if species and react and not any(sp.lower() in react for sp in species):
        return False
    if apps and app_txt:
        for want in apps:
            w = want.lower()
            if w in app_txt:
                continue
            if w in ("if", "icc") and ("if" in app_txt or "icc" in app_txt):
                continue
            if w == "wb" and "western" in app_txt:
                continue
            return False
    return True


class Engine:
    def __init__(self, site_keys=None, save_snapshot=True):
        self.site_keys = site_keys or [s["key"] for s in SITES]
        self.save_snapshot = save_snapshot

    # ---------- 单个站点 ----------
    def _query(self, site, target):
        """先按输入词检索；无结果时做等价改写重试，并记录实际用词。

        浏览器渲染型站点偶发“页面还没渲染完就取内容”，若无命中会再试一次。
        """
        tried = []
        for q in self._variants(target):
            tried.append(q)
            cands = site.search(q)
            if not cands and getattr(site, "engine", "http") == "browser":
                time.sleep(1.5)
                cands = site.search(q)
            if cands:
                return cands, q
        return [], tried[-1] if tried else target

    @staticmethod
    def _variants(target: str):
        target = target.strip()
        out = [target]
        alt = target.replace("-", " ").strip()
        if alt != target:
            out.append(alt)
        alt2 = re.sub(r"^anti-?", "", target, flags=re.I).strip()
        if alt2 and alt2 != target and alt2 not in out:
            out.append(alt2)
        # 磷酸化形式的靶标（如 p-MLC）追加 "phospho MLC" 说法，提高站内命中率
        m = (re.match(r"^[pP][-\s]([A-Za-z][\w\-]*)$", target)
             or re.match(r"^p([A-Z][A-Za-z0-9]*)$", target))
        if m:
            for extra in (f"phospho {m.group(1)}", f"phospho-{m.group(1)}"):
                if extra not in out:
                    out.append(extra)
        return out

    def _one(self, site_key, target, species=None, apps=None):
        site = get_site(site_key)
        started = time.time()
        log = {"靶标": target, "站点": SITE_MAP[site_key]["label"], "查询词": target,
               "状态": "", "候选数": 0, "耗时(秒)": 0, "说明": "", "证据快照": ""}
        rec = {"target": target, "site": site_key, "site_label": SITE_MAP[site_key]["label"],
               "url": "", "status": MISSING, "message": "", "alternatives": [],
               "searched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        try:
            cands, used = self._query(site, target)
            log["查询词"] = used
            rec["query_used"] = used
            log["候选数"] = len(cands)
            if species or apps:
                kept = [c for c in cands if _pass_filter(c.extra, species, apps)]
                if kept:
                    cands = kept          # 列表级字段能判断的先筛掉；判不了（字段缺失）的留到详情页再定

            if not cands:
                rec["status"] = MISSING
                rec["message"] = "站内检索无匹配一抗"
                log["状态"] = MISSING
                log["说明"] = rec["message"]
                return rec, log

            # 统一排除试剂盒、重组蛋白、多肽等非抗体条目（新站点也适用）
            cands = [c for c in cands if looks_primary(c.name, c.catalog)] or cands

            want_phos = bool(re.match(r"^[pP][-\s][A-Za-z]", target)
                             or re.match(r"^p[A-Z][A-Za-z0-9]*$", target))
            cands.sort(key=lambda c: score(c, target, want_phos), reverse=True)

            best, fields = None, {}
            if species or apps:
                # 逐个打开详情核对，取第一个同时满足种属与应用的产品（最多看 3 个）
                for c in cands[:3]:
                    try:
                        f = site.detail(c) or {}
                    except Exception:  # noqa: BLE001
                        f = {}
                    if _match_fields(f, species, apps):
                        best, fields = c, f
                        break
                if best is None:
                    rec["status"] = MISSING
                    rec["message"] = "该厂商没有符合所选种属/应用的产品"
                    for k in FIELD_KEYS:
                        rec[k] = MISSING
                    log["状态"] = MISSING
                    log["说明"] = rec["message"]
                    return rec, log
            else:
                best = cands[0]
                try:
                    fields = site.detail(best) or {}
                except Exception as e:  # noqa: BLE001
                    rec["message"] = f"详情页解析异常：{e}"

            rec.update({"url": best.url, "catalog_raw": best.catalog, "citation": best.citation})
            rec["alternatives"] = [
                {"name": c.name, "catalog": c.catalog, "url": c.url,
                 "type": c.product_type, "citation": c.citation,
                 "phospho": is_phospho(c.name)}
                for c in cands[:8]
            ]

            if not any(fields.get(k) for k in FIELD_KEYS):
                rec["status"] = "检索失败"
                rec["message"] = (rec["message"] + "；" if rec["message"] else "") +                     "产品页内容未能解析，请重试或直接打开来源链接"

            # 详情页无值时，回退到检索结果自带的字段（不臆造，仅用站内既有数据）
            extra = best.extra or {}
            if not fields.get("host") and extra.get("host"):
                fields["host"] = str(extra["host"]).split("/")[0].strip()
            if not fields.get("reactivity") and extra.get("react"):
                fields["reactivity"] = extra["react"]
            if not fields.get("applications") and extra.get("apps"):
                fields["applications"] = re.sub(r"<[^>]+>", "", str(extra["apps"]))

            for k in FIELD_KEYS:
                v = fields.get(k)
                rec[k] = v if v else MISSING
            # 详情页没拿到名称/货号时，回退到检索列表里的值（不臆造）
            if rec.get("name") in (None, "", MISSING):
                rec["name"] = best.name or MISSING
            if rec.get("catalog") in (None, "", MISSING):
                rec["catalog"] = best.catalog or MISSING
            if fields.get("name"):
                best.name = fields["name"]
            rec["url"] = best.url
            rec["status"] = "已检索"
            log["状态"] = "已检索"
            if species and (not rec.get("reactivity") or rec.get("reactivity") == MISSING):
                rec["message"] = (rec["message"] + "；" if rec["message"] else "") +                     "官网未标注种属反应性，无法确认是否包含 " + "/".join(species)
            if apps and (not rec.get("applications") or rec.get("applications") == MISSING):
                rec["message"] = (rec["message"] + "；" if rec["message"] else "") +                     "官网未标注应用，无法确认是否支持 " + "/".join(apps)

            if best.note:
                rec["message"] = (rec["message"] + "；" if rec["message"] else "") + best.note
            if want_phos and not is_phospho(best.name):
                rec["message"] = (rec["message"] + "；" if rec["message"] else "") +                     "站内命中产品未标注磷酸化特异性，请核对"
            if is_phospho(best.name) and not want_phos:
                rec["message"] = (rec["message"] + "；" if rec["message"] else "") + \
                    "站内仅命中磷酸化抗体，请核对是否为目标抗体"

            if self.save_snapshot:
                try:
                    text = site.snapshot(best)
                    if text:
                        d = SNAPSHOT_DIR / _safe(target)
                        d.mkdir(parents=True, exist_ok=True)
                        p = d / f"{site_key}_{_safe(best.catalog)}.txt"
                        p.write_text(text, encoding="utf-8")
                        rec["snapshot"] = str(p.relative_to(SNAPSHOT_DIR.parent))
                        log["证据快照"] = rec["snapshot"]
                except Exception:  # noqa: BLE001
                    pass
            return rec, log

        except Exception as e:  # noqa: BLE001
            rec["status"] = "检索失败"
            rec["message"] = str(e)[:200]
            log["状态"] = "检索失败"
            log["说明"] = str(e)[:200] + " | " + traceback.format_exc(limit=1).splitlines()[-1][:120]
            for k in FIELD_KEYS:
                rec.setdefault(k, MISSING)
            return rec, log
        finally:
            log["耗时(秒)"] = round(time.time() - started, 1)

    # ---------- 二抗 ----------
    def _secondary(self, item):
        """二抗固定从碧云天官网检索（HRP 标记山羊抗兔 / 抗小鼠 IgG）。"""
        site = get_site("beyotime")
        started = time.time()
        rec = {"target": item["label"], "site": "beyotime", "site_label": site.label_cn,
               "url": "", "status": MISSING, "message": "", "alternatives": [],
               "query_used": item["query"], "is_secondary": True,
               "searched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        log = {"靶标": item["label"], "站点": site.label_cn, "查询词": item["query"],
               "状态": "", "候选数": 0, "耗时(秒)": 0, "说明": "", "证据快照": ""}
        try:
            cands = site.search(item["query"], item["keyword"])
            log["候选数"] = len(cands)
            if species or apps:
                cands = [c for c in cands if _pass_filter(c.extra, species, apps)] or cands

            if not cands:
                rec["status"] = MISSING
                rec["message"] = "站内检索无匹配二抗"
                log["状态"] = MISSING
                log["说明"] = rec["message"]
                for k in FIELD_KEYS:
                    rec[k] = MISSING
                return rec, log

            cands.sort(key=lambda c: site.score(c, item["keyword"]), reverse=True)
            best = cands[0]
            d = site.detail(best)
            rec.update({
                "name": d.get("name") or best.name,
                "catalog": d.get("catalog") or best.catalog,
                "host": d.get("host") or MISSING,
                "dilution": d.get("dilution") or MISSING,
                "url": best.url,
                "status": "已检索",
            })
            for k in FIELD_KEYS:
                if not rec.get(k):
                    rec[k] = MISSING
            log["状态"] = "已检索"
            rec["alternatives"] = [
                {"name": c.name, "catalog": c.catalog, "url": c.url, "citation": 0, "phospho": False}
                for c in cands[:5]
            ]
            try:
                text = site.snapshot(best)
                if text and self.save_snapshot:
                    dd = SNAPSHOT_DIR / "二抗"
                    dd.mkdir(parents=True, exist_ok=True)
                    p = dd / f"beyotime_{_safe(best.catalog)}.txt"
                    p.write_text(text, encoding="utf-8")
                    rec["snapshot"] = str(p.relative_to(SNAPSHOT_DIR.parent))
                    log["证据快照"] = rec["snapshot"]
            except Exception:  # noqa: BLE001
                pass
            return rec, log
        except Exception as e:  # noqa: BLE001
            rec["status"] = "检索失败"
            rec["message"] = str(e)[:200]
            log["状态"] = "检索失败"
            log["说明"] = str(e)[:200]
            for k in FIELD_KEYS:
                rec.setdefault(k, MISSING)
            return rec, log
        finally:
            log["耗时(秒)"] = round(time.time() - started, 1)

    # ---------- 批量 ----------
    def run(self, targets, on_progress=None, species=None, apps=None):
        targets = [t.strip() for t in targets if t and t.strip()]
        total = len(targets) * len(self.site_keys) + len(SECONDARY_QUERIES)
        done = 0
        records, logs = [], []
        for target in targets:
            for key in self.site_keys:
                rec, log = self._one(key, target, species=species, apps=apps)
                for k in FIELD_KEYS:
                    if not rec.get(k):
                        rec[k] = MISSING
                records.append(rec)
                logs.append(log)
                done += 1
                if on_progress:
                    on_progress({"done": done, "total": total, "current": f"{target} · {SITE_MAP[key]['label']}",
                                 "record": rec})

        for item in SECONDARY_QUERIES:
            rec, log = self._secondary(item)
            for k in FIELD_KEYS:
                if not rec.get(k):
                    rec[k] = MISSING
            records.append(rec)
            logs.append(log)
            done += 1
            if on_progress:
                on_progress({"done": done, "total": total, "current": f"二抗 · {item['label']}",
                             "record": rec})
        return records, logs
