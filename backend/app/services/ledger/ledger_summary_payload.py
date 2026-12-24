# -*- coding: utf-8 -*-
"""账户列表 / 概览摘要编排（含累计盈亏三段）。下沉到 service 是因为视图层被
``check_view_thickness.py`` 冻结，且这属于业务编排而非 HTTP 编排。
本模块 import ``ledger_service``，不能被 ``summary_service`` 反向 import（成环）。
"""

from sqlalchemy.orm import Session

from app.services.ledger.ledger_cumulative_pnl import (
    attach_cumulative_pnl,
    buy_fee_by_ledger,
    realized_pnl_by_ledger,
)
from app.services.ledger.ledger_presenter import ledger_to_dict
from app.services.ledger.ledger_service import LedgerService
from app.services.ledger.nav_prewarm import prewarm_list_navs
from app.services.mcp.ledger_bindings import bindings_by_ledger

# 只有这几类账户有「市值 − 成本」意义上的盈亏；bank / property 口径不同（不下发三段）
INVESTMENT_LEDGER_TYPES = ('stock', 'fund', 'e_account')


def build_ledger_list_items(
    db: Session,
    family_id: int,
    ledgers: list,
    last_used_map: dict,
    member_names: dict,
    user_id: int,
) -> list[dict]:
    """把账户 ORM 列表拼成 ``GET /api/ledgers/`` 的 items。
    已实现与买入费和净值都在循环外批量取（含已清仓持仓），避免逐账户 N+1。

    ``sync_link`` 是**账户级事实**（这本账绑了哪个上游账户、上次同步什么时候），
    不是「连接器支持同步」的能力声明——后者跟具体账户无关，落到卡片上就是错的。
    """
    prewarm_list_navs(db, ledgers)
    realized_by_ledger = realized_pnl_by_ledger(db, family_id)
    fee_by_ledger = buy_fee_by_ledger(db, family_id)
    sync_links = bindings_by_ledger(db, user_id, [ledger.id for ledger in ledgers])
    items: list[dict] = []
    for ledger in ledgers:
        item = ledger_to_dict(ledger, last_used_map.get(ledger.id), member_names)
        # 先落 0 占位：attach_ledger_summary 只会覆写该类型有口径的字段，
        # 未覆写的类型（如 property 无 pnl）保留 0.0，与拆分前逐字一致。
        item['total_market_value'] = 0.0
        item['pnl'] = 0.0
        item['position_count'] = 0
        item['cash_balance'] = 0.0
        item['sync_link'] = sync_links.get(ledger.id)
        LedgerService.attach_ledger_summary(db, ledger, item)
        if ledger.ledger_type in INVESTMENT_LEDGER_TYPES:
            attach_cumulative_pnl(item, realized_by_ledger.get(ledger.id, 0), fee_by_ledger.get(ledger.id, 0))
        items.append(item)
    return items


def attach_detail_cumulative_pnl(db: Session, family_id: int, ledger, data: dict) -> dict:
    """给单账户概览（``GET /api/ledgers/<id>/summary/``）附加累计盈亏三段。

    未实现直接取 ``data['position_pnl']``——同一张卡上已经展示的那个持仓盈亏——而不是
    从持仓再算一遍（理由见 ``ledger_cumulative_pnl.attach_cumulative_pnl``）。
    """
    if ledger.ledger_type not in INVESTMENT_LEDGER_TYPES:
        return data
    attach_cumulative_pnl(
        data,
        realized_pnl_by_ledger(db, family_id, [ledger.id]).get(ledger.id, 0),
        buy_fee_by_ledger(db, family_id, [ledger.id]).get(ledger.id, 0),
        unrealized_yuan=data.get('position_pnl'),
    )
    return data
