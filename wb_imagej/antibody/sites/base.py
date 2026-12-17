# -*- coding: utf-8 -*-
"""站点适配器基类与候选抗体模型。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..config import SITE_MAP


@dataclass
class Candidate:
    site: str
    name: str
    catalog: str
    url: str
    product_type: str = ""
    citation: int = 0
    note: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def site_label(self) -> str:
        return SITE_MAP[self.site]["label"]


class BaseSite:
    key = ""
    engine = "http"

    @property
    def label(self) -> str:
        return SITE_MAP[self.key]["label"]

    @property
    def home(self) -> str:
        return SITE_MAP[self.key]["home"]

    def search(self, query: str) -> list[Candidate]:
        raise NotImplementedError

    def detail(self, cand: Candidate) -> dict:
        """补充详情页字段：name/host/reactivity/applications/catalog/mw/dilution。"""
        return {}

    def snapshot(self, cand: Candidate) -> str:
        """返回用于留证的页面文本，默认空。"""
        return ""


# 判断是否为“目标蛋白的常规一抗”（排除磷酸化、偶联物、二抗、试剂盒等）
_PHOS_WORD = re.compile(r"(phospho|磷酸化)", re.I)
_PHOS_CODE = re.compile(r"(\(p[SsTtYy]\d+\)|\bp-[A-Z]|\bP-[A-Z])")
_CONJ = re.compile(r"(alexa|fitc|pe\b|apc\b|biotin|coralite|hrp|cy3|cy5|peroxidase|偶联)", re.I)
_KIT = re.compile(r"(elisa|kit|试剂盒|peptide|多肽|protein|蛋白|lysate|裂解液|primer|sirna|antibody pair)", re.I)


def looks_primary(name: str, catalog: str = "") -> bool:
    text = f"{name} {catalog}"
    if _KIT.search(text):
        return False
    if _CONJ.search(text):
        return False
    return True


def is_phospho(name: str) -> bool:
    return bool(_PHOS_WORD.search(name) or _PHOS_CODE.search(name))


def score(cand: Candidate, query: str, want_phospho: bool = False) -> float:
    """候选排序评分：与查询词强相关、引用多；泛抗体优先，查询本身是磷酸化形式时反之。"""
    s = 0.0
    name = cand.name or ""
    if is_phospho(name):
        s += 40 if want_phospho else -60
    elif want_phospho:
        s -= 20
    if query and query.lower() in name.lower():
        s += 25
    s += min(cand.citation, 500) / 10.0
    if re.search(r"(polyclonal|pAb|多克隆)", name, re.I):
        s += 4
    if re.search(r"(monoclonal|mAb|单抗)", name, re.I):
        s += 3
    return s
