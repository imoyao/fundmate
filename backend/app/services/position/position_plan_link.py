# -*- coding: utf-8 -*-
"""买入流水的定投计划关联（#2138 接线）。

`position_buy_command.py` 已贴体量基线（只减不增），故把「plan_id 校验 +
extra 归一」下沉到本模块，买入命令只留一行调用。校验口径：
- 只允许本家庭的计划（越权与不存在同判业务错，不泄露别家存在性）；
- 只允许 `buy` 流水挂计划（摘要只数 buy 算计划执行）；
- `extra` 允许 dict/list → 统一 JSON 文本（`Transaction.extra` 是 TEXT 列）。
"""

import json


def resolve_plan_id(db, raw_plan_id, family_id: int, txn_type: str):
    """校验并归一 ``plan_id``；``None``/空串保留「非定投」语义。"""
    if raw_plan_id in (None, ''):
        return None
    try:
        plan_id = int(raw_plan_id)
    except (TypeError, ValueError):
        raise ValueError('定投计划 ID 不合法') from None
    if txn_type != 'buy':
        raise ValueError('只有买入流水可以关联定投计划')
    from app.domains.recurring.models import RecurringPlan  # noqa: PLC0415

    exists = (
        db.query(RecurringPlan.id).filter(RecurringPlan.id == plan_id, RecurringPlan.family_id == family_id).first()
    )
    if exists is None:
        raise ValueError(f'定投计划不存在: {plan_id}')
    return plan_id


def normalize_extra(raw_extra):
    """`extra` 对象归一成 JSON 文本；字符串 / None 原样返回。"""
    if isinstance(raw_extra, (dict, list)):
        return json.dumps(raw_extra, ensure_ascii=False)
    return raw_extra
