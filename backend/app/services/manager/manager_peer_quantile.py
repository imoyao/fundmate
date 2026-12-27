# -*- coding: utf-8 -*-
"""经理事实层 P0 维度⑤：同类参照系分位（#4165）。

## 回答什么问题

「这位经理的代表作在同类里处于什么位置」——收益、回撤、波动、规模四个分位，
并明确同类定义与样本量，避免「只跟指数比」或「跟全市场比」的口径漂移。

## 同类定义（可核验、可复现）

- **分类**：`funds.fund_type_id`（混合型 / 股票型 / 指数型 / 债券型 / 货币型）；
- **指标池**：`fund_risk_metrics` 中**同 fund_type_id 且 basis='acc_nav'** 的全部基金
  （`distorted` 口径不回撤可比性差，排除；口径与 `basis` 一并下发）；
- **规模池**：同 fund_type_id 基金各自**最新一期** `fund_scale_history` 期末净资产；
- **分位定义**：升序位置分位（0 = 池内最小，100 = 池内最大），与 `manager_scale.scale_percentile`
  同口径。回撤本身是负数，分位越大表示回撤越接近 0（越浅）——故只给数值与分位，不做好坏染色；
- **样本不足**：池子 < `MIN_POOL_SIZE`（20）时不给分位（个位数样本的分位是噪音），
  `percentile=null` + `reason`，并照实给 `pool_size`。
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

#: 同类池样本下限（与 manager_scale.MIN_POOL_SIZE 同值同理由）
MIN_POOL_SIZE = 20
#: 风险指标池只取「累计净值」口径，排除 distorted
PEER_BASIS = 'acc_nav'

#: (指标 key, 中文名, 在 pool_rows 元组里的下标) —— 下标与下方查询列顺序绑定
_RISK_METRICS: Tuple[Tuple[str, str, int], ...] = (
    ('annual_return', '年化收益', 1),
    ('max_drawdown', '最大回撤', 2),
    ('annual_volatility', '年化波动率', 3),
)


def _percentile(values: Sequence[Optional[float]], self_value: Optional[float]) -> Dict[str, Any]:
    clean = sorted(float(v) for v in values if v is not None)
    if self_value is None:
        return {'available': False, 'percentile': None, 'pool_size': len(clean), 'reason': '自身指标缺失'}
    if len(clean) < MIN_POOL_SIZE:
        return {
            'available': False,
            'percentile': None,
            'pool_size': len(clean),
            'reason': f'同类池样本不足（{len(clean)} 只 < {MIN_POOL_SIZE}），分位不可用',
        }
    below = sum(1 for v in clean if v < self_value)
    return {
        'available': True,
        'percentile': round(below / len(clean) * 100.0, 2),
        'pool_size': len(clean),
        'reason': None,
    }


def _size_pool(db: Session, fund_type_id: int) -> Dict[str, float]:
    """同分类各基金最新一期期末净资产（亿元）。"""
    from app.domains.funds.models import Fund, FundScaleHistory  # noqa: PLC0415

    codes = [c for (c,) in db.query(Fund.fund_code).filter(Fund.fund_type_id == fund_type_id).all()]
    if not codes:
        return {}
    rows = (
        db.query(FundScaleHistory.fund_code, FundScaleHistory.report_date, FundScaleHistory.net_assets)
        .filter(FundScaleHistory.fund_code.in_(codes), FundScaleHistory.net_assets.isnot(None))
        .order_by(FundScaleHistory.report_date.asc())
        .all()
    )
    latest: Dict[str, Tuple[Any, float]] = {}
    for code, report_date, assets in rows:
        prev = latest.get(code)
        if prev is None or report_date >= prev[0]:
            latest[code] = (report_date, float(assets))
    return {code: value for code, (_d, value) in latest.items()}


def build_peer_quantiles(db: Session, fund_code: Optional[str]) -> Dict[str, Any]:
    """组装 `peer_quantiles` 块（维度⑤）。"""
    from app.domains.funds.models import Fund, FundRiskMetrics, FundType  # noqa: PLC0415

    base: Dict[str, Any] = {
        'fund_code': fund_code,
        'coverage': 'unavailable',
        'available': False,
        'peer_definition': None,
        'metrics': None,
        'reason': None,
        'basis': (
            '同类 = 同 funds.fund_type_id；收益/回撤/波动取 fund_risk_metrics(basis=acc_nav) 同类型池；'
            '规模取同类型基金最新一期季报净资产；分位为升序位置（0=池内最小，100=池内最大）'
        ),
    }
    if not fund_code:
        return {**base, 'reason': '无可分析的在管基金'}

    row = db.query(Fund.fund_type_id).filter(Fund.fund_code == fund_code).first()
    fund_type_id = row[0] if row else None
    if fund_type_id is None:
        return {**base, 'reason': '该基金未分类（fund_type_id 为空），无法建立同类池'}
    type_row = db.query(FundType.name).filter(FundType.id == fund_type_id).first()
    type_name = type_row[0] if type_row else None

    pool_rows = (
        db.query(
            FundRiskMetrics.fund_code,
            FundRiskMetrics.annual_return,
            FundRiskMetrics.max_drawdown,
            FundRiskMetrics.annual_volatility,
            FundRiskMetrics.window_label,
        )
        .filter(FundRiskMetrics.fund_type_id == fund_type_id, FundRiskMetrics.basis == PEER_BASIS)
        .all()
    )
    by_code = {r[0]: r for r in pool_rows}
    subject = by_code.get(fund_code)
    if subject is None:
        return {
            **base,
            'peer_definition': {
                'fund_type_id': fund_type_id,
                'fund_type_name': type_name,
                'basis': PEER_BASIS,
                'pool_size': len(pool_rows),
            },
            'reason': '该基金无同类风险指标快照（fund_risk_metrics 无记录或口径非 acc_nav）',
        }

    metrics: Dict[str, Any] = {}
    sample_sizes: Dict[str, int] = {}
    for key, _label, idx in _RISK_METRICS:
        values = [r[idx] for r in pool_rows]
        self_value = subject[idx]
        stat = _percentile(values, None if self_value is None else float(self_value))
        stat['value'] = None if self_value is None else round(float(self_value), 2)
        metrics[key] = stat
        sample_sizes[key] = stat['pool_size']

    size_pool = _size_pool(db, fund_type_id)
    self_size = size_pool.get(fund_code)
    size_stat = _percentile(list(size_pool.values()), self_size)
    size_stat['value'] = None if self_size is None else round(self_size, 4)
    metrics['size'] = size_stat
    sample_sizes['size'] = size_stat['pool_size']

    all_available = all(m.get('available') for m in metrics.values())
    # 有快照但分位都不可用（样本不足）仍算 partial：整块并非无数据
    return {
        **base,
        'coverage': 'available' if all_available else 'partial',
        'available': True,
        'peer_definition': {
            'fund_type_id': fund_type_id,
            'fund_type_name': type_name,
            'window_label': subject[4],
            'basis': PEER_BASIS,
            'pool_rule': '同 fund_type_id + fund_risk_metrics.basis=acc_nav；规模=同类型最新一期季报净资产',
            'sample_size': sample_sizes,
        },
        'metrics': metrics,
        'reason': None,
    }


__all__ = ['MIN_POOL_SIZE', 'PEER_BASIS', 'build_peer_quantiles']
