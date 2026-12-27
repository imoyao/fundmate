# -*- coding: utf-8 -*-
"""ETF 数据连接器统一入口：能力白名单 + 凭据路由 + provider 调用。

凭据路由（红线，勿在调用点 if/else）：
- ``user_id`` 非空 → ``resolve_token(provider, scope, user_id)`` 走用户自己的 Key
  （用户没接就抛 McpUserTokenMissing，绝不回退系统 Key）；
- ``user_id`` 为空（后台批量 job）→ 走系统 Key（``_TOKEN_ENV`` 环境变量）；
- 两条链路在 ``credentials.resolve_token`` 一个点分流，与 MCP 体系同构。

能力白名单 :data:`CAPABILITIES` 是 Agent 工具与批量 job 的唯一准入真源；
未登记的能力一律拒绝，不拼凑、不猜协议。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from app.services.etf_connectors.base import EtfConnectorError
from app.services.mcp.credentials import DataScope, resolve_token


@dataclass(frozen=True)
class EtfCapability:
    """一个 ETF 数据能力（Agent 工具 / 批量 job 的准入单元）。"""

    key: str
    provider: str
    label: str
    summary: str
    #: 上游接口名（provider 内部 API_FOR_CAPABILITY / ROUTE_FOR_CAPABILITY 的键）
    upstream: str = ''
    #: 是否可作为批量入库抓取源（公开市场数据、目标池可控）
    batchable: bool = False


#: 准入真源。增删能力只改这里；Agent 工具目录与批量 job 都从这里派生。
CAPABILITIES: Tuple[EtfCapability, ...] = (
    # 华泰柏瑞：PCF/估值/盈利预测/经理评分/分红（批量入库 + Agent 按需）
    EtfCapability(
        'htbr_pcf', 'htbr', '华泰PCF清单', 'ETF 申赎成份清单（含申万一级行业与收盘价，支持历史区间）', 'pcf', True
    ),
    EtfCapability(
        'htbr_index_valuation',
        'htbr',
        '华泰指数估值',
        '指数 PE/PB/PCF/PS/股息率/历史分位/股债风险溢价',
        'index_valuation',
        True,
    ),
    EtfCapability(
        'htbr_earning_forecast',
        'htbr',
        '华泰盈利预测',
        'ETF 跟踪指数 EPS/营收/净利预测及同比',
        'earning_forecast',
        True,
    ),
    EtfCapability('htbr_dividend', 'htbr', '华泰历史分红', '基金历史分红记录', 'dividend', True),
    EtfCapability(
        'htbr_manager_image',
        'htbr',
        '华泰经理评分',
        '基金经理评分画像与同类排名（第三方评价，展示折叠；需 typeCodes + personalCodes，'
        'personalCodes 先经 htbr_manager_resolve 由姓名解析）',
        'manager_image',
        False,
    ),
    EtfCapability(
        'htbr_manager_resolve',
        'htbr',
        '华泰经理解析',
        '按经理姓名解析华泰 personalCode（恒生聚源内码），供经理评分/观点使用',
        'manager_resolve',
        False,
    ),
    EtfCapability(
        'htbr_fund_resolve',
        'htbr',
        '华泰基金解析',
        '按基金代码（secuCode）解析华泰 innerCode（内部解析接口，批量 job 用）',
        'fund_resolve',
        False,
    ),
    EtfCapability('htbr_capital_flow', 'htbr', '华泰ETF资金流', '单只 ETF 逐日分档资金流', 'capital_flow', True),
    EtfCapability(
        'htbr_fund_holding', 'htbr', '华泰基金持仓', '基金持股/持债明细（支持全部持股口径）', 'fund_holding', False
    ),
    EtfCapability(
        'htbr_manager_viewpoint',
        'htbr',
        '华泰经理观点',
        '基金经理定期报告观点原文（公开披露）',
        'manager_viewpoint',
        False,
    ),
    # 易方达：筛选排序/反查/分红/指数估值（批量 + Agent）
    EtfCapability(
        'efund_etf_screen',
        'efund',
        '易方达ETF筛选',
        '按规模/估值/股息/净流入等条件服务端筛选排序 ETF',
        'etf_advanced',
        False,
    ),
    EtfCapability(
        'efund_stock_to_etf', 'efund', '易方达个股反查ETF', '按一或多只重仓股反查持有它的 ETF', 'etf_by_stock', False
    ),
    EtfCapability('efund_etf_dividend', 'efund', '易方达ETF分红', 'ETF 历史分红明细', 'etf_dividends', True),
    EtfCapability(
        'efund_index_valuation', 'efund', '易方达指数估值', '指数 PE/PB/PS 及近5年分位、股息率', 'index_valuation', True
    ),
    EtfCapability('efund_index_dividend', 'efund', '易方达股息率', '指数股息率历史序列', 'index_dividend', True),
    EtfCapability(
        'efund_etf_detail', 'efund', '易方达ETF详情', 'ETF 规模/费率/跟踪指数/经理/跟踪误差', 'etf_detail', False
    ),
    # 南方：实时行情/资金流/资讯（Agent 按需为主，现金流批量）
    EtfCapability(
        'etfirst_realtime', 'etfirst', '南方实时行情', 'ETF/指数盘中实时行情与溢折率（5秒刷新）', 'etf_list', False
    ),
    EtfCapability(
        'etfirst_etf_list', 'etfirst', '南方ETF列表', 'ETF 列表与多周期净流入（1周/1月/3月/1年）', 'etf_list', True
    ),
    EtfCapability('etfirst_index_class', 'etfirst', '南方指数分类', '指数分类树（18级）', 'index_class', False),
    EtfCapability(
        'etfirst_market_heat', 'etfirst', '南方市场热点', '全网热议/今日风口/阶段主线/快讯看盘', 'market_heat', False
    ),
    # 华宝：动态元数据 + 360 聚合（风险指标最专业）
    EtfCapability(
        'fsfund_list_apis',
        'fsfund',
        '华宝接口清单',
        '拉取华宝 UDSP 网关当前可用的接口清单（动态元数据）',
        'list_apis',
        False,
    ),
    EtfCapability('fsfund_schema', 'fsfund', '华宝接口Schema', '查看某接口的入参/出参/必填组 schema', 'schema', False),
    EtfCapability(
        'fsfund_fund360',
        'fsfund',
        '华宝基金360',
        '基金净值/规模/业绩/经理/持仓/行业聚合（含 Alpha/Beta/信息比率）',
        'FUND360_DATA',
        True,
    ),
    EtfCapability(
        'fsfund_index360',
        'fsfund',
        '华宝指数360',
        '指数行业权重/成分权重/行情/历史估值/主力资金流',
        'INDX360_DATA',
        True,
    ),
)

_BY_KEY = {cap.key: cap for cap in CAPABILITIES}
_ETF_PROVIDERS = frozenset(cap.provider for cap in CAPABILITIES)


def provider_names() -> Tuple[str, ...]:
    return tuple(sorted(_ETF_PROVIDERS))


def is_etf_provider(provider: str) -> bool:
    """该 provider 是否属于 ETF/指数数据连接器（htbr / efund / etfirst / fsfund）。"""
    return provider in _ETF_PROVIDERS


def batchable_capabilities() -> Tuple[EtfCapability, ...]:
    """可批量入库的能力（批量 job 用系统 Key 抓公开市场数据）。"""
    return tuple(cap for cap in CAPABILITIES if cap.batchable)


def _connector(provider: str):
    """按 provider 取连接器实例（延迟导入，避免 import 期拉起全部依赖）。"""
    from app.services.etf_connectors.efund import EfundConnector
    from app.services.etf_connectors.etfirst import EtfirstConnector
    from app.services.etf_connectors.fsfund import FsfundConnector
    from app.services.etf_connectors.htbr import HuataiConnector

    connectors = {
        'htbr': HuataiConnector,
        'efund': EfundConnector,
        'etfirst': EtfirstConnector,
        'fsfund': FsfundConnector,
    }
    cls = connectors.get(provider)
    if cls is None:
        raise EtfConnectorError(f'未登记的 ETF 数据 provider：{provider}')
    return cls()


def invoke_etf(
    capability: str,
    params: Dict[str, Any],
    *,
    user_id: Optional[str] = None,
    scope: DataScope | str = DataScope.PUBLIC_MARKET,
) -> Any:
    """调用一个 ETF 数据能力。

    Args:
        capability: CAPABILITIES 中登记的能力 key。
        params: 业务参数（原样透传给 provider，口径以各家 SKILL.md 为准）。
        user_id: 用户身份；非空走用户自己的 Key，为空走系统 Key（后台 job）。
        scope: 数据归属，默认公开市场数据。

    Returns:
        provider 解析后的 data 部分（dict / list）。

    Raises:
        ValueError: 能力未登记。
        McpUserTokenMissing: 用户上下文但用户没接自己的 Key（不回退系统 Key）。
        EtfConnectorError: 上游调用失败。
    """
    cap = _BY_KEY.get(capability)
    if cap is None:
        raise ValueError(f'未登记的 ETF 数据能力：{capability}')
    token = resolve_token(cap.provider, scope, user_id)
    if user_id is None:
        # 系统 Key 调用记账（华泰 500/日整把 Key 共享；批量预取按此账算剩余额度）
        from app.services.etf_connectors.usage_ledger import metered, record_system_call

        if metered(cap.provider):
            record_system_call(cap.provider)
    return _connector(cap.provider).call(cap.upstream, params, token)


def verify_etf(provider: str, user_id: Optional[object]) -> Dict[str, Any]:
    """用当前用户凭据校验一家 ETF 连接器，返回与 MCP 连接校验同形的工具清单。

    连接卡是 static_token：有用户身份时 ``resolve_token`` 只走用户自己的 Key，
    未连接直接抛 ``McpUserTokenMissing``（不回退系统 Key）。工具清单从
    CAPABILITIES 派生，与连接页动作同源，前端可按 action_key 映射中文名。
    """
    token = resolve_token(provider, DataScope.PUBLIC_MARKET, user_id=user_id)
    result = _connector(provider).verify(token)
    caps = [cap for cap in CAPABILITIES if cap.provider == provider]
    return {
        'provider': provider,
        'ok': bool(result.get('ok')),
        'tool_count': len(caps),
        'tools': [{'name': cap.key, 'description': cap.summary} for cap in caps],
    }


__all__ = [
    'EtfCapability',
    'CAPABILITIES',
    'invoke_etf',
    'is_etf_provider',
    'provider_names',
    'verify_etf',
    'batchable_capabilities',
]
