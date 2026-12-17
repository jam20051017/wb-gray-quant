# -*- coding: utf-8 -*-
"""HTTP 抓取与 HTML 文本化工具。所有页面原文按 URL 缓存，便于复核。"""
from __future__ import annotations

import hashlib
import json
import re
import time

import requests

from .config import CACHE_DIR, REQUEST_TIMEOUT, UA

_session = None


def session():
    global _session
    if _session is None:
        s = requests.Session()
        s.headers.update({
            "User-Agent": UA,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        })
        _session = s
    return _session


def _cache_path(url: str):
    key = hashlib.md5(url.encode("utf-8")).hexdigest()
    return CACHE_DIR / f"{key}.txt"


def get_text(url: str, use_cache: bool = False, referer: str | None = None, retries: int = 2) -> str:
    """GET 页面并返回文本（默认不缓存，保证每次都是新检索）。"""
    last = None
    for i in range(retries + 1):
        try:
            h = {"Referer": referer} if referer else {}
            r = session().get(url, headers=h, timeout=REQUEST_TIMEOUT)
            r.encoding = r.apparent_encoding or r.encoding
            txt = r.text
            if use_cache:
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                _cache_path(url).write_text(txt, encoding="utf-8")
            return txt
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.2 * (i + 1))
    raise RuntimeError(f"页面获取失败：{url} ({last})")


def post_json(url: str, payload: dict, referer: str | None = None, retries: int = 2) -> dict:
    """POST JSON 接口，返回解析后的 dict。"""
    last = None
    for i in range(retries + 1):
        try:
            h = {"Content-Type": "application/json;charset=UTF-8"}
            if referer:
                h["Origin"] = referer.rstrip("/")
                h["Referer"] = referer
            r = session().post(url, data=json.dumps(payload), headers=h, timeout=REQUEST_TIMEOUT)
            r.encoding = r.apparent_encoding or r.encoding
            return r.json()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.2 * (i + 1))
    raise RuntimeError(f"接口请求失败：{url} ({last})")


def to_lines(html: str) -> list[str]:
    """把 HTML 粗转为“一行一元素”的纯文本，用于按标签定位取值。"""
    t = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", html)
    t = re.sub(r"(?is)<br\s*/?>", "\n", t)
    t = re.sub(r"(?is)</(p|div|li|tr|td|th|h[1-6]|span|a|section)>", "\n", t)
    t = re.sub(r"(?is)<[^>]+>", " ", t)
    t = (t.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<")
          .replace("&gt;", ">").replace("&quot;", '"').replace("&#39;", "'"))
    out = []
    for line in t.split("\n"):
        line = re.sub(r"[ \t\u3000]+", " ", line).strip()
        if line:
            out.append(line)
    return out


def value_after(lines: list[str], label: str, span: int = 1) -> str | None:
    """取“标签”之后 span 行内的第一个非空内容（跳过再次出现的同一标签）。"""
    for i, line in enumerate(lines):
        if line == label or line.rstrip(":：") == label.rstrip(":："):
            for j in range(i + 1, min(i + 1 + span + 2, len(lines))):
                v = lines[j].strip()
                if v and v != label and not v.endswith(":"):
                    return v
            return None
    return None


def find_line(lines: list[str], pattern: str, flags: int = 0):
    rx = re.compile(pattern, flags)
    for line in lines:
        m = rx.search(line)
        if m:
            return m
    return None


def clean(s: str | None) -> str | None:
    if s is None:
        return None
    s = re.sub(r"\s+", " ", str(s)).strip(" ;,，。、\u00a0")
    return s or None


_SPECIES_MAP = {
    "human": "Human", "mouse": "Mouse", "rat": "Rat", "monkey": "Monkey", "pig": "Pig",
    "rabbit": "Rabbit", "dog": "Dog", "canine": "Canine", "bovine": "Bovine", "horse": "Horse",
    "sheep": "Sheep", "chicken": "Chicken", "yeast": "Yeast", "zebrafish": "Zebrafish",
    "xenopus": "Xenopus", "hamster": "Hamster", "mink": "Mink", "virus": "Virus", "all": "All",
}


def fmt_species(s: str | None) -> str | None:
    """统一“种属反应性”书写：Human, Mouse, Rat。仅做大小写规范，不改动内容。"""
    s = clean(s)
    if not s:
        return None
    parts = [p.strip() for p in re.split(r"[,;/、]", s) if p.strip()]
    out = []
    for p in parts:
        low = p.lower()
        if low in _SPECIES_MAP:
            out.append(_SPECIES_MAP[low])
        else:
            out.append(p[0].upper() + p[1:])
    return ", ".join(dict.fromkeys(out))


def tidy_apps(s: str | None) -> str | None:
    s = clean(s)
    if not s:
        return None
    s = re.sub(r"\s*Application Description\s*$", "", s, flags=re.I)
    s = re.sub(r"\s+and\s*More\s*\(\d+\)", "", s, flags=re.I)
    return clean(s)

