# -*- coding: utf-8 -*-
"""支付宝确认单的「交易类型 → 方向」判定（2026-12-04，022365 事故）。

## 为什么单独成模块

`parsers/alipay_pdf.py` 的体量基线被 `guard_service_size.py` 冻结在 239 行（只减不增），
而这次修复要在解析器里新增约 50 行判定逻辑。规则要求「新增即红」，正解不是抬基线，
而是把职责下沉到本模块（services/importer 内部互相调用是合法边）。

## 为什么不能 `.get(raw, 'buy')`

旧实现 `ALIPAY_PDF_OP_MAP.get(business_type_raw, 'buy')` 把**未识别类型静默当买入**。
支付宝的「用户跨TA转换」恰好不在映射表里，且文本本身没有方向词——转出腿被记成加仓，
持仓不减反增、成本被污染，全程不报错（只在对账里报一句 no_anchor，指不到根因）。
真库事故：022365 在 2025-12-09 转出 295 份 / 1083.71 元到 010710，落库成了
2025-12-10 的「初始买入」。

`docs/working-notes/fund-conversion-design-2026-10-17.md` §10.2 的 L1/L2 结论同样适用：
**L1 只认确定性证据**（类型文本里的方向词、申请侧的份额/金额），判不出来就交人工；
不做跨行配对推断（同日「卖 A 买 B」与转换在字段上同构，§10.2 的「宁漏勿错」）。

## 方向判据（按优先级）

1. 映射表命中 → 直接用（`用户买入` / `用户卖出` / `营销买入` / `机构分红`）；
2. 类型文本含「转出 / 卖出」→ `sell`；含「转入 / 买入」→ `buy`；
3. 只含「转换」无方向词 → 看申请侧：**只有申请份额** = 转出（按份额申请）→ `sell`；
   **只有申请金额** = 转入（按金额申请）→ `buy`；
4. 仍有歧义（两侧都有 / 都没有）→ 返回占位 `buy` + 错误说明，由预览页让用户手选，
   **不落库、不猜**。
"""

from typing import List, Tuple

from app.services.importer.mappings import ALIPAY_PDF_OP_MAP

#: 判不出来时的占位类型。预览行据此保持可编辑（金额/份额/代码都在），
#: 用户补一个方向即可入库；`error` 非空的行在 commit 前会被过滤（orchestrator_commit）。
_PLACEHOLDER = 'buy'


def resolve_alipay_type(business_type_raw: str, row: List[str]) -> Tuple[str, str]:
    """返回 ``(business_type, error)``；``error`` 非空表示方向待人工确认。"""
    mapped = ALIPAY_PDF_OP_MAP.get(business_type_raw)
    if mapped:
        return mapped, ''

    if '转换' in business_type_raw:
        direction = _conversion_direction(business_type_raw, row)
        if direction:
            return direction, ''
        return _PLACEHOLDER, f'无法判断转换方向（{business_type_raw}），请手工确认是买入还是卖出'

    return _PLACEHOLDER, f'无法识别的交易类型（{business_type_raw}），请手工确认是买入还是卖出'


def _conversion_direction(raw: str, row: List[str]) -> str:
    """转换腿方向；判不出来返回空串（调用方转成错误说明，不猜）。"""
    if '转出' in raw or '卖出' in raw:
        return 'sell'
    if '转入' in raw or '买入' in raw:
        return 'buy'

    apply_amount = _decimal(row[6]) if len(row) > 6 else 0.0
    apply_shares = _decimal(row[7]) if len(row) > 7 else 0.0
    if apply_shares > 0 and apply_amount <= 0:
        return 'sell'
    if apply_amount > 0 and apply_shares <= 0:
        return 'buy'
    return ''


def _decimal(value: str) -> float:
    """宽松解析申请侧数值；`/`、空串、无法解析一律 0（与解析器 `_parse_decimal` 同义）。"""
    try:
        return float(str(value).replace(',', ''))
    except (TypeError, ValueError):
        return 0.0
