# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/8/13
# File : catalog.py
"""AI 识别域类型/名称反查门面：识别结果 → 资产类型/市场/场所（证券/基金表消歧）。

从旧 `ocr_service.py` 的 `_enrich_items` 迁出（P1 抽象），供自选/持仓两个场景共用：
持仓候选（含 business_type/金额/份额等字段）通过本层反查 type/venue/symbol 后，
前端才能决定按基金还是股票的精度规则展示与入库。

逐条反查规则与「截图只有名称」兜底均下沉到 :mod:`catalog_enrich`；本文件只保留
对外门面与兼容旧命名，避免冻结文件的体量/复杂度回潮。
"""

from typing import List

from app.services.ai_recognizer import catalog_enrich

name_hits = catalog_enrich.name_hits
is_listed_fund_code = catalog_enrich.is_listed_fund_code
_normalize_code = catalog_enrich.normalize_code


def enrich(items: List[dict]) -> List[dict]:
    """为识别结果补充资产类型/市场/场所（含名称-only 候选的代码反查）。"""
    from app.core.database import get_session

    with get_session() as db:
        return catalog_enrich.enrich_items(items, db)


# 兼容旧命名（历史内置名，供既有调用/测试引用；原 ocr_service 门面已删）
_name_hits = name_hits
_is_listed_fund_code = is_listed_fund_code
_enrich_items = enrich
