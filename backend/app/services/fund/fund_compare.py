# -*- coding: utf-8 -*-
"""基金 1:1 对比数据组装（配置重复抽屉一期，#3702）。

只回答「这两只基金各自的客观指标是什么」，**不做**「卖 A 留 B」的强结论。
三块数据各有独立的诚实降级：

- 风险指标：只读 ``FundRiskMetrics`` 快照，且必须 ``caliber_version`` 匹配、
  ``basis='acc_nav'``；口径不符 / 没跑过快照 → ``None``（前端显「—」），
  绝不拿旧口径数字硬比，也不现算（对比是「有则展示」的加分项）。
- 同类分位：走 ``peer_percentiles_for``（同类样本 < 5 时该指标缺席）；分位已按
  「越大越好」归一，跨类型只比分位、不比绝对值。
- XIRR：加分项。只有 ``xirr_reason is None && cashflow_count > 0`` 才出值，
  否则 ``xirr=None``，绝不把「算不出」渲染成 0.00%。

## 指标方向（重设计 #3702）

每个指标下发 ``higher_is_better``，让前端能按**指标含义**判优劣，而不是粗暴比
绝对值（波动/溃疡指数是「越小越好」，回撤存的是负数、「−8 优于 −25」）。
方向**不在这里重抄**：直接读 ``fund_risk_ranking.SORTABLE_METRICS``——那是排行榜
排序用的权威表，两处必须是同一份，否则「榜单说好、对比说差」用户无从判断。
跨类比分位时该方向不参与（分位已统一为越大越好），前端按 ``comparison_basis`` 分流。

作用域（family / ledger / portfolio）由视图层校验后传入；服务层沿用既有
「吞异常降级」纪律，不让某一维度缺数打断整块对比。
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.asset_types import EXCLUDED_ASSET_TYPES
from app.domains.transactions.models import Transaction
from app.services.common.scope import filter_positions_by_scope, member_ledger_ids, resolve_scope_label
from app.services.common.symbol_scope import (
    build_transaction_symbol_conditions,
    query_positions_by_symbol,
)
from app.services.performance.calculators import (
    _batch_get_position_values,
    _calculate_xirr_for_cashflows,
    _is_money_fund_for_pricing,
)
from app.services.performance.xirr_engine import generate_cashflows

#: 对比表展示的快照指标（顺序即前端列顺序）。
COMPARE_METRICS = (
    'annual_return',
    'ret_1m',
    'ret_3m',
    'ret_1y',
    'annual_volatility',
    'max_drawdown',
    'current_drawdown',
    'sharpe',
    'sortino',
    'calmar',
    'ulcer_index',
    'upi',
    'return_drawdown_ratio',
    'win_rate',
)

#: 无现金流时的原因码（与 xirr_outcome 的原因码同族，语义为「无可算流水」）。
REASON_NO_CASHFLOW = 'no_cashflow'

#: 备注只留「不写就会误读」的两条（重设计）：①「—」不是 0；②跨类只比分位。
#: 删掉的：acc_nav 技术口径（非决策所需）、样本≥5（并入②）、份额说明（与本对比无关）。
CAVEATS = (
    '「—」表示口径不一致、样本不足或算不出，不是 0',
    '跨基金类型只比同类分位（已归一为越大越好）；同类基金才直比绝对值',
)

#: XIRR 单列一行：它是「你的持有收益」，取决于买入时点，不是基金本身好坏。
#: 与 CAVEATS 分开下发，前端把它放在紧邻表格的一行小注，不混进脚注列表。
XIRR_NOTE = '持有年化 XIRR 取决于你的买入时点，不代表基金本身好坏。'


def _number(value: Any) -> Optional[float]:
    """Decimal / None → JSON 友好的 float / None；不把缺失伪装成 0。"""
    return None if value is None else float(value)


def _risk_snapshot(db: Session, code: str) -> Optional[Dict[str, Any]]:
    """口径一致的最新风险快照；没有就 ``None``（不是全 0 的空壳）。"""
    from app.domains.funds.models import FundRiskMetrics
    from app.services.sync.jobs.fund_risk_metrics_job import CALIBER_VERSION

    snap = (
        db.query(FundRiskMetrics)
        .filter(
            FundRiskMetrics.fund_code == code,
            FundRiskMetrics.caliber_version == CALIBER_VERSION,
            FundRiskMetrics.basis == 'acc_nav',
        )
        .order_by(FundRiskMetrics.as_of.desc())
        .first()
    )
    if snap is None:
        return None
    return {
        'as_of': snap.as_of.isoformat(),
        'fund_type_id': snap.fund_type_id,
        'window_label': snap.window_label,
        'sample_points': snap.sample_points,
        'basis': snap.basis,
        'metrics': {m: _number(getattr(snap, m, None)) for m in COMPARE_METRICS},
    }


def _scoped_xirr(
    db: Session,
    symbol: str,
    family_id: int,
    *,
    ledger_id: Optional[int] = None,
    portfolio_id: Optional[int] = None,
) -> Dict[str, Any]:
    """产品级 XIRR，按 ledger / portfolio 同时收敛现金流与市值。

    ``calculate_symbol_xirr`` 没有 scope 入参，这里复用它的匹配条件、现金流
    生成与求解器，只在持仓与流水两侧补作用域过滤，口径逐行对齐。
    """
    positions = query_positions_by_symbol(db, symbol, family_id=family_id)
    positions = filter_positions_by_scope(db, family_id, positions, ledger_id=ledger_id, portfolio_id=portfolio_id)
    txn_q = db.query(Transaction).filter(
        Transaction.family_id == family_id,
        or_(*build_transaction_symbol_conditions(symbol)),
        Transaction.asset_type.is_(None) | Transaction.asset_type.not_in(EXCLUDED_ASSET_TYPES),
    )
    if ledger_id is not None:
        txn_q = txn_q.filter(Transaction.ledger_id == ledger_id)
    elif portfolio_id is not None:
        txn_q = txn_q.filter(Transaction.ledger_id.in_(member_ledger_ids(db, family_id, portfolio_id)))
    transactions = txn_q.all()

    open_positions = [
        p
        for p in positions
        if (p.quantity or 0) > 0 and p.asset_type not in EXCLUDED_ASSET_TYPES and not _is_money_fund_for_pricing(p)
    ]
    total_value = sum(_batch_get_position_values(db, open_positions).values())

    if not transactions and total_value <= 1e-8:
        return {'xirr': None, 'xirr_reason': REASON_NO_CASHFLOW, 'cashflow_count': 0}

    cashflows = generate_cashflows(transactions, total_value)
    result = _calculate_xirr_for_cashflows(cashflows, total_value, method='xirr')
    count = int(result.get('cashflow_count') or 0)
    if result.get('xirr') is None or count <= 0:
        return {
            'xirr': None,
            'xirr_reason': result.get('xirr_reason') or REASON_NO_CASHFLOW,
            'cashflow_count': count,
        }
    return {
        'xirr': result['xirr'],
        'xirr_reason': None,
        'cashflow_count': count,
        'net_invested': result.get('net_invested'),
        'current_value': result.get('current_value'),
        'total_return': result.get('total_return'),
    }


def _metrics_pending(db: Session, codes: Iterable[str]) -> List[str]:
    """快照缺失的基金触发一次后台回填，返回**已派发**的代码（前端据此局部轮询）。

    「缺则现算 + 落快照」是 #4303 的设计转向：主请求只读判定、后台补数；任何异常
    都不影响对比主流程（照 XIRR / 分位的吞异常降级纪律）。
    """
    try:
        from app.services.fund.fund_metrics_on_demand import ensure_fund_metrics_for

        return ensure_fund_metrics_for(db, codes)
    except Exception:  # noqa: BLE001 - 按需回填是加分项，不让对比页 500
        return []


def compare_funds(
    db: Session,
    family_id: int,
    code_a: str,
    code_b: str,
    *,
    ledger_id: Optional[int] = None,
    portfolio_id: Optional[int] = None,
) -> Dict[str, Any]:
    """组装两只基金的可比数据；任一块缺数各自降级，不拖垮整体。"""
    codes = [code_a, code_b]
    snapshots = [_risk_snapshot(db, code) for code in codes]
    # 方向表是静态字典，import 必须在 try 外：分位计算失败时不能让方向一起退化成
    # 全 True（那样波动率「越小越好」会被标反，等于给错误结论背书）。
    from app.services.fund.fund_risk_ranking import SORTABLE_METRICS

    try:
        from app.services.fund.fund_risk_ranking import peer_percentiles_for

        pcts = peer_percentiles_for(db, codes)
    except Exception:  # noqa: BLE001 — 分位是加分项，失败不该让整块对比 500
        pcts = {}
    # 方向读权威表；COMPARE_METRICS 里若有该表未收录的指标，默认按「越大越好」
    # 只在下发时取一次，前端据此判优劣，不在对比模块重抄方向（重设计 #3702）。
    metric_directions = {m: SORTABLE_METRICS.get(m, True) for m in COMPARE_METRICS}

    type_a = snapshots[0]['fund_type_id'] if snapshots[0] else None
    type_b = snapshots[1]['fund_type_id'] if snapshots[1] else None
    same_type = type_a is not None and type_a == type_b

    funds = []
    for code, snap in zip(codes, snapshots):
        funds.append(
            {
                'fund_code': code,
                'risk': snap,
                'peer_percentiles': pcts.get(code) or {},
                'xirr': _scoped_xirr(db, code, family_id, ledger_id=ledger_id, portfolio_id=portfolio_id),
            }
        )

    return {
        'scope': resolve_scope_label(ledger_id, portfolio_id),
        'fund_type_ids': [type_a, type_b],
        'same_type': same_type,
        'comparison_basis': 'absolute' if same_type else 'percentile',
        #: 每个指标「数值越大是否越好」——前端按它判优劣，不自己抄方向表。
        'metric_directions': metric_directions,
        'funds': funds,
        #: 本次派发了后台回填的基金代码：非空 = 部分指标「准备中」，前端据此局部轮询；
        #: 空 = 没有在补的（要么都有快照，要么确实没有）。
        'metrics_pending': _metrics_pending(db, codes),
        'caveats': list(CAVEATS),
        'xirr_note': XIRR_NOTE,
    }


__all__ = ['compare_funds']
