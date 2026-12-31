# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/5/17 10:56
# File : views.py
"""资金容器 API — 基本 CRUD"""

from apiflask import APIBlueprint
from flask import abort, jsonify, request
from sqlalchemy import func

from app.core.auth import get_family_id
from app.core.constants import LEDGER_TYPE_LABELS
from app.core.database import get_db
from app.core.retry import retry_on_db_locked
from app.domains.ledgers.access import (
    current_user_id,
    get_visible_ledger_or_404,
    resolve_ledger_scope,
    visible_ledger_id_set,
)
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position, SalesInstitution
from app.domains.transactions.models import Transaction
from app.services.cash import cash_like_settle as cash_like_svc
from app.services.common.position_presenter import enrich_position_dict

# #1132 场内证券聚合：与 #1101 基金聚合并列，纯 position 级聚合，零 schema 迁移。
from app.services.family.family_member_service import member_name_map
from app.services.ledger import ledger_migration_service as migration_svc
from app.services.ledger import ledger_write_service as ledger_write_svc
from app.services.ledger.ledger_presenter import ledger_to_dict
from app.services.ledger.ledger_service import LedgerService  # noqa: E402
from app.services.ledger.ledger_summary_payload import attach_detail_cumulative_pnl, build_ledger_list_items
from app.services.position.position_aggregation import (
    DEFAULT_PAGE_SIZE,
)
from app.services.position.position_aggregation import (
    get_fund_aggregation as svc_get_fund_aggregation,
)
from app.services.position.position_aggregation import (  # noqa: E402
    get_securities_aggregation as svc_get_securities_aggregation,
)
from app.services.position.position_edit_service import apply_position_edit
from app.services.transaction.transaction_service import transaction_edit_payload
from app.services.transaction.transfer_group_service import delete_position_transactions

ledgers_bp = APIBlueprint('ledgers', __name__, url_prefix='/api/ledgers')


@ledgers_bp.get('/overview/')
def get_ledgers_overview():
    with get_db() as db:
        data = LedgerService.get_overview_stats(db, get_family_id())
        return jsonify({'data': data, 'message': 'ok'})


def _aggregation_args() -> dict:
    """解析聚合接口的公共查询参数（#1133）。

    - dimension：'product'（默认）| 'institution'。原 'app'（交易前端）维度已收敛去掉——
      其本质即销售机构、与 institution 重复；传入时静默降级为 institution，保证旧链接不报错。
    - sort：'market_value'（默认）| 'quantity' | 'name' | 'symbol' | 'return_pct'。
    - order：'desc'（默认）| 'asc'。
    - keyword：名称/代码模糊搜索。
    - fund_type：基金小类名精确筛选；'__none__' 表示筛选「未分类」。
    """
    dimension = request.args.get('dimension', 'product')
    if dimension == 'app':
        dimension = 'institution'
    if dimension not in ('product', 'institution'):
        dimension = 'product'
    return {
        'dimension': dimension,
        'sort': request.args.get('sort', 'market_value'),
        'order': request.args.get('order', 'desc'),
        'page': request.args.get('page', 1, type=int),
        'page_size': request.args.get('page_size', DEFAULT_PAGE_SIZE, type=int),
        'keyword': request.args.get('keyword', '').strip() or None,
        'fund_type': request.args.get('fund_type', '').strip() or None,
        'asset_type': request.args.get('asset_type', '').strip() or None,
    }


@ledgers_bp.get('/fund-aggregation/')
def get_fund_aggregation():
    """场外基金（含 E 账户）持仓跨账本聚合（#1101）：按产品/机构维度，供概览卡片与下钻页 /funds。"""
    with get_db() as db:
        data = svc_get_fund_aggregation(db, get_family_id(), **_aggregation_args())
        return jsonify({'data': data, 'message': 'ok'})


@ledgers_bp.get('/securities-aggregation/')
def get_securities_aggregation():
    """场内证券（股票/ETF/可转债）持仓跨账本聚合（#1132）：按产品/机构维度，供下钻页 /stocks。"""
    with get_db() as db:
        data = svc_get_securities_aggregation(db, get_family_id(), **_aggregation_args())
        return jsonify({'data': data, 'message': 'ok'})


def _ledger_type_label(ledger_type: str) -> str:
    """账户类型中文映射"""
    return LEDGER_TYPE_LABELS.get(ledger_type, ledger_type)


@ledgers_bp.get('/sales-institutions/')
def list_sales_institutions():
    """销售机构名录（AMAC 权威数据，全局共享，供账户表单下拉选择）

    只返回 is_active=True 的机构：与导入匹配逻辑一致，下架机构不可再新关联；
    已关联的历史账户不受影响（展示名仍由名录实时解析）。

    查询参数：org_types 可选（逗号分隔或重复参数），提供时仅返回命中类型
              （#1082：按账户类型过滤可见机构，如证券账户只看券商）。

    排序：默认按 pinyin_short 首字母 A→Z（缺失排最后），同音按中文名兜底；
    is_common / common_sort 仍下发供快捷筛选，但不参与默认排序（2026-11-07）。
    """
    # 兼容两种传参：逗号分隔（org_types=A,B）或重复参数（org_types=A&org_types=B）
    org_types: list[str] = []
    for raw in request.args.getlist('org_types'):
        for t in raw.split(','):
            t = t.strip()
            if t:
                org_types.append(t)

    with get_db() as db:
        query = db.query(SalesInstitution).filter(SalesInstitution.is_active.is_(True))
        if org_types:
            query = query.filter(SalesInstitution.org_type.in_(org_types))
        institutions = query.order_by(
            SalesInstitution.pinyin_short.asc().nullslast(),
            SalesInstitution.org_name.asc(),
        ).all()
        data = [
            {
                'id': institution.id,
                'org_name': institution.org_name,
                'display_name': institution.display_name,
                'org_type': institution.org_type,
                'is_common': institution.is_common,
                'common_sort': institution.common_sort,
                'pinyin_short': institution.pinyin_short,
                'pinyin_full': institution.pinyin_full,
            }
            for institution in institutions
        ]
        return jsonify({'data': data, 'message': 'ok'})


@ledgers_bp.post('/')
def create_ledger():
    """创建新账户（业务规则下沉至 ledger_write_service，#1642 A 块）.

    可见性由服务端决定（#3246）：缺省 private + 当前 user 为判定主体，客户端只能显式
    请求 shared；取值非法一律 400，不静默降级。
    """
    data = request.get_json() or {}
    family_id = get_family_id()
    visibility, owner_user_id, scope_error = resolve_ledger_scope(data, current_user_id())
    if scope_error:
        abort(400, scope_error)
    with get_db() as db:
        try:
            ledger = ledger_write_svc.create_ledger(
                db, family_id, data, visibility=visibility, owner_user_id=owner_user_id
            )
        except ledger_write_svc.LedgerWriteError as e:
            if e.error_code is None:
                abort(e.status_code, e.message)
            return jsonify({'data': None, 'message': e.message, 'error_code': e.error_code}), e.status_code
        return jsonify({'data': ledger_to_dict(ledger), 'message': 'ok'})


@ledgers_bp.get('/')
def list_ledgers():
    """获取所有账户（含摘要统计）。

    include_archived=true 时一并返回已归档账户；默认仅返回活跃账户
    （归档账户保留全部数据、仍参与收益计算，仅从日常视图默认隐藏）。
    按类型的摘要统计下沉至 LedgerService.attach_ledger_summary（#1642 A 块）。
    """
    include_archived = request.args.get('include_archived', 'false').lower() == 'true'
    with get_db() as db:
        # 可见性收口（#3246）：family 内再按 visible_ledger_ids 二次收敛，判定只经 access。
        query = db.query(Ledger).filter(
            Ledger.family_id == get_family_id(),
            Ledger.id.in_(visible_ledger_id_set(db)),
        )
        if not include_archived:
            query = query.filter(Ledger.is_active.is_(True))
        # 隐藏聚合/系统账本（如基金E账户），不出现在用户账户列表（#1101）
        query = query.filter(Ledger.is_aggregation.is_(False))
        # 默认：手动排序序号在前（NULL 视为未排序排到后面），同组内再按创建时间稳定序。
        # 前端若检测到组内存在 display_order 则以它为准；否则按持仓金额降序。
        ledgers = query.order_by(
            Ledger.display_order.is_(None),
            Ledger.display_order.asc(),
            Ledger.created_at.asc(),
        ).all()
        # 派生"最近使用时间"：每个账户最近一笔交易的确认日期（单条聚合查询，避免 N+1）
        last_used_rows = (
            db.query(Transaction.ledger_id, func.max(Transaction.confirm_date).label('last_date'))
            .filter(Transaction.family_id == get_family_id())
            .group_by(Transaction.ledger_id)
            .all()
        )
        last_used_map = {row.ledger_id: row.last_date for row in last_used_rows}
        # 归属成员称谓映射（#1173）：一次查全量贴名字，避免逐账户 join
        member_names = member_name_map(db, get_family_id())
        # 摘要统计与账户级「累计盈亏」整体下沉到 ledger_summary_payload（视图只做 HTTP 编排）
        result = build_ledger_list_items(db, get_family_id(), ledgers, last_used_map, member_names, current_user_id())
        return jsonify({'data': result, 'message': 'ok'})


@ledgers_bp.patch('/reorder/')
def reorder_ledgers():
    """对同一类型内的账户手动排序落库（#1083）。

    入参：{ ledger_type: str, ordered_ids: [int,...] }
    仅接受该家族下、且类型匹配、且属于 ordered_ids 的账户，赋 display_order = 序号(1-based)。
    客户端每次拖拽都发送该类型下的完整有序 id 列表，因此同类型要么全手动、要么全默认。
    """
    data = request.get_json(silent=True) or {}
    ledger_type = data.get('ledger_type')
    ordered_ids = data.get('ordered_ids')
    if not isinstance(ledger_type, str) or not isinstance(ordered_ids, list):
        return jsonify({'data': None, 'message': '参数错误：ledger_type 与 ordered_ids 必填', 'error_code': 1001}), 400

    with get_db() as db:
        fam = get_family_id()
        ledgers = (
            db.query(Ledger)
            .filter(
                Ledger.family_id == fam,
                Ledger.ledger_type == ledger_type,
                Ledger.id.in_(ordered_ids),
                # 可见性（#3246）：批量重排是可写路径，不可见账户不能被他人改，静默忽略（不 404）
                Ledger.id.in_(visible_ledger_id_set(db)),
            )
            .all()
        )
        owned = {led.id: led for led in ledgers}
        for idx, lid in enumerate(ordered_ids):
            matched = owned.get(lid)
            if matched is not None:
                matched.display_order = idx + 1
        db.flush()
    return jsonify({'data': None, 'message': 'ok'})


@ledgers_bp.get('/<int:ledger_id>/')
def get_ledger(ledger_id: int):
    """获取单个账户详情"""
    with get_db() as db:
        ledger = get_visible_ledger_or_404(db, ledger_id)
        if not ledger:
            abort(404, '账户不存在')
        return jsonify({'data': ledger_to_dict(ledger), 'message': 'ok'})


@ledgers_bp.patch('/<int:ledger_id>/')
def update_ledger(ledger_id: int):
    """更新账户信息（业务规则下沉至 ledger_write_service，#1642 A 块）"""
    data = request.get_json() or {}
    family_id = get_family_id()
    with get_db() as db:
        ledger = get_visible_ledger_or_404(db, ledger_id)
        if not ledger:
            abort(404, '账户不存在')
        try:
            ledger = ledger_write_svc.update_ledger(db, ledger, data, family_id)
        except ledger_write_svc.LedgerWriteError as e:
            if e.error_code is None:
                abort(e.status_code, e.message)
            return jsonify({'data': None, 'message': e.message, 'error_code': e.error_code}), e.status_code
        return jsonify({'data': ledger_to_dict(ledger), 'message': 'ok'})


@ledgers_bp.delete('/<int:ledger_id>/')
def delete_ledger(ledger_id: int):
    """删除账户，可选择同时删除关联持仓（业务规则下沉至 ledger_write_service）"""
    delete_positions = request.args.get('delete_positions', 'false').lower() == 'true'

    with get_db() as db:
        ledger = get_visible_ledger_or_404(db, ledger_id)
        if not ledger:
            abort(404, '账户不存在')
        try:
            ledger_write_svc.delete_ledger(db, ledger, delete_positions, get_family_id())
        except ledger_write_svc.LedgerWriteError as e:
            return jsonify({'data': None, 'message': e.message, 'error_code': e.error_code}), e.status_code
        return jsonify({'data': {}, 'message': 'ok'})


@ledgers_bp.post('/<int:ledger_id>/archive/')
def archive_ledger(ledger_id: int):
    """归档账户：保留全部交易/持仓/资产数据，仅置 is_active=False 从日常视图默认隐藏。

    归档后数据仍参与收益计算（计算服务默认不过滤 is_active）。与删除不同——
    有数据的账户不可删除，只能归档。无"当前账本"全局指针，归档不影响其他状态。
    """
    with get_db() as db:
        ledger = get_visible_ledger_or_404(db, ledger_id)
        if not ledger:
            abort(404, '账户不存在')
        ledger.is_active = False
        db.flush()
        db.refresh(ledger)
        return jsonify({'data': ledger_to_dict(ledger), 'message': 'ok'})


@ledgers_bp.post('/<int:ledger_id>/unarchive/')
def unarchive_ledger(ledger_id: int):
    """激活账户：is_active=True，重新出现在日常视图。"""
    with get_db() as db:
        ledger = get_visible_ledger_or_404(db, ledger_id)
        if not ledger:
            abort(404, '账户不存在')
        ledger.is_active = True
        db.flush()
        db.refresh(ledger)
        return jsonify({'data': ledger_to_dict(ledger), 'message': 'ok'})


# ────────────────────────── 账本批量迁移（两段式：预览 → 提交） ──────────────────────────
# 业务规则（三分类 / 决议 / 守恒校验 / 单事务回滚）已下沉 services.ledger_migration_service（#1606），
# 视图只保留入参解析、归属校验与响应组织；错误经 MigrationError 转统一信封。


@ledgers_bp.post('/<int:ledger_id>/migrations/preview/')
def preview_migration(ledger_id: int):
    """迁移预览（只读，不写库）：对源账本全部持仓/资产做三分类并给出守恒预估。

    用户关闭预览即无任何副作用——「回滚」由「不提交」自然实现（设计文档 §4.1）。
    """
    data = request.get_json() or {}
    target_id = data.get('target_ledger_id')
    if not target_id:
        return jsonify({'data': None, 'message': '缺少 target_ledger_id', 'error_code': 1001}), 400

    with get_db() as db:
        source = get_visible_ledger_or_404(db, ledger_id)
        target = db.query(Ledger).get(target_id)
        if not source or not target:
            return jsonify({'data': None, 'message': '账户不存在', 'error_code': 1002}), 404
        try:
            migration_svc.check_migration_target(source, target)
            payload = migration_svc.preview_migration(db, source, target, get_family_id())
        except migration_svc.MigrationError as e:
            return jsonify({'data': None, 'message': e.message}), e.status_code
        return jsonify({'data': payload, 'message': 'ok'})


@ledgers_bp.post('/<int:ledger_id>/migrations/commit/')
def commit_migration(ledger_id: int):
    """迁移提交（单事务 + 整体回滚）：按预览分类与用户决议执行写入。

    - conflict 行必须有 resolution（keep_source/keep_target/merge），缺任一条 → 400 且不写任何数据；
    - 任一异常（含守恒校验不过）→ rollback，返回 500，源数据原样（设计文档 §4.2/§6）。
    """
    data = request.get_json() or {}
    target_id = data.get('target_ledger_id')
    if not target_id:
        return jsonify({'data': None, 'message': '缺少 target_ledger_id', 'error_code': 1001}), 400

    with get_db() as db:
        source = get_visible_ledger_or_404(db, ledger_id)
        target = db.query(Ledger).get(target_id)
        if not source or not target:
            return jsonify({'data': None, 'message': '账户不存在', 'error_code': 1002}), 404
        try:
            migration_svc.check_migration_target(source, target)
            counts = migration_svc.commit_migration(
                db,
                source,
                target,
                get_family_id(),
                resolutions=data.get('resolutions') or [],
                # 跨销售机构软闸门：仅显式 true 放行（与下沉前 `is not True` 判定等价）
                allow_cross_institution=data.get('allow_cross_institution') is True,
            )
        except migration_svc.MigrationError as e:
            return jsonify({'data': None, 'message': e.message}), e.status_code

        # 响应文案属「响应组织」职责，留在视图层（计数来自服务层）
        message = (
            f'已迁移至「{target.name}」：{counts["position_count"]} 项持仓迁入、{counts["dedup_count"]} 项去重、'
            f'{counts["merged_count"]} 项合并、{counts["keep_source_count"]} 项冲突留源、{counts["asset_count"]} 项资产'
        )
        if counts['transaction_count']:
            message += f'；另归并 {counts["transaction_count"]} 笔交易'
        return jsonify({'data': counts, 'message': message})


# ────────────────────────────── 账户详情页专用接口 ──────────────────────────────


@ledgers_bp.get('/<int:ledger_id>/pending-estimate/')
def get_ledger_pending_estimate(ledger_id: int):
    """#863 2-A：账户「确认中」货基申购预估（UI 标注过渡，非账本口径）。

    二期 B1 在途状态机上线后数据源切 pending 表，路径/字段不变。
    """
    with get_db() as db:
        ledger = get_visible_ledger_or_404(db, ledger_id)
        data = LedgerService.get_pending_money_fund_estimate(db, ledger.id, get_family_id())
    return jsonify({'data': data, 'message': 'ok', 'error_code': 0})


@ledgers_bp.get('/<int:ledger_id>/summary/')
def get_ledger_summary(ledger_id: int):
    """获取单账户概览卡片数据，根据账户类型返回不同指标（当日盈亏见 today-pnl，D92）"""
    with get_db() as db:
        ledger = get_visible_ledger_or_404(db, ledger_id)
        if not ledger:
            abort(404, '账户不存在')

        data = {'ledger_type': ledger.ledger_type, 'ledger_name': ledger.name}

        if ledger.ledger_type in ('stock', 'fund', 'e_account'):
            stats = LedgerService.get_portfolio_stats(db, ledger.id)
            data.update(stats)
            data['cumulative_return'] = LedgerService.get_cumulative_return(db, ledger.id)
            # 「累计盈亏」三段：已实现/买入费走流水级（含已清仓持仓），未实现取上面的 position_pnl
            attach_detail_cumulative_pnl(db, get_family_id(), ledger, data)

            if ledger.ledger_type == 'stock':
                data['cash_balance'] = LedgerService.get_cash_balance(db, ledger)
            elif ledger.ledger_type in ('fund', 'e_account'):
                # FIX-3: 传入 ledger.id 而非 ledger.name
                money_fund = LedgerService.get_money_fund_stats(db, ledger.id)
                data.update(money_fund)

        elif ledger.ledger_type == 'bank':
            data.update(LedgerService.get_bank_stats(db, ledger.id))

        elif ledger.ledger_type == 'property':
            data.update(LedgerService.get_property_stats(db, ledger.id))

        # 类现金统计（#1137 → #3115 D1）：货基 + 逆回购 + 账户现金，口径与 XIRR 的
        # EXCLUDED_ASSET_TYPES 一致。原先只挂在 stock/fund/e_account 分支，而 G5 的
        # 「录入账户现金」入口对所有账户开放——bank 账户录完现金后 summary 响应里
        # account_cash_amount 等字段缺失，前端类现金卡读到的全是 undefined → 0 →
        # 恒判空态（真机：微众银行 id=3 录 6000 元后仍显示「本账户还没有类现金记录」）。
        # 提到分支外对所有账户类型统一出数。
        data.update(LedgerService.get_cash_like_stats(db, ledger.id, get_family_id()))

        # 「投资 / 持仓内类现金」两片划分见
        # `LedgerService.split_cash_like_allocation`（#1606 业务规则下沉 services）。
        # ⚠️ 依赖上一行写入的 money_fund_amount，必须在其**之后**执行
        # （回归网 test_in_positions_field_is_subset_of_total_market_value 抓过反序）；
        # 且只有投资分支有这张环形图口径（total_market_value 来自 get_portfolio_stats）。
        if ledger.ledger_type in ('stock', 'fund', 'e_account'):
            LedgerService.split_cash_like_allocation(data)

        return jsonify({'data': data, 'message': 'ok'})


@ledgers_bp.get('/<int:ledger_id>/positions/')
def get_ledger_positions(ledger_id: int):
    """获取账户持仓明细，支持分页与名称/代码搜索（#982）"""
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    search = request.args.get('search') or None

    with get_db() as db:
        ledger = get_visible_ledger_or_404(db, ledger_id)
        if not ledger:
            return jsonify({'data': None, 'message': '账户不存在', 'error_code': 1002}), 404
        items, total = LedgerService.get_positions_paginated(db, ledger.id, page, per_page, search=search)
        return jsonify(
            {
                'data': {
                    'items': items,
                    'total': total,
                    'page': page,
                    'per_page': per_page,
                },
                'message': 'ok',
            }
        )


@ledgers_bp.get('/<int:ledger_id>/transactions/')
def get_ledger_transactions(ledger_id: int):
    """获取账户交易记录，支持分页与名称/代码搜索（#982）"""
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    search = request.args.get('search') or None

    with get_db() as db:
        ledger = get_visible_ledger_or_404(db, ledger_id)
        if not ledger:
            return jsonify({'data': None, 'message': '账户不存在', 'error_code': 1002}), 404
        items, total = LedgerService.get_transactions_paginated(db, ledger.id, page, per_page, search=search)
        return jsonify(
            {
                'data': {
                    'items': items,
                    'total': total,
                    'page': page,
                    'per_page': per_page,
                },
                'message': 'ok',
            }
        )


@ledgers_bp.patch('/<int:ledger_id>/positions/<int:position_id>/')
def update_ledger_position(ledger_id: int, position_id: int):
    """编辑账户内持仓（配置目标 / 现价 / 备注 / 到期日 / 手工标的名称与编码）"""
    data = request.get_json() or {}
    with get_db() as db:
        ledger = get_visible_ledger_or_404(db, ledger_id)
        if not ledger:
            abort(404, '账户不存在')
        pos = (
            db.query(Position)
            .filter(
                Position.id == position_id,
                Position.ledger_id == ledger_id,  # 外键过滤
            )
            .first()
        )
        if not pos:
            abort(404, '持仓不存在或不属于该账户')

        try:
            apply_position_edit(db, pos, data)
        except ValueError as exc:
            abort(400, str(exc))
        db.flush()
        db.refresh(pos)
        return jsonify({'data': enrich_position_dict(pos), 'message': 'ok'})


@ledgers_bp.delete('/<int:ledger_id>/positions/<int:position_id>/')
@retry_on_db_locked()
def delete_ledger_position(ledger_id: int, position_id: int):
    """删除账户内持仓"""
    delete_txns = request.args.get('delete_transactions', 'false').lower() == 'true'
    with get_db() as db:
        ledger = get_visible_ledger_or_404(db, ledger_id)
        if not ledger:
            abort(404, '账户不存在')
        pos = (
            db.query(Position)
            .filter(
                Position.id == position_id,
                Position.ledger_id == ledger.id,
            )
            .first()
        )
        if not pos:
            abort(404, '持仓不存在或不属于该账户')

        if delete_txns:
            delete_position_transactions(db, pos, ledger_id=ledger.id, fallback_identity=False)
        db.delete(pos)
        db.flush()
        return jsonify({'message': 'ok', 'data': None})


@ledgers_bp.patch('/<int:ledger_id>/transactions/<int:transaction_id>/')
def update_ledger_transaction(ledger_id: int, transaction_id: int):
    """编辑账户内交易（金额/数量/价格/日期/备注，见 issue #1112，#1642 A 块）。

    - 归属类字段（ledger_id/symbol/account 等）由本入口拦截；
    - 金额类/日期/备注字段的改写、金额重算、import_hash 清空下沉至 ledger_write_service；
    - 响应体组装（含 Money 反算与 #2137 fee_breakdown）下沉至
      `transaction_service.transaction_edit_payload`，视图只做 HTTP 编排
      （#1606 视图职责边界；本文件被 check_view_thickness 冻结「只减不增」）。
    """
    data = request.get_json() or {}
    forbidden = {'id', 'ledger_id', 'symbol', 'account', 'family_id', 'created_at', 'updated_at'}
    bad = [k for k in data if k in forbidden]
    if bad:
        abort(400, f'禁止修改字段: {", ".join(sorted(bad))}')

    with get_db() as db:
        ledger = get_visible_ledger_or_404(db, ledger_id)
        if not ledger:
            abort(404, '账户不存在')
        txn = (
            db.query(Transaction)
            .filter(
                Transaction.id == transaction_id,
                Transaction.ledger_id == ledger.id,
            )
            .first()
        )
        if not txn:
            abort(404, '交易不存在或不属于该账户')

        try:
            txn = ledger_write_svc.update_ledger_transaction(db, ledger, txn, data)
        except ledger_write_svc.LedgerWriteError as e:
            if e.error_code is None:
                abort(e.status_code, e.message)
            return jsonify({'data': None, 'message': e.message, 'error_code': e.error_code}), e.status_code

        return jsonify({'data': transaction_edit_payload(txn, db), 'message': 'ok'})


# ────────────────────────────── 未归置数据（orphan）归入/清理 ──────────────────────────────


@ledgers_bp.get('/orphan/detail/')
def get_orphan_detail():
    """查询未归置数据（孤儿）明细：孤儿持仓/资产/交易清单 + 汇总（业务规则见 service）。

    前端此前只能看到汇总数字（N 个持仓、合计 ¥X），无法定位具体是哪些数据；
    本接口补齐明细，孤儿判定与归入/清理完全一致（ledger_id 为空或不在当前家庭
    有效账户 id 集合内），保证「明细展示 → 归入/清理」所见即所得。
    """
    with get_db() as db:
        payload = migration_svc.build_orphan_detail(db, get_family_id())
    return jsonify({'data': payload, 'message': 'ok'})


@ledgers_bp.post('/orphan/migrations/')
def migrate_orphan_data():
    """将未归置数据（孤儿持仓/资产/交易）归入指定账户"""
    data = request.get_json() or {}
    target_id = data.get('target_ledger_id')
    if not target_id:
        return jsonify({'data': None, 'message': '缺少 target_ledger_id', 'error_code': 1001}), 400

    with get_db() as db:
        target = get_visible_ledger_or_404(db, target_id)
        try:
            counts = migration_svc.migrate_orphan_data(db, target, get_family_id())
        except migration_svc.MigrationError as e:
            return jsonify({'data': None, 'message': e.message}), e.status_code
        # 文案在会话内取 target.name（服务层已提交，对象过期后需会话存活才能懒加载）
        return jsonify(
            {
                'data': counts,
                'message': f'已将 {counts["total"]} 项未归置数据归入「{target.name}」',
            }
        )


@ledgers_bp.delete('/orphan/')
def delete_orphan_data():
    """清理所有未归置数据（孤儿持仓/资产/交易）"""
    with get_db() as db:
        counts = migration_svc.delete_orphan_data(db, get_family_id())
    total = counts['position_count'] + counts['asset_count'] + counts['transaction_count']
    return jsonify(
        {
            'data': counts,
            'message': f'已清理 {total} 项未归置数据',
        }
    )


# ────────────────────────────── 类现金：逆回购到期回款（#3087 / D114）─────────────────────────


@ledgers_bp.post('/<int:ledger_id>/cash-like/reverse-repo/settle/')
@retry_on_db_locked()
def settle_reverse_repo_flow(ledger_id: int):
    """把一笔逆回购结清：写一条回款流水（本金）+ 可选的利息流水（口径见 D114）。

    参数：`symbol`、`settle_date`、`interest`（利息，元）、`transaction_id`（买入流水 id，多笔未回款时必须点名）。
    金额恒等于该笔在途本金（整笔结清），不提供任意金额/方向——详见 `services/cash/cash_like_settle.py`。
    """
    try:
        payload = cash_like_svc.parse_settle_request(request.get_json() or {})
    except cash_like_svc.SettleError as e:
        return jsonify({'data': None, 'message': e.message, 'error_code': 1001}), e.status_code

    with get_db() as db:
        ledger = get_visible_ledger_or_404(db, ledger_id)
        try:
            result = cash_like_svc.settle_reverse_repo(db, family_id=get_family_id(), ledger_id=ledger.id, **payload)
        except cash_like_svc.SettleError as e:
            return jsonify({'data': None, 'message': e.message, 'error_code': 1001}), e.status_code
        return jsonify({'data': result, 'message': cash_like_svc.settle_message(result)})
