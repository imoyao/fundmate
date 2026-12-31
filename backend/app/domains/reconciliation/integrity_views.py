# -*- coding: utf-8 -*-
"""#2866 悬空 position_id 引用 / #2875 缺账本孤儿流水的只读暴露与受控回补（对账域 F/G）。

## 为什么单独一个 blueprint

``views.py`` 在 ``scripts/check_view_thickness.py`` 的基线里冻结为 390 行（只减不增）。
本域新增 16 个端点全是 HTTP 编排（业务规则全在 services 层：
``dangling_ref_service.py`` / ``orphan_ledger_service.py`` /
``dangling_ref_remediation_service.py`` / ``dangling_ref_rebuild_service.py``），与域 B/C/D/E 的既有端点
没有共享状态，故按域内子模块拆成独立 blueprint，而不是把既有视图压榨到基线以下、
也不是重取基线。``VIEWS_GLOB = backend/app/domains/*/views.py`` 不匹配本文件是守卫的
既有口径，**不是**绕过「业务规则下沉 services」这条约束：本文件不含任何 ORM 查询与业务判定。

## 安全边界（与 services 模块 docstring 同源）

``transactions.position_id`` 无外键，历史「清仓删行」留下指向已删除持仓的流水
（真库实测 637 条）。自动修复不安全：从流水派生份额可能把 9000 份改成 48300 份。
#2875 的 26 笔 ``ledger_id IS NULL`` 流水 symbol 全空，夜间回填 job 第一步即按
``no_identity`` 跳过（判据不看 ledger_id），故补账本不会触发自动重挂、不改份额。
#2866 后续另补 6 个端点让 532 条 blocked 数据可处置：补全只填空值（symbol /
trade_date），删除要求后端硬校验 ``confirm is True`` 且 ``confirm_phrase == '删除'``，
删除前把完整行快照写进审计日志以便精确恢复。

因此四组端点都遵守：
- ``GET`` 只读，不改任何数据；
- ``POST /reattach/`` / ``POST /orphan-ledger/backfill/`` / ``POST /enrich/`` 只在
  用户显式指定时写，**绝不重算份额**（分别只改 position_id / ledger_id / 空字段）；
  ``POST /delete/`` 二次确认后物理删除，也绝不改动现存持仓份额；
- ``POST /rebuild/`` 是唯一**会新建持仓行**的端点：份额与成本由这一组流水派生（没有
  持仓行可改），仍要求二次确认、仍留审计与撤销；
- 每次写入都记 ``adjustment_logs``，可凭 ``log_id`` 撤销。

#3089「归置」沿用同一套边界：``POST /orphan-coverage/`` 与 ``/undo/``
只 UPDATE ``transactions.covered_position_id`` 一列，不改 ``position_id`` /
金额 / 账本、不重算份额、不删流水，归置与撤销都留审计日志。
"""

from apiflask import APIBlueprint
from flask import abort, jsonify, request

from app.core.auth import get_family_id
from app.core.database import user_session
from app.services import unowned_reattach_service as unowned_reattach_svc
from app.services.dangling import dangling_ref_mislink_service as mislink_svc
from app.services.dangling import dangling_ref_settle_service as settle_svc
from app.services.dangling import dangling_ref_unowned_service as unowned_svc
from app.services.dangling.dangling_ref_rebuild_service import (
    preview_rebuild,
    preview_rebuild_batch,
    rebuild_batch,
    rebuild_position,
    undo_rebuild,
    undo_rebuild_batch,
)
from app.services.dangling.dangling_ref_remediation_service import (
    delete_transactions,
    enrich_transactions,
    preview_delete,
    preview_enrichment,
    undo_delete,
    undo_enrichment,
)
from app.services.dangling.dangling_ref_service import (
    preview_reattach,
    reattach_transactions,
    scan_dangling_refs,
    undo_reattach,
)
from app.services.dividend.dividend_evidence_audit import (
    preview_recompute as preview_dividend_recompute_svc,
)
from app.services.dividend.dividend_evidence_audit import (
    recompute_dividends,
    scan_dividend_evidence_gaps,
)
from app.services.dividend.dividend_evidence_audit import (
    undo_recompute as undo_dividend_recompute,
)
from app.services.orphan import orphan_coverage_service as coverage_svc
from app.services.orphan.orphan_ledger_service import (
    backfill_orphan_ledgers,
    scan_orphan_ledgers,
    undo_backfill,
)
from app.services.position.position_share_audit import scan_disproved_shares

bp = APIBlueprint('reconciliation_integrity', __name__, url_prefix='/api/reconciliation')


@bp.get('/dangling-refs/')
def list_dangling_refs():
    """列出当前家庭 position_id 悬空的流水（只读，域 F）。

    按 (ledger_id, symbol or '') 分组，附净额 / 同 ledger 候选持仓 / 风险 flags /
    按 created_at 聚簇的导入批次，以及全局的空 symbol / 空 trade_date 计数。
    所有 quantity 字段为「份」、amount 为「元」（服务层已换算，见其 docstring）。
    """
    family_id = get_family_id()
    with user_session() as db:
        return jsonify({'data': scan_dangling_refs(db, family_id), 'message': 'ok'})


@bp.get('/dangling-refs/preview/')
def preview_dangling_reattach():
    """回补前预览（**纯只读，绝不写库**）。

    query: ``transaction_ids=1,2&target_position_id=9``
    ``quantity_if_recomputed`` 是「目标持仓现存份额 + 本批流水净额」的保守预估，
    用于让用户看清「如果将来手动重算会怎样」；系统本身不会重算。
    ``safe=false`` 只表示数据不自洽（净额 / 代码 / 账户不一致），**不阻止回补**，
    warnings 里逐条写明原因，由用户知情后决定。
    """
    raw_ids = request.args.get('transaction_ids', '')
    target_position_id = request.args.get('target_position_id', type=int)
    if target_position_id is None:
        abort(400, description='缺少或非法的 target_position_id')
    ids = _parse_transaction_ids_arg(raw_ids)
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = preview_reattach(db, family_id, ids, target_position_id)
        except ValueError as e:
            abort(400, description=str(e))
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/dangling-refs/reattach/')
def reattach_dangling_refs():
    """把一批悬空流水挂回用户显式指定的目标持仓（只改指针，不重算份额）。

    body: ``{ transaction_ids: int[], target_position_id: int, reason?: str }``
    ``recompute`` 若为 true 一律 400：全量派生重算会改份额、不可逆且带清仓复活 /
    删行副作用，不属于「安全的二次回补」，需要用户到持仓页手动执行。

    事务边界：全部校验与写入都在单个 ``user_session()`` 里，服务层只 flush、
    抛 ``ValueError`` 转 400，请求 teardown 收到异常会 rollback。
    """
    body = request.get_json(silent=True)
    if body is None:
        body = {}
    elif not isinstance(body, dict):
        abort(400, description='请求体必须是 JSON 对象')
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = reattach_transactions(
                db,
                family_id,
                transaction_ids=body.get('transaction_ids'),
                target_position_id=body.get('target_position_id'),
                reason=body.get('reason'),
                recompute=body.get('recompute', False),
                operator=body.get('operator'),
            )
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/dangling-refs/undo/')
def undo_dangling_reattach():
    """撤销一次回补（body: ``{ log_id: int }``）。

    仅当 txn 当前 position_id 仍等于 after 值才恢复（幂等）；每次撤销另写一条
    ``dangling_ref_undo`` 留痕。服务层对历史 ``recompute=true`` 日志仍保留拒绝分支
    （防御旧数据），但本版本不会再产生这类日志。
    """
    body = request.get_json(silent=True)
    if body is None:
        body = {}
    elif not isinstance(body, dict):
        abort(400, description='请求体必须是 JSON 对象')
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = undo_reattach(db, family_id, body.get('log_id'))
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


# ── #2866 后续：blocked 数据的「补全信息 / 显式删除」（域 F，6 个端点）────────


@bp.get('/dangling-refs/enrich-preview/')
def preview_dangling_enrichment():
    """补全前预览（**纯只读**）。

    query: ``transaction_ids=1,2&symbol=600519&trade_date=2026-11-07``
    返回哪些字段会被补、补完后有没有同账本同标的的现存持仓可挂回。
    """
    ids = _parse_transaction_ids_arg(request.args.get('transaction_ids', ''))
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = preview_enrichment(
                db,
                family_id,
                ids,
                symbol=request.args.get('symbol'),
                trade_date=request.args.get('trade_date'),
            )
        except ValueError as e:
            abort(400, description=str(e))
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/dangling-refs/enrich/')
def enrich_dangling_refs():
    """补全空字段（body: ``{ transaction_ids, symbol?, trade_date?, reason?, confirm }``）。

    只补 ``symbol`` / ``trade_date`` 的空值，已有值不覆盖；只改流水列、不碰份额。
    ``confirm`` 必须为 true（后端硬校验），写 ``dangling_ref_enrich`` 审计日志。
    """
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = enrich_transactions(
                db,
                family_id,
                transaction_ids=body.get('transaction_ids'),
                symbol=body.get('symbol'),
                trade_date=body.get('trade_date'),
                reason=body.get('reason'),
                operator=body.get('operator'),
                confirm=body.get('confirm', False),
            )
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/dangling-refs/enrich-undo/')
def undo_dangling_enrichment():
    """撤销一次补全（body: ``{ log_id: int }``），仅恢复未被后续改动的行。"""
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = undo_enrichment(db, family_id, body.get('log_id'))
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


@bp.get('/dangling-refs/delete-preview/')
def preview_dangling_delete():
    """删除前预览（**纯只读**）。query: ``transaction_ids=1,2``。

    展示将删除的记录、金额合计与完整快照列数；不删行、不写日志。
    """
    ids = _parse_transaction_ids_arg(request.args.get('transaction_ids', ''))
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = preview_delete(db, family_id, ids)
        except ValueError as e:
            abort(400, description=str(e))
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/dangling-refs/delete/')
def delete_dangling_refs():
    """显式删除悬空流水（body: ``{ transaction_ids, reason?, confirm, confirm_phrase }``）。

    后端硬校验 ``confirm is True`` 且 ``confirm_phrase == '删除'``；删除前把**完整行快照**
    写进 ``adjustment_logs.before_json``，可凭 ``log_id`` 精确恢复。删除会影响已实现盈亏
    与收益统计，但不改动现存持仓份额（悬空行的持仓已不存在、无归属行本来就没挂持仓）。
    ``#3126`` 起无归属行（position_id 为空）同样在可删范围。
    """
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = delete_transactions(
                db,
                family_id,
                transaction_ids=body.get('transaction_ids'),
                reason=body.get('reason'),
                operator=body.get('operator'),
                confirm=body.get('confirm', False),
                confirm_phrase=body.get('confirm_phrase'),
            )
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/dangling-refs/delete-undo/')
def undo_dangling_delete():
    """撤销一次删除（body: ``{ log_id: int }``），按完整快照逐行恢复。

    若某个原 id 已被新流水占用则跳过、绝不覆盖；幂等且每次留痕。
    """
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = undo_delete(db, family_id, body.get('log_id'))
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


# ── 按流水重建持仓（域 F 的第三条写路径）：预览 / 重建 / 撤销 ────────────────────
# 适用场景：持仓行被旧版「整笔卖出删行」物理删除、买入流水还在（真库 637 条悬空
# 引用里的一部分）。既有两条路都救不了它——「回补关联」只认现存候选持仓，
# 「补全信息」只改 symbol / trade_date。业务口径全在 services 层。


@bp.get('/dangling-refs/rebuild-preview/')
def preview_dangling_rebuild():
    """重建前预览（**纯只读**）。query: ``transaction_ids=1,2``。

    返回将建出的份额 / 成本 / 账本 / 日期区间、可否重建及不可重建的可执行原因。
    """
    ids = _parse_transaction_ids_arg(request.args.get('transaction_ids', ''))
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = preview_rebuild(db, family_id, ids)
        except ValueError as e:
            abort(400, description=str(e))
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/dangling-refs/rebuild/')
def rebuild_dangling_position():
    """按流水重建持仓并把这一组流水挂回去。

    body: ``{ transaction_ids, reason?, operator?, confirm }``；``confirm`` 必须是布尔
    ``true``（后端硬校验）。重建出的持仓份额 / 成本由流水派生，写前写后各留一条审计快照，
    可凭 ``log_id`` 撤销。
    """
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = rebuild_position(
                db,
                family_id,
                transaction_ids=body.get('transaction_ids'),
                reason=body.get('reason'),
                operator=body.get('operator'),
                confirm=body.get('confirm', False),
            )
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/dangling-refs/rebuild-undo/')
def undo_dangling_rebuild():
    """撤销一次重建（body: ``{ log_id: int }``）：流水回到原悬空状态、新持仓删掉。

    仅当持仓份额 / 成本与流水归属都还是重建时那一份才真正回滚；否则 ``skipped=1``
    并给 ``skip_reason``（例如用户已经补录了卖出），绝不抹掉后来的业务事实。
    """
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = undo_rebuild(db, family_id, body.get('log_id'))
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


# ── 批量重建：与上面三件套一一对应，只是把「一组」换成「一次多组」 ──────────────
# 真库 rebuild 阶段实测 90 组（2026-11-14），逐组点 = 180 次往返。批量**不新增写路径**：
# 每组仍走 `rebuild_position`（同一份 plan、同一条审计日志），只是收在一次请求里。


@bp.get('/dangling-refs/rebuild-batch-preview/')
def preview_dangling_rebuild_batch():
    """批量重建预览（**纯只读**，无参数）：枚举全部悬空组，逐组给出将建出的持仓。

    与 ``/rebuild-preview/`` 同一份 plan，只是把「一组」换成「全部组」。不可重建的组
    照常返回并带 ``block_reason``——服务端不替用户筛，前端要能摊开说明为什么跳过。
    """
    family_id = get_family_id()
    with user_session() as db:
        return jsonify({'data': preview_rebuild_batch(db, family_id), 'message': 'ok'})


@bp.post('/dangling-refs/rebuild-batch/')
def rebuild_dangling_position_batch():
    """批量按流水重建持仓（body: ``{ groups: [[txn_id...], ...], reason?, operator?, confirm }``）。

    逐组重新 plan：业务上不可重建的组进 ``skipped``（带原话原因），其余照常建成；
    ``confirm`` 必须是布尔 ``true``（后端硬校验）。每组一条审计日志，凭 ``log_ids``
    可整批撤销。除 ``ValueError`` 外的异常整批回滚。
    """
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = rebuild_batch(
                db,
                family_id,
                groups=body.get('groups'),
                reason=body.get('reason'),
                operator=body.get('operator'),
                confirm=body.get('confirm', False),
            )
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/dangling-refs/rebuild-batch-undo/')
def undo_dangling_rebuild_batch():
    """批量撤销重建（body: ``{ log_ids: int[] }``）：逐条回滚，单条失败不影响其余。

    每条都走 ``undo_rebuild`` 的同一份「期间有没有被改过」判据；被改过的那条
    ``skipped=1`` 并给 ``skip_reason``，绝不抹掉后来的业务事实。
    """
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = undo_rebuild_batch(db, family_id, body.get('log_ids'))
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


# ── 挂错标的（position_id 指向别的标的的现存持仓）：检出 / 改挂 / 撤销 ──────────
# 既有的两条修法都够不到它：「回补关联」与「按流水重建持仓」的前置都要求
# `position_id` 悬空（持仓行不存在），而这里持仓**存在**、只是标的对不上。
# 业务口径全在 services 层（dangling_ref_mislink_service）。


@bp.get('/dangling-refs/mislinked/')
def list_mislinked_refs():
    """列出 position_id 指向**别的标的**现存持仓的流水（只读，域 F 新阶段）。

    组的形状与 `/dangling-refs/` 兼容，另有 ``mislinked`` / ``fix_mode`` /
    ``wrong_positions`` 三个字段说明「这笔现在挂在哪、怎么改」。
    判据比的是归一后的**证券代码**，不是含交易场所的 ``symbol_norm``——
    后者会把「同一代码、场内/场外标注不一致」误报成挂错标的。
    """
    family_id = get_family_id()
    with user_session() as db:
        return jsonify({'data': mislink_svc.scan_mislinked_refs(db, family_id), 'message': 'ok'})


@bp.get('/dangling-refs/mislink-preview/')
def preview_dangling_mislink():
    """改挂前预览（**纯只读**）。query: ``transaction_ids=1,2``。

    返回将落到哪条持仓（``target_position``，为空表示会按流水新建一行）、
    派生份额 / 成本、可否改挂与不可改挂的可执行原因。
    """
    ids = _parse_transaction_ids_arg(request.args.get('transaction_ids', ''))
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = mislink_svc.preview_mislink_fix(db, family_id, ids)
        except ValueError as e:
            abort(400, description=str(e))
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/dangling-refs/mislink/')
def fix_dangling_mislink():
    """把一批挂错标的的流水改挂到正确标的（body: ``{ transaction_ids, reason?, operator?, confirm }``）。

    同账本已有同标的持仓行 ⇒ 只改 ``position_id``（份额一字不动）；没有 ⇒ 按这组流水
    新建一条再挂回（份额/成本由流水派生）。``confirm`` 必须是布尔 ``true``；
    写 ``dangling_ref_mislink`` 审计日志，可凭 ``log_id`` 撤销。
    """
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = mislink_svc.fix_mislink(
                db,
                family_id,
                transaction_ids=body.get('transaction_ids'),
                reason=body.get('reason'),
                operator=body.get('operator'),
                confirm=body.get('confirm', False),
            )
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/dangling-refs/mislink-undo/')
def undo_dangling_mislink():
    """撤销一次改挂（body: ``{ log_id: int }``）：流水放回原持仓、本次新建的持仓删掉。

    仅当流水归属与持仓份额/成本都还是改挂时那一份才真正回滚，否则 ``skipped=1``
    并给 ``skip_reason``；幂等，且每次撤销都留痕。
    """
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = mislink_svc.undo_mislink(db, family_id, body.get('log_id'))
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


# ── #3135 份额被流水反证（reattach 漏网持仓）：只读暴露 ────────────────────────
# 判据与判定口径全在 `position_share_audit`（对账收尾每次都会报数），这里只做 HTTP 编排。
# 单独开一个 GET 的理由：工作台要一条能**随页面打开就看见**的线索——只写进
# `reconciliation_runs.summary_json` 的话，用户不点「运行对账」就永远看不到。


@bp.get('/share-integrity/')
def list_share_integrity():
    """列出「份额被流水反证」的持仓（只读，不写库、不重算）。

    每条含：账上份额 / 按流水派生份额 / 差额 / 流水净额 / ``remedy``（核对入口），
    以及 ``adjustment_txns``——该持仓名下由「对账补录」写出的流水。有补录时
    ``remedy.action`` 是 ``review_adjustment``：先核对/回滚这几笔补录（补录同时改
    流水与份额，差额恒定），再按账单确认份额。两种 action 都不提供一键清仓。
    """
    family_id = get_family_id()
    with user_session() as db:
        items = scan_disproved_shares(db, family_id)
    return jsonify({'data': {'items': items, 'total': len(items)}, 'message': 'ok'})


# ── 分红记账证据缺口（2026-12-18）：缺买入流水 / 分红早于建仓 ────────────────────
# 判据全在 `dividend_evidence_audit`（扫描 + 受控重算 + 撤销），这里只做 HTTP 编排。
# 单独开只读端点：工作台要在打开页面时就看见「这几只请先把交易流水补上」，
# 而不是等用户点「运行对账」才在 summary 里发现。


@bp.get('/dividend-buy-evidence/')
def list_dividend_buy_evidence():
    """列出「分红流水缺买入证据 / 分红早于建仓」的持仓（只读，不写库、不重算）。

    ``no_buy_flow``（含只有卖出）——必须先补带份额的买入流水；``dividend_before_buy``
    ——已有买入且存在自动现金分红，可重算；``dividend_before_buy_manual``——无自动
    现金分红（如仅红利税/再投/送股），需人工核对；``buy_flow_missing_shares``——买入
    早于首笔分红但历史买入没记数量/份额（不得说成「分红在买入之前」），提示补数量。
    每条的 ``remedy.hint`` 是可直接给用户看的操作文案。
    """
    family_id = get_family_id()
    with user_session() as db:
        items = scan_dividend_evidence_gaps(db, family_id)
    return jsonify({'data': {'items': items, 'total': len(items)}, 'message': 'ok'})


@bp.get('/dividend-buy-evidence/preview/')
def preview_dividend_recompute():
    """重算前预览（**纯只读**）。query: ``position_id=<int>``。

    返回将被清除的自动现金分红流水（金额已换算为元）与 ``has_buy_flow``；
    ``preview.has_buy_flow=false`` 时前端不该给「重算」按钮。
    """
    position_id = request.args.get('position_id', type=int)
    if position_id is None:
        abort(400, description='缺少或非法的 position_id')
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = preview_dividend_recompute_svc(db, family_id, position_id)
        except ValueError as e:
            abort(400, description=str(e))
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/dividend-buy-evidence/recompute/')
def recompute_dividend_evidence():
    """清除按错误份额记的自动现金分红（body: ``{ position_id, confirm, operator? }``）。

    后端硬校验 ``confirm is True`` 且持仓已有带份额买入流水；只删自动 job 生成的
    现金分红（不碰送股 / 红利再投 / 配股 / 红利税），整行快照进 ``adjustment_logs``
    可凭 ``log_id`` 撤销。清除成功后由调用方重跑 ``dividend_split`` job 按真实持有重记。
    """
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = recompute_dividends(
                db,
                family_id,
                body.get('position_id'),
                confirm=body.get('confirm', False),
                operator=body.get('operator'),
            )
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/dividend-buy-evidence/recompute-undo/')
def undo_dividend_recompute_evidence():
    """撤销一次重算（body: ``{ log_id }``）：按快照逐条恢复，id 被占用则跳过。"""
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = undo_dividend_recompute(db, family_id, body.get('log_id'))
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


# ── #3126 无归属流水（position_id 为空、无持仓承接）：只读暴露 ──────────────────
# 既有的三类修法都够不到它：域 F 要求 position_id 悬空、域 G 要求账本为空、
# 「归置」只收 money_fund / reverse_repo。这批流水（真库 10 笔 quantity≠0，多为
# 历史卖出）界面上完全不可见。业务口径全在 services 层（dangling_ref_unowned_service）。


@bp.get('/dangling-refs/unowned/')
def list_unowned_flows():
    """列出「无持仓承接」的流水（只读，#3126 新类）。

    检出 = position_id 为空 + 账本非空 + 数量非零 + 非账外类现金（money_fund /
    reverse_repo 归「归置」域）。组的形状与 ``/dangling-refs/`` 兼容，另带
    ``unowned`` 标记；``fixable`` 恒为 false（不进域 F 的通用挂回）。唯一候选组可走
    ``/unowned/preview/`` + ``/unowned/reattach/`` 核对后立即挂回并重算；其余仍只能
    补全标的（``/enrich/``）或删除（``/delete/``），夜间回填照常运行。
    """
    family_id = get_family_id()
    with user_session() as db:
        return jsonify({'data': unowned_svc.scan_unowned_flows(db, family_id), 'message': 'ok'})


@bp.get('/dangling-refs/unowned/preview/')
def preview_unowned_reattach():
    """无归属组核对预览（只读）：query ``transaction_ids=1,2&target_position_id=9``。

    形状与域 F 的 ``/preview/`` 完全一致；目标持仓由服务层现算，前端传来的 id
    必须等于唯一候选，否则 400。
    """
    raw_ids = request.args.get('transaction_ids', '')
    target_position_id = request.args.get('target_position_id', type=int)
    if target_position_id is None:
        abort(400, description='缺少或非法的 target_position_id')
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = unowned_reattach_svc.preview_unowned_reattach(
                db, family_id, _parse_transaction_ids_arg(raw_ids), target_position_id
            )
        except ValueError as e:
            abort(400, description=str(e))
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/dangling-refs/unowned/reattach/')
def reattach_unowned_flows():
    """核对后把无归属流水挂回唯一候选持仓，并按流水重算份额（写操作，可凭 log_id 撤销）。

    body: ``{ transaction_ids: int[], target_position_id: int, reason?: str }``。
    重算带「不许把有正份额的持仓算到 0」闸门，被拒则整批 400、不写任何东西。
    """
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        abort(400, description='请求体必须是 JSON 对象')
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = unowned_reattach_svc.reattach_unowned(
                db,
                family_id,
                body.get('transaction_ids'),
                body.get('target_position_id'),
                reason=body.get('reason'),
                operator=body.get('operator'),
            )
        except ValueError as e:
            # 闸门可能在写完指针后才抛；显式回滚，绝不把半写入的状态留给后续请求
            db.rollback()
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


# ── 无归属组「建清仓持仓并挂回」（净额 ≤ 0 的第 5 个出口）────────────────────


@bp.get('/dangling-refs/unowned/settle-cleared/preview/')
def preview_settle_cleared():
    """只读预演：这组能不能建清仓持仓、锚点落在哪天、会承接几条（**绝不写库**）。

    query: ``transaction_ids=1,2``（组内流水 id，可只给一条）
    返回 ``settleable`` / ``block_reason`` / ``anchor_date`` / ``sibling_count`` 等；
    ``sibling_count`` 是同账本同标的的**零份额**流水数——它们在无归属清单里看不见
    （`unowned_condition` 排除 `quantity = 0`），但会随组一起挂回（成本凭据就在这里）。
    """
    raw_ids = request.args.get('transaction_ids', '')
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = settle_svc.plan_settle_cleared(db, family_id, _parse_transaction_ids_arg(raw_ids))
        except ValueError as e:
            abort(400, description=str(e))
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/dangling-refs/unowned/settle-cleared/')
def settle_cleared_unowned():
    """为净额 ≤ 0 的无归属组补建「已清仓」持仓行并挂回整组（写操作，可凭 log_id 撤销）。

    body: ``{ transaction_ids: int[], reason?: str, operator?: int }``。
    服务层硬校验：仍是无归属流水 / 同账本单一标的 / 字段齐 / 净额 ≤ 0 /
    同账本同标的尚无持仓；任一不满足整体 400、零写入。建出的持仓 quantity=0、
    锚点 = (0, 0, 组内最后一条流水归属日, manual)，与既有清仓行同形。
    """
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = settle_svc.settle_cleared(
                db,
                family_id,
                body.get('transaction_ids'),
                reason=body.get('reason'),
                operator=body.get('operator'),
            )
        except ValueError as e:
            db.rollback()
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/dangling-refs/unowned/settle-cleared/undo/')
def undo_settle_cleared_unowned():
    """撤销一次「补建已清仓持仓」（body: ``{ log_id: int }``）。

    仅当该持仓仍为 0 份额、且名下没有新挂入的流水时成立；否则整体拒绝并提示人工核对。
    撤销后流水回到原状（``position_id=NULL``、``entry_status`` 原值），持仓行删除。
    """
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = settle_svc.undo_settle_cleared(db, family_id, body.get('log_id'))
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': f'已撤销：还原交易并删除补建持仓 {data["deleted_position_id"]}'})


@bp.get('/dangling-refs/unowned/settle-cleared/history/')
def list_settle_cleared_history():
    """最近补建的已清仓持仓（只读，复用 adjustment_logs 审计快照）。

    query: ``limit``（默认 20，上限 100）。只返回仍存在且未撤销的记录，
    每条带当前能否撤销及原因；关闭结果弹窗后仍可从这里找回操作编号并撤销。
    """
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = settle_svc.list_settle_cleared_history(
                db, family_id, limit=request.args.get('limit', default=None, type=int)
            )
        except ValueError as e:
            abort(400, description=str(e))
        return jsonify({'data': data, 'message': 'ok'})


@bp.get('/dangling-refs/unowned/settle-cleared-batch-preview/')
def preview_settle_cleared_batch():
    """批量「补建已清仓持仓」预览（**纯只读**，无参数）：枚举全部无归属组并逐组判定。

    与单组预览同一份 plan；可处理的组给出清仓日与挂回条数，不可处理的组照常返回
    并带 ``block_reason``，前端摊开说明哪些会跳过。
    """
    family_id = get_family_id()
    with user_session() as db:
        return jsonify({'data': settle_svc.preview_settle_cleared_batch(db, family_id), 'message': 'ok'})


@bp.post('/dangling-refs/unowned/settle-cleared-batch/')
def settle_cleared_unowned_batch():
    """批量「补建已清仓持仓」（body: ``{ groups: [[txn_id...], ...], reason?, operator?, confirm }``）。

    逐组重新 plan：业务上不可处理的组进 ``skipped``（带原话原因），其余照常处理；
    ``confirm`` 必须是布尔 ``true``。每组一条审计日志，凭 ``log_ids`` 可整批撤销。
    """
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = settle_svc.settle_cleared_batch(
                db,
                family_id,
                groups=body.get('groups'),
                reason=body.get('reason'),
                operator=body.get('operator'),
                confirm=body.get('confirm', False),
            )
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/dangling-refs/unowned/settle-cleared-batch-undo/')
def undo_settle_cleared_unowned_batch():
    """批量撤销「补建已清仓持仓」（body: ``{ log_ids: int[] }``）：逐条回滚，单条失败不影响其余。

    每条都走 ``undo_settle_cleared`` 的同一份「期间有没有被改过」判据；被改过的那条
    ``skipped=1`` 并给原因，绝不抹掉后来的业务事实。
    """
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = settle_svc.undo_settle_cleared_batch(db, family_id, body.get('log_ids'))
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


# ── #2875 缺账本孤儿流水（域 G）：只读暴露 / 显式回填 / 可撤销 ──────────────────


@bp.get('/orphan-ledger/')
def list_orphan_ledger():
    """列出当前家庭缺账本孤儿流水（只读，#2875 域 G）。

    检出 = ``ledger_id IS NULL AND position_id IS NULL`` 且 family 匹配；按 account_name
    在同 family 精确同名解析归属账本，给出可修 / 不可修分组与按 created_at 聚簇的批次。
    ``amount`` 为「元」（服务层已 /100），``quantity`` 与任何持仓列一个字节都不返回。
    """
    family_id = get_family_id()
    with user_session() as db:
        return jsonify({'data': scan_orphan_ledgers(db, family_id), 'message': 'ok'})


@bp.post('/orphan-ledger/backfill/')
def backfill_orphan_ledger():
    """把用户显式给出的一批孤儿流水回填账本（**只改 ledger_id，绝不重算份额**）。

    body: ``{ transaction_ids: int[], reason?: str }``
    服务层逐条硬校验「仍满足检出条件 + 可唯一归属账本」，任一不满足整体 400、零写入；
    只 UPDATE ``transactions.ledger_id``，写 ``adjustment_logs`` 供 ``log_id`` 撤销。
    """
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = backfill_orphan_ledgers(
                db,
                family_id,
                transaction_ids=body.get('transaction_ids'),
                reason=body.get('reason'),
                operator=body.get('operator'),
            )
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


@bp.post('/orphan-ledger/undo/')
def undo_orphan_ledger_backfill():
    """撤销一次回填（body: ``{ log_id: int }``），幂等、每次留痕。

    仅当 txn 当前 ledger_id 仍等于 after 值才恢复成 NULL；拒绝非
    ``orphan_ledger_backfill`` 的日志；另写 ``orphan_ledger_undo`` 审计日志。
    """
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = undo_backfill(db, family_id, body.get('log_id'))
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': 'ok'})


# ── #3089 同一笔钱两处记账：账外类现金流水归置 / 撤销 ──────────────────────


@bp.post('/orphan-coverage/')
def cover_orphan_cash_flows():
    """把用户显式指认的一批孤儿流水标记为「已由某持仓体现」（只改一列）。

    body: ``{ transaction_ids: int[], covered_position_id: int, reason?: str, operator?: int }``
    服务层逐条硬校验「本家庭 + 账外类现金 + 未被归置」且持仓存在，任一不满足整体 400、零写入；
    ``adjustment_logs`` 记录 before/after，凭返回的 ``log_id`` 撤销。
    """
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = coverage_svc.cover_orphan_flows(
                db,
                family_id,
                transaction_ids=body.get('transaction_ids'),
                covered_position_id=body.get('covered_position_id'),
                reason=body.get('reason'),
                operator=body.get('operator'),
            )
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': coverage_svc.cover_message(data)})


@bp.post('/orphan-coverage/undo/')
def undo_orphan_cash_flows():
    """撤销一次归置（body: ``{ log_id: int }``），幂等、每次留痕。

    仅当流水当前 ``covered_position_id`` 仍等于归置后的值才恢复成 NULL；
    拒绝非 ``orphan_flow_cover`` 的日志。撤销后类现金与总资产回到归置前。
    """
    body = _json_object()
    family_id = get_family_id()
    with user_session() as db:
        try:
            data = coverage_svc.undo_cover(db, family_id, body.get('log_id'))
        except ValueError as e:
            abort(400, description=str(e))
        db.flush()
        return jsonify({'data': data, 'message': f'已撤销归置：恢复 {data["restored"]} 笔流水'})


def _json_object() -> dict:
    """把 POST 请求体解析成 dict；空体当 {}，非对象一律 400（与既有端点同口径）。"""
    body = request.get_json(silent=True)
    if body is None:
        return {}
    if not isinstance(body, dict):
        abort(400, description='请求体必须是 JSON 对象')
    return body


def _parse_transaction_ids_arg(raw: str) -> list[int]:
    """把 preview 的 CSV query 参数 ``transaction_ids=1,2`` 解析成 int 列表。

    空值 / 非整数一律 400；非空、去重、≤500 由 service 层再校验一次（double guard）。
    """
    if not raw or not raw.strip():
        abort(400, description='缺少 transaction_ids')
    out = []
    for part in raw.split(','):
        part = part.strip()
        if not part:
            continue
        try:
            out.append(int(part))
        except ValueError:
            abort(400, description=f'transaction_ids 含非法值: {part!r}')
    return out
