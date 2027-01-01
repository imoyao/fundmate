# -*- coding: utf-8 -*-
"""可转债转股的自动识别与分级处置（M29 / P2）。

判据与 `bond_conversion_candidates.scan_candidates` 共用同一份（面值守恒在
`plan_carryover`、转股价/张数在注册表 detect 说明里），不另写第二套容差：

- **高置信**：候选适用（面值守恒通过），且（可取得转股价时）`stock_qty ≈ bond_qty×100/convert_price`
  在「1 股或 0.5%」内；→ 自动 `apply_carryover` 并标 `auto_applied` + rule + evidence；
- **待核对**：可取得转股价但股数对不上 → 只标 `pending_review`，不落结转，留下给对账工作台；
- 已忽略的配对不自动处理；重复调用幂等（成组后扫描不再产出）。
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, Iterable, Optional, Tuple

from loguru import logger
from sqlalchemy.orm import Session

from app.services.bond.bond_conversion_candidates import ignored_pair_keys, scan_candidates
from app.services.bond.bond_conversion_carryover import apply_carryover
from app.services.bond.bond_operation_annotation import (
    BOND_CONVERT_CODE,
    stamp_conversion_annotation,
)

RULE_FACE = 'bond_convert.pair_face_v1'
RULE_SHARES = 'bond_convert.pair_face_v1+shares_v1'
RULE_WINDOW = 'bond_convert.transfer_window_v1'
_RATIO = Decimal('100')
_SHARES_TOL_PCT = Decimal('0.005')


def _load_convert_prices(symbols: Iterable[str]) -> Dict[str, Decimal]:
    """读可转债条款转股价（market 域）；跨域用独立 market 会话，失败降级为空。"""
    wanted = sorted({s for s in symbols if s})
    if not wanted:
        return {}
    try:
        from app.core.database import market_session  # noqa: PLC0415
        from app.domains.securities.models import ConvertibleBondTerm  # noqa: PLC0415

        with market_session() as mdb:
            rows = (
                mdb.query(ConvertibleBondTerm.symbol, ConvertibleBondTerm.convert_price)
                .filter(ConvertibleBondTerm.symbol.in_(wanted))
                .all()
            )
        return {sym: Decimal(str(price)) for sym, price in rows if price is not None and Decimal(str(price)) > 0}
    except Exception as exc:  # noqa: BLE001 — 条款表不可达只是降级为无转股价（不阻断导入）
        logger.warning(f'[bond_convert] 读取转股价失败，降级为无转股价判据：{exc}')
        return {}


def _load_transfer_windows(symbols: Iterable[str]) -> Dict[str, Tuple[date, Optional[date]]]:
    """读转股期起始/最后转股日（market 域条款）；缺数据或不可达返回空（降级不阻断）。"""
    wanted = sorted({s for s in symbols if s})
    if not wanted:
        return {}
    try:
        from app.core.database import market_session  # noqa: PLC0415
        from app.domains.securities.models import ConvertibleBondTerm  # noqa: PLC0415

        with market_session() as mdb:
            rows = (
                mdb.query(
                    ConvertibleBondTerm.symbol,
                    ConvertibleBondTerm.transfer_start_date,
                    ConvertibleBondTerm.transfer_end_date,
                )
                .filter(ConvertibleBondTerm.symbol.in_(wanted))
                .all()
            )
        return {sym: (start, end) for sym, start, end in rows if start or end}
    except Exception as exc:  # noqa: BLE001 — 缺条款日期只是降级，不影响面值/股数判据
        logger.warning(f'[bond_convert] 读取转股期失败，降级为不校验日期窗口：{exc}')
        return {}


def _classify(
    cand: Dict[str, Any],
    convert_price: Optional[Decimal],
    transfer_window: Optional[Tuple[date, Optional[date]]] = None,
) -> Tuple[str, str, Dict[str, Any]]:
    """返回 (confidence, rule, evidence)；confidence ∈ high/pending。"""
    evidence: Dict[str, Any] = {
        'rule': None,
        'ledger_id': cand.get('ledger_id'),
        'day': cand.get('day'),
        'bond_symbol': cand.get('bond_symbol'),
        'stock_symbol': cand.get('stock_symbol'),
        'bond_quantity': cand.get('bond_quantity'),
        'stock_quantity': cand.get('stock_quantity'),
        'face_diff_cents': cand.get('face_diff_cents'),
        'face_tolerance_cents': cand.get('face_tolerance_cents'),
        'convert_price': float(convert_price) if convert_price else None,
        'transfer_start_date': transfer_window[0].isoformat() if transfer_window and transfer_window[0] else None,
        'transfer_end_date': transfer_window[1].isoformat() if transfer_window and transfer_window[1] else None,
    }
    if transfer_window:
        day_text = str(cand.get('day') or '')[:10]
        try:
            day = date.fromisoformat(day_text)
        except ValueError:
            day = None
        start, end = transfer_window
        if day is not None and ((start and day < start) or (end and day > end)):
            evidence['rule'] = RULE_WINDOW
            evidence['reason'] = '转股日期不在条款转股期内，留待人工核对'
            return 'pending', RULE_WINDOW, evidence
    if not convert_price:
        evidence['rule'] = RULE_FACE
        evidence['reason'] = '无可转债条款转股价，按面值守恒判为高置信'
        return 'high', RULE_FACE, evidence

    bond_qty = Decimal(str(cand.get('bond_quantity') or 0))
    stock_qty = Decimal(str(cand.get('stock_quantity') or 0))
    expected = (bond_qty * _RATIO / convert_price).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)
    tol = max(Decimal('1'), expected * _SHARES_TOL_PCT)
    diff = abs(stock_qty - expected)
    evidence.update(
        {
            'expected_stock_quantity': float(expected),
            'shares_diff': float(diff),
            'shares_tolerance': float(tol),
        }
    )
    if diff <= tol:
        evidence['rule'] = RULE_SHARES
        return 'high', RULE_SHARES, evidence
    evidence['rule'] = RULE_FACE
    evidence['reason'] = '转股价折算股数与股腿不符，留待人工核对'
    return 'pending', RULE_FACE, evidence


def auto_resolve_bond_conversions(
    db: Session,
    family_id: int,
    *,
    ledger_ids: Optional[Iterable[int]] = None,
    days: Optional[set] = None,
    apply_high: bool = True,
) -> Dict[str, Any]:
    """扫描并分级处置可转债转股候选；返回 applied/pending/skipped_ignored 明细。"""
    lids = list(ledger_ids) if ledger_ids else [None]
    candidates: list[dict] = []
    for lid in lids:
        candidates.extend(scan_candidates(db, family_id, ledger_id=lid, days=days))
    if not candidates:
        return {'applied': [], 'pending': [], 'skipped_ignored': 0}

    ignored = ignored_pair_keys(db, family_id)
    prices = _load_convert_prices(c.get('bond_symbol') for c in candidates)
    windows = _load_transfer_windows(c.get('bond_symbol') for c in candidates)
    applied: list[dict] = []
    pending: list[dict] = []
    skipped = 0
    for cand in candidates:
        pair_key = cand['pair_key']
        if pair_key in ignored:
            skipped += 1
            continue
        bond_symbol = cand.get('bond_symbol') or ''
        confidence, rule, evidence = _classify(cand, prices.get(bond_symbol), windows.get(bond_symbol))
        if confidence == 'high' and apply_high:
            apply_carryover(
                db,
                family_id,
                bond_txn_id=int(cand['bond_transaction_id']),
                stock_txn_id=int(cand['stock_transaction_id']),
                reason='自动识别转股（账面价值结转）',
                source='auto_detect',
                operation_rule=rule,
                operation_evidence=evidence,
            )
            applied.append(
                {
                    'pair_key': pair_key,
                    'bond_transaction_id': cand['bond_transaction_id'],
                    'stock_transaction_id': cand['stock_transaction_id'],
                    'rule': rule,
                }
            )
        else:
            stamp_conversion_annotation(
                db,
                int(cand['bond_transaction_id']),
                int(cand['stock_transaction_id']),
                status='pending_review',
                origin='auto_detect',
                rule=rule,
                evidence=evidence,
            )
            pending.append(
                {
                    'pair_key': pair_key,
                    'bond_transaction_id': cand['bond_transaction_id'],
                    'stock_transaction_id': cand['stock_transaction_id'],
                    'rule': rule,
                }
            )
    return {'applied': applied, 'pending': pending, 'skipped_ignored': skipped}


def auto_resolve_after_import(rows: list, family_id: int) -> Optional[Dict[str, Any]]:
    """导入确认后的自动识别入口：只扫本批涉及的账本/日期，失败只告警不影响导入。"""
    ledgers = {int(r['ledger_id']) for r in rows if isinstance(r, dict) and r.get('ledger_id')}
    days = set()
    for r in rows:
        if not isinstance(r, dict):
            continue
        day = str(r.get('trade_date') or r.get('confirm_date') or '')[:10]
        if day:
            try:
                days.add(date.fromisoformat(day))
            except ValueError:
                continue
    if not ledgers or not days:
        return None
    try:
        from app.core.database import get_db  # noqa: PLC0415

        totals = {'applied': [], 'pending': [], 'skipped_ignored': 0}
        with get_db() as db:
            for lid in sorted(ledgers):
                res = auto_resolve_bond_conversions(db, family_id, ledger_ids=(lid,), days=days)
                totals['applied'].extend(res['applied'])
                totals['pending'].extend(res['pending'])
                totals['skipped_ignored'] += res['skipped_ignored']
        if totals['applied'] or totals['pending']:
            logger.info(
                '[bond_convert] 导入后自动识别：auto_applied={} pending_review={} skipped_ignored={}',
                len(totals['applied']),
                len(totals['pending']),
                totals['skipped_ignored'],
            )
        return totals
    except Exception as exc:  # noqa: BLE001 — 自动识别失败不阻断本次导入（导入结果已提交）
        logger.warning(f'[bond_convert] 导入后自动识别失败（不影响导入结果）：{exc}')
        return None


__all__ = [
    'BOND_CONVERT_CODE',
    'RULE_FACE',
    'RULE_SHARES',
    'auto_resolve_after_import',
    'auto_resolve_bond_conversions',
]
