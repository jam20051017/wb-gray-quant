# -*- coding: utf-8 -*-
"""全局配置：站点定义、字段定义、输出约定。"""

import sys
from pathlib import Path

if getattr(sys, "frozen", False):          # PyInstaller 打包后的 exe
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    # 合并进 wb_imagej 后：数据都落在项目根的 output 下，和 WB 板块同一个输出目录
    _ROOT = Path(__file__).resolve().parents[2]
    BASE_DIR = _ROOT / "output"
CACHE_DIR = BASE_DIR / ".cache"
SNAPSHOT_DIR = BASE_DIR / "证据快照"
OUTPUT_DIR = BASE_DIR / "抗体检索输出"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

# 站点顺序与《抗体信息举例》文档中列出的顺序一致
SITES = [
    {"key": "ptg",    "label": "武汉三鹰 Proteintech",  "home": "https://www.ptgcn.com",         "engine": "http"},
    {"key": "aff",    "label": "亲科生物 Affinity",      "home": "https://www.affbiotech.cn",     "engine": "http"},
    {"key": "bioss",  "label": "博奥森 Bioss",           "home": "https://www.biosschina.com",    "engine": "http"},
    {"key": "cst",    "label": "CST",                    "home": "https://www.cellsignal.cn",     "engine": "browser"},
    {"key": "thermo", "label": "Invitrogen / 赛默飞",     "home": "https://www.thermofisher.cn",   "engine": "browser"},
    {"key": "abcam",  "label": "abcam",                  "home": "https://www.abcam.cn",          "engine": "http"},
    {"key": "immunoway", "label": "Immunoway",            "home": "https://www.immunoway.com.cn",  "engine": "http"},
    {"key": "servicebio", "label": "赛维尔 Servicebio",    "home": "https://www.servicebio.cn",     "engine": "http"},
    {"key": "huilan", "label": "慧蓝 Huilan",              "home": "https://www.huilanbio.cn",      "engine": "browser"},
    {"key": "abmart", "label": "艾比玛特 Abmart",          "home": "https://www.ab-mart.com.cn",    "engine": "http"},
]

SITE_MAP = {s["key"]: s for s in SITES}

# 导出表格「生产商」列使用的品牌简称
SITE_SHORT = {
    "ptg": "Proteintech",
    "aff": "Affinity",
    "bioss": "Bioss",
    "cst": "CST",
    "thermo": "Invitrogen",
    "abcam": "abcam",
    "immunoway": "Immunoway",
    "servicebio": "Servicebio",
    "huilan": "Huilan",
    "abmart": "Abmart",
    "beyotime": "Beyotime",
}

# 检索字段（与文档“需要查找的信息”一一对应）
FIELD_KEYS = ["name", "aliases", "host", "reactivity", "applications", "catalog", "mw", "dilution"]
FIELD_LABELS = {
    "name": "一抗名称",
    "host": "一抗来源种属",
    "reactivity": "种属反应性",
    "applications": "应用",
    "catalog": "货号",
    "mw": "分子量",
    "dilution": "稀释比例",
}

MISSING = "未检索到"

# 二抗：固定信息（按用户提供的表格固定，不再实时检索）
SECONDARY_FIXED = [
    {"name": "HRP-Goat anti Rabbit", "vendor": "Proteintech", "catalog": "RGAR001",
     "diluent": "碧云天二抗稀释液", "ratio": "1:10000"},
    {"name": "HRP-Goat anti Mouse", "vendor": "Proteintech", "catalog": "RGAM001",
     "diluent": "碧云天二抗稀释液", "ratio": "1:10000"},
]
SECONDARY_QUERIES = []

# 稀释方法为实验室固定记录（官网不提供该项），导出时按此填写
DILUENT_PRIMARY = "碧云天一抗稀释液"
DILUENT_SECONDARY = "碧云天二抗稀释液"

REQUEST_TIMEOUT = 30
BROWSER_WAIT_MS = 9000


# 需要浏览器渲染的站点（Chromium 已不支持 Windows 7，Win7 版自动隐藏这些）
BROWSER_SITE_KEYS = {"cst", "thermo", "abcam", "huilan"}


def available_sites():
    """当前运行环境实际可用的站点：没有 playwright/浏览器内核时自动剔除需渲染的站点。"""
    try:
        from .browser import PLAYWRIGHT_OK
    except Exception:  # noqa: BLE001
        PLAYWRIGHT_OK = False
    if PLAYWRIGHT_OK:
        return list(SITES)
    return [x for x in SITES if x["key"] not in BROWSER_SITE_KEYS]
