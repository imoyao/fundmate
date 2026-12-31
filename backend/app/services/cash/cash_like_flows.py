# -*- coding: utf-8 -*-
"""账外类现金流水（货基 / 逆回购）的逐笔管理：#4261。

## 为什么单独一个模块

「类现金」不建 positions：导入路径只落 ``transactions``（``position_id IS NULL``，
净额由 ``summary_service.orphan_flow_delta`` 单点判定），持仓列表查不到、以
``position_id`` 为主键的增删改也没有对象。本模块只给这批流水补上
**列表 / 搜索 / 补录 / 单笔编辑 / 删除** 能力，不改任何既有口径代码：

- 不改 ``summary_service``（冻结基线）：净额桶仍由 ``orphan_flow_delta`` 判定，
  写完后汇总消费方自然收敛；
- 不碰「归置」（#3089 ``covered_position_id``）与逆回购到期回款（#3087
  ``cash_like_settle``）——这两件已有专门实现。已归置流水（``covered_position_id``
  或 ``position_id`` 非空）禁止在本模块编辑 / 删除，须先在对账页撤销归置；
- 不批量回填 ``trade_date`` / ``symbol`` / ``import_hash``（D99：系统派生回填＝造数），
  用户可单笔显式手填；补录新行的 ``trade_date`` 由 ``TransactionService.create``
  走唯一写入口径（``dates.prepare_write_kwargs``，由用户给的 ``confirm_date`` 兜底）。
"""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime
from typing import Any

from loguru import logger
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.constants import POSITION_SOURCE_LABELS, PositionSource
from app.core.money import Money
from app.domains.ledgers.models import Ledger
from app.domains.transactions.models import Transaction
from app.services.summary import ORPHAN_FLOW_ASSET_TYPES, orphan_flow_delta
from app.services.transaction.trading import TransactionService

#: 与 ``summary_service.ORPHAN_FLOW_ASSET_TYPES`` 同值；本模块不另写一份字面量。
CASH_LIKE_ASSET_TYPES = ORPHAN_FLOW_ASSET_TYPES
#: 允许补录 / 编辑的流水类型（``repayment`` 已由 #3087 结清端点承担，不在此列）。
FLOW_KINDS = ('buy', 'deposit', 'sell', 'withdraw', 'dividend', 'dividend_cash', 'dividend_tax')
#: 单笔编辑允许改的字段；``trade_date`` 只允许显式手填，留空＝不改。
EDITABLE_FIELDS = (
    'amount',
    'confirm_date',
    'trade_date',
    'position_name',
    'symbol',
    'txn_type',
    'notes',
)
FORBIDDEN_FIELDS = (
    'import_hash',
    'position_id',
    'covered_position_id',
    'ledger_id',
    'asset_type',
    'quantity',
    'price',
    'fee',
    'family_id',
)

SYMBOL_SOURCE_KEY = 'cash_like_symbol_source'
MANUAL_KEY = 'cash_like_manual'
IMPORT_HASH_PREFIX = 'cash_like|manual|'
MAX_PER_PAGE = 100


def _load_extra(txn: Transaction) -> dict[str, Any]:
    """``extra`` 是自由 Text JSON；坏数据按空字典处理，绝不让一条脏行炸掉整个列表。"""
    if not txn.extra:
        return {}
    try:
        parsed = json.loads(txn.extra)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _save_extra(txn: Transaction, data: dict[str, Any]) -> None:
    txn.extra = json.dumps(data, ensure_ascii=False) if data else None


def _date_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()[:10]
    return text or None


def _parse_date(value: Any, field: str) -> date:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{field} 不能为空')
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError as e:
        raise ValueError(f'{field} 格式须为 YYYY-MM-DD') from e


def _amount_cents(value: Any, field: str = 'amount') -> int:
    try:
        yuan = float(value)
    except (TypeError, ValueError) as e:
        raise ValueError(f'{field} 必须是数字') from e
    if yuan <= 0:
        raise ValueError(f'{field} 必须大于 0')
    return Money.yuan_to_cents(yuan)


def _row(txn: Transaction, ledger_names: dict[int, str] | None = None) -> dict[str, Any]:
    """列表行；``bucket`` 复用净额判据，让「这笔进哪个桶」可逐笔核对。"""
    extra = _load_extra(txn)
    moved = orphan_flow_delta(txn.txn_type, txn.amount, txn.is_income)
    covered = txn.position_id is not None or txn.covered_position_id is not None
    return {
        'id': txn.id,
        'ledger_id': txn.ledger_id,
        'ledger_name': (ledger_names or {}).get(txn.ledger_id) or '未归属账本',
        'asset_type': txn.asset_type,
        'txn_type': txn.txn_type,
        'amount': round(Money.cents_to_yuan(txn.amount or 0), 2),
        'position_name': txn.position_name or '',
        'symbol': txn.symbol or '',
        'symbol_inferred': extra.get(SYMBOL_SOURCE_KEY) == 'inferred_from_position',
        'source': txn.source or '',
        'trade_date': _date_text(txn.trade_date),
        'confirm_date': _date_text(txn.confirm_date),
        'notes': txn.notes or '',
        'is_income': bool(txn.is_income),
        'position_id': txn.position_id,
        'covered_position_id': txn.covered_position_id,
        'covered': covered,
        'bucket': moved[0] if moved else None,
        'is_manual': bool(extra.get(MANUAL_KEY)),
    }


def _scope(db: Session, family_id: int, include_covered: bool):
    query = db.query(Transaction).filter(
        Transaction.family_id == family_id,
        Transaction.asset_type.in_(CASH_LIKE_ASSET_TYPES),
        Transaction.position_id.is_(None),
    )
    if not include_covered:
        query = query.filter(Transaction.covered_position_id.is_(None))
    return query


def _ledger_name_map(db: Session, family_id: int) -> dict[int, str]:
    return dict(db.query(Ledger.id, Ledger.name).filter(Ledger.family_id == family_id).all())


def list_flows(
    db: Session,
    family_id: int,
    *,
    ledger_id: int | None = None,
    asset_type: str | None = None,
    q: str | None = None,
    include_covered: bool = False,
    page: int = 1,
    per_page: int = 50,
) -> dict[str, Any]:
    """逐笔列出账外类现金流水（分页、可搜索）；默认只列未归置的。"""
    page = max(1, int(page or 1))
    per_page = min(MAX_PER_PAGE, max(1, int(per_page or 50)))
    query = _scope(db, family_id, include_covered)
    if ledger_id is not None:
        query = query.filter(Transaction.ledger_id == int(ledger_id))
    if asset_type:
        if asset_type not in CASH_LIKE_ASSET_TYPES:
            raise ValueError(f'不支持的资产类型: {asset_type}')
        query = query.filter(Transaction.asset_type == asset_type)
    keyword = (q or '').strip()
    if keyword:
        like = f'%{keyword}%'
        query = query.filter(or_(Transaction.position_name.ilike(like), Transaction.symbol.ilike(like)))
    total = query.count()
    rows = (
        query.order_by(Transaction.confirm_date.desc(), Transaction.id.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    ledger_names = _ledger_name_map(db, family_id)
    return {
        'items': [_row(t, ledger_names) for t in rows],
        'total': total,
        'page': page,
        'per_page': per_page,
        'has_more': page * per_page < total,
    }


def _common_create_kwargs(db: Session, family_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    """补录新行的公共字段；``trade_date`` 交给唯一写入汇点（confirm_date 兜底）。"""
    ledger_id = payload.get('ledger_id')
    if ledger_id is None:
        raise ValueError('缺少 ledger_id')
    ledger = db.query(Ledger).filter(Ledger.id == int(ledger_id), Ledger.family_id == family_id).first()
    if ledger is None:
        raise ValueError('目标账本不存在或无权访问')
    asset_type = payload.get('asset_type')
    if asset_type not in CASH_LIKE_ASSET_TYPES:
        raise ValueError(f'asset_type 须为 {CASH_LIKE_ASSET_TYPES}')
    confirm_date = _parse_date(payload.get('confirm_date'), 'confirm_date')
    source = (payload.get('source') or '').strip() or PositionSource.MANUAL.value
    if source not in POSITION_SOURCE_LABELS:
        raise ValueError(f'非法来源 source={source!r}')
    extra: dict[str, Any] = {MANUAL_KEY: True}
    if payload.get('symbol_inferred'):
        extra[SYMBOL_SOURCE_KEY] = 'inferred_from_position'
    elif (payload.get('symbol') or '').strip():
        extra[SYMBOL_SOURCE_KEY] = 'user'
    trade_date = None
    if payload.get('trade_date') not in (None, ''):
        trade_date = datetime.combine(_parse_date(payload.get('trade_date'), 'trade_date'), datetime.min.time())
    return {
        'position_id': None,
        'ledger_id': ledger.id,
        'account_name': ledger.name,
        'asset_type': asset_type,
        'confirm_date': confirm_date,
        'trade_date': trade_date,
        'quantity': 0,
        'price': 0,
        'fee': 0,
        'status': 'success',
        'entry_status': 'orphan',
        'position_name': (payload.get('position_name') or '').strip() or '未命名',
        'symbol': (payload.get('symbol') or '').strip() or None,
        'source': source,
        'notes': (payload.get('notes') or '').strip() or None,
        'family_id': family_id,
        'extra': json.dumps(extra, ensure_ascii=False),
    }


def create_flow(db: Session, family_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    """补录一笔账外类现金流水；``client_token`` 幂等（命中既有 import_hash 时复用）。"""
    kind = payload.get('kind') or payload.get('txn_type') or 'buy'
    if kind not in FLOW_KINDS:
        raise ValueError(f'不支持的补录类型: {kind}')
    amount_cents = _amount_cents(payload.get('amount'))
    common = _common_create_kwargs(db, family_id, payload)
    token = (payload.get('client_token') or '').strip() or uuid.uuid4().hex
    import_hash = f'{IMPORT_HASH_PREFIX}{token}'
    existing = (
        db.query(Transaction).filter(Transaction.family_id == family_id, Transaction.import_hash == import_hash).first()
    )
    if existing is not None:
        return {'ids': [existing.id], 'created': 0, 'reused': 1, 'kind': kind}
    txn = TransactionService.create(
        db,
        **common,
        txn_type=kind,
        amount=amount_cents,
        import_hash=import_hash,
    )
    db.flush()
    logger.info('类现金补录：kind={} ledger={} id={}', kind, common['ledger_id'], txn.id)
    return {'ids': [txn.id], 'created': 1, 'reused': 0, 'kind': kind}


def _find_editable(db: Session, family_id: int, txn_id: int) -> Transaction:
    txn = (
        db.query(Transaction)
        .filter(
            Transaction.id == txn_id,
            Transaction.family_id == family_id,
            Transaction.asset_type.in_(CASH_LIKE_ASSET_TYPES),
        )
        .first()
    )
    if txn is None:
        raise ValueError('流水不存在或不是账外类现金流水')
    if txn.position_id is not None or txn.covered_position_id is not None:
        raise ValueError('该流水已归置到持仓，请先在对账页撤销归置再编辑 / 删除')
    return txn


def _apply_edit_field(txn: Transaction, extra: dict[str, Any], field: str, value: Any, payload: dict[str, Any]) -> None:
    """单字段写入。拆出来让 ``update_flow`` 与字段分派的圈复杂度都留在预算内。"""
    if field == 'amount':
        txn.amount = _amount_cents(value)
    elif field == 'confirm_date':
        txn.confirm_date = _parse_date(value, 'confirm_date')
    elif field == 'trade_date':
        # D99：只接受用户单笔显式手填；留空＝不改，绝不从 confirm_date 派生回填。
        if value not in (None, ''):
            txn.trade_date = datetime.combine(_parse_date(value, 'trade_date'), datetime.min.time())
    elif field == 'txn_type':
        if value not in FLOW_KINDS:
            raise ValueError(f'不支持的流水类型: {value}')
        txn.txn_type = value
    elif field == 'symbol':
        txn.symbol = str(value).strip() or None
        extra.pop(SYMBOL_SOURCE_KEY, None)
        if txn.symbol:
            extra[SYMBOL_SOURCE_KEY] = 'inferred_from_position' if payload.get('symbol_inferred') else 'user'
    elif field == 'notes':
        txn.notes = (str(value).strip() or None) if value is not None else None
    else:
        txn.position_name = str(value).strip() or '未命名'


def update_flow(db: Session, family_id: int, txn_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    """单笔编辑；**不动** ``import_hash`` / ``position_id`` / ``covered_position_id`` / ``ledger_id`` / ``asset_type``。"""
    forbidden = [k for k in FORBIDDEN_FIELDS if k in payload]
    if forbidden:
        raise ValueError(f'以下字段不可修改: {", ".join(forbidden)}')
    touched = [f for f in EDITABLE_FIELDS if f in payload and not (f == 'trade_date' and payload[f] in (None, ''))]
    if not touched:
        raise ValueError('没有可更新的字段')
    txn = _find_editable(db, family_id, txn_id)
    extra = _load_extra(txn)
    for field in touched:
        _apply_edit_field(txn, extra, field, payload[field], payload)
    _save_extra(txn, extra)
    db.flush()
    return _row(txn)


def delete_flow(db: Session, family_id: int, txn_id: int) -> None:
    """删除单笔未归置流水（``position_id IS NULL``，不触发持仓份额重算）。"""
    txn = _find_editable(db, family_id, txn_id)
    db.delete(txn)
    db.flush()


__all__ = ['list_flows', 'create_flow', 'update_flow', 'delete_flow', 'FLOW_KINDS']
