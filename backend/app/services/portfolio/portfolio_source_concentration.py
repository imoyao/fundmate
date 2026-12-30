# -*- coding: utf-8 -*-
"""组合「同源集中」诊断（#1943 P0）：同一基金经理 / 同一管理人合计权重。

回答持仓数据看不出的盲区：几只基金重仓股不同，但由同一位经理或同一家公司管理，
投研框架与风控共用，实际分散度低于表面。

口径（沿用 fund-portfolio-checkup 阈值体系，不自造第二套）：
- 权重 = 该基金持仓市值 / 范围内基金持仓总市值 × 100；
- 同一基金经理合计：红 >40% / 黄 >25%；同一管理人合计：红 >60% / 黄 >40%；
- **仅在组内基金数 ≥2 时诊断**（单只基金的集中度是另一件事，不在这里重复计）；
- 共管基金计入每位在任经理，因此经理维度各组之和可能超过 100%（口径声明）；
- 缺市场元数据 / 缺经理关系的基金不计入对应分组，覆盖率如实披露，不假装 100%。

复用 ``holding_overlap.merge_fund_positions`` 的市值合并口径（同基金多账户先合并），
不另写一份持仓聚合；不做评分、不给买卖建议，固定带「客观参考，非投资建议」。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from loguru import logger
from sqlalchemy.orm import Session

from app.core.time_utils import today_shanghai
from app.services.analytics.equity_risk_band import assess as assess_risk_band
from app.services.analytics.rebalance_reference_rules import (
    CAUTION_WEIGHT_PCT,
    WATCH_WEIGHT_PCT,
    level_label,
    weight_level,
)
from app.services.holding.holding_overlap import merge_fund_positions
from app.services.portfolio.portfolio_risk_profile import resolve_risk_profile
from app.services.portfolio.portfolio_structure_checklist import build_structure_checklist
from app.services.position.position_aggregation import get_fund_aggregation

MANAGER_RED_PCT = 40.0
MANAGER_YELLOW_PCT = 25.0
COMPANY_RED_PCT = 60.0
COMPANY_YELLOW_PCT = 40.0
MIN_FUNDS_IN_GROUP = 2
MAX_GROUPS = 20

DISCLAIMER = '客观参考，非投资建议'
SOURCE = 'positions / funds / fund_managers / managers'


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
        'source': SOURCE,
        'as_of': as_of,
        'age_note': age_note,
    }
    out.update(payload)
    return out


def concentration_level(weight_pct: Optional[float], red_pct: float, yellow_pct: float) -> str:
    """阈值分级：严格大于红/黄线才算命中（与源文档 ``>`` 一致）。"""
    if weight_pct is None:
        return 'unknown'
    if weight_pct > red_pct:
        return 'red'
    if weight_pct > yellow_pct:
        return 'yellow'
    return 'ok'


def aggregate_concentration_groups(
    entries: Sequence[Tuple[str, str, Mapping[str, Any]]],
    *,
    red_pct: float,
    yellow_pct: float,
    label_key: str,
) -> List[Dict[str, Any]]:
    """按分组键汇总权重；只保留组内基金数 ≥2 的组（纯函数）。

    ``entries`` 每项 ``(group_id, group_name, fund)``，``fund`` 含 fund_code / name /
    market_value_cents / weight_pct。同一基金对同一经理只应出现一次（由上层去重）。
    """
    buckets: Dict[str, Dict[str, Any]] = {}
    for group_id, group_name, fund in entries:
        if not group_id or not fund:
            continue
        bucket = buckets.setdefault(
            group_id,
            {
                'group_id': group_id,
                'name': group_name or group_id,
                'exposure_pct': 0.0,
                'market_value_cents': 0,
                'funds': [],
            },
        )
        bucket['exposure_pct'] += float(fund.get('weight_pct') or 0.0)
        bucket['market_value_cents'] += int(fund.get('market_value_cents') or 0)
        bucket['funds'].append(
            {
                'fund_code': fund.get('fund_code'),
                'fund_name': fund.get('name'),
                'weight_pct': fund.get('weight_pct'),
            }
        )

    groups: List[Dict[str, Any]] = []
    for bucket in buckets.values():
        if len(bucket['funds']) < MIN_FUNDS_IN_GROUP:
            continue
        exposure = round(bucket['exposure_pct'], 2)
        funds = sorted(bucket['funds'], key=lambda f: (-(f.get('weight_pct') or 0.0), f.get('fund_code') or ''))
        groups.append(
            {
                'group_id': bucket['group_id'],
                'name': bucket['name'],
                'exposure_pct': exposure,
                'market_value_cents': bucket['market_value_cents'],
                'fund_count': len(funds),
                'funds': funds,
                'level': concentration_level(exposure, red_pct, yellow_pct),
                'label': label_key,
            }
        )
    groups.sort(key=lambda g: (-g['exposure_pct'], g['group_id']))
    return groups[:MAX_GROUPS]


def fund_weight_concentration(fund_rows: Mapping[str, Mapping[str, Any]], total_cents: int) -> Dict[str, Any]:
    """基金权重集中度（#1943 P1）：HHI / 有效基金数 / Top1·Top3 占比（纯函数）。

    ``HHI = Σ (w_i)²``，``w_i`` 取 0~1 的占比；``有效基金数 = 1/HHI``（等价基金数，
    即「看起来 N 只、实际相当于几只」）。**不含任何买卖含义**：Top1 档位复用
    ``rebalance_reference_rules`` 的单一标的阈值（20% 起留意 / 35% 起偏高），不另造一套。
    """
    if total_cents <= 0 or not fund_rows:
        return {'available': False, 'reason': '暂无可用持仓市值（总额不可算，不补 0）'}
    shares = sorted(
        (int(row.get('market_value_cents') or 0) / total_cents for row in fund_rows.values()),
        reverse=True,
    )
    shares = [s for s in shares if s > 0]
    if not shares:
        return {'available': False, 'reason': '暂无可用持仓市值（总额不可算，不补 0）'}
    hhi = round(sum(s * s for s in shares), 4)
    top1 = round(shares[0] * 100, 2)
    top3 = round(sum(shares[:3]) * 100, 2)
    level = weight_level(top1)
    return {
        'available': True,
        'reason': None,
        'hhi': hhi,
        'effective_fund_count': round(1 / hhi, 1) if hhi > 0 else None,
        'top1_pct': top1,
        'top3_pct': top3,
        'fund_count': len(shares),
        'level': level,
        'level_label': level_label(level),
        'thresholds': {'watch_pct': WATCH_WEIGHT_PCT, 'caution_pct': CAUTION_WEIGHT_PCT},
    }


def equity_exposure(
    fund_rows: Mapping[str, Mapping[str, Any]],
    total_cents: int,
    risk_profile: Optional[str] = None,
) -> Dict[str, Any]:
    """穿透股票仓位（#1943 P1）：组合加权 ``equity_position`` + 覆盖率（纯函数）。

    ``Σ w_i × equity_position_i`` 只对**有仓位数据**的基金求和，分母固定为全部持仓市值
    （不归一化到 100%）——缺口如实落进 ``coverage_pct``，不假装覆盖满。

    ``risk_profile``（D202）给了就顺带比目标区间，档位来自
    ``analytics.equity_risk_band.assess``（阈值只有那一个出处）；不给 ⇒ 档位 unknown
    （「未设偏好」不能冒充「合格」）。
    """
    if total_cents <= 0 or not fund_rows:
        return {'available': False, 'reason': '暂无可用持仓市值（总额不可算，不补 0）'}
    covered_cents = 0
    weighted = 0.0
    missing = []
    for code, row in fund_rows.items():
        mv = int(row.get('market_value_cents') or 0)
        eq = row.get('equity_position')
        if eq is None:
            missing.append(
                {
                    'fund_code': code,
                    'fund_name': row.get('name'),
                    'weight_pct': round(mv / total_cents * 100, 2),
                }
            )
            continue
        covered_cents += mv
        weighted += mv / total_cents * float(eq)
    coverage = round(covered_cents / total_cents * 100, 2)
    if covered_cents <= 0:
        return {
            'available': False,
            'reason': '持仓基金暂无股票仓位披露（equity_position 未同步）',
            'coverage_pct': 0.0,
            'equity_pct': None,
        }
    equity_pct = round(weighted, 2)
    return {
        'available': True,
        'reason': None,
        'equity_pct': equity_pct,
        'coverage_pct': coverage,
        'covered_cents': covered_cents,
        'missing': sorted(missing, key=lambda m: -(m['weight_pct'] or 0))[:10],
        'missing_count': len(missing),
        'risk_band': assess_risk_band(equity_pct, risk_profile),
    }


def _fund_weight_block(result: Dict[str, Any], *, as_of: str) -> Dict[str, Any]:
    return _block(
        available=result.get('available') is True,
        reason=result.get('reason'),
        as_of=as_of,
        age_note='按当前基金持仓市值占比现算；HHI 为份额平方和，有效基金数 = 1/HHI',
        hhi=result.get('hhi'),
        effective_fund_count=result.get('effective_fund_count'),
        top1_pct=result.get('top1_pct'),
        top3_pct=result.get('top3_pct'),
        fund_count=result.get('fund_count'),
        level=result.get('level'),
        level_label=result.get('level_label'),
        thresholds=result.get('thresholds'),
    )


def _equity_exposure_block(result: Dict[str, Any], *, as_of: str) -> Dict[str, Any]:
    return _block(
        available=result.get('available') is True,
        reason=result.get('reason'),
        as_of=as_of,
        age_note='股票仓位取 funds.equity_position（行业配置合计口径，最新报告期）；未覆盖部分不归一化',
        equity_pct=result.get('equity_pct'),
        coverage_pct=result.get('coverage_pct'),
        missing=result.get('missing') or [],
        missing_count=result.get('missing_count') or 0,
        risk_band=result.get('risk_band'),
    )


def _concentration_block(
    groups: Sequence[Mapping[str, Any]],
    *,
    red_pct: float,
    yellow_pct: float,
    coverage_pct: Optional[float],
    available: bool,
    reason: Optional[str],
    as_of: str,
) -> Dict[str, Any]:
    warnings = [dict(group) for group in groups if group.get('level') in ('red', 'yellow')]
    return _block(
        available=available,
        reason=reason,
        as_of=as_of,
        age_note='基于当前持仓市值与基金最新经理/管理人信息',
        thresholds={'red_pct': red_pct, 'yellow_pct': yellow_pct, 'min_funds': MIN_FUNDS_IN_GROUP},
        groups=[dict(group) for group in groups],
        warnings=warnings,
        max_exposure_pct=groups[0]['exposure_pct'] if groups else None,
        group_count=len(groups),
        coverage_pct=coverage_pct,
    )


def _load_fund_meta(db: Session, codes: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    from app.domains.funds.models import Fund, FundCompany

    if not codes:
        return {}
    rows = (
        db.query(
            Fund.fund_code,
            Fund.id,
            Fund.name,
            Fund.company_id,
            FundCompany.name,
            Fund.equity_position,
            Fund.equity_position_period,
        )
        .outerjoin(FundCompany, Fund.company_id == FundCompany.id)
        .filter(Fund.fund_code.in_(codes))
        .all()
    )
    return {
        code: {
            'fund_id': fid,
            'name': name,
            'company_id': cid,
            'company_name': company_name,
            'equity_position': float(eq) if eq is not None else None,
            'equity_position_period': eq_period,
        }
        for code, fid, name, cid, company_name, eq, eq_period in rows
    }


def _load_manager_pairs(db: Session, meta: Mapping[str, Mapping[str, Any]]) -> Dict[str, List[Tuple[str, str]]]:
    from app.domains.funds.models import FundManager, Manager

    fund_ids = {meta[code]['fund_id']: code for code in meta}
    if not fund_ids:
        return {}
    rows = (
        db.query(FundManager.fund_id, FundManager.mgr_id, Manager.name)
        .join(Manager, FundManager.mgr_id == Manager.id)
        .filter(FundManager.fund_id.in_(list(fund_ids)))
        .all()
    )
    result: Dict[str, List[Tuple[str, str]]] = {}
    for fund_id, mgr_id, mgr_name in rows:
        code = fund_ids.get(fund_id)
        if code:
            result.setdefault(code, []).append((str(mgr_id), mgr_name or str(mgr_id)))
    return result


def _structure_checklist(
    result: Mapping[str, Any], *, as_of: str, available: bool, reason: Optional[str]
) -> Dict[str, Any]:
    """结构清单（#1943 P1）：把四块事实汇总成红黄绿阈值诊断表（纯汇总，不新增取数）。

    阈值与事实块同源（都从本模块的常量传入，不在清单里另存一份）。
    """
    return build_structure_checklist(
        manager_block=result.get('manager_concentration') or {},
        company_block=result.get('company_concentration') or {},
        weight_block=result.get('fund_weight_concentration') or {},
        equity_block=result.get('equity_exposure') or {},
        manager_red_pct=MANAGER_RED_PCT,
        manager_yellow_pct=MANAGER_YELLOW_PCT,
        company_red_pct=COMPANY_RED_PCT,
        company_yellow_pct=COMPANY_YELLOW_PCT,
        min_funds=MIN_FUNDS_IN_GROUP,
        as_of=as_of,
        available=available,
        reason=reason,
    )


def _empty_blocks(result: Dict[str, Any], *, as_of: str, reason: str) -> Dict[str, Any]:
    result['manager_concentration'] = _concentration_block(
        [],
        red_pct=MANAGER_RED_PCT,
        yellow_pct=MANAGER_YELLOW_PCT,
        coverage_pct=None,
        available=False,
        reason=reason,
        as_of=as_of,
    )
    result['company_concentration'] = _concentration_block(
        [],
        red_pct=COMPANY_RED_PCT,
        yellow_pct=COMPANY_YELLOW_PCT,
        coverage_pct=None,
        available=False,
        reason=reason,
        as_of=as_of,
    )
    result['fund_weight_concentration'] = _fund_weight_block({'available': False, 'reason': reason}, as_of=as_of)
    result['equity_exposure'] = _equity_exposure_block({'available': False, 'reason': reason}, as_of=as_of)
    result['structure_checklist'] = _structure_checklist(result, as_of=as_of, available=False, reason=reason)
    return result


def _build_fund_rows(
    resolved: Sequence[Any], meta: Mapping[str, Mapping[str, Any]], total_cents: int
) -> Dict[str, Dict[str, Any]]:
    rows: Dict[str, Dict[str, Any]] = {}
    for fund in resolved:
        info = meta.get(fund.fund_code, {})
        rows[fund.fund_code] = {
            'fund_code': fund.fund_code,
            'name': info.get('name') or fund.name,
            'market_value_cents': fund.market_value_cents,
            'weight_pct': round(fund.market_value_cents / total_cents * 100, 2),
            'company_id': info.get('company_id'),
            'company_name': info.get('company_name'),
            'equity_position': info.get('equity_position'),
            'equity_position_period': info.get('equity_position_period'),
        }
    return rows


def _manager_entries(
    manager_map: Mapping[str, Sequence[Tuple[str, str]]], fund_rows: Mapping[str, Mapping[str, Any]]
) -> Tuple[List[Tuple[str, str, Mapping[str, Any]]], set]:
    entries: List[Tuple[str, str, Mapping[str, Any]]] = []
    codes = set()
    for code, pairs in manager_map.items():
        fund = fund_rows.get(code)
        if not fund:
            continue
        codes.add(code)
        for mgr_id, mgr_name in pairs:
            entries.append((mgr_id, mgr_name, fund))
    return entries, codes


def _company_entries(
    fund_rows: Mapping[str, Mapping[str, Any]],
) -> Tuple[List[Tuple[str, str, Mapping[str, Any]]], set]:
    entries: List[Tuple[str, str, Mapping[str, Any]]] = []
    codes = set()
    for code, fund in fund_rows.items():
        company_id = fund.get('company_id')
        if company_id is None:
            continue
        codes.add(code)
        entries.append((str(company_id), fund.get('company_name') or f'管理人 {company_id}', fund))
    return entries, codes


def _covered_cents(fund_rows: Mapping[str, Mapping[str, Any]], selected: Sequence[str]) -> int:
    return sum(fund_rows[code]['market_value_cents'] for code in selected if code in fund_rows)


def build_portfolio_source_concentration(
    db: Session,
    family_id: int = 1,
    *,
    ledger_id: Optional[int] = None,
    portfolio_id: Optional[int] = None,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """组合同源集中诊断（家庭 / 账户 / 组合三级作用域）。"""
    as_of = (today or today_shanghai()).isoformat()
    result: Dict[str, Any] = {
        'as_of': as_of,
        'disclaimer': DISCLAIMER,
        'degraded': False,
        'total_market_value_cents': 0,
        'fund_count': 0,
        'coverage': {},
        'caveats': [
            '权重按当前基金持仓市值占比计算，未穿透基金底层资产',
            '同一经理/管理人不等于重仓股重叠；重仓股重叠请看持仓重叠度',
            '共管基金会计入每位在任经理，因此各经理组合计可能超过 100%',
            '经理/公司信息来自基金最新公开资料；缺失基金不计入对应分组，覆盖率见 coverage',
        ],
    }
    try:
        payload = get_fund_aggregation(db, family_id, page_size=0, ledger_id=ledger_id, portfolio_id=portfolio_id)
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - 展示接口失败不应整体 500
        logger.warning(f'同源集中：持仓聚合失败（降级为空）: {exc}')
        result['degraded'] = True
        return _empty_blocks(result, as_of=as_of, reason='持仓聚合失败，暂时取不到同源集中数据')

    funds = merge_fund_positions(payload.get('groups') or [])
    total_cents = sum(fund.market_value_cents for fund in funds)
    result['fund_count'] = len(funds)
    result['total_market_value_cents'] = total_cents
    if not funds or total_cents <= 0:
        return _empty_blocks(result, as_of=as_of, reason='暂无可分析的基金持仓')

    resolved = [fund for fund in funds if not fund.fund_code.startswith('__unresolved__')]
    risk_profile = resolve_risk_profile(db, family_id, ledger_id=ledger_id, portfolio_id=portfolio_id)
    result['risk_profile'] = risk_profile
    meta = _load_fund_meta(db, [fund.fund_code for fund in resolved])
    manager_map = _load_manager_pairs(db, meta)
    fund_rows = _build_fund_rows(resolved, meta, total_cents)
    manager_entries, manager_codes = _manager_entries(manager_map, fund_rows)
    company_entries, company_codes = _company_entries(fund_rows)
    manager_coverage = round(_covered_cents(fund_rows, manager_codes) / total_cents * 100, 2)
    company_coverage = round(_covered_cents(fund_rows, company_codes) / total_cents * 100, 2)

    result['coverage'] = {
        'with_market_meta': len(meta),
        'with_manager': len(manager_codes),
        'with_company': len(company_codes),
        'manager_weight_pct': manager_coverage,
        'company_weight_pct': company_coverage,
    }
    result['manager_concentration'] = _concentration_block(
        aggregate_concentration_groups(
            manager_entries,
            red_pct=MANAGER_RED_PCT,
            yellow_pct=MANAGER_YELLOW_PCT,
            label_key='同一基金经理',
        ),
        red_pct=MANAGER_RED_PCT,
        yellow_pct=MANAGER_YELLOW_PCT,
        coverage_pct=manager_coverage,
        available=bool(manager_entries),
        reason=None if manager_entries else '持仓基金暂无经理任职数据',
        as_of=as_of,
    )
    result['company_concentration'] = _concentration_block(
        aggregate_concentration_groups(
            company_entries,
            red_pct=COMPANY_RED_PCT,
            yellow_pct=COMPANY_YELLOW_PCT,
            label_key='同一管理人',
        ),
        red_pct=COMPANY_RED_PCT,
        yellow_pct=COMPANY_YELLOW_PCT,
        coverage_pct=company_coverage,
        available=bool(company_entries),
        reason=None if company_entries else '持仓基金暂无管理人信息',
        as_of=as_of,
    )
    result['fund_weight_concentration'] = _fund_weight_block(
        fund_weight_concentration(fund_rows, total_cents), as_of=as_of
    )
    result['equity_exposure'] = _equity_exposure_block(
        equity_exposure(fund_rows, total_cents, risk_profile), as_of=as_of
    )
    result['structure_checklist'] = _structure_checklist(result, as_of=as_of, available=True, reason=None)
    return result


__all__ = [
    'MANAGER_RED_PCT',
    'MANAGER_YELLOW_PCT',
    'COMPANY_RED_PCT',
    'COMPANY_YELLOW_PCT',
    'aggregate_concentration_groups',
    'build_portfolio_source_concentration',
    'concentration_level',
    'equity_exposure',
    'fund_weight_concentration',
]
