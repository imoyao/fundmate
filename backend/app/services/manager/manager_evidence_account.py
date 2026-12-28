# -*- coding: utf-8 -*-
"""P6-2 账户层面 XIRR 卡片注入（#4195）。

## 为什么单独注入、不进事实包缓存

`manager_deep_analysis` 的缓存是 market 域的经理事实，跨家庭共用；用户账户 XIRR 属
user 域私有数据，不能落进共享缓存，否则 A 家庭打开报告会看到 B 家庭的收益。
故在跨域编排层（`build_with_quota`，已持有 `user_db` 与 `family_id`）计算后直接挂到返回
字典的 `account_return_caliber` 上，**不写 `manager_analysis_cache`**。

## 口径边界

- 这里算的是「该用户家庭账户持有该基金」的资金加权年化 XIRR（`calculate_symbol_xirr`）；
- 与 `fund_return_caliber`（基金层面持有人整体、本期加权平均净值利润率）分母不同，
  两张卡片独立渲染、口径说明分开，绝不互相冒充；
- `cashflow_count == 0` 时 `calculate_symbol_xirr` 返回全 0 结构，此处转显式
  `xirr=None + reason`，不把「没有流水」显示成 0%。
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

_NO_CASHFLOW_REASON = '当前家庭账户未持有该基金或无对应现金流，账户层面 XIRR 不可用'
_BASIS = (
    '用户账户层面资金加权年化（XIRR），跨账户按基金代码合并现金流与当前市值；'
    '与基金层面持有人整体收益口径不同，不与本期加权平均净值利润率混用。'
)


def build_account_return(user_db: Session, family_id: int, fund_code: Optional[str]) -> Dict[str, Any]:
    """组装账户层面收益卡片；无持仓或计算失败时显式留空 + reason。"""
    base: Dict[str, Any] = {
        'coverage': 'unavailable',
        'available': False,
        'scope': 'user_account',
        'symbol': fund_code,
        'xirr': None,
        'method': 'xirr',
        'cashflow_count': None,
        'basis': _BASIS,
        'reason': _NO_CASHFLOW_REASON,
    }
    if not fund_code:
        return {**base, 'reason': '该经理无可分析的在管基金'}
    from app.services.performance.calculators import calculate_symbol_xirr  # noqa: PLC0415

    try:
        result = calculate_symbol_xirr(user_db, fund_code, family_id=family_id)
    except Exception as e:  # noqa: BLE001 - 账户口径不可算不应打断经理报告
        return {**base, 'reason': f'账户层面 XIRR 计算不可用：{e}'}
    count = int(result.get('cashflow_count') or 0)
    value = result.get('xirr')
    if count <= 0:
        return {**base, 'cashflow_count': count}
    if value is None:
        return {
            **base,
            'cashflow_count': count,
            'reason': f'账户有 {count} 笔现金流，但 XIRR 不可计算（缺少估值市值或现金流无变号）',
        }
    return {
        **base,
        'coverage': 'available',
        'available': True,
        'xirr': float(value),
        'cashflow_count': count,
        'reason': None,
    }


def attach_account_return(user_db: Session, family_id: int, data: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """把账户 XIRR 卡片挂到返回字典（不修改缓存行内容）。"""
    if data is None:
        return None
    subject = data.get('subject') or {}
    data['account_return_caliber'] = build_account_return(user_db, family_id, subject.get('fund_code'))
    return data


__all__ = ['attach_account_return', 'build_account_return']
