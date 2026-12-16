# -*- coding: utf-8 -*-
"""MCP 流水同步 / 绑定落点 API（预览 / 落库 / 方式策略 / 绑定）。

单独蓝图而不是塞进 ``domains/mcp/views.py``：那边是连接编排（凭据 / OAuth /
异步对账任务），这边是「上游账户 → 本地账本」的落点与流水导入，职责不同；
独立文件也不会推高存量视图的体量基线。归属校验与上游映射都在服务层。
"""

from apiflask import APIBlueprint
from flask import abort, jsonify

from app.core.auth import get_family_id
from app.core.validation import parse_body
from app.domains.mcp.schemas import BindLinkIn, FlowCommitIn, FlowDetailRefreshIn, FlowPreviewIn
from app.domains.mcp.views import _known_provider, _sync_error_status, _user_id
from app.services.connectors import ttfund_data
from app.services.connectors.errors import ConnectorAuthError, ConnectorError
from app.services.connectors.registry import get_connector, is_connector
from app.services.importer import flow_preview_task
from app.services.importer.connector_flow import commit_connector_flows, preview_connector_flows
from app.services.importer.mcp_flow import FlowPreviewError, commit_flows, flow_policy, preview_flows
from app.services.mcp.account_link import BindError, bind
from app.services.mcp.errors import McpError

mcp_flow_bp = APIBlueprint('mcp-flow', __name__, url_prefix='/api/mcp')


@mcp_flow_bp.post('/connections/<provider>/flows/preview/')
def preview_provider_flows(provider: str):
    """流水同步预览（#3326）：拉上游成交流水 → 映射成导入预览行 → **不写库**。

    与 ``/sync/`` 的分工：对账回答「持仓对不对」（只读结论）；预览回答「具体哪几笔
    流水要进账本」（可落库的行）。两者都先给人看，写入必须由用户勾选后显式提交。

    为什么这个接口是**同步**的（对账那条改成了异步）：股票流水一年 492 行、3 页，
    实测 3~6 秒；期初建仓只有一次持仓查询。异步化要多一张任务表与一套轮询，
    而收益只是「进度条」——先把「能落库的预览」跑通，慢到需要进度条再说。
    前端对这个请求单独放宽超时（全局 10 秒不够）。
    """
    _known_provider(provider)
    data = parse_body(FlowPreviewIn)
    account = data.account.model_dump()
    account['name'] = data.account_name
    try:
        service = preview_connector_flows if is_connector(provider) else preview_flows
        result = service(
            provider,
            _user_id(),
            account=account,
            ledger_id=data.ledger_id,
            mode=data.mode,
            as_of=data.as_of,
            start=data.start,
            end=data.end,
        )
    except FlowPreviewError as exc:
        abort(422, description=str(exc))
    except McpError as exc:
        abort(_sync_error_status(exc), description=exc.user_message)
    return jsonify({'data': result, 'message': 'ok'})


@mcp_flow_bp.post('/connections/<provider>/flows/preview/tasks/')
def preview_provider_flows_async(provider: str):
    """流水预览（异步）：立即返回 202 + 任务快照，拉数在后台线程跑。

    为什么新增异步端点而不替换同步那个（2026-12-16）：天天基金详情拉取 120 条
    × 0.6s ≈ 70s，前端 ``previewMcpFlows`` 超时只有 60s ⇒「后端成功、前端报失败」。
    与 ``/sync/`` 异步化同因（见 ``services/mcp/sync_task`` 的 WHY）。保留同步端点
    供脚本/调试调用；导入页改走这里 + 轮询 ``GET .../preview/tasks/<id>/``，
    进度（已拉详情条数）随快照返回，用户不再对着转圈干等。
    """
    _known_provider(provider)
    data = parse_body(FlowPreviewIn)
    try:
        task = flow_preview_task.dispatch(
            provider,
            _user_id(),
            account=data.account.model_dump(),
            ledger_id=data.ledger_id,
            mode=data.mode,
            as_of=data.as_of,
            start=data.start,
            end=data.end,
            account_name=data.account_name,
        )
    except FlowPreviewError as exc:
        abort(422, description=str(exc))
    return jsonify({'data': task, 'message': 'ok'}), 202


@mcp_flow_bp.get('/connections/<provider>/flows/preview/tasks/<int:task_id>/')
def flow_preview_task_status(provider: str, task_id: int):
    """查询流水预览任务状态（前端轮询）：含进度 / running / success / error。"""
    _known_provider(provider)
    task = flow_preview_task.get_task(_user_id(), provider, task_id)
    if task is None:
        abort(404, description='流水预览任务不存在')
    return jsonify({'data': task, 'message': 'ok'})


@mcp_flow_bp.post('/connections/<provider>/flows/detail/refresh/')
def refresh_provider_flow_detail(provider: str):
    """手动重拉单笔详情（错误行抽屉的「重新拉取这条」）：绕过负缓存直连上游。

    只支持天天基金连接器——只有它的详情走 ``trade_cache`` 负缓存、才有「上次
    限流失败被缓存、下次预览仍报同一句」的问题；别的 provider 没有这条链路。
    成功会把真实详情同键覆盖进缓存，失败一个字节不写（保留原 TTL 语义）；前端
    据此重新跑一次预览，让这一行按新详情重新映射/判重，而不是在前端就地拼行。
    """
    _known_provider(provider)
    if provider != 'ttfund':
        abort(422, description='当前连接不支持单笔详情重拉')
    data = parse_body(FlowDetailRefreshIn)
    trade = data.trade
    if not str(trade.get('tradeId') or '').strip():
        abort(422, description='缺少上游交易号，无法重拉这条流水')
    try:
        detail, error = ttfund_data.refresh_detail(get_connector(provider), _user_id(), trade)
    except ConnectorAuthError as exc:
        abort(400, description=exc.user_message)
    except ConnectorError as exc:
        abort(502, description=exc.user_message)
    if detail is None:
        # 业务失败（如仍在限流窗口内）：200 + detail=false，让抽屉原样展示原因，
        # 不覆盖缓存也不误报成系统错误；用户可稍后再点。
        return jsonify({'data': {'detail': None, 'error': error}, 'message': 'ok'})
    return jsonify({'data': {'detail': detail, 'error': ''}, 'message': 'ok'})


@mcp_flow_bp.post('/connections/<provider>/flows/commit/')
def commit_provider_flows(provider: str):
    """流水落库（#3326）：用户勾选后的预览行 → 复用导入编排写入。

    幂等由 ``(ledger_id, import_hash)`` 唯一约束兜底：同一批重复提交只会 skip，
    不会多记一笔。落库后的名录/行业补录由 ``commit_import_rows`` 内部异步触发。
    """
    _known_provider(provider)
    data = parse_body(FlowCommitIn)
    rows = [dict(row) for row in data.rows]
    try:
        if is_connector(provider):
            result = commit_connector_flows(provider, rows, get_family_id())
        else:
            result = commit_flows(rows, get_family_id())
    except FlowPreviewError as exc:
        abort(422, description=str(exc))
    return jsonify({'data': result, 'message': 'ok'})


@mcp_flow_bp.post('/connections/<provider>/links/')
def bind_provider_account(provider: str):
    """绑定 / 换绑：上游账户 → 本地账本（连接详情抽屉的显式绑定入口）。

    为什么要有独立接口：以前绑定只在 ``run_reconcile`` 里顺手 ``bind()``（对账时
    选一次账本），于是「先有绑定才能对账、对账才产生绑定」成了死锁——0 条绑定时
    连接页没有选择入口，用户既不能选上游账户也不能选本地账本。同键再次提交即
    改绑（唯一键 upsert 覆盖落点），所以「换绑账本」也走这里，不必等一次对账。
    """
    _known_provider(provider)
    data = parse_body(BindLinkIn)
    try:
        result = bind(_user_id(), provider, data.group, data.upstream_account_id, data.ledger_id)
    except BindError as exc:
        abort(422, description=str(exc))
    return jsonify({'data': result, 'message': 'ok'})


@mcp_flow_bp.get('/ledgers/<int:ledger_id>/flow-options/')
def ledger_flow_options(ledger_id: int):
    """账本的导入方式策略（导入页首屏）：空账本默认期初建仓，非空账本只允许历史流水。

    为什么不给前端自己按「有没有持仓」猜：全清仓账本持仓为 0 但流水满页，猜成
    「空账本」就会按期初建仓叠加仓位。账本不存在 / 越权一律 404（与未绑定空态分开）。
    """
    data = flow_policy(_user_id(), ledger_id)
    if data is None:
        abort(404, description='账本不存在或不属于当前家庭')
    return jsonify({'data': data, 'message': 'ok'})
