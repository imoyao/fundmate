# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/5/7 21:19
# File : views.py
"""持仓相关 API."""

from apiflask import APIBlueprint
from flask import abort, jsonify, request
from loguru import logger
from sqlalchemy.exc import IntegrityError

from app.core.auth import get_family_id, get_owned_or_404
from app.core.database import get_db
from app.core.money import Money
from app.core.retry import retry_on_db_locked
from app.core.validation import parse_body, parse_query
from app.domains.ledgers.access import assert_ledger_visible, visible_ledger_id_set
from app.domains.positions.models import Position
from app.domains.positions.schemas import (
    ConversionEstimate,
    ConversionSubmit,
    PositionCreate,
    PositionListRequest,
    PositionUpdate,
)
from app.domains.transactions.models import Transaction
from app.services.advisor_position import build_advisor_context, parse_adjust_limit
from app.services.common.position_presenter import enrich_position_dict
from app.services.conversion_service import ConversionService
from app.services.position_entry_normalize import KNOWN_OP_TYPES, normalize_money_fund_type
from app.services.position_preview import build_preview
from app.services.position_service import (
    PositionService,
    list_position_transactions,
    query_transactions_by_identity,
    resolve_ledger_change,
    resolve_portfolio_change,
    serialize_position_transaction,
)
from app.services.position_valuation import allocate_value
from app.services.price_range_service import validate_trade_price_within_range
from app.services.trading import TradeService

bp = APIBlueprint('positions', __name__, url_prefix='/api/positions/')


@bp.get('/')
def list_positions():
    """获取所有持仓记录，支持分页和按账户分组.

    过滤参数见 `PositionListRequest`（#1966 起改由 schema 统一声明，视图只做编排）。
    可见性（#3246 第三段）：除 family 隔离外还要按**当前用户可见账户**收敛——持仓经
    `ledger_id` 归属账户，不可见账户的持仓必须连行数都不出现（判定收口在
    `position_scope`/`visibility.restrict_visible`，视图只负责把集合取出来传下去）。
    """
    q: PositionListRequest = parse_query(PositionListRequest)

    with get_db() as db:
        try:
            payload = PositionService.build_position_list(
                db,
                get_family_id(),
                q.group_by,
                q.page,
                q.per_page,
                q.ledger_id,
                q.symbol,
                q.market,
                q.member_id,
                visible_ledger_id_set(db),
                q.portfolio_id,
            )
        except ValueError as e:
            # 组合不存在 / 非本家庭 / 与 ledger_id 互斥 —— 入参问题，不是服务故障
            abort(400, str(e))
        return jsonify({**payload, 'message': 'ok'})


@bp.get('/<int:id>/transactions/')
def get_position_transactions(id: int):
    """某持仓的交易流水（持仓抽屉数据源）。

    取数、排序、行序列化全部下沉到 `position_service`（#2712）：视图只做 HTTP 编排，
    与 `/api/transactions` 共用同一套「有效交易日倒序 + 日期粒度 + 资产类型兜底」口径。
    """
    with get_db() as db:
        position = get_owned_or_404(db, Position, id)
        if not position:
            abort(404, '持仓不存在')
        assert_ledger_visible(db, position.ledger_id)
        data = [serialize_position_transaction(t, position) for t in list_position_transactions(db, position)]
        return jsonify({'data': data, 'message': 'ok'})


@bp.get('/<int:id>/advisor-context/')
def get_position_advisor_context(id: int):
    """投顾组合持仓的主理人调仓（只读，**仅提示**）。

    与 `/api/funds/advisors/<code>/adjusts/` 的分工：那个按**组合码**取（还没持仓也能看），
    本接口按**持仓 id** 取，回答「我持有的这个组合，主理人最近动过什么」。

    `data=null` + `error_code=0` 是「本地暂未收录该组合」这个**可降级**状态，不是错误
    （组合属市场域，缺它不影响记账 / 市值 / 盈亏的算法）；非组合持仓直接 400——
    否则「查不到数据」与「调用点写错」会共用同一个 null，前端分不清。
    """
    with get_db() as db:
        position = get_owned_or_404(db, Position, id)  # 越权与不存在统一 404
        if not position:
            abort(404, '持仓不存在')
        assert_ledger_visible(db, position.ledger_id)
        if position.asset_type != 'portfolio':
            abort(400, '该持仓不是投顾组合，没有主理人调仓信息')
        data = build_advisor_context(db, position, parse_adjust_limit(request.args.get('limit')))
        if data is None:
            # error_code=0 沿用 search/ledgers 视图「ok 但无内容」的既有约定。
            return jsonify({'data': None, 'message': '本地暂未收录该投顾组合的调仓数据', 'error_code': 0})
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/preview/')
def preview_position():
    """持仓变更**预演**（只读，不落库）：记账页「本次变更」条的取数口。

    入参与 `POST /api/positions/` 同构（同一个 `PositionCreate`、同一份前置归一）。
    实现在 `services/position_preview`——不另算一套，而是真跑一遍写路径再整体回滚，
    故口径与提交逐字一致；业务校验失败一律 200 + `valid:false` + `error`。
    """
    payload = parse_body(PositionCreate)
    data = payload.model_dump()
    data['family_id'] = get_family_id()
    op_type = data.get('op_type', 'buy')
    if op_type not in KNOWN_OP_TYPES:
        abort(400, description=f'不支持的操作类型: {op_type}')
    normalize_money_fund_type(data, op_type)
    with get_db() as db:
        result = build_preview(db, data, op_type)
    return jsonify({'data': result, 'message': 'ok'})


@bp.post('/')
def create_position():
    """新增/修改持仓，并写入交易流水.

    支持的操作类型:
    - buy: 买入（创建新持仓 + 买入流水）
    - sell: 卖出（减少持仓数量 + 卖出流水）
    - dividend: 分红（不改变持仓数量 + 分红流水）
    - dividend_reinvest: 红利再投资（分红现金流水 + 按净值申购流水，份额增加）
    - deposit: 存入（增加持仓 + 存入流水）
    - withdraw: 取出（减少持仓 + 取出流水）
    """
    json_data = parse_body(PositionCreate)
    data = json_data.model_dump()
    validate_trade_price_within_range(data)
    data['family_id'] = get_family_id()
    op_type = data.get('op_type', 'buy')
    normalize_money_fund_type(data, op_type)
    if op_type not in KNOWN_OP_TYPES:
        abort(400, description=f'不支持的操作类型: {op_type}')
    with get_db() as db:
        try:
            position = PositionService.dispatch_position_op(db, data, op_type)
        except ValueError as e:
            logger.exception('持仓操作业务校验失败: %s', e)
            # 业务逻辑错误，返回明确提示
            return jsonify({'message': str(e), 'data': None, 'error_code': 1001}), 400
        except IntegrityError as e:
            # 唯一约束冲突：幂等键(import_hash)重复 → 视为「请勿重复提交 / 已迁移」。
            # 典型场景：
            #   - 手动记账：网络超时后客户端用同一幂等键重发，服务端已落库，重发被唯一约束拦截；
            #   - 探市迁移：重跑迁移同一持有命中唯一约束 → 跳过，避免重复持仓。
            # 用 409 Conflict 而非 400，便于调用方（迁移逻辑）按状态码识别「已存在」并跳过。
            db.rollback()
            logger.warning('持仓操作唯一约束冲突（疑似重复提交/重复迁移）: %s', e)
            return jsonify({'message': '该笔交易已记录，请勿重复提交', 'data': None, 'error_code': 1003}), 409
        except Exception:
            # ⭐ 捕获所有未预期的异常，打印完整堆栈
            logger.exception('持仓操作未预期异常')
            db.rollback()
            abort(500, description='服务器内部错误，请稍后重试')

        if position is None:
            db.flush()
            return jsonify({'message': '持仓已清空', 'data': None})
        wrap_position = enrich_position_dict(position)
        db.flush()
        return jsonify({'data': wrap_position, 'message': 'ok'})


@bp.post('/conversion/estimate/')
def estimate_conversion():
    """基金转换试算（只读，不落库）；设计：fund-conversion-design-2026-10-17.md §4.1。"""
    payload = parse_body(ConversionEstimate)
    # schema 字段与服务 kwargs 同构（刻意保持同名，改字段名需同步服务签名）
    with get_db() as db:
        data = ConversionService.estimate_conversion(db=db, family_id=get_family_id(), **payload.model_dump())
    return jsonify({'data': data, 'message': 'ok'})


@bp.post('/conversion/')
def submit_conversion():
    """基金转换提交（落库）；设计：fund-conversion-design-2026-10-17.md §4.1。

    单事务内 OUT 卖出腿（关闭自动申购）→ IN 买入腿 → REFUND 退款腿（可选），
    2~3 条流水同 link_group_id；同幂等键重复提交由服务层抛
    SBException(1003/409) 经全局处理器收敛，detail 带原组号。
    """
    payload = parse_body(ConversionSubmit)
    with get_db() as db:
        data = ConversionService.submit_conversion(db=db, family_id=get_family_id(), **payload.model_dump())
        db.flush()
    return jsonify({'data': data, 'message': 'ok'})


@bp.patch('/<int:id>/')
def update_position(id):
    json_data = parse_body(PositionUpdate)
    with get_db() as db:
        position = get_owned_or_404(db, Position, id)
        if not position:
            abort(404, description='Position not found')

        update_data = json_data.model_dump(exclude_unset=True)

        # 持仓所属组合改派 + 账户变更的校验都下沉到 service（#2372 / #2740）：
        # 视图只留「校验不通过就 abort」这条 HTTP 语义。
        portfolio_err = resolve_portfolio_change(db, update_data, get_family_id())
        if portfolio_err:
            abort(404, description=portfolio_err)

        # #2372：ledger_id 变更的账户存在性校验与 account_name 快照同步下沉到 service
        ledger_err = resolve_ledger_change(db, position, update_data, get_family_id())
        if ledger_err:
            abort(404, description=ledger_err)

        for field, value in update_data.items():
            # 金额/份额字段转换为内部单位
            if field in ('current_price', 'avg_price'):
                value = Money.yuan_to_price_units(value)
            elif field == 'quantity':
                value = Money.shares_to_min_unit(value)
            setattr(position, field, value)

        db.flush()
        db.refresh(position)
        return jsonify({'data': enrich_position_dict(position), 'message': 'ok'})


@bp.delete('/<int:id>/')
@retry_on_db_locked()
def delete_position(id):
    """删除某条持仓记录."""
    delete_txns = request.args.get('delete_transactions', 'false').lower() == 'true'
    with get_db() as db:
        position = get_owned_or_404(db, Position, id)
        if not position:
            abort(404, description='Position not found')

        if delete_txns:
            # 优先使用 position_id 删除
            deleted = db.query(Transaction).filter(Transaction.position_id == id).delete()
            if deleted == 0:
                query_transactions_by_identity(db, position).delete()

        db.delete(position)
        db.flush()
        return jsonify({'message': 'ok', 'data': None})


@bp.post('/validate/')
def validate_trade_order():
    data = request.get_json()
    symbol = data.get('symbol')
    market = data.get('market', 'CN_A')
    asset_type = data.get('type')
    current_hold = data.get('current_hold', 0)
    order_qty = data.get('order_qty', 0)
    op_type = data.get('op_type', 'buy')

    # 🔥 核心：一行代码调用你封装好的 TradeService
    result = TradeService.validate_transaction(symbol, market, asset_type, current_hold, order_qty, op_type)

    return jsonify(result)


@bp.post('/allocate-value/')
def allocate_position_value():
    """按占比批量更新某产品跨账户总价（P1-4）。

    同一产品分散在多个账户时，只需录入一次产品维度总价，系统按各账户当前市值占比
    自动分摊写入每笔持仓的 ``market_value_override``（整数分，尾差归占比最大一笔）。
    典型场景：投顾组合 / 银行理财只有组合级估值、无逐笔净值。
    """
    from app.domains.positions.schemas import AllocateValueRequest

    data = parse_body(AllocateValueRequest).model_dump()
    with get_db() as db:
        try:
            result = allocate_value(
                db,
                get_family_id(),
                data['symbol'],
                data['total_value'],
                as_of=data.get('as_of'),
                ledger_id=data.get('ledger_id'),
            )
        except ValueError as e:
            logger.warning('按占比分摊失败: %s', e)
            return jsonify({'message': str(e), 'data': None, 'error_code': 1001}), 400
        db.flush()
        return jsonify({'data': result, 'message': 'ok'})
