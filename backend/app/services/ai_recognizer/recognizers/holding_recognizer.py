# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/8/23
# File : holding_recognizer.py
"""持仓场景识别器：持仓截图 / 粘贴文本 → 持仓候选（代码/名称/份额/成本/市值/快照日）。

从旧 ocr_service.py 迁入的「自选识别」范式扩展而来，与 txn_import 完全独立：
本识别器只产出「持仓」，绝不产出交易流水。提交阶段由 OCR 端点路由到
ImportOrchestrator.preview_holding_records / commit_holdings，而非
process_buy_or_deposit，从而修复 #1018（AI 持仓识别误经交易管线建流水）。

字段层（prompt / 日期与数值容错 / 清洗校验）下沉到 :mod:`holding_fields`，
本文件只留类壳（与 :mod:`txn_recognizer` 同构）。
"""

from typing import List

from app.services.ai_recognizer.base import BaseRecognizer, extract_json_array
from app.services.ai_recognizer.recognizers import holding_fields
from app.services.ai_recognizer.schemas import HoldingCandidateDict


class HoldingRecognizer(BaseRecognizer):
    key = 'holding_import'
    feature = 'holding_import'
    # 上限统一由 BaseRecognizer.max_items 提供（200）；不再各自设值造成口径漂移
    system_prompt = holding_fields.SYSTEM_PROMPT

    # ── 正则层 ──
    # 持仓含份额/成本/市值等多字段，正则无法稳定提取，直接交给 LLM 兜底。

    def regex_extract(self, text: str) -> List[HoldingCandidateDict]:
        return []

    # ── LLM 层 ──

    def extract(self, raw: str) -> List[HoldingCandidateDict]:
        return extract_json_array(raw)

    def validate(self, items: List[HoldingCandidateDict]) -> List[HoldingCandidateDict]:
        """清洗校验（名称-only 行的代码留到 enrich 阶段按基金表反查）。"""
        return holding_fields.validate(items)
