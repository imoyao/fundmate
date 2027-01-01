# -*- coding: utf-8 -*-
"""可转债领域服务包（转股结转/候选/自动识别/操作标注）。"""

from app.services.bond.bond_conversion_autodetect import auto_resolve_after_import

__all__ = ['auto_resolve_after_import']
