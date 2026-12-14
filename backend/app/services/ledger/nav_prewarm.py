# -*- coding: utf-8 -*-
"""账户列表页的净值预取（账户页性能）。

真库实测：列表页逐账户统计时，各账户持有不同基金 code，请求级缓存虽已消除
「同 code 重复查」，仍会每账户各查一轮 DailyWorth（15 个账户 ≈ 15 轮）。
本模块把这些 code 在循环前一次性取回并塞进同一请求级缓存，使逐账户统计全部命中。

只在 HTTP 请求上下文启用：CLI / 批跑的 Session 生命周期长，缓存会读到陈旧净值。
"""

from flask import has_request_context
from sqlalchemy.orm import Session

from app.domains.positions.models import Position
from app.services.ledger.ledger_service import LedgerService


def prewarm_list_navs(db: Session, ledgers: list) -> None:
    """一次取全本页基金的净值，预热请求级缓存；失败不阻断列表页。"""
    ledger_ids = [ledger.id for ledger in ledgers]
    if not ledger_ids or not has_request_context():
        return
    codes = [
        row[0]
        for row in db.query(Position.symbol)
        .filter(Position.ledger_id.in_(ledger_ids), Position.asset_type.in_(('fund', 'money_fund')))
        .distinct()
        .all()
        if row[0]
    ]
    if codes:
        LedgerService._batch_fund_latest_navs(db, codes)
