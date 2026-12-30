# -*- coding: utf-8 -*-
"""可转债下修历史**回填覆盖**的写入口（#1875）。

为什么单独一个模块而不塞进 `bond_adjust_log_job.py`：那个 job 文件被
``scripts/guard_service_size.py`` 的 BASELINE 冻结（只减不增），且覆盖标记是
「每只目标一行结论」的**独立事实**，与「抓多少行下修事件」是两件事——分开写，
`bond_adjust_log_job` 只多一行调用（写入语义与幂等键都读得到本模块的 docstring）。

覆盖一行 = 最近一次抓取的结论（唯一键 ``symbol``，覆盖式 upsert）：

| status | 含义 | 读侧怎么用 |
|---|---|---|
| ``with_records`` | 有已生效下修（明细表有行） | 下修历史表有内容 |
| ``no_records`` | 源侧「暂无数据」 | 「历史无下修」（**不是**「未回填」） |
| ``no_adjust`` | 源侧有行但无一条已生效 | 同上，不下修行 |
| ``failed`` | 抓取/解析失败 | 结论不可信，须与「未回填」分开 |

**没有这一行** ⇒ 从未抓过这个 symbol ⇒ 「未回填」（D68 的已知限制即由此解开：
此前空集在两种情形下长得一样）。
"""

from __future__ import annotations

from typing import Dict, Optional

from sqlalchemy.orm import Session

from app.core.time_utils import now_shanghai
from app.domains.securities.models import ConvertibleBondAdjustCoverage
from app.services.sync.bulk_ops import set_if_changed

#: 与 ``bond_adjust_log_job`` 的分桶同名（读侧 ``bond_profile`` 也认这四个值）
STATUS_WITH_RECORDS = 'with_records'
STATUS_NO_RECORDS = 'no_records'
STATUS_NO_ADJUST = 'no_adjust'
STATUS_FAILED = 'failed'


def record_coverage(
    db: Session,
    symbol: str,
    status: str,
    *,
    bond_code: Optional[str] = None,
    detail_rows: Optional[int] = None,
    source: str = 'jisilu_adj_logs',
) -> None:
    """写（或覆盖）一只债的抓取结论行；**调用方负责 commit**。

    幂等：同一 symbol 只有一行，值与上次完全相同时 ``set_if_changed`` 不动该字段
    （避免每轮重跑都写一遍远端库）。
    """
    row = db.query(ConvertibleBondAdjustCoverage).filter(ConvertibleBondAdjustCoverage.symbol == symbol).first()
    if row is None:
        row = ConvertibleBondAdjustCoverage(symbol=symbol)
        db.add(row)
    set_if_changed(row, 'bond_code', bond_code)
    set_if_changed(row, 'status', status)
    set_if_changed(row, 'detail_rows', detail_rows)
    set_if_changed(row, 'source', source)
    set_if_changed(row, 'checked_at', now_shanghai())


def record_coverage_batch(db: Session, outcomes: Dict[str, Dict[str, object]]) -> int:
    """批量写覆盖标记并 commit；返回写入的 symbol 数。

    ``outcomes`` 形如 ``{symbol: {'status': ..., 'bond_code': ..., 'detail_rows': ...}}``
    ——由 job 在抓取时按目标逐只记下（一次 HTTP 的结论就地留下，不必回头再查源）。
    """
    if not outcomes:
        return 0
    for symbol, info in outcomes.items():
        record_coverage(
            db,
            symbol,
            str(info.get('status') or ''),
            bond_code=info.get('bond_code') if isinstance(info.get('bond_code'), str) else None,
            detail_rows=info.get('detail_rows') if isinstance(info.get('detail_rows'), int) else None,
        )
    db.commit()
    return len(outcomes)
