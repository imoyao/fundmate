# -*- coding: utf-8 -*-
"""同步能力矩阵（D140）：上游账户能同步哪些数据、各自落在哪里。

为什么把这张表放在代码里、而不是让前端自己按 provider 猜：

- 前端的「能力胶囊」来自 ``mcp_provider_actions``（产品定义），它回答的是
  「这家服务声称能做什么」；本模块回答的是「**我们真的接了什么**」。两者混用会
  出现「卡片上写着能同步盈亏、点进去什么都没有」——#3326 之前「假导入」的同一类
  问题，只是发生在能力展示层。
- 因此每条能力都带 ``status``：``ready`` = 已接通并有落点；``planned`` = 上游有这个
  工具、但我们还没定义落点口径（本地按流水复算，直接覆盖会改坏账）。前端把
  ``planned`` 灰显成「待接入」，而不是给一个点了没反应的按钮。

新增一条 ``ready`` 能力的判据（防止「登记即完成」）：必须有对应工具、有落点
（**表、列、或既有记录上的字段**都算，前提是「读者只有一个」）、并且有测试钉住
「数据真的进了那个落点」。D140 的「账户汇总」就是落在一列上（``mcp_sync_audits
.summary_json``），而不是新表——落点形态不是判据，**有没有真正的写入与读取**才是。
"""

from typing import Any, Dict, List, Tuple

from app.services.mcp.provider_catalog import PROVIDER_CATALOG
from app.services.mcp.registry import UnknownMcpProvider, get_provider

#: 证券类账户组（use 股票工具）；其余视为基金账户组（use 基金工具）
STOCK_GROUPS = ('fund_key', 'rzrq_fund_key', 'manual_id')
FUND_GROUPS = ('fund_id', 'cust_id')

STATUS_READY = 'ready'
STATUS_PLANNED = 'planned'

#: (key, 名称, 说明, 状态, {family: 上游工具名})
#: 顺序即页面展示顺序：已接通的在前，待接入的在后。
SYNC_KINDS: Tuple[Tuple[str, str, str, str, Dict[str, str]], ...] = (
    (
        'position',
        '持仓对账',
        '拉上游持仓与本地账本逐条比对，只出结论、不写账本',
        STATUS_READY,
        {'stock': 'queryStockPosition', 'fund': 'queryFundAccount'},
    ),
    (
        'flows',
        '成交流水',
        '把上游成交记录导入账本（勾选后写入，按指纹去重）',
        STATUS_READY,
        {'stock': 'queryMoneyHistory', 'fund': 'queryFundSummaryHistory'},
    ),
    (
        'statement',
        '账户汇总',
        '上游每次同步声明的总资产 / 可用资金 / 总负债随审计留痕，用于跨口径核对',
        STATUS_READY,
        {'stock': 'queryStockPosition', 'fund': 'queryFundAccount'},
    ),
    (
        'pnl',
        '盈亏与收益',
        '上游盈亏汇总与收益日历：本地已按流水复算（FIFO 配对 / PnlDailySnapshot），上游那份只作对照，不落第二份日线',
        STATUS_PLANNED,
        {'stock': 'queryPnlSummary', 'fund': 'queryFundHoldingReturns'},
    ),
    (
        'cleared',
        '已清仓记录',
        '上游清仓历史，可与本地 FIFO 配对出的清仓周期相互校验',
        STATUS_PLANNED,
        {'stock': 'queryClearedPosition'},
    ),
)

#: provider 展示名（代码目录是真相源，seed 只是把它写进库给连接页用）
_PROVIDER_NAMES = {item['provider']: item['name'] for item in PROVIDER_CATALOG}


def family_of(group: str) -> str:
    """账户组 → 数据族（stock / fund）。未知组按 fund 处理会让证券账户用错工具，
    故只认白名单：两者都不在时返回空串，由调用方过滤掉所有能力（fail closed）。"""
    if group in STOCK_GROUPS:
        return 'stock'
    if group in FUND_GROUPS:
        return 'fund'
    return ''


def provider_display_name(provider: str) -> str:
    """服务显示名：静态目录优先；连接器从适配器取（未登记时回退 provider 原名）。"""
    if provider in _PROVIDER_NAMES:
        return _PROVIDER_NAMES[provider]
    from app.services.connectors.registry import ConnectorNotFound, get_connector  # noqa: PLC0415

    try:
        return get_connector(provider).name
    except ConnectorNotFound:
        return provider


#: 连接器能力 key → 同步能力展示（复用 MCP 同一条 ``SYNC_KINDS`` 文案）
_CONNECTOR_SYNC_CAPABILITY = {
    'position': 'ACCOUNT_HOLDING',
    'flows': 'TRADE_QUERY',
    'statement': 'ACCOUNT_HOLDING',
}


def _connector_capabilities(provider: str) -> List[Dict[str, Any]]:
    from app.services.connectors.registry import get_connector  # noqa: PLC0415

    enabled = {cap.key for cap in get_connector(provider).capabilities if cap.enabled}
    kinds = {item[0]: item for item in SYNC_KINDS}
    items: List[Dict[str, Any]] = []
    for key, cap_key in _CONNECTOR_SYNC_CAPABILITY.items():
        if cap_key not in enabled:
            continue
        _, label, detail, status, _ = kinds[key]
        items.append({'key': key, 'label': label, 'detail': detail, 'status': status, 'tool': cap_key})
    return items


def capabilities_for(provider: str, group: str) -> List[Dict[str, Any]]:
    """该上游账户当前可同步的数据清单（含 planned；工具不存在的直接不列）。

    工具不存在就整条不列，而不是列成 unavailable：能力清单是「你能做什么」，
    列一堆「你不能做什么」只会稀释信息。``planned`` 是例外——它是我们自己还没做，
    上游确实有，值得让用户知道路线图。
    """
    from app.services.connectors.registry import is_connector  # noqa: PLC0415

    if is_connector(provider):
        return _connector_capabilities(provider)
    family = family_of(group)
    if not family:
        return []
    try:
        provider_obj = get_provider(provider)
    except UnknownMcpProvider:
        # 已下架 / 改名后的历史绑定：账本页不能因此 500，能力清单按空处理
        return []
    available = getattr(provider_obj, 'tool_capabilities', None) or {}
    items: List[Dict[str, Any]] = []
    for key, label, detail, status, tools in SYNC_KINDS:
        tool = tools.get(family)
        if not tool or tool not in available:
            continue
        items.append({'key': key, 'label': label, 'detail': detail, 'status': status, 'tool': tool})
    return items
