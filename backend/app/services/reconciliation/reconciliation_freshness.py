# -*- coding: utf-8 -*-
"""对账新鲜度判定：数据是否已在上次域 B 对账之后发生变化。

## 为什么需要这一层

域 B 的差异是「算出来落库」的（`discrepancies.expected_value/actual_value/diff`），
`GET /discrepancies/` 只读 stored 行、不重算。原先唯一的刷新入口是用户点「运行对账」，
于是任何**不在对账台内**发生的写入（导入交割单、别的页面编辑流水、快照导入）都会让
卡片停在上一轮数字上——用户看到的是「早已不成立的差异」，只能靠手点按钮消除。

本模块只回答一个问题：**这次的数据比上次跑完对账时更新吗？** 前端据此决定要不要
在首屏先跑一次域 B，而不是每次打开都无条件跑（`reconciliation_runs` 没有清理策略，
无条件跑会让表随打开次数线性膨胀）。

## 为什么比较这两个表，而不是 `positions.updated_at`

对账只关心**份额与流水归属**，不关心价格。`positions.updated_at` 会被每日净值/价格
更新刷新（`price_date` 每天变），拿它当判据会让每个交易日都判 stale——虽然对账只要
百毫秒，但这会凭空产生一条 run 记录，噪音大于收益。

真正会改变域 B 结论的写路径只有两条：
1. `transactions` 新增 / 编辑 / 删除（导入交割单、手动记一笔、修正流水）；
2. `position_import_meta` 新增（快照导入会改写持仓份额，但不一定写流水）。

两者任一更新晚于上次域 B run，就判 stale。

## 时区

`transactions` / `position_import_meta` / `reconciliation_runs` 三者的时间戳都来自
`TimestampMixin`（东八区 naive datetime），可直接比较。**不要**改用
`reconciliation_runs.started_at`——那是 `datetime.utcnow()` 写入的 UTC naive，
直接比会整体偏 8 小时，把「刚跑完」误判成「数据又变了」。
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.domains.positions.models import PositionImportMeta
from app.domains.reconciliation.models import ReconciliationRun
from app.domains.transactions.models import Transaction

#: 域 B（持仓快照一致性）。域 C 由导入后自动触发，不参与"是否该重跑"的判定。
_DOMAIN_B = 'B'


def _latest_change(db: Session, family_id: int) -> Optional[datetime]:
    """该家庭最后一次可能影响域 B 结论的写入时间；无数据返回 None。"""
    last_txn = db.query(func.max(Transaction.updated_at)).filter(Transaction.family_id == family_id).scalar()
    last_meta = (
        db.query(func.max(PositionImportMeta.updated_at)).filter(PositionImportMeta.family_id == family_id).scalar()
    )
    candidates = [t for t in (last_txn, last_meta) if t is not None]
    return max(candidates) if candidates else None


def get_freshness(db: Session, family_id: int) -> dict:
    """返回 ``{stale, last_run_at, data_changed_at}``（时间均为东八区 ISO 字符串）。

    - 从未跑过域 B ⇒ ``stale=True``（首次打开必须算一次，否则首屏无差异可读）；
    - 有 run 但之后无写入 ⇒ ``stale=False``（直接读 stored 行即可）；
    - 有 run 且之后有写入 ⇒ ``stale=True``。

    ``data_changed_at`` 与 ``last_run_at`` 同时返回，便于前端在提示文案里说明
    "数据在 X 之后改过"，也便于排查时直接看出是哪个方向的时间在前。
    """
    last_run = (
        db.query(ReconciliationRun)
        .filter(
            ReconciliationRun.family_id == family_id,
            ReconciliationRun.domain == _DOMAIN_B,
        )
        .order_by(ReconciliationRun.id.desc())
        .first()
    )
    last_run_at = last_run.created_at if last_run else None
    data_changed_at = _latest_change(db, family_id)

    if last_run_at is None:
        stale = True
    else:
        stale = data_changed_at is not None and data_changed_at > last_run_at

    return {
        'stale': stale,
        'last_run_at': last_run_at.isoformat() if last_run_at else None,
        'data_changed_at': data_changed_at.isoformat() if data_changed_at else None,
    }
