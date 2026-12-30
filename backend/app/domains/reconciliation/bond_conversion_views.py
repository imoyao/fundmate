# -*- coding: utf-8 -*-
"""可转债转股候选端点（#3644）。

## 为什么单独一个 blueprint

`views.py` 在 `scripts/check_view_thickness.py` 的基线里冻结（只减不增）。本次要加
5 个端点，全部是 HTTP 编排——扫描与忽略判定在 `services/bond/bond_conversion_candidates.py`、
落库口径在 `services/bond/bond_conversion_carryover.py`——与既有 A~F 端点没有共享状态，
故按 `freshness_views.py` / `integrity_views.py` 的同一先例拆成独立 blueprint，
而不是把既有视图压榨到基线以下、也不是重取基线。
`VIEWS_GLOB = backend/app/domains/*/views.py` 不匹配本文件是守卫的既有口径，
**不是**绕过「业务规则下沉 services」：本文件不含任何 ORM 查询与业务判定。

## 端点

- GET    /api/reconciliation/bond-conversions/                        待确认候选（实时派生，减掉已忽略）
- POST   /api/reconciliation/bond-conversions/apply/                   确认「是转股」→ 按账面价值结转
- POST   /api/reconciliation/bond-conversions/<bond>/<stock>/ignore/   确认「不是转股」→ 幂等忽略
- DELETE /api/reconciliation/bond-conversions/ignored/<id>/           撤销忽略
- GET    /api/reconciliation/bond-conversions/ignored/                已忽略清单（可撤销）

## 为什么列表是只读的

用户不点确认就等于什么都没发生：候选是**实时扫出来的**，不落库。这也让「不点确认
时零写入」成为结构性质而不是需要额外守卫的约定。
"""

from apiflask import APIBlueprint
from flask import abort, jsonify, request

from app.core.auth import get_family_id
from app.core.database import user_session
from app.services.bond.bond_conversion_candidates import (
    ignore_pair,
)
from app.services.bond.bond_conversion_candidates import (
    list_ignores as list_bond_conversion_ignores,
)
from app.services.bond.bond_conversion_candidates import (
    list_visible_candidates as list_bond_conversion_candidates,
)
from app.services.bond.bond_conversion_candidates import (
    undo_ignore_by_id as undo_bond_conversion_ignore,
)
from app.services.bond.bond_conversion_carryover import apply_carryover

bp = APIBlueprint('bond_conversion', __name__, url_prefix='/api/reconciliation')


@bp.get('/bond-conversions/')
def list_bond_conversions():
    """待确认的转股候选（实时派生，减掉已忽略）。

    数据源是 `services.bond.bond_conversion_candidates.scan_candidates`：把同日同账本的
    `withdraw` + `deposit` 配对，逐对跑 `plan_carryover` 的面值守恒判据。
    判据只有一份——这里不另算容差（#3608 的教训：同一判断两套容差，
    落在缝隙里的数据两侧都看不见）。
    """
    family_id = get_family_id()
    with user_session() as db:
        candidates = list_bond_conversion_candidates(db, family_id)
        ignored_count = len(list_bond_conversion_ignores(db, family_id))
        return jsonify({'data': {'candidates': candidates, 'ignored_count': ignored_count}, 'message': 'ok'})


@bp.get('/bond-conversions/ignored/')
def list_bond_conversion_ignored():
    """已忽略清单（撤销入口的数据源）。"""
    family_id = get_family_id()
    with user_session() as db:
        return jsonify({'data': list_bond_conversion_ignores(db, family_id), 'message': 'ok'})


@bp.post('/bond-conversions/apply/')
def apply_bond_conversion():
    """确认「是转股」→ 按 `book_value_carryover` 结转（#3607 的 `apply_carryover`）。

    body: { bond_transaction_id: int, stock_transaction_id: int, reason: str?, operator: int? }

    幂等由 service 保证：成组后两腿带 `link_group_id`，扫描不再产出该候选，
    重复调用被 `plan_carryover` 以「两腿中已有成组标记」拒绝（400）。
    """
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        abort(400, description='请求体必须是 JSON 对象')
    bond_id = body.get('bond_transaction_id')
    stock_id = body.get('stock_transaction_id')
    if not isinstance(bond_id, int) or not isinstance(stock_id, int):
        abort(400, description='bond_transaction_id / stock_transaction_id 必须是整数')
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = apply_carryover(
                db,
                family_id,
                bond_txn_id=bond_id,
                stock_txn_id=stock_id,
                reason=body.get('reason') or '对账工作台确认转股',
                operator=body.get('operator'),
                source='reconciliation_ui',
            )
        except ValueError as e:
            return jsonify({'data': None, 'message': str(e), 'error_code': 1001}), 400
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/bond-conversions/<int:bond_id>/<int:stock_id>/ignore/')
def ignore_bond_conversion(bond_id: int, stock_id: int):
    """确认「不是转股」→ 记幂等忽略（下次扫描不再提示）。

    body: { reason: str?, operator: int? }
    """
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        abort(400, description='请求体必须是 JSON 对象')
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = ignore_pair(
                db, family_id, bond_id, stock_id, reason=body.get('reason'), operator=body.get('operator')
            )
        except ValueError as e:
            return jsonify({'data': None, 'message': str(e), 'error_code': 1001}), 400
        return jsonify({'data': data, 'message': 'ok'})


@bp.delete('/bond-conversions/ignored/<int:ignore_id>/')
def revoke_bond_conversion_ignore(ignore_id: int):
    """撤销忽略（幂等：已不存在返回 deleted=False，不报 404）。

    函数名与 service 的 `undo_ignore_by_id` 刻意不同：视图层若与导入名同名，
    函数体内那次调用会解析到**自己**（模块名遮蔽），递归到 `TypeError`。
    """
    family_id = get_family_id()
    with user_session() as db:
        deleted = undo_bond_conversion_ignore(db, family_id, ignore_id)
        return jsonify({'data': {'deleted': deleted}, 'message': 'ok'})
