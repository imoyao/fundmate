# app/services/importer/stale_snapshot_guard.py
"""陈旧持仓快照闸门：用户上传的持仓快照不得复活已清仓持仓。

背景（020106 实踩）：持仓快照走 ``upsert_from_holding``，它按 (ledger, symbol)
复用既有行；清仓行保留后（#2343）必然命中。``_apply_anchor_set`` 无条件把
``ownership_status`` 从 cleared 翻回 active、整条覆盖锚点，而
``_assert_anchor_accepts`` 又对 cleared 行放行时间轴守卫——于是任何一份旧快照
都能把已清仓持仓"复活"成幽灵份额。

为什么不改通用 upsert：#2343 明确「清仓后重新导入快照 = 新一轮周期」，且有
``test_cleared_row_accepts_older_snapshot`` 锁住该语义；对账工作台的显式校准
（``kind='set'`` / 影子行归属）也走同一汇点，不能一并拦掉。本闸门只加在
用户上传持仓文件的入口 ``ImportOrchestrator.commit_holdings``，把"陈旧快照"
与"新一轮"区分开。

判据：快照日 <= ``cleared_at`` ⇒ 属于上一轮周期的陈旧数据，跳过。
``cleared_at`` 缺失的历史清仓行一律跳过，交对账工作台显式校准（迁移不回填该列，
没有可靠的时间下界可判）。快照日 > 清仓日正常放行，新一轮照常建仓。
"""

from datetime import date, datetime

from app.services.position.position_write_support import _find_existing_position


def is_stale_cleared_snapshot(db, family_id: int, data: dict) -> bool:
    """这份快照是否落在已清仓周期之内（是则导入侧应跳过）。"""
    existing = _find_existing_position(
        db,
        ledger_id=data.get('ledger_id'),
        family_id=family_id,
        symbol=data.get('symbol') or '',
        venue=data.get('venue'),
    )
    if existing is None or existing.ownership_status != 'cleared':
        return False
    cleared_at = existing.cleared_at
    if cleared_at is None:
        return True
    cleared_on = cleared_at.date() if isinstance(cleared_at, datetime) else cleared_at
    snapshot_date = data.get('snapshot_date') or date.today()
    return snapshot_date <= cleared_on


__all__ = ['is_stale_cleared_snapshot']
