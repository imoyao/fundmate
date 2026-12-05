# -*- coding: utf-8 -*-
"""交易场景识别器的字段层（prompt / 正则 / 清洗校验）。

从 ``txn_recognizer.py`` 下沉，让冻结文件只保留类壳；新增「名称-only 候选」
规则写在这里，不顶破存量文件的体量与复杂度基线。
"""

import re
from datetime import date
from typing import List, Optional

from app.core.time_utils import today_shanghai
from app.services.ai_recognizer.base import extract_json_array, is_valid_code
from app.services.ai_recognizer.schemas import TransactionCandidateDict

SYSTEM_PROMPT = (
    '你是一个基金/股票交易记录识别助手。请从用户提供的持仓或交易截图/文本中，'
    '只提取交易明细行；不要提取收益汇总、区间走势、持有天数等非交易行。'
    '只输出 JSON 数组，数组元素为对象：'
    '{"code": "6位数字代码", "name": "名称", '
    '"business_type": "买入|卖出|申购|赎回|转换转出|转换转入|现金分红|红利再投资", '
    '"trade_date": "申请日 YYYY-MM-DD", "confirm_date": "确认日 YYYY-MM-DD（可空）", '
    '"amount": 金额（元，数字）, "shares": 份额/股数（数字）, "nav": 净值/单价（元，数字）, "fee": 手续费（元，数字）}。'
    '图片没有显示代码时 code 必须留空，不要编造；name 必须原样抄录。'
    '识别不出的字段用 null 或空字符串。若无有效交易记录，输出 []。'
    '「转换」类业务必须输出「转换转出」或「转换转入」，**不得**改写成买入/卖出；'
    '若截图只写「转换」看不出方向，business_type 原样输出「转换」。'
    '不要输出任何其他文字或解释。'
)

# 中文交易词 → importer 内部编码（与 mappings.BusinessType 对齐）
# 转换两腿在存储层没有独立类型，只能落成 sell / buy 两笔；**方向必须由文本给出**，
# 判不出来就留空（`continue` 丢行交用户手填），绝不做 `.get(action, 'buy')` 式兜底。
_OP_SYNONYMS = {
    '买入': 'buy',
    '买': 'buy',
    '申购': 'buy',
    '认购': 'buy',
    '买入(申购)': 'buy',
    '买入（申购）': 'buy',
    '卖出': 'sell',
    '卖': 'sell',
    '赎回': 'sell',
    '赎回(卖出)': 'sell',
    '赎回（卖出）': 'sell',
    '转换转入': 'buy',
    '转换转出': 'sell',
    '基金转换转入': 'buy',
    '基金转换转出': 'sell',
    '现金分红': 'dividend_cash',
    '红利再投资': 'dividend_reinvest',
}
_VALID_OP_CODES = {'buy', 'sell', 'dividend_cash', 'dividend_reinvest'}

# 简单排版：代码 → 可选名称 → 买卖词 → 金额
_REGEX_TXN_RE = re.compile(
    r'(?P<code>\d{6})'
    r'(?:[^\d]{1,40}?(?P<name>[\u4e00-\u9fa5A-Za-z]{2,12}))?'
    r'[^\d]{0,20}?(?P<action>买入|卖出|申购|赎回|认购)'
    r'[^\d]{0,40}?(?P<amount>\d+(?:\.\d+)?)'
)
_DATE_RE = re.compile(r'(\d{4})-(\d{1,2})-(\d{1,2})')


def _salvage_date(value: str, field: str, warnings: list) -> str:
    """从 LLM 输出中抢救日期（YYYY-MM-DD，容忍 / 或 年月日 混排），非法则清空。"""
    if not value:
        return ''
    text = str(value).strip()
    m = _DATE_RE.search(text)
    if m:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f'{year:04d}-{month:02d}-{day:02d}'
    text_slash = text.replace('/', '-')
    m = _DATE_RE.search(text_slash)
    if m:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f'{year:04d}-{month:02d}-{day:02d}'
    warnings.append(f'{field} 无法识别为日期，已清空，请人工补填')
    return ''


def _to_positive_float(value, field: str, warnings: list) -> Optional[float]:
    """数值化（元/份原始单位），非法/非正数返回 None（不得篡改为 0）。"""
    if value is None or value == '':
        return None
    try:
        num = float(str(value).replace(',', '').replace('，', ''))
    except (TypeError, ValueError):
        warnings.append(f'{field} 无法识别为数字，已清空，请人工补填')
        return None
    if num <= 0:
        warnings.append(f'{field} 需为正数，已清空，请人工补填')
        return None
    return round(num, 6)


def regex_extract(text: str) -> List[TransactionCandidateDict]:
    """简单排版（「代码 名称? 买卖 金额」）直接出候选行，不调 LLM。"""
    items = []
    for m in _REGEX_TXN_RE.finditer(text):
        code = m.group('code')
        if not is_valid_code(code):
            continue
        action = m.group('action')
        # 正则只认「买入|卖出|申购|赎回|认购」，理论上必在表内；仍不设 buy 兜底，
        # 将来扩正则忘了同步词表时宁可丢行，也不要把方向猜反（022365 事故复盘点）。
        op_code = _OP_SYNONYMS.get(action, '')
        if not op_code:
            continue
        items.append(
            {
                'code': code,
                'name': (m.group('name') or '').strip(),
                'business_type': op_code,
                'trade_date': '',
                'confirm_date': '',
                'amount': float(m.group('amount')),
                'shares': None,
                'nav': None,
                'fee': 0.0,
            }
        )
    return items


def extract(raw: str) -> List[TransactionCandidateDict]:
    """LLM 输出 → 结构化行：中文买卖词归一为内部编码、数值/日期容错。"""
    rows = extract_json_array(raw)
    items = []
    for it in rows:
        code = str(it.get('code', '') or '').strip()
        name = str(it.get('name', '') or '').strip()
        raw_op = str(it.get('business_type', '') or '').strip()
        op_code = _OP_SYNONYMS.get(raw_op, _OP_SYNONYMS.get(raw_op.replace(' ', ''), '')) or ''
        warnings = []
        trade_date = _salvage_date(it.get('trade_date'), '申请日', warnings)
        confirm_date = _salvage_date(it.get('confirm_date'), '确认日', warnings)
        items.append(
            {
                'code': code,
                'name': name,
                'business_type': op_code,
                'trade_date': trade_date,
                'confirm_date': confirm_date,
                'amount': _to_positive_float(it.get('amount'), '金额', warnings),
                'shares': _to_positive_float(it.get('shares'), '份额', warnings),
                'nav': _to_positive_float(it.get('nav'), '净值', warnings),
                'fee': _to_positive_float(it.get('fee'), '手续费', warnings) or 0.0,
                'warnings': warnings,
            }
        )
    return items


def _parse_iso_date(value) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def _self_check(item) -> List[str]:
    """识别结果自洽校验（只告警、不丢行）：金额/份额/净值三件套互验 + 日期两列先后。

    2026-12-04 010710 的根因之一就是这里没有校验：LLM 把「确认日 + 确认净值」
    和「申请日 + 申请日净值」两个口径混着给，预览里看不出任何异常。
    三条判据都能在落库前把可疑行标出来（人工核对成本远低于事后清库）。
    """
    out: List[str] = []
    amount, shares, nav = item.get('amount'), item.get('shares'), item.get('nav')
    if amount and shares and nav:
        product = float(shares) * float(nav)
        base = max(float(amount), product, 1.0)
        drift = abs(float(amount) - product) / base
        if drift > 0.01:
            out.append(f'金额 {float(amount):,.2f} 与 份额×净值 {product:,.2f} 不符（差 {drift:.1%}），请核对')

    trade = _parse_iso_date(item.get('trade_date'))
    confirm = _parse_iso_date(item.get('confirm_date'))
    for label, value in (('申请日', trade), ('确认日', confirm)):
        if value and value > today_shanghai():
            out.append(f'{label} {value.isoformat()} 晚于今天，请核对')
    if trade and confirm:
        if confirm < trade:
            out.append('确认日早于申请日，两列可能识别反了，请核对')
        elif (confirm - trade).days > 10:
            out.append(f'申请日与确认日相差 {(confirm - trade).days} 天，请核对')
    return out


def validate(items: List[TransactionCandidateDict]) -> List[TransactionCandidateDict]:
    """清洗校验：代码 6 位或名称非空 + 类型合法 + 金额/份额至少其一。

    名称-only 行（清仓记录详情截图常见）代码留空，enrich 阶段按本地基金表
    精确反查；反查不到也保留行+告警，不再把整张截图判成「无法识别」。
    """
    cleaned = []
    for it in items:
        code = str(it.get('code', '') or '').strip()
        name = str(it.get('name', '') or '').strip()
        if not is_valid_code(code):
            code = ''
            if not name:
                continue
        op_code = str(it.get('business_type', '') or '').strip()
        if op_code not in _VALID_OP_CODES:
            op_code = ''
        if not op_code:
            continue
        amount = it.get('amount')
        shares = it.get('shares')
        if (not amount or amount <= 0) and (not shares or shares <= 0):
            continue
        cleaned.append(
            {
                'code': code,
                'name': name,
                'business_type': op_code,
                'trade_date': it.get('trade_date', '') or '',
                'confirm_date': it.get('confirm_date', '') or '',
                'amount': amount,
                'shares': shares,
                'nav': it.get('nav'),
                'fee': float(it.get('fee') or 0),
                'warnings': (it.get('warnings') or []) + _self_check(it),
            }
        )
    return cleaned
