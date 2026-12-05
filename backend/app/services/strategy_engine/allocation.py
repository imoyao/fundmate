# -*- coding: utf-8 -*-
"""目标配比与偏离（#2237）：读写目标配比，算「当前占比 vs 目标占比」并判定越线。

职责边界（2026-11-30）
--------------------
本模块只做「目标本身」：读写某一作用域的目标、编排偏离计算。相邻两块已各自独立，
都是被 `guard_service_size` 的行数闸门逼出来的拆分，但职责切分本身也成立：

- `allocation_weights.py`：从持仓算「市值 → 占比」的纯计算层；
- `allocation_reminders.py`：提醒的措辞、去重 key 与落库（「说」而非「算」）。

口径契约
--------
1. **两档互不继承**：`portfolio_id=None` 读家庭默认档，传组合 id 读该组合自己的目标。
   组合档**不继承**家庭档，`compute_deviation` 也不做合并——一套目标若被隐式继承，
   用户在组合里看到的偏离就分不清是「按自己的线」还是「按家庭的线」。
2. **市值口径不在这里**：一律走 `allocation_weights` → `position_valuation`，
   禁止在主流程重写（否则 `market_value_override` / balance 模式的持仓会被算错）。

合规
----
本模块只产出**事实陈述**：「当前占比 46.20%，目标 40.00%，偏离 +6.20 个百分点」。
禁止产出「建议减仓 / 建议加仓」——是否行动、怎么行动由用户决定，这也是本功能
与「给建议」的根本区别（见需求文档 §合规）。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Optional, Sequence

from sqlalchemy.orm import Session

from app.domains.strategy.models import FAMILY_DEFAULT_PORTFOLIO_ID, TargetAllocation
from app.services.strategy_engine.allocation_weights import (
    build_items,
    position_weights,
)

# 偏离阈值（百分点）：超出即视为「越过了你自己定的线」。
# 5 个百分点是再平衡实践里最常见的容忍带，保守到不至于天天提醒。
DEFAULT_THRESHOLD_PCT = 5.0


def _to_float(value: Any) -> Optional[float]:
    """Numeric/Decimal → float；None 直传（「未设置」是合法状态，不退化成 0）。"""
    if value is None:
        return None
    return float(value)


def _scope_id(portfolio_id: Optional[int]) -> int:
    """对外 `None` = 家庭级；落库统一成哨兵 0（见 `FAMILY_DEFAULT_PORTFOLIO_ID`）。"""
    return FAMILY_DEFAULT_PORTFOLIO_ID if portfolio_id is None else int(portfolio_id)


def read_targets(db: Session, family_id: int, portfolio_id: Optional[int] = None) -> dict[str, float]:
    """读取某一作用域的目标配比：{symbol: 目标占比（百分点）}。

    `portfolio_id=None` 读的是家庭默认档；传组合 id 读该组合自己的目标。
    两档互不可见——组合档不会「继承」家庭档，`compute_deviation` 也不做合并：
    一套目标若被隐式继承，用户在组合里看到的偏离就分不清是「按自己的线」还是
    「按家庭的线」。
    """
    rows = (
        db.query(TargetAllocation)
        .filter(
            TargetAllocation.family_id == family_id,
            TargetAllocation.portfolio_id == _scope_id(portfolio_id),
        )
        .all()
    )
    return {r.symbol: _to_float(r.target_weight) for r in rows if _to_float(r.target_weight) is not None}


def save_targets(
    db: Session,
    family_id: int,
    items: Sequence[dict[str, Any]],
    portfolio_id: Optional[int] = None,
) -> int:
    """批量保存（按 symbol upsert），返回落库条数。

    为什么是「整体覆盖」而不是逐条 PATCH：目标配比是一组相互制衡的约定，逐条改容易
    出现「改完一只、整体早已失衡却看不见」；整体提交让用户在保存前看到总和与偏离预览。
    覆盖范围**只限本次作用域**：在组合 A 里保存不会动到家庭档，也不会动到组合 B。
    """
    scope_id = _scope_id(portfolio_id)
    existing = {
        r.symbol: r
        for r in db.query(TargetAllocation)
        .filter(
            TargetAllocation.family_id == family_id,
            TargetAllocation.portfolio_id == scope_id,
        )
        .all()
    }
    touched: set[str] = set()
    for item in items:
        symbol = str(item.get('symbol') or '').strip()
        if not symbol:
            continue
        weight = Decimal(str(item['target_weight']))
        row = existing.get(symbol)
        if row is None:
            db.add(
                TargetAllocation(
                    family_id=family_id,
                    portfolio_id=scope_id,
                    symbol=symbol,
                    target_weight=weight,
                    notes=(item.get('notes') or None),
                )
            )
        else:
            row.target_weight = weight
            row.notes = item.get('notes') or None
        touched.add(symbol)
    # 未出现在本次提交里的旧目标视为被移除（整体覆盖语义）
    for symbol, row in existing.items():
        if symbol not in touched:
            db.delete(row)
    db.flush()
    return len(touched)


def clear_targets(db: Session, family_id: int, portfolio_id: Optional[int] = None) -> int:
    """清空某一作用域的目标配比，返回清除条数（只清该作用域）。"""
    scope_id = _scope_id(portfolio_id)
    query = db.query(TargetAllocation).filter(
        TargetAllocation.family_id == family_id,
        TargetAllocation.portfolio_id == scope_id,
    )
    count = query.count()
    query.delete(synchronize_session=False)
    db.flush()
    return int(count)


def compute_deviation(
    db: Session,
    family_id: int,
    *,
    threshold_pct: float = DEFAULT_THRESHOLD_PCT,
    portfolio_id: Optional[int] = None,
) -> dict[str, Any]:
    """当前占比 vs 目标占比。

    返回：
        {
          total_value_cents, threshold_pct, configured_count,
          items: [{symbol, name, market_value_cents, weight_pct,
                   target_pct, deviation_pct, breached}],
          breached_count
        }

    `portfolio_id` 同时决定**两件事**：分母取哪个作用域的持仓、读哪一档目标。
    两者必须同源——拿组合的持仓去比家庭的目标，算出来的偏离没有任何含义。
    """
    total, aggregated = position_weights(db, family_id, portfolio_id)
    targets = read_targets(db, family_id, portfolio_id)
    items = build_items(aggregated, total, targets, threshold_pct)

    breached = [i for i in items if i['breached']]
    return {
        'total_value_cents': total,
        'threshold_pct': threshold_pct,
        'configured_count': len([i for i in items if i['target_pct'] is not None]),
        'target_sum_pct': round(sum(t for t in targets.values()), 2),
        'items': items,
        'breached_count': len(breached),
    }
