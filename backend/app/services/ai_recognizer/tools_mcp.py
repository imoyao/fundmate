# -*- coding: utf-8 -*-
"""账本精灵·MCP 工具桥：把外部 MCP 服务的**白名单只读工具**接进 agent 工具面。

为什么需要（2026-12-10 排查结论，设计文档 ``docs/design/agent-mcp-tool-bridge.md``）
--------------------------------------------------------------------------------
账本精灵原本只有 17 个自有工具，且慢上游 ``tools/list`` 实测 71 个工具
（回测 / 蒙特卡洛 / 相关性 / 组合诊断 / 资讯检索等），agent 一个都用不上——
「外部能力接入 MCP，agent 却在自有工具里打转」。本模块是那座桥：

- **真源**：``mcp_provider_tools`` 采样表（tools/list 全量落库），策展上架目录
  （``provider_catalog``）与能力映射（``providers/*._CAPABILITY_TOOLS``）不再约束 agent；
- **准入**：默认不暴露、白名单准入（``MCP_TOOLS``）。71 个工具里有明确不能给模型的
  （RenderHtmlToPdf / RenderEchart）与产品线专用分析接口，逐条过目后才进清单；
- **形态**：白名单内每个工具在运行时生成一条与自有工具**同形**的元数据
  （name / description / parameters 从上游 inputSchema 归一），复用既有的签名渲染 /
  域预筛 / schema 校验 / ``[agent.tool]`` 日志整条管线——不用「一个万能代理工具」，
  那会让模型自己拼 arguments JSON，绕开「schema 外参数硬拒绝」的防编造机制。

装载时机与缓存
--------------
懒加载 + TTL（:data:`SURFACE_TTL`）：首次决策轮拼 prompt 时读采样表，之后走缓存。
表空 / Token 缺失 / schema 缺失 → 对应工具本轮不注册（**不是故障**：目录与 Token 都是
可选组件；但缺 Token 只 warn 不静默——响亮原则与 ``scope_of`` 注释一致）。
Token 在装载期探测：不可解析的工具不上工具面（避免「模型调了必报错」的浪费），
新配 Token 最多等一个 TTL 生效。

事务纪律
--------
本模块执行路径**零 DB 写**（``mcp_call_logs`` 审计在 ``record_call`` 内部走独立短会话），
不碰请求级事务；也不用 ``get_session``（#3516 工具面判据天然满足）。
"""

import json
import threading
import time
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple

from loguru import logger

from app.models.mcp_provider_tool import McpProviderTool
from app.services.mcp.credentials import DataScope, resolve_token
from app.services.mcp.errors import McpError
from app.services.mcp.registry import get_provider
from app.services.mcp.transport import McpTransport

#: MCP 工具结果的字符上限。净值历史一次 2250 行（实测），不截断会撑爆叙事轮上下文。
RESULT_CAP = 8000
#: 工具面缓存 TTL（秒）。采样目录与 Token 都低频变化，600s 足够新鲜。
SURFACE_TTL = 600.0


class McpToolSpec(NamedTuple):
    """白名单条目：上游工具名 → 准入元数据。

    ``scope`` 声明数据归属（B1 全部平台公开）；``label`` 进能力全景短标签；
    ``summary`` 是给模型的一句话语义（拼在 description 首部，上游原文在后）。
    """

    provider: str
    label: str
    scope: DataScope
    summary: str


#: 白名单（准入真源）。增删条目只改这里：域表（tool_domains.DOMAIN_TOOLS['mcp']）、
#: 能力全景短标签（tool_domains.TOOL_LABELS 的 MCP 段）都派生自本表。
MCP_TOOLS: Dict[str, McpToolSpec] = {
    'SearchFunds': McpToolSpec(
        'qieman',
        '基金搜索',
        DataScope.PLATFORM_PUBLIC,
        '按名称/代码/拼音搜索基金，确定基金代码',
    ),
    'GuessFundCode': McpToolSpec(
        'qieman',
        '基金代码猜测',
        DataScope.PLATFORM_PUBLIC,
        '按基金名称匹配最相近的基金代码',
    ),
    'BatchGetFundsDetail': McpToolSpec(
        'qieman',
        '基金档案详情',
        DataScope.PLATFORM_PUBLIC,
        '批量查基金基本概况（净值/规模/基准/风险等级/类型）与经营指标',
    ),
    'GetBatchFundPerformance': McpToolSpec(
        'qieman',
        '基金批量业绩',
        DataScope.PLATFORM_PUBLIC,
        '批量查基金业绩（收益能力/风险控制）与阶段收益',
    ),
    'BatchGetFundNavHistory': McpToolSpec(
        'qieman',
        '基金历史净值',
        DataScope.PLATFORM_PUBLIC,
        '批量查基金历史净值（单位/累计净值与日涨跌）',
    ),
    'GetFundDiagnosis': McpToolSpec(
        'qieman',
        '基金诊断',
        DataScope.PLATFORM_PUBLIC,
        '单只基金的诊断信息：风险评价/估值/业绩/行业分布/资产配置',
    ),
    'GetFundsBackTest': McpToolSpec(
        'qieman',
        '组合回测',
        DataScope.PLATFORM_PUBLIC,
        '按基金列表回测组合历史表现',
    ),
    'MonteCarloSimulate': McpToolSpec(
        'qieman',
        '蒙特卡洛模拟',
        DataScope.PLATFORM_PUBLIC,
        '按资产权重测算组合未来收益概率分布',
    ),
    'AnalyzePortfolioRisk': McpToolSpec(
        'qieman',
        '组合风险指标',
        DataScope.PLATFORM_PUBLIC,
        '按基金代码+权重计算组合风险指标',
    ),
    'GetFundsCorrelation': McpToolSpec(
        'qieman',
        '基金相关性',
        DataScope.PLATFORM_PUBLIC,
        '分析多只基金之间的收益相关性',
    ),
    'GetAssetAllocation': McpToolSpec(
        'qieman',
        '组合资产配置分析',
        DataScope.PLATFORM_PUBLIC,
        '按基金列表穿透分析组合的资产配置',
    ),
    'GetAssetAllocationPlan': McpToolSpec(
        'qieman',
        '资产配置方案',
        DataScope.PLATFORM_PUBLIC,
        '按投资三性参数（收益/回撤/波动）生成资产配置方案',
    ),
    'SearchFinancialNews': McpToolSpec(
        'qieman',
        '财经资讯检索',
        DataScope.PLATFORM_PUBLIC,
        '按关键词与时间范围搜索财经资讯',
    ),
    'SearchManagerViewpoint': McpToolSpec(
        'qieman',
        '基金经理观点',
        DataScope.PLATFORM_PUBLIC,
        '按时间与关键词搜索基金经理的行业观点与市场分析',
    ),
    'GetStrategyAdjustments': McpToolSpec(
        'qieman',
        '投顾调仓记录',
        DataScope.PLATFORM_PUBLIC,
        '查询投顾组合策略的历史调仓记录',
    ),
    'GetStrategyBenchmark': McpToolSpec(
        'qieman',
        '策略业绩基准',
        DataScope.PLATFORM_PUBLIC,
        '查询投顾组合策略的业绩基准信息',
    ),
}

#: 传输实例缓存：provider → (构造时 token, transport)。token 变了必须重建
#: （post 闭包把 token 织进了请求头）；token 没变则复用（会话缓存在 transport 实例上）。
_transports: Dict[str, Tuple[str, McpTransport]] = {}
_transport_lock = threading.Lock()

#: 工具面缓存（None = 尚未装载过；[] = 装载过但为零个，同样是有效状态）。
_surface: Optional[List[dict]] = None
_surface_at = 0.0
_surface_lock = threading.Lock()


def _read_sampled_rows(provider_names: Tuple[str, ...]) -> List[McpProviderTool]:
    """读采样表（provider 级共享缓存）。库异常按零工具处理并 warn：目录是可选组件，
    不让 MCP 桥的故障烧穿 agent 主链路；warn 留痕供排障。"""
    from app.core.db_factory import user_session_factory

    db = user_session_factory()()
    try:
        return (
            db.query(McpProviderTool)
            .filter(McpProviderTool.provider.in_(provider_names))
            .order_by(McpProviderTool.tool_name)
            .all()
        )
    except Exception as exc:  # noqa: BLE001  可选组件降级：见 docstring
        logger.warning('[agent.mcp] 采样目录读取失败，本轮零 MCP 工具: {}', exc)
        return []
    finally:
        db.close()


def _normalize_schema(raw: str) -> Optional[dict]:
    """上游 inputSchema（JSON 原文）→ 本仓工具元数据的 ``parameters`` 形状。

    返回 None = 不暴露：schema 缺失 / 不可解析 / 没有 properties（#3326 教训：
    参数名只信上游 schema，宁缺勿编）。类型归一：``["string","null"]`` 取首个非 null；
    缺失类型留给渲染层显示 ``any``（校验器对未知类型天然跳过，宽容不误伤）。
    """
    try:
        schema = json.loads(raw or '{}')
    except ValueError:
        return None
    if not isinstance(schema, dict):
        return None
    props = schema.get('properties')
    if not isinstance(props, dict) or not props:
        return None
    normalized: Dict[str, dict] = {}
    for name, spec in props.items():
        if not isinstance(spec, dict):
            continue
        item = {k: spec[k] for k in ('description', 'enum', 'pattern', 'items', 'minimum', 'maximum') if k in spec}
        type_ = spec.get('type')
        if isinstance(type_, list):
            type_ = next((t for t in type_ if t != 'null'), None)
        if isinstance(type_, str):
            item['type'] = type_
        normalized[str(name)] = item
    if not normalized:
        return None
    result: dict = {'type': 'object', 'properties': normalized}
    required = [str(r) for r in (schema.get('required') or []) if str(r) in normalized]
    if required:
        result['required'] = required
    return result


def _build_surface() -> List[dict]:
    """采样表 ∩ 白名单 → 工具元数据。Token 探测失败的条目跳过（warn 留痕）。"""
    rows = _read_sampled_rows(tuple({spec.provider for spec in MCP_TOOLS.values()}))
    metas: List[dict] = []
    for name, spec in MCP_TOOLS.items():
        row = None
        for candidate in rows:
            if candidate.provider == spec.provider and candidate.tool_name == name:
                row = candidate
                break
        if row is None:
            continue  # 未采样过：上游没有这个工具（或从未 verify），不暴露
        params = _normalize_schema(getattr(row, 'input_schema', '') or '')
        if params is None:
            logger.warning('[agent.mcp] 工具 {} 的 inputSchema 缺失或不可解析，不暴露', name)
            continue
        try:
            resolve_token(spec.provider, spec.scope)
        except McpError as exc:
            logger.warning('[agent.mcp] 工具 {} 凭据不可用，不暴露: {}', name, exc.user_message)
            continue
        metas.append(
            {
                'name': name,
                'description': f'{spec.summary}（来源：{spec.label}，MCP/{spec.provider}）'
                f'上游说明：{(row.description or "")[:200]}',
                'parameters': params,
            }
        )
    return metas


def _sync_registry(metas: List[dict]) -> None:
    """把元数据同步进 tools 注册表（追加/移除，原地改，所有按引用持有方同步生效）。

    延迟导入 ``ai_recognizer.tools``：本模块被 tools_domain 在 tools.py 的 import 期
    装配，模块级导入会形成循环。调用发生在首决策轮，届时 tools 已完整加载。
    """
    from app.services.ai_recognizer import tools as _tools

    known = {m['name'] for m in metas}
    existing = {m['name'] for m in _tools.TOOLS_METADATA if m['name'] in MCP_TOOLS}
    for stale in existing - known:
        _tools.TOOLS_METADATA[:] = [m for m in _tools.TOOLS_METADATA if m['name'] != stale]
        _tools._FUNCTION_MAP.pop(stale, None)
    for meta in metas:
        if meta['name'] not in existing:
            _tools.TOOLS_METADATA.append(meta)
        _tools._FUNCTION_MAP[meta['name']] = _make_executor(meta['name'])


def ensure_mcp_tools() -> List[dict]:
    """取当前 MCP 工具元数据（懒加载 + TTL）。首次成功装载时同步注册表。

    副作用（只发生在 TTL 过期后的刷新）：TOOLS_METADATA / _FUNCTION_MAP 原地增删。
    线程安全：决策轮可能并发（多用户同时提问），双检锁兜住。
    """
    global _surface, _surface_at
    if _surface is not None and time.monotonic() - _surface_at < SURFACE_TTL:
        return _surface
    with _surface_lock:
        if _surface is not None and time.monotonic() - _surface_at < SURFACE_TTL:
            return _surface
        metas = _build_surface()
        _sync_registry(metas)
        _surface = metas
        _surface_at = time.monotonic()
        if metas:
            logger.info('[agent.mcp] 工具面装载完成：{} 个（白名单 {} 个）', len(metas), len(MCP_TOOLS))
        return _surface


def _make_executor(name: str) -> Callable[[dict], str]:
    """生成该工具的执行闭包（签名与自有工具一致：merged → data）。"""

    def run(merged: dict) -> str:
        spec = MCP_TOOLS[name]
        token = resolve_token(spec.provider, spec.scope)
        transport = _transport_for(spec.provider, token)
        text = transport.call_tool(
            name,
            dict(merged),
            token=token,
            capability=name,  # 传了才落 mcp_call_logs 审计（现成机制）
            scope=spec.scope,
        )
        if isinstance(text, str) and len(text) > RESULT_CAP:
            text = text[:RESULT_CAP] + f'\n[结果已截断：完整结果共 {len(text)} 字符]'
        return text

    return run


def _transport_for(provider_name: str, token: str) -> McpTransport:
    """按 provider 取传输实例（token 变化才重建；不变则复用会话缓存）。"""
    with _transport_lock:
        cached = _transports.get(provider_name)
        if cached and cached[0] == token:
            return cached[1]
        from app.services.mcp.connection_check import _post_factory

        transport = get_provider(provider_name).build_transport(_post_factory(get_provider(provider_name), token, None))
        _transports[provider_name] = (token, transport)
        return transport


def install_mcp_tools(register: Callable[[str, Callable], None], metadata: List[dict]) -> None:
    """装配入口（tools_domain 域装配器调用）。

    采样表是运行时数据，**不在 import 期读库**——这里只把「首决策轮装载」的钩子
    挂上：真正注册发生在 ``ensure_mcp_tools`` 首次被 tool_budget 调用时。
    ``register`` / ``metadata`` 参数仅为与其它域装配器同形，此处不使用。
    """
    del register, metadata  # 同形占位：见 docstring


__all__ = ['MCP_TOOLS', 'McpToolSpec', 'RESULT_CAP', 'SURFACE_TTL', 'ensure_mcp_tools', 'install_mcp_tools']
