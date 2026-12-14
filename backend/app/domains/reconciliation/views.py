# -*- coding: utf-8 -*-
"""统一对账 API（#1232 / P1）。

域 B（持仓快照一致性对账）的核心端点：
- POST /api/reconciliation/run/          触发一次对账（域 B 数量差异 + 孤儿检测）
- GET  /api/reconciliation/discrepancies/ 列出当前活跃差异
- POST /api/reconciliation/discrepancies/<id>/ignore/  忽略（临时/永久）

域 D（跨账本重复交易，#2151）：
- GET    /api/reconciliation/ghost-duplicates/                     列出未忽略的重复组（实时派生）
- POST   /api/reconciliation/ghost-duplicates/<fingerprint>/ignore/ 忽略（幂等）
- DELETE /api/reconciliation/ghost-duplicates/<fingerprint>/ignore/ 撤销忽略
- GET    /api/reconciliation/ghost-duplicates/ignored/             已忽略清单（可撤销）

域 E（红利税提醒，#541）：
- GET    /api/reconciliation/dividend-tax/                        列出「哪笔分红还没记扣税 / 扣税比例异常」
- POST   /api/reconciliation/dividend-tax/record/                 一键补记一笔红利税（幂等）

域 F（可转债转股候选，#3644；入账口径见 #3607）：
- GET    /api/reconciliation/bond-conversions/                        列出待确认的转股候选（实时派生，减掉已忽略）
- POST   /api/reconciliation/bond-conversions/apply/                   确认「是转股」→ 按账面价值结转（幂等：成组后不再出现）
- POST   /api/reconciliation/bond-conversions/<bond>/<stock>/ignore/   确认「不是转股」→ 记幂等忽略
- DELETE /api/reconciliation/bond-conversions/ignored/<id>/           撤销忽略
- GET    /api/reconciliation/bond-conversions/ignored/                已忽略清单（可撤销）

域 B 算法（设计文档 §6.1）：
    理论持仓 = 期初快照份额 + 期后流水净变化（confirm_date > snapshot_date）
    差异     = 实际持仓（positions.quantity）− 理论持仓
    检测范围：该 (ledger_id, symbol) 在 transactions 有记录才纳入；纯快照无流水则 skip。
"""

import json
from datetime import datetime

from apiflask import APIBlueprint
from flask import abort, jsonify, request

from app.core.auth import get_family_id
from app.core.database import user_session
from app.domains.reconciliation.models import AdjustmentLog, ReconciliationDiscrepancy
from app.services.bond_conversion_candidates import (
    ignore_pair,
)
from app.services.bond_conversion_candidates import (
    list_ignores as list_bond_conversion_ignores,
)
from app.services.bond_conversion_candidates import (
    list_visible_candidates as list_bond_conversion_candidates,
)
from app.services.bond_conversion_candidates import (
    undo_ignore_by_id as undo_bond_conversion_ignore,
)
from app.services.bond_conversion_carryover import apply_carryover
from app.services.dividend_tax_service import ack_from_payload, record_tax_from_payload, revoke_from_payload
from app.services.ghost_duplicate_service import (
    ignore_group,
    list_ignores,
    scan_visible_groups,
    undo_ignore,
    undo_ignore_by_id,
)
from app.services.reconciliation_consistency import get_ledger_snapshot_consistency
from app.services.reconciliation_query import (
    list_active_discrepancies,
    list_dividend_tax_payload,
    serialize_discrepancies,
)
from app.services.reconciliation_service import apply_decision
from app.services.reconciliation_service import run_reconciliation as run_reconciliation_service

bp = APIBlueprint('reconciliation', __name__, url_prefix='/api/reconciliation')


@bp.post('/adjustments/')
def apply_adjustment():
    """就地补充/调整裁决（§5.4 / P2）：生成调整凭证 + 审计日志。

    body:
        kind: increment（默认，补一笔）| set（改数量成本）| anchor（以持仓现值写锚点）
              | recompute（按流水重算份额）
        op_type: buy|sell|deposit|withdraw（increment 必填）
        discrepancy_id: 可选，关联差异（补录后重算，没轧平则仍留在待办队列）
        reason / operator: 可选；其余字段透传给汇点（symbol/ledger_id/quantity/...）

    语义分派（不新建调整表）：
        increment → 买卖汇点（Transaction+Position）| set → upsert_from_holding（不建流水）
        anchor → 写人工锚点 | recompute → 按流水覆写持仓份额（只改持仓，不建流水）
    """
    payload = request.get_json(silent=True)
    if payload is None:
        payload = {}
    elif not isinstance(payload, dict):
        abort(400, description='请求体必须是 JSON 对象')
    # increment 必须明确操作类型（buy/sell/deposit/withdraw），避免隐式回退 'buy' 掩盖调用方漏传（AI review #8）
    kind = payload.get('kind', 'increment')
    # symbol 只对按标的定位的动作必需：anchor / recompute 以差异行为依据（前端不传，无条件要求会必 400）
    if kind in ('increment', 'set') and not payload.get('symbol'):
        abort(400, description='缺少 symbol')
    if kind == 'increment' and not payload.get('op_type'):
        abort(400, description='缺少 op_type（increment 模式必填）')
    family_id = get_family_id()
    with user_session() as db:
        try:
            result = apply_decision(db, family_id, payload)
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': result, 'message': 'ok'})


@bp.post('/run/')
def run_reconciliation():
    """触发一次对账（域 B 默认；域 C 为导入后自动触发）。

    body: { domain: 'B' | 'C' }（默认 B）。
    """
    body = request.get_json(silent=True)
    if body is None:
        body = {}
    elif not isinstance(body, dict):
        abort(400, description='请求体必须是 JSON 对象')
    domain = body.get('domain', 'B')
    if domain not in ('B', 'C'):
        abort(400, description=f'支持域 B/C 对账，收到 domain={domain!r}')
    family_id = get_family_id()
    with user_session() as db:
        try:
            run, created = run_reconciliation_service(db, family_id, domain=domain)
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify(
            {
                'data': {
                    'run_id': run.id,
                    'domain': run.domain,
                    'data_date': run.data_date.isoformat() if run.data_date else None,
                    'summary': _parse_summary(run.summary_json),
                    'created': created,
                },
                'message': 'ok',
            }
        )


@bp.get('/discrepancies/')
def list_discrepancies():
    """列出当前家庭活跃差异（可按域/状态筛；支持分页）。

    分页参数：page / page_size（AI review：大数据量下未分页有性能风险）。
    未传 page_size 时返回全部（保持旧行为，前端工作台默认拉全量）。
    """
    family_id = get_family_id()
    with user_session() as db:
        items, total = list_active_discrepancies(
            db,
            family_id,
            domain=request.args.get('domain'),
            status=request.args.get('status'),
            page=request.args.get('page', type=int),
            page_size=request.args.get('page_size', type=int),
        )
        return jsonify({'data': serialize_discrepancies(db, family_id, items), 'total': total, 'message': 'ok'})


@bp.post('/discrepancies/<int:discrepancy_id>/ignore/')
def ignore_discrepancy(discrepancy_id: int):
    """忽略一条差异（临时或永久）。

    body: { permanent: bool, reason: str? }
    - permanent=false（默认）：status='ignored', is_permanent=false（下期 run 重置 pending）
    - permanent=true：is_permanent=true（永久静默，可撤销）
    写 adjustment_logs 审计（用户主动操作，§5.5）。
    """
    body = request.get_json(silent=True)
    if body is None:
        body = {}
    elif not isinstance(body, dict):
        abort(400, description='请求体必须是 JSON 对象')
    permanent = body.get('permanent', False) is True
    reason = body.get('reason')
    family_id = get_family_id()
    with user_session() as db:
        d = (
            db.query(ReconciliationDiscrepancy)
            .filter(ReconciliationDiscrepancy.id == discrepancy_id, ReconciliationDiscrepancy.family_id == family_id)
            .first()
        )
        if not d:
            abort(404, '差异不存在或无权访问')
        before = {
            'status': d.status,
            'is_permanent': d.is_permanent,
            'diff': d.diff,
            'symbol': d.symbol,
        }
        d.status = 'ignored'
        d.is_permanent = permanent
        d.ignored_reason = reason
        d.ignored_at = datetime.utcnow()
        # 审计日志（仅用户主动操作）
        db.add(
            AdjustmentLog(
                family_id=family_id,
                discrepancy_id=d.id,
                run_id=d.last_run_id,
                action='ignore_permanent' if permanent else 'ignore_temporary',
                before_json=json.dumps(before, ensure_ascii=False),
                reason=reason,
                operator=body.get('operator'),
            )
        )
        db.flush()
        return jsonify({'data': {'id': d.id, 'status': d.status, 'is_permanent': d.is_permanent}, 'message': 'ok'})


@bp.get('/ledger-consistency/')
def ledger_consistency():
    """账户持仓快照一致性（只读、按需检查，#1133 §4 温柔提醒数据源）。

    返回各 (ledger_id, symbol) 的快照日 vs 流水推演差异明细，供前端轻量提示
    （账户列表角标 / 账本详情页 banner），不写 discrepancies 表
    （那是工作台域 B 对账的落点）。纯快照模式（无流水）由 service 层跳过，不误报。
    """
    family_id = get_family_id()
    ledger_id = request.args.get('ledger_id', type=int)
    with user_session() as db:
        items = get_ledger_snapshot_consistency(db, family_id, ledger_id)
        return jsonify({'data': {'items': items}, 'message': 'ok'})


@bp.get('/ghost-duplicates/')
def list_ghost_duplicates():
    """域 D：跨账本疑似重复交易组（实时派生，减掉已忽略）。

    数据源是 `services.summary_service.scan_cross_ledger_duplicates`——
    它归 summary 域只是历史落点，**定性本身是对账**（后端注释自带：
    「本扫描在 family 级识别同一笔交易疑似出现在多个账本」）。故列表挂在
    `/api/reconciliation/` 下，A/B/C/D 四域的入口与忽略语义统一在这里。
    """
    family_id = get_family_id()
    with user_session() as db:
        groups = scan_visible_groups(db, family_id)
        ignored_count = len(list_ignores(db, family_id))
        return jsonify({'data': {'groups': groups, 'ignored_count': ignored_count}, 'message': 'ok'})


@bp.get('/ghost-duplicates/ignored/')
def list_ghost_duplicate_ignores():
    """域 D：已忽略清单（撤销入口的数据源）。

    ⚠️ 必须注册在 `/<fingerprint>/ignore/` **之前**的同层，且路径段固定为
    `ignored` —— Flask 的 `<fingerprint>` 是字符串转换器（接受任意非斜杠串），
    若顺序反了 `/ghost-duplicates/ignored/` 会被前者吃掉。此处顺序已固定。
    """
    family_id = get_family_id()
    with user_session() as db:
        return jsonify({'data': list_ignores(db, family_id), 'message': 'ok'})


@bp.post('/ghost-duplicates/<fingerprint>/ignore/')
def ignore_ghost_duplicate(fingerprint: str):
    """忽略一组跨账本重复（幂等）。

    body: { reason: str?, operator: int? }
    幂等语义：同一指纹重复忽略不报错（前端刷新 / 重放安全）。
    上限：单家庭 `MAX_IGNORES_PER_FAMILY` 条，超出回 400 并提示先撤销。
    """
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        abort(400, description='请求体必须是 JSON 对象')
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = ignore_group(db, family_id, fingerprint, reason=body.get('reason'), operator=body.get('operator'))
        except ValueError as e:
            return jsonify({'data': None, 'message': str(e), 'error_code': 1001}), 400
        return jsonify({'data': data, 'message': 'ok'})


@bp.delete('/ghost-duplicates/ignored/<int:ignore_id>/')
def undo_ghost_duplicate_ignore(ignore_id: int):
    """按记录 id 撤销忽略（已忽略清单页用）。

    为什么有 id 版而不是只留指纹版：清单页拿到的就是行（含 id 与人类可读摘要），
    让前端为撤销再去拼指纹（64 位十六进制）是把内部实现推给 UI。
    幂等：不存在的记录返回 deleted=False，不报 404 —— 撤销一个「已经撤销过」的目标，
    用户的意图已经达成，报错只会制造无意义红字。
    """
    family_id = get_family_id()
    with user_session() as db:
        deleted = undo_ignore_by_id(db, family_id, ignore_id)
        return jsonify({'data': {'deleted': deleted}, 'message': 'ok'})


@bp.delete('/ghost-duplicates/<fingerprint>/ignore/')
def undo_ghost_duplicate_ignore_by_fingerprint(fingerprint: str):
    """按指纹撤销忽略（幂等，语义同 id 版）。"""
    family_id = get_family_id()
    with user_session() as db:
        deleted = undo_ignore(db, family_id, fingerprint)
        return jsonify({'data': {'deleted': deleted}, 'message': 'ok'})


@bp.get('/bond-conversions/')
def list_bond_conversions():
    """域 F：待确认的转股候选（实时派生，减掉已忽略）。

    数据源是 `services.bond_conversion_candidates.scan_candidates`：把同日同账本的
    `withdraw` + `deposit` 配对，逐对跑 `plan_carryover` 的面值守恒判据。
    判据只有一份——这里不另算容差（#3608 的教训：同一判断两套容差，
    落在缝隙里的数据两侧都看不见）。

    只读：本端点不写任何表，用户不点确认就等于什么都没发生。
    """
    family_id = get_family_id()
    with user_session() as db:
        candidates = list_bond_conversion_candidates(db, family_id)
        ignored_count = len(list_bond_conversion_ignores(db, family_id))
        return jsonify({'data': {'candidates': candidates, 'ignored_count': ignored_count}, 'message': 'ok'})


@bp.get('/bond-conversions/ignored/')
def list_bond_conversion_ignored():
    """域 F：已忽略清单（撤销入口的数据源）。"""
    family_id = get_family_id()
    with user_session() as db:
        return jsonify({'data': list_bond_conversion_ignores(db, family_id), 'message': 'ok'})


@bp.post('/bond-conversions/apply/')
def apply_bond_conversion():
    """域 F：确认「是转股」→ 按 `book_value_carryover` 结转（#3607 的 `apply_carryover`）。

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
    """域 F：确认「不是转股」→ 记幂等忽略（下次扫描不再提示）。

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
    """域 F：撤销忽略（幂等：已不存在返回 deleted=False，不报 404）。

    函数名与 service 的 `undo_ignore_by_id` 刻意不同：视图层若与导入名同名，
    函数体内那次调用会解析到**自己**（局部/模块名遮蔽），递归到 `TypeError`。
    """
    family_id = get_family_id()
    with user_session() as db:
        deleted = undo_bond_conversion_ignore(db, family_id, ignore_id)
        return jsonify({'data': {'deleted': deleted}, 'message': 'ok'})


@bp.get('/dividend-tax/')
def list_dividend_tax_pending():
    """域 E：红利税待办清单（#541；2026-11-08 按「是否已卖出」重做分诊）。

    `status` 四种，只有前两种进待办，后两种只回计数供前端折叠说明：

    - `待核对`：已卖出、持股 ≤1 年、却没配到扣税流水（漏导入 / 券商未扣）；
    - `已记-比例异常`：配到了，但金额超过分红的 20%（红利税上限）；
    - `暂不扣税`：分红日之后还没卖出过——101 号文派息时暂不扣缴，此刻无税是法定的；
    - `依法免税`：已卖出，但持股明显超过 1 年。

    口径与制度依据见 `services/dividend_tax_scan` 与 `dividend_tax_service`。
    """
    with user_session() as db:
        data = list_dividend_tax_payload(db, get_family_id())
    return jsonify({'data': data, 'message': 'ok'})


@bp.post('/dividend-tax/record/')
def record_dividend_tax():
    """补记一笔红利税流水（#541，幂等）。

    body: { symbol, amount_cents?, amount?, tax_on?, account_name? }

    - `amount_cents` 与 `amount`（元）二选一，前端传元更自然；
    - `tax_on` 缺省今天。同标的同一天重复提交 ⇒ 返回既有那笔，不报错、不重复记
      —— 这是「不能双重记账」这条要求的落点。

    为什么不放在通知里直接写：通知是「提醒」，记账是「用户动作」。
    两者合一时点一次按钮就悄悄改了账，用户再也分不清哪笔是自己记的。
    金额/日期口径与落库都交给 `dividend_tax_service.record_tax_from_payload`（视图只做编排）。
    """
    payload = request.get_json(silent=True)
    if payload is None:
        payload = {}
    elif not isinstance(payload, dict):
        abort(400, description='请求体必须是 JSON 对象')
    if not str(payload.get('symbol') or '').strip():
        abort(400, description='缺少 symbol')

    family_id = get_family_id()
    with user_session() as db:
        try:
            data = record_tax_from_payload(db, family_id, payload)
        except ValueError as e:
            abort(400, description=str(e))
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/dividend-tax/ack/')
@bp.post('/dividend-tax/ack/revoke/')
def dividend_tax_ack():
    """确认（`/ack/`）或撤销（`/ack/revoke/`）「这笔分红确实没有税」，两者都幂等（域 E）。

    参数 `symbol` + `dividend_on`；`account_name` 必须回传，它参与身份匹配。
    为什么不记 0 元扣税：见 `dividend_tax_service.ack_dividend_tax` 的 docstring。
    """
    handler = revoke_from_payload if request.path.endswith('/revoke/') else ack_from_payload
    with user_session() as db:
        try:
            data = handler(db, get_family_id(), request.get_json(silent=True) or {})
        except ValueError as e:
            abort(400, description=str(e))
        return jsonify({'data': data, 'message': 'ok'})


def _parse_summary(raw: str | None) -> dict:
    """解析 run.summary_json（字符串 JSON），失败返回空。"""
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return {}
