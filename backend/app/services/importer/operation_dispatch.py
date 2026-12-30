# -*- coding: utf-8 -*-
"""导入落库的「常规操作」派发（#3004 拆分）。

## 为什么单独一个模块

``ImportOrchestrator.commit()`` 已经贴着 services 体量闸门（``scripts/guard_service_size.py``）
的基线，而「按业务类型选落库命令 + 判定这笔是否没归位」本身就是一段独立职责，
与 SAVEPOINT / 去重 / 计数无关。下沉后 commit() 只保留编排，新增一种业务类型也不必
再去动那个已经很长的方法。

## 返回值

``(position, is_orphan)``：``position is None`` 有两种含义——

- 卖出整只卖光（清仓，#2343 行保留 + cleared）；
- 没匹配到持仓，落的是孤儿流水。

两者靠 ``is_orphan`` 区分（见 :class:`app.services.position.position_orphan_flows.SellOutcome`），
调用方不要再拿 ``position is None`` 当「孤立」判据，否则整只卖光会被错报成「没归位」。

业务类型不受支持时返回 :data:`UNSUPPORTED`，调用方据此计入 ``skipped`` 并跳过。
"""

from typing import Any, Tuple

from app.core.constants import ValuationMode
from app.services.importer.mappings import BusinessType
from app.services.position.position_buy_command import _BALANCE_ONLY_ASSET_TYPES
from app.services.position.position_sell_import import process_sell_or_withdraw_import
from app.services.position.position_service import PositionService

UNSUPPORTED = object()


def _inject_balance_mode_for_import(data: dict) -> None:
    """导入侧给 balance-only 品类补 ``valuation_mode`` 与 ``amount``（#理财通非基金产品导入 / #3647）。

    为什么在派发层补、而不是让导入链每一处都传：``run_buy_or_deposit`` 的
    ``mode = data.get('valuation_mode') or NAV`` 缺省 nav，而导入链路
    （``_build_import_data`` → 本模块）全程不带这个键。若用户把一行标成
    ``bank_wealth``（理财通的非基金产品）却没补 mode，写入侧
    ``_assert_balance_only_asset_type`` 会直接抛 ValueError，导入当场失败。

    ``amount`` 同理：balance 分支校验「金额必须大于 0」，而 ``_build_import_data``
    只带 ``net_amount``（快速记账的余额录入才叫 amount）——不把发生金额接过来，
    组合买入会在校验处全军覆没（#3647 实测）。

    判据取后端的权威集合 ``_BALANCE_ONLY_ASSET_TYPES``（D70），不在前端复制一份；
    调用方**显式**传了 mode / amount 时不覆盖。只作用于 buy/deposit——
    卖出/分红不建仓，无计价模式可言（卖出金额口径见 position_sell_import）。
    """
    asset_type = data.get('asset_type') or data.get('type')
    if asset_type not in _BALANCE_ONLY_ASSET_TYPES:
        return
    if not data.get('valuation_mode'):
        data['valuation_mode'] = ValuationMode.BALANCE.value
    net = abs(data.get('net_amount') or 0)
    if net and not data.get('amount'):
        data['amount'] = net


def dispatch_standard_operation(db, data: dict, business_type: str) -> Tuple[Any, bool]:
    """按业务类型派发到持仓命令，返回 ``(position, is_orphan)``。"""
    if business_type in (BusinessType.BUY.code, BusinessType.DEPOSIT.code):
        _inject_balance_mode_for_import(data)
        return PositionService.process_buy_or_deposit(db, data), False
    if business_type in (BusinessType.SELL.code, BusinessType.WITHDRAW.code):
        outcome = process_sell_or_withdraw_import(db, data)
        return outcome.position, outcome.is_orphan
    if business_type == BusinessType.DIVIDEND_REINVEST.code:
        position = PositionService.process_orphan_dividend_reinvest(db, data)
    elif business_type == BusinessType.SPLIT.code:
        position = PositionService.process_orphan_split(db, data)
    elif business_type in (BusinessType.DIVIDEND_CASH.code, BusinessType.DIVIDEND.code):
        # #541：自动抓取路径用的通用「分红」码（与手动导入的 dividend_cash 同落
        # txn_type='dividend'，只是不带再投语义）
        position = PositionService.process_orphan_dividend(db, data)
    else:
        return UNSUPPORTED, False
    # 分红/送转没有「清仓」语义：返回 None 就是没匹配到持仓（孤儿流水）。
    return position, position is None
