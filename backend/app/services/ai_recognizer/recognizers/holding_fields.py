# -*- coding: utf-8 -*-
"""持仓场景识别器的字段层（prompt / 日期与数值容错 / 清洗校验）。

从 ``holding_recognizer.py`` 下沉，让冻结文件只保留类壳（与 ``txn_fields`` 同构）。
新增「名称-only 候选」规则写在这里，不顶破 ``holding_recognizer.py`` 的体量与
复杂度基线。
"""

import re
from datetime import datetime
from typing import List

from app.services.ai_recognizer.base import is_valid_code
from app.services.ai_recognizer.schemas import HoldingCandidateDict

SYSTEM_PROMPT = (
    '你是一个基金/股票持仓提取助手。请从用户提供的持仓截图或文本中，'
    '提取每一项持仓。只输出 JSON 数组，数组元素为对象：'
    '{"code": "6 位数字代码", "name": "名称", "shares": 份额或股数(数字), '
    '"avg_cost": 单位成本价(元, 数字), "market_value": 当前市值(元, 数字), '
    '"snapshot_date": "快照日期 YYYY-MM-DD(可选)"}。'
    'shares 与 market_value 至少其一为正数；识别不出名称时 name 可为空字符串；'
    '截图没有显示代码时 code 必须留空，不要编造；name 必须原样抄录。'
    '无快照日时 snapshot_date 可为空字符串。若无有效持仓，输出 []。'
    '不要输出任何其他文字或解释。'
)

# 日期宽松匹配：2026-08-23 / 2026/8/23 / 2026年8月23日
_DATE_RE = re.compile(r'(\d{4})[-/年.](\d{1,2})[-/月.](\d{1,2})')


def parse_date(value):
    """宽松解析快照日；识别不出返回 None（由前端展示层显示「--」）。"""
    if not value:
        return None
    m = _DATE_RE.search(str(value))
    if not m:
        return None
    try:
        return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).date()
    except ValueError:
        return None


def _to_float(value) -> float:
    """数值化；缺失/非法一律 0（持仓侧的判据是「至少一个为正」，不做逐字段告警）。"""
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def validate(items: List[HoldingCandidateDict]) -> List[HoldingCandidateDict]:
    """清洗校验：代码 6 位 **或** 名称非空，且 shares / market_value 至少其一为正。

    名称-only 行（E账户持仓页常只印名称、不印代码）代码留空往下走：enrich 阶段
    按本地基金表**精确**反查（``catalog_enrich.resolve_code_by_name``），反查不到
    也保留行 + 告警，交预览表补选——与交易侧同一口径（#3432）。
    此前这里硬要求 ``is_valid_code``，一张只印名称的持仓截图会被整批丢掉，前端
    只能报「未能识别出记录」，而截图里份额/市值全都清晰可读。
    """
    cleaned = []
    for it in items:
        code = str(it.get('code', '') or '').strip()
        name = str(it.get('name', '') or '').strip()
        if not is_valid_code(code):
            code = ''
            if not name:
                # 代码非法且名称也空 = 没有任何身份线索，落不了库也补不了
                continue
        shares = _to_float(it.get('shares'))
        market_value = _to_float(it.get('market_value'))
        if shares <= 0 and market_value <= 0:
            continue
        snapshot_date = parse_date(str(it.get('snapshot_date', '') or ''))
        cleaned.append(
            {
                'code': code,
                'symbol': it.get('symbol') or code,
                'asset_type': it.get('asset_type') or '',
                'name': name,
                'shares': shares,
                'avg_cost': _to_float(it.get('avg_cost')),
                'market_value': market_value,
                'snapshot_date': snapshot_date.isoformat() if snapshot_date else '',
                # 告警由 enrich 追加（已按名称反查 / 未识别到代码），必须逐层带上，
                # 否则「行保住了但用户不知道要补什么」——与丢掉整批只有一步之差
                'warnings': list(it.get('warnings') or []),
            }
        )
    return cleaned
