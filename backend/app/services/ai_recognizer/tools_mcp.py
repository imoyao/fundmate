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
from app.services.ai_recognizer.tools_mcp_support import credential_possible, strip_internal_ctx, user_guidance
from app.services.ai_recognizer.tools_mcp_tzzb import TZZB_TOOLS
from app.services.mcp.credentials import DataScope, resolve_token
from app.services.mcp.errors import McpAuthError, McpUserTokenMissing
from app.services.mcp.registry import get_provider
from app.services.mcp.transport import McpTransport

#: MCP 工具结果的字符上限。净值历史一次 2250 行（实测），不截断会撑爆叙事轮上下文。
RESULT_CAP = 8000
#: 工具面缓存 TTL（秒）。采样目录与 Token 都低频变化，600s 足够新鲜。
SURFACE_TTL = 600.0


class McpToolSpec(NamedTuple):
    """白名单条目：表面名 → 准入元数据。

    ``scope`` 声明数据归属；``label`` 进能力全景短标签；``summary`` 是给模型的
    一句话语义（拼在 description 首部，上游原文在后）。

    ``upstream``：上游真名（缺省 = 与表面名相同）。B2 起万得直连域的工具是
    snake_case，其中 ``get_fund_performance`` / ``get_fund_holdings`` 与**自有**工具
    同名——表面名加 ``wind_`` 前缀避免覆盖自有执行器，分发时翻译回上游真名。
    """

    provider: str
    label: str
    scope: DataScope
    summary: str
    upstream: str = ''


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
    # ── B2 扩容（2026-12-10）：且慢 10 + 万得直连三域 16。──
    # 入选判据与 B1 相同：高价值只读、产品线通用、对照 tools/list 实测签名逐条过目。
    # 万得聚合网关域（wind）**不接**：数据工具不在 tools/list、无上游 schema（#3326
    # 教训下不暴露），且指数 K 线等需求已由 wind_index 直连域覆盖（实测 2026-12-10）。
    'DiagnoseFundPortfolio': McpToolSpec(
        'qieman', '持仓组合诊断', DataScope.PLATFORM_PUBLIC, '按基金列表诊断持仓组合的配置与风险'
    ),
    'AnalyzeFundRisk': McpToolSpec('qieman', '基金风险分析', DataScope.PLATFORM_PUBLIC, '按基金代码分析风险指标'),
    'GetFundAssetClassAnalysis': McpToolSpec(
        'qieman', '基金资产穿透', DataScope.PLATFORM_PUBLIC, '按持仓列表穿透分析单基金资产类别构成'
    ),
    'GetStrategyAssetClassAnalysis': McpToolSpec(
        'qieman', '策略资产穿透', DataScope.PLATFORM_PUBLIC, '分析投顾策略的资产类别构成'
    ),
    'GetPortfolioNavHistoryV2': McpToolSpec(
        'qieman', '投顾组合净值', DataScope.PLATFORM_PUBLIC, '查投顾组合策略区间净值历史'
    ),
    'BatchGetStrategyRiskInfo': McpToolSpec(
        'qieman', '策略风险指标', DataScope.PLATFORM_PUBLIC, '批量查投顾策略的风险指标'
    ),
    'SearchHotTopic': McpToolSpec('qieman', '市场热点', DataScope.PLATFORM_PUBLIC, '按关键词搜索当前市场热点话题'),
    'GetFundRelatedStrategies': McpToolSpec(
        'qieman', '基金关联策略', DataScope.PLATFORM_PUBLIC, '查某基金可关联的投顾组合策略'
    ),
    'BatchGetFundsDividendRecord': McpToolSpec(
        'qieman', '基金分红记录', DataScope.PLATFORM_PUBLIC, '批量查基金历史分红记录'
    ),
    'GetTxnDayRange': McpToolSpec(
        'qieman', '申赎确认日窗口', DataScope.PLATFORM_PUBLIC, '按基金与时间查申赎确认日窗口（货基预估同源口径）'
    ),
    # 万得股票域（直连，实测 10 工具取 7）
    'get_stock_kline': McpToolSpec(
        'wind_stock', '个股K线', DataScope.PUBLIC_MARKET, '查个股区间日K量价序列（开盘/收盘/最高/最低/成交量）'
    ),
    'get_stock_basicinfo': McpToolSpec(
        'wind_stock', '个股档案', DataScope.PUBLIC_MARKET, '查个股公司身份与分类档案（简称/板块/行业）'
    ),
    'get_stock_fundamentals': McpToolSpec(
        'wind_stock', '个股基本面', DataScope.PUBLIC_MARKET, '查个股财务原始指标与衍生指标（三大报表/盈利/成长）'
    ),
    'get_stock_events': McpToolSpec(
        'wind_stock', '公司事件', DataScope.PUBLIC_MARKET, '查个股公司行动与事件记录（结构化，非公告文本）'
    ),
    'get_stock_technicals': McpToolSpec(
        'wind_stock', '个股技术指标', DataScope.PUBLIC_MARKET, '查个股区间涨跌幅/均线等派生指标（日频）'
    ),
    'get_risk_metrics': McpToolSpec(
        'wind_stock', '个股风险指标', DataScope.PUBLIC_MARKET, '查个股 Beta 等风险与波动性指标'
    ),
    'search_stocks': McpToolSpec('wind_stock', '选股反查', DataScope.PUBLIC_MARKET, '按自然语言条件反查股票代码列表'),
    # 万得基金域（直连，实测 10 工具取 5）
    # 与自有工具同名的两个：表面名加 wind_ 前缀，分发时翻译回上游真名（防覆盖自有执行器）
    'wind_get_fund_performance': McpToolSpec(
        'wind_fund',
        '万得基金业绩',
        DataScope.PUBLIC_MARKET,
        '查基金净值/业绩度量/评价（场内外均可）',
        upstream='get_fund_performance',
    ),
    'wind_get_fund_holdings': McpToolSpec(
        'wind_fund',
        '万得基金持仓',
        DataScope.PUBLIC_MARKET,
        '查基金披露持仓与资产类别构成（重仓股/重仓债/FOF）',
        upstream='get_fund_holdings',
    ),
    'get_fund_kline': McpToolSpec(
        'wind_fund', 'ETF/LOF日K', DataScope.PUBLIC_MARKET, '查场内基金（ETF/LOF）区间日K价格序列'
    ),
    'get_fund_info': McpToolSpec(
        'wind_fund', '万得基金档案', DataScope.PUBLIC_MARKET, '查基金产品档案（类型风格/跟踪指数/费率/经理）'
    ),
    'search_funds': McpToolSpec(
        'wind_fund', '万得选基反查', DataScope.PUBLIC_MARKET, '按自然语言条件从全市场反查基金代码'
    ),
    # 万得指数域（直连，实测 6 工具取 4）
    'get_index_kline': McpToolSpec(
        'wind_index', '指数日K', DataScope.PUBLIC_MARKET, '查指数区间日K点位序列（行业指数/宽基均可）'
    ),
    'get_index_technicals': McpToolSpec(
        'wind_index', '指数技术指标', DataScope.PUBLIC_MARKET, '查指数区间涨跌幅/均线等派生指标'
    ),
    'get_index_fundamentals': McpToolSpec(
        'wind_index', '指数估值', DataScope.PUBLIC_MARKET, '查指数成份股加权 PE/PB/股息率与历史分位'
    ),
    'get_index_basicinfo': McpToolSpec(
        'wind_index', '指数档案', DataScope.PUBLIC_MARKET, '查指数基本档案（名称/发布机构/基日基点/成份股）'
    ),
}

MCP_TOOLS.update({n: McpToolSpec('tzzb', lb, DataScope.USER_PRIVATE, sm) for n, lb, sm in TZZB_TOOLS})  # tzzb 15 个

#: 传输实例缓存：provider → (token, transport)。token 变了必须重建（post 闭包含 token）。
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
        # 采样表存的是**上游真名**（tools/list 原文）；表面名 ≠ 真名时按 upstream 匹配
        upstream_name = spec.upstream or name
        row = None
        for candidate in rows:
            if candidate.provider == spec.provider and candidate.tool_name == upstream_name:
                row = candidate
                break
        if row is None:
            continue  # 未采样过：上游没有这个工具（或从未 verify），不暴露
        params = _normalize_schema(getattr(row, 'input_schema', '') or '')
        if params is None:
            logger.warning('[agent.mcp] 工具 {} 的 inputSchema 缺失或不可解析，不暴露', name)
            continue
        if not credential_possible(spec.provider):
            logger.warning('[agent.mcp] 工具 {} 无可解析凭据，不暴露（平台未配且用户不可连接）', name)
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
    """取当前 MCP 工具元数据（懒加载 + TTL）；首次成功装载时同步注册表。

    副作用：TOOLS_METADATA / _FUNCTION_MAP 原地增删（双检锁兜并发，决策轮可并发）。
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
    """生成该工具的执行闭包（签名与自有工具一致：merged → data）。

    取谁的 Token（#1679）：有 ``user_id``（服务端权威注入）就用用户自己的。"""

    def run(merged: dict) -> str:
        spec = MCP_TOOLS[name]
        try:
            token = resolve_token(spec.provider, spec.scope, user_id=merged.get('user_id'))
        except (McpUserTokenMissing, McpAuthError):
            return user_guidance(spec.provider)  # 未连接 / 授权失效：成功信封给引导
        transport = _transport_for(spec.provider, token)
        upstream = spec.upstream or name  # 表面名 ≠ 上游真名时翻译（见 McpToolSpec.upstream）
        text = transport.call_tool(
            upstream,
            strip_internal_ctx(merged),
            token=token,
            capability=upstream,  # 传了才落 mcp_call_logs 审计（现成机制）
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
    """装配入口（同形占位）：采样表是运行时数据，不在 import 期读库；真正注册在 ensure 时。"""
    del register, metadata  # 同形占位：见 docstring


__all__ = ['MCP_TOOLS', 'McpToolSpec', 'RESULT_CAP', 'SURFACE_TTL', 'ensure_mcp_tools', 'install_mcp_tools']
