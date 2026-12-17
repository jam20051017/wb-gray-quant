# -*- coding: utf-8 -*-
"""站点适配器注册表。"""

from .http_sites import PtgSite, AffSite, BiossSite
from .browser_sites import CstSite, ThermoSite, AbcamSite
from .beyotime import BeyotimeSite
from .cn_sites import ImmunowaySite, AbmartSite, ServicebioSite, HuilanSite

ALL_SITES = {
    "ptg": PtgSite(),
    "aff": AffSite(),
    "bioss": BiossSite(),
    "cst": CstSite(),
    "thermo": ThermoSite(),
    "abcam": AbcamSite(),
    "beyotime": BeyotimeSite(),
    "immunoway": ImmunowaySite(),
    "abmart": AbmartSite(),
    "servicebio": ServicebioSite(),
    "huilan": HuilanSite(),
}


def get_site(key):
    return ALL_SITES[key]
