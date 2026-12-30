# -*- coding: utf-8 -*-
"""组合加权持有成本（#1942 余项）：年化费率（bp）与一年费用拖累金额。

#1942 只做了**单只基金**的年度持有成本（`fund_diagnosis` → `fee_ledger.annual_cost`），
#1943 的组合体检停在「同源集中 / 权重集中度 / 穿透股票仓位」三项事实，组合层的
#「这一篮子一年大概被费率吃掉多少钱」一直缺出口。本模块补这一块：零新数据源。

## 口径（改之前先读）

- **权重** = 该基金持仓市值 / 范围内基金持仓总市值 × 100（与同源集中同分母，
  成员合并复用 ``holding_overlap.merge_fund_positions``）；
- **单只年化费率** = 管理费 + 托管费 + 销售服务费，**三项齐全才算可算**——
  与 ``fund_fee_ledger._annual_cost_block`` 同一判据，否则同一只基金在详情页
  「基金体检」与组合页会给出两个数；缺任一项的基金不进加权，落进 ``missing``；
- **分母固定为全部持仓市值、不归一化**（与 ``equity_exposure`` 同纪律）：
  缺费率的那些基金照实拉低 ``coverage_pct``，不把覆盖面伪装成 100%；
- **金额 = 持仓市值 × 年化费率**（分）：回答「一年大约付多少」，不是精确账单
  （申赎费、持有不足一年的赎回档不在内），不含任何买卖含义。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from loguru import logger
from sqlalchemy.orm import Session

from app.core.coerce import to_float_or_none
from app.core.time_utils import today_shanghai
from app.services.holding.holding_overlap import merge_fund_positions
from app.services.position.position_aggregation import get_fund_aggregation

DISCLAIMER = '客观参考，非投资建议'
SOURCE_COST = 'positions / fee_ratios'

#: 运作费用三类（与 ``fund_fee_sync._OPERATING_FEE_TYPES`` 同枚举）。
OPERATING_FEE_TYPES: Tuple[str, ...] = ('management', 'custody', 'sales_service')

#: 缺数基金 / 高成本基金的展示条数上限（长尾不上屏）。
TOP_N = 5


def _block(
    *,
    available: bool,
    reason: Optional[str],
    as_of: Optional[str],
    age_note: Optional[str],
    **payload: Any,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        'available': available,
        'reason': reason,
        'source': SOURCE_COST,
        'as_of': as_of,
        'age_note': age_note,
    }
    out.update(payload)
    return out


def load_operating_rates(db: Session, codes: Sequence[str]) -> Dict[str, Dict[str, float]]:
    """批量读管理 / 托管 / 销售服务费 → ``{fund_code: {fee_type: 年化小数}}``。

    与 ``fund_fee_ledger._annual_fee_rates`` 同一口径（同一张 ``fee_ratios``、
    同三类、缺项不入 dict），差别只是**一次查多只**（组合层 N 只基金不逐个打查）。
    """
    from app.domains.funds.models import FeeRatio

    if not codes:
        return {}
    rows = (
        db.query(FeeRatio.fund_code, FeeRatio.fee_type, FeeRatio.rate)
        .filter(FeeRatio.fund_code.in_(list(codes)), FeeRatio.fee_type.in_(list(OPERATING_FEE_TYPES)))
        .all()
    )
    out: Dict[str, Dict[str, float]] = {}
    for code, fee_type, rate in rows:
        value = to_float_or_none(rate)
        if value is None:
            continue
        out.setdefault(code, {}).setdefault(fee_type, value)
    return out


def total_annual_rate(rates: Optional[Mapping[str, float]]) -> Optional[float]:
    """三项齐全的年化费率（小数）；缺任一项返回 ``None``（不补 0）。

    判据与 ``fund_fee_ledger._annual_cost_block`` 逐条一致——两处必须同结论，
    否则「基金体检」的年度成本与组合页的加权费率会互相打架。
    """
    if not rates:
        return None
    parts = [rates.get(fee_type) for fee_type in OPERATING_FEE_TYPES]
    if any(part is None for part in parts):
        return None
    return round(sum(parts), 6)


def weighted_annual_cost(rows: Mapping[str, Mapping[str, Any]], total_cents: int) -> Dict[str, Any]:
    """按持仓市值加权的年化费率与年度费用金额（纯函数）。

    ``rows`` 每项 ``{fund_code: {fund_name, market_value_cents, annual_rate, missing_fields}}``；
    ``annual_rate`` 为年化小数（None = 该基金费率不全）。
    """
    if total_cents <= 0 or not rows:
        return {'available': False, 'reason': '暂无可用持仓市值（总额不可算，不补 0）'}

    weighted = 0.0
    covered_cents = 0
    cost_cents = 0
    missing: List[Dict[str, Any]] = []
    funds: List[Dict[str, Any]] = []
    for code, row in rows.items():
        mv = int(row.get('market_value_cents') or 0)
        if mv <= 0:
            continue
        weight_pct = round(mv / total_cents * 100, 2)
        rate = row.get('annual_rate')
        if rate is None:
            missing.append(
                {
                    'fund_code': code,
                    'fund_name': row.get('fund_name'),
                    'weight_pct': weight_pct,
                    'missing_fields': list(row.get('missing_fields') or []),
                }
            )
            continue
        covered_cents += mv
        weighted += mv / total_cents * float(rate)
        fund_cost = round(mv * float(rate))
        cost_cents += fund_cost
        funds.append(
            {
                'fund_code': code,
                'fund_name': row.get('fund_name'),
                'weight_pct': weight_pct,
                'annual_rate_pct': round(float(rate) * 100, 4),
                'annual_cost_cents': fund_cost,
            }
        )

    if covered_cents <= 0:
        return {
            'available': False,
            'reason': '持仓基金的运作费率（管理费/托管费/销售服务费）均未入库，算不出组合年化费率',
            'coverage_pct': 0.0,
            'missing': missing[:TOP_N],
            'missing_count': len(missing),
        }

    funds.sort(key=lambda f: (-f['annual_cost_cents'], f['fund_code']))
    return {
        'available': True,
        'reason': None,
        'weighted_annual_rate': round(weighted, 6),
        'weighted_annual_rate_pct': round(weighted * 100, 4),
        'weighted_annual_rate_bp': round(weighted * 10000, 1),
        'annual_cost_cents': cost_cents,
        'covered_market_value_cents': covered_cents,
        'coverage_pct': round(covered_cents / total_cents * 100, 2),
        'fund_count': len(funds) + len(missing),
        'covered_fund_count': len(funds),
        'missing': missing[:TOP_N],
        'missing_count': len(missing),
        'top_funds': funds[:TOP_N],
    }


def _cost_payload(result: Dict[str, Any], *, as_of: str) -> Dict[str, Any]:
    return _block(
        available=result.get('available') is True,
        reason=result.get('reason'),
        as_of=as_of,
        age_note='加权年化费率 = Σ 持仓权重 × 该基金（管理费+托管费+销售服务费）；分母为全部基金持仓市值，缺口不归一化',
        weighted_annual_rate_pct=result.get('weighted_annual_rate_pct'),
        weighted_annual_rate_bp=result.get('weighted_annual_rate_bp'),
        annual_cost_cents=result.get('annual_cost_cents'),
        coverage_pct=result.get('coverage_pct'),
        covered_market_value_cents=result.get('covered_market_value_cents'),
        fund_count=result.get('fund_count'),
        covered_fund_count=result.get('covered_fund_count'),
        missing=result.get('missing') or [],
        missing_count=result.get('missing_count') or 0,
        top_funds=result.get('top_funds') or [],
    )


def _fund_rows(funds: Sequence[Any], rates: Mapping[str, Mapping[str, float]]) -> Dict[str, Dict[str, Any]]:
    rows: Dict[str, Dict[str, Any]] = {}
    for fund in funds:
        fund_rates = rates.get(fund.fund_code) or {}
        rows[fund.fund_code] = {
            'fund_name': fund.name,
            'market_value_cents': fund.market_value_cents,
            'annual_rate': total_annual_rate(fund_rates),
            'missing_fields': [t for t in OPERATING_FEE_TYPES if fund_rates.get(t) is None],
        }
    return rows


def build_portfolio_cost(
    db: Session,
    family_id: int = 1,
    *,
    ledger_id: Optional[int] = None,
    portfolio_id: Optional[int] = None,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """组合加权持有成本（家庭 / 账户 / 组合三级作用域，与同源集中同分母）。"""
    as_of = (today or today_shanghai()).isoformat()
    result: Dict[str, Any] = {
        'as_of': as_of,
        'disclaimer': DISCLAIMER,
        'degraded': False,
        'total_market_value_cents': 0,
        'fund_count': 0,
        'caveats': [
            '权重按当前基金持仓市值占比计算，只覆盖场外基金持仓（ETF / 股票不在本块）',
            '费率来自最近一次同步的公开费率页快照；管理费/托管费/销售服务费缺任一项的基金不进加权',
            '年度费用金额 = 持仓市值 × 年化费率，不含申赎费与持有不足一年的赎回档',
        ],
    }
    try:
        payload = get_fund_aggregation(db, family_id, page_size=0, ledger_id=ledger_id, portfolio_id=portfolio_id)
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - 展示接口失败不应整体 500
        logger.warning(f'组合持有成本：持仓聚合失败（降级为空）: {exc}')
        result['degraded'] = True
        result.update(
            _cost_payload({'available': False, 'reason': '持仓聚合失败，暂时取不到组合持有成本'}, as_of=as_of)
        )
        return result

    funds = merge_fund_positions(payload.get('groups') or [])
    total_cents = sum(fund.market_value_cents for fund in funds)
    result['fund_count'] = len(funds)
    result['total_market_value_cents'] = total_cents
    if not funds or total_cents <= 0:
        result.update(_cost_payload({'available': False, 'reason': '暂无可分析的基金持仓'}, as_of=as_of))
        return result

    resolved = [fund for fund in funds if not fund.fund_code.startswith('__unresolved__')]
    rates = load_operating_rates(db, [fund.fund_code for fund in resolved])
    rows = _fund_rows(resolved, rates)
    result.update(_cost_payload(weighted_annual_cost(rows, total_cents), as_of=as_of))
    return result


__all__ = [
    'DISCLAIMER',
    'OPERATING_FEE_TYPES',
    'SOURCE_COST',
    'build_portfolio_cost',
    'load_operating_rates',
    'total_annual_rate',
    'weighted_annual_cost',
]
