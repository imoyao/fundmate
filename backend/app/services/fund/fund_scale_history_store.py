# -*- coding: utf-8 -*-
"""`fund_scale_history` 的**唯一写入口**（季频规模史的 upsert 口径）。

## 为什么单独成模块

同一张表现在有**两条采集路径**（都来自 F10 `gmbd` 那一个源）：

- `scripts/backfill_fund_scale_history.py`（人工 / 批量回填）；
- `services/fund/fund_scale_on_demand.py`（用户打开基金详情时的按需回补，源 CNB #1941）。

若两条路各写一份 upsert，「同一列该不该覆盖」的口径迟早分叉（历史教训：
`fund_nav_persist` 单独成模块就是同一类问题的产物）。写入口径只留这一份，
两条路径都调它。

## 口径（改动前请读完）

1. **幂等键 = `(fund_code, report_date)`**（`uq_fund_scale_history_code_date`）：
   同一报告期反复抓取只落一行；
2. **列用覆盖式写**：上游会对已披露的报告期补正（实测 `nav_change_rate` 后加列），
   所以已有行**照写**而不是跳过——`INSERT OR IGNORE` 会让补正永远进不来；
3. **`None` 不覆盖已有非空值**：上游某次返回缺列（解析退化 / 部分行为空）时，
   拿 `None` 抹掉库里已有的数，等于把已有数据弄坏。只在给到值时写；
4. **`source` 只在新建时写**：它是「这行最初由哪个通道落库」的审计信息，
   后面被另一条路径重写不该改写成别人的名字。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Iterable, List, Sequence, Tuple

from sqlalchemy.orm import Session

from app.domains.funds.models import FundScaleHistory

#: 真实数据列（`None` 不覆盖已有非空值的那批）；`fund_code` / `report_date` 是幂等键。
_VALUE_COLUMNS = (
    'subscribe_shares',
    'redeem_shares',
    'total_shares',
    'net_assets',
    'nav_change_rate',
)
#: 新建行的默认来源标识（与 `scripts/backfill_fund_scale_history.py` 既有值一致）。
DEFAULT_SOURCE = 'em_f10_gmbd'
#: `in_` 分批（SQLite 变量上限防御，与 `sync/jobs/base.py` 的 IN_CHUNK_SIZE 同源）。
_IN_CHUNK_SIZE = 900


def _chunks(values: Sequence[str], size: int = _IN_CHUNK_SIZE) -> Iterable[Sequence[str]]:
    for i in range(0, len(values), size):
        yield values[i : i + size]


def _parse_date(value: Any) -> Any:
    """`'2026-09-30'` → `date`；已是 `date` 原样返回；认不出返回 None。"""
    if isinstance(value, date):
        return value
    text = str(value or '').strip()[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _load_existing(db: Session, fund_code: str, dates: List[date]) -> Dict[date, FundScaleHistory]:
    """取该基金这些报告期已有的行（按日期索引）。"""
    out: Dict[date, FundScaleHistory] = {}
    for part in _chunks(dates):
        rows = (
            db.query(FundScaleHistory)
            .filter(
                FundScaleHistory.fund_code == fund_code,
                FundScaleHistory.report_date.in_(part),
            )
            .all()
        )
        for row in rows:
            out[row.report_date] = row
    return out


def save_scale_history(
    db: Session,
    fund_code: str,
    rows: Sequence[Dict[str, Any]],
    *,
    source: str = DEFAULT_SOURCE,
    commit: bool = True,
) -> Tuple[int, int]:
    """把一只基金的规模史行 upsert 进 `fund_scale_history`。

    Args:
        db: market 域会话。
        fund_code: 6 位基金代码（裸码）。
        rows: F10 `gmbd` 解析结果（键为 `report_date` / `subscribe_shares` /
            `redeem_shares` / `total_shares` / `net_assets` / `nav_change_rate`）。
        source: 新建行时写入的 `source` 列。
        commit: 是否在此 commit（批量脚本想整批提交时传 False）。

    Returns:
        `(inserted, updated)` 两个计数——「写了多少」必须可观测，
        否则「跑了但一行没落」与「跑了并落库」在日志里长得一样。
    """
    parsed: Dict[date, Dict[str, Any]] = {}
    for row in rows or []:
        report_date = _parse_date(row.get('report_date'))
        if report_date is None:
            continue  # 认不出日期（脚注行 / 源改版）不猜
        parsed[report_date] = row

    if not parsed:
        return (0, 0)

    existing = _load_existing(db, fund_code, sorted(parsed))
    inserted = updated = 0
    for report_date in sorted(parsed):
        row = parsed[report_date]
        current = existing.get(report_date)
        if current is None:
            # 新建后**保留对象引用**，不要 add 完再查一遍：待 flush 的对象查不回来
            # （脚本初版踩过这个坑），会拿到 None 并在下一行炸掉。
            current = FundScaleHistory(fund_code=fund_code, report_date=report_date, source=source)
            db.add(current)
            inserted += 1
        else:
            updated += 1
        for column in _VALUE_COLUMNS:
            value = row.get(column)
            if value is None and getattr(current, column, None) is not None:
                continue  # `None` 不覆盖已有非空值（见模块 docstring 第 3 条）
            setattr(current, column, value)

    if commit:
        db.commit()
    else:
        db.flush()
    return (inserted, updated)


__all__ = ['DEFAULT_SOURCE', 'save_scale_history']
