# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/5/10 8:22
# File : views.py

"""交易流水相关 API."""

from datetime import date

from apiflask import APIBlueprint
from flask import Response, abort, jsonify, request

from app.core.auth import get_family_id
from app.core.database import get_db
from app.core.retry import retry_on_db_locked
from app.domains.ledgers.access import visible_ledger_id_set
from app.domains.transactions.models import Transaction
from app.services.transaction.transaction_service import (
    build_transaction_detail,
    build_transaction_list,
    build_transactions_csv,
    filters_from_args,
)
from app.services.transaction.transaction_summary import build_transaction_summary
from app.services.transaction.transfer_group_service import delete_transaction_with_group

bp = APIBlueprint('transactions', __name__, url_prefix='/api/transactions')


@bp.get('/summary/')
def get_transaction_summary():
    """汇总条（跟随筛选；公式见 ``build_transaction_summary``，前端不二次求和）。"""
    with get_db() as db:
        data = build_transaction_summary(
            db, get_family_id(), filters_from_args(request.args), visible_ledger_id_set(db)
        )
    return jsonify({'data': data, 'message': 'ok'})


@bp.get('/<int:transaction_id>/')
def get_transaction(transaction_id: int):
    """单条流水详情（列表行「展开详情」按需取；为什么单开端点见 ``build_transaction_detail``）。"""
    with get_db() as db:
        detail = build_transaction_detail(db, get_family_id(), transaction_id, visible_ledger_id_set(db))
    if detail is None:
        abort(404, '交易不存在或无权访问')
    return jsonify({'data': detail, 'message': 'ok'})


@bp.get('/')
def list_transactions():
    """获取交易流水列表，支持多维筛选与分页."""
    page, per_page = request.args.get('page', 1, type=int), request.args.get('per_page', 20, type=int)
    with get_db() as db:
        payload = build_transaction_list(
            db, get_family_id(), page, per_page, filters_from_args(request.args), visible_ledger_id_set(db)
        )
        return jsonify({**payload, 'message': 'ok'})


@bp.get('/export/')
def export_transactions():
    """导出当前家庭全部交易流水为 CSV（数据主权承诺：随时可带走）。

    列与导入模板列对齐，便于用户导出后迁往其他工具或再导入。
    金额一律基于 money 换算（分 → 元），不直接对 float 做乘除。
    """
    filename = f'transactions_{date.today().isoformat()}.csv'

    with get_db() as db:
        content = build_transactions_csv(db, get_family_id(), visible_ledger_id_set(db))
    return Response(
        content,
        mimetype='text/csv; charset=utf-8',
        headers={'Content-Disposition': f'attachment; filename={filename}'},
    )


@bp.delete('/<int:transaction_id>/')
@retry_on_db_locked()
def delete_transaction(transaction_id: int):
    """删除交易流水，并回滚对应持仓份额（buy/sell/deposit/withdraw/split）。

    转托管腿按组删除（同组转出+转入一起删，避免留下无配对的半组）；
    历史孤立腿按残留清理并返回 ``orphan_leg=True``。逻辑收口在
    ``transfer_group_service.delete_transaction_with_group``，端点保持薄。
    """
    with get_db() as db:
        txn = (
            db.query(Transaction)
            .filter(Transaction.id == transaction_id, Transaction.family_id == get_family_id())
            .first()
        )
        if not txn:
            abort(404, '交易不存在或无权访问')
        result = delete_transaction_with_group(db, txn)
        db.flush()
        return jsonify({'message': 'ok', 'data': result.as_dict()})
