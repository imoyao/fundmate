# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/8/13
# File : txn_recognizer.py
"""持仓/交易场景识别器：持仓/交易截图、粘贴文本 → 交易候选行。

字段集比自选场景多：code、name、business_type（买入/卖出/申购/赎回）、
trade_date（申请日）、confirm_date（确认日）、amount、shares、nav、fee。

分层策略（ai-recognizer-architecture-2026-08-13.md §4.2）：
- 正则层：提取「代码 + 买卖词 + 金额」简单排版（代码段可靠，其余字段留给人工核对）；
- LLM 层：复杂文本（自然语言夹杂、名称在代码前等）全字段提取，便宜模型兜底；
- 反查：catalog.enrich 同自选场景（识别标的是基金还是股票 → 决定份额/净值精度）。

约束：日期/金额/份额 AI 可能识别错，前端确认弹窗必须逐行人工核对，不自动入库。
字段层（prompt / 正则 / 清洗校验）下沉到 :mod:`txn_fields`，本文件只留类壳。
"""

from typing import List

from app.services.ai_recognizer.base import BaseRecognizer
from app.services.ai_recognizer.recognizers import txn_fields
from app.services.ai_recognizer.schemas import TransactionCandidateDict


class TxnRecognizer(BaseRecognizer):
    key = 'txn_import'
    feature = 'txn_import'
    # 上限统一由 BaseRecognizer.max_items 提供（200）；不再各自设值造成口径漂移
    system_prompt = txn_fields.SYSTEM_PROMPT

    def regex_extract(self, text: str) -> List[TransactionCandidateDict]:
        """简单排版（「代码 名称? 买卖 金额」）直接出候选行，不调 LLM。"""
        return txn_fields.regex_extract(text)

    def extract(self, raw: str) -> List[TransactionCandidateDict]:
        """LLM 输出 → 结构化行：中文买卖词归一为内部编码、数值/日期容错。"""
        return txn_fields.extract(raw)

    def validate(self, items: List[TransactionCandidateDict]) -> List[TransactionCandidateDict]:
        """清洗校验（名称-only 行的代码留到 enrich 阶段按基金表反查）。"""
        return txn_fields.validate(items)
