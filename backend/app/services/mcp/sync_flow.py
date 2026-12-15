# -*- coding: utf-8 -*-
"""数据对账流（#3304 起，2026-11-29 改为只读对账）：账户发现 → 工具调用 → 差异比对 → 审计留痕。

解决的事实（全部 2026-11-28 真机采样）：tzzb 的 15 个工具都要求账户参数
（fundKey/rzrqFundKey/manualId/fundId/custId），**未用的类型必须传空串**（不是省略）；
账户键必须先调 ``promptAccountSelection``（required ``scope``）动态获取，
返回按 param 分组的五组列表。选错账户类型（证券同步选了基金账户）会让
上游返回与所选账户对不上的数据。

── 为什么是「对账」而不是「导入」（2026-11-29 用户裁定 + 真机数据验证）──
改之前 ``imported=True`` 只写一行审计、**一个字段都没进账本**，前端却显示
「校验通过 · 完成」——是**假导入**：用户以为同步好了，账本其实没变。
更要紧的是直接写入会毁账本：拿真机 payload 对 ledger 12 实测，上游 30 笔、
本地 150 行，其中 159316 上游 13500 份而本地 0、159857 上游 35000 而本地 9000，
成本价也普遍不一致。照那个数据覆盖下去，本地账本当场失真。

所以本模块只产出**对账结论**，不写 positions / transactions（返回值里
``wrote: False`` 是契约的一部分，不是注释）：

1. ``fetch_accounts``：拉账户清单，按五组归一化（每组附中文名与工具参数名）；
2. ``run_reconcile``：装配参数调上游 → 与**该账本**的本地持仓逐条比对 →
   产出差异行与计数 → 写审计；
3. 前端拿到差异表，由人决定「忽略 / 期初建仓 / 去核对本地流水」。

上游持仓是**别人的账**（某时点余额快照：数量 + 成本价 + 市值，没有方向、
没有成交时间），本地持仓是**我的账**（由成对流水累加，``#3135`` 份额不变量）。
两者只能对账，不能相搬；真要写入必须生成**流水**（期初建仓另开卡）。

置信度判定（现口径）：
- ``high``：结构完整 且 本地账本非空 且「上游有本地无 + 本地有上游无」占比 < 50%；
- ``low``：其余情况。低置信不等于「数据错」，而是「需要人确认」——尤其
  ``ledger_state='empty'``（本地账本**真正为空**：既无持仓行也无流水行，可能只是
  首次对账）必须与「差异率过高，可能绑错账本」区分开，否则新账本会被误报成绑错。
  全清仓但仍留有历史流水的账本不是空账本（有历史就不能期初建仓，否则会叠加仓位）。

上游异常（``isError`` / 非 JSON）由传输层类型化抛出（``McpError`` 家族），
审计行记 ``confidence='error'`` 后原样上抛，不吞错。
"""

import json
from typing import Any, Dict, List, Optional, Set, Tuple

from app.core.coerce import to_float_or_none as _to_float
from app.core.database import user_session
from app.core.time_utils import now_shanghai
from app.models.mcp_sync_audit import PAYLOAD_MAX_CHARS, McpSyncAudit
from app.services.mcp.connection_check import _post_factory
from app.services.mcp.credentials import DataScope, resolve_token
from app.services.mcp.errors import McpBadResponse, McpError
from app.services.mcp.oauth_connection_routes import resolve_connection_route
from app.services.mcp.registry import get_provider
from app.services.mcp.transport import McpTransport
from app.services.mcp.user_credentials import credential_auth_type

#: 账户发现工具（真机 schema：required=['scope']；scope=all 返回全部账户）
ACCOUNT_TOOL = 'promptAccountSelection'

#: 账户分组 → (中文名, 工具参数名)。顺序即前端展示顺序；组键是上游原文，
#: **不要**改成本地概念（前端直接展示这里的 label）。
ACCOUNT_GROUPS: Dict[str, Tuple[str, str]] = {
    'fund_key': ('证券账户', 'fundKey'),
    'rzrq_fund_key': ('融资融券', 'rzrqFundKey'),
    'manual_id': ('手工券商', 'manualId'),
    'fund_id': ('手工基金', 'fundId'),
    'cust_id': ('爱基金客户号', 'custId'),
    # 连接器单一登录账户（provider 即账户 id；组键/参数名与 connectors.accounts 对齐）
    'connector': ('连接器账户', 'account'),
}

#: 仅 MCP 账户发现需要遍历的五组（连接器组由各自适配器返回，不在 promptAccountSelection 里）
MCP_ACCOUNT_GROUPS = tuple(group for group in ACCOUNT_GROUPS if group != 'connector')

#: 可同步工具 → (工具族, 允许的账户分组)。参数集由组参数名推导：
#: 证券工具的 schema 就是 fundKey/rzrqFundKey/manualId，基金工具是 fundId/custId
#: ——按组推导参数恰好与 schema 对齐，不用再维护一份参数清单。
SYNC_TOOLS: Dict[str, Tuple[str, Tuple[str, ...]]] = {
    'queryStockPosition': ('stock', ('fund_key', 'rzrq_fund_key', 'manual_id')),
    'queryFundAccount': ('fund', ('fund_id', 'cust_id')),
}

#: 账户分组 → 同步工具（从 SYNC_TOOLS 反推，唯一真相）。交互层只让用户选
#: 「账户类型（组）→ 账户」，用哪个工具是本模块的实现细节，前端不传工具名。
GROUP_TOOL: Dict[str, str] = {group: tool for tool, (_, allowed) in SYNC_TOOLS.items() for group in allowed}

# ── 对账行状态（前端按此分组渲染，顺序即展示优先级）──
ROW_ONLY_UPSTREAM = 'only_upstream'  # 上游有、本地没有（新增候选）
ROW_ONLY_LOCAL = 'only_local'  # 本地有、上游没有（本地多记 / 上游已清仓）
ROW_QUANTITY_DIFF = 'quantity_diff'  # 代码对得上但数量不一致
ROW_MARKET_VALUE_DIFF = 'market_value_diff'  # 上游只有市值口径（连接器），市值不一致
ROW_COST_DIFF = 'cost_diff'  # 数量一致但成本价不一致（多为口径差）
ROW_MATCH = 'match'  # 数量与成本都在容差内
ROW_STATUSES = (
    ROW_ONLY_UPSTREAM,
    ROW_ONLY_LOCAL,
    ROW_QUANTITY_DIFF,
    ROW_MARKET_VALUE_DIFF,
    ROW_COST_DIFF,
    ROW_MATCH,
)

#: 本地账本状态。``empty`` 必须与「绑错账本」分开：新账本对账永远差异 100%，
#: 但那不是错误，是还没有可比的东西。
LEDGER_EMPTY = 'empty'
LEDGER_OK = 'ok'

#: 数量容差（份）：场内是整数份，场外基金最多 4 位小数，0.01 份以内视为一致。
QUANTITY_TOLERANCE = 0.01
#: 成本价相对容差：上游成本可能含费 / 按摊薄算，与本地买入均价存在系统性小差，
#: 5% 以内不报差异（超过就该看了——真机样本里的差异都在 10% 以上）。
COST_TOLERANCE_PCT = 0.05
#: 市值相对容差（连接器口径）：上游只有市值，差异多来自估值日/行情或份额差，
#: 1% 以内视为一致，超出才报「市值不一致」。
MARKET_VALUE_TOLERANCE_PCT = 0.01
#: 差异率超过它就判低置信（可能绑错账本）：只统计「一边有另一边没有」的行。
SUSPECT_DIFF_RATIO = 0.5


class SyncSelectionError(ValueError):
    """账户选择不合法（未选账户 / 类型与工具错位）。视图层转 422。"""


# ── 传输 ──
def _transport_for(provider: str, user_id: int) -> Tuple[McpTransport, str]:
    """构造打用户凭据的传输层（与连接校验同构；route 按认证方式选路）。"""
    provider_obj = get_provider(provider)
    token = resolve_token(provider, DataScope.USER_PRIVATE, user_id=user_id)
    route = resolve_connection_route(provider, credential_auth_type(user_id, provider), token)
    transport = provider_obj.build_transport(_post_factory(provider_obj, token, route))
    return transport, token


def _parse_json_result(text: str, provider: str, what: str) -> Dict[str, Any]:
    """工具返回的文本片段 → dict；不是 JSON / 不是对象都按坏响应类型化上抛。"""
    try:
        payload = json.loads(text)
    except ValueError as exc:
        raise McpBadResponse(f'{what}返回不是 JSON', provider=provider) from exc
    if not isinstance(payload, dict):
        raise McpBadResponse(f'{what}返回不是对象', provider=provider)
    return payload


# ── 第一步：账户发现 ──
def fetch_accounts(provider: str, user_id: int) -> Dict[str, Any]:
    """拉上游账户清单并按五组归一化；组缺失按空组处理（上游只回非空组）。

    Raises:
        SyncSelectionError: provider 没有账户发现工具（不支持同步）。
        McpError: 凭据缺失 / 上游失败 / 返回结构异常（均已脱敏）。
    """
    from app.services.connectors.registry import is_connector  # noqa: PLC0415 - 避免顶层循环依赖

    if is_connector(provider):
        from app.services.connectors.accounts import fetch_connector_accounts  # noqa: PLC0415

        return fetch_connector_accounts(provider, user_id)
    capabilities = getattr(get_provider(provider), 'tool_capabilities', None) or {}
    if ACCOUNT_TOOL not in capabilities:
        raise SyncSelectionError('该服务暂不支持账户选择，无法发起同步')
    transport, token = _transport_for(provider, user_id)
    text = transport.call_tool(
        ACCOUNT_TOOL,
        {'scope': 'all'},
        token=token,
        capability='sync_account_selection',
        scope=str(user_id),
    )
    raw = _parse_json_result(text, provider, '账户清单')
    # 绑定状态（#3315 阶段②）：已绑定的账户向导预选 + 带出落点账本
    from app.services.mcp.account_link import links_for  # noqa: PLC0415 - 避免循环导入

    links = links_for(user_id, provider)
    groups = []
    for group in MCP_ACCOUNT_GROUPS:
        label, param = ACCOUNT_GROUPS[group]
        entries = raw.get(group)
        accounts = []
        for item in entries if isinstance(entries, list) else []:
            if not isinstance(item, dict) or not item.get('id'):
                continue  # 畸形条目丢弃，不让一条脏数据炸掉整页账户
            account_id = str(item['id'])
            accounts.append(
                {
                    'id': account_id,
                    'name': str(item.get('name') or ''),
                    'lastSyncTime': item.get('lastSyncTime') or None,
                    'link': links.get(f'{group}:{account_id}'),
                }
            )
        groups.append({'group': group, 'label': label, 'param': param, 'accounts': accounts})
    return {'provider': provider, 'groups': groups}


# ── 参数装配 ──
def tool_for_accounts(accounts: List[Dict[str, Any]]) -> str:
    """所选账户 → 同步工具：组的工具归属必须一致（混族 = 前端漏拦，这里兜底）。

    组键未知同样拒绝——组清单是账户发现下发的，前端不存映射，出现未知组
    说明请求被伪造或版本错位。
    """
    tools = set()
    for acc in accounts:
        group = str(acc.get('group') or '')
        tool = GROUP_TOOL.get(group)
        if tool is None:
            label = ACCOUNT_GROUPS.get(group, (group, ''))[0]
            raise SyncSelectionError(f'未知的账户类型（{label}），请重新拉取账户清单')
        tools.add(tool)
    if len(tools) > 1:
        raise SyncSelectionError('所选账户类型不属于同一类数据，请分开同步')
    return tools.pop()


def build_tool_args(tool: str, accounts: List[Dict[str, Any]]) -> Dict[str, str]:
    """所选账户 → 工具参数：同组多个 id 逗号拼接，未选组传**空串**（上游契约）。

    组不在工具允许范围内 = 用户选错了账户类型（证券同步选了基金账户），
    在这里响亮拒绝——这是 API 层的双层校验（UI 层由选择器按工具过滤）。
    """
    _, allowed = SYNC_TOOLS[tool]
    by_group: Dict[str, List[str]] = {}
    for acc in accounts:
        group = str(acc.get('group') or '')
        if group not in allowed:
            label = ACCOUNT_GROUPS.get(group, (group, ''))[0]
            raise SyncSelectionError(f'所选账户类型（{label}）与该同步工具不匹配')
        acc_id = str(acc.get('id') or '')
        if acc_id:
            by_group.setdefault(group, []).append(acc_id)
    args: Dict[str, str] = {}
    for group in allowed:
        ids = dict.fromkeys(by_group.get(group, []))  # 去重保序
        args[ACCOUNT_GROUPS[group][1]] = ','.join(ids)
    return args


# ── 置信度判定 ──
def _code_key(code: Any) -> str:
    """代码归一：有数字取数字（SH600519 / OF017787 → 600519 / 017787）；
    纯字母码（如连接器 tg 的 XCOVSEX / 活期宝 hqb）保大写，避免被丢成空串。"""
    raw = str(code or '').strip()
    digits = ''.join(ch for ch in raw if ch.isdigit())
    return digits or raw.upper()


def _local_positions(user_id: int, ledger_id: int) -> Dict[str, Dict[str, Any]]:
    """**该账本**的本地持仓，按数字代码索引（上游代码只有数字形态）。

    必须按 ``ledger_id`` 过滤，不能按 family：family 级全量会把别的账本的持仓
    算进本次对账——历史实现就是这么写的，结果「账本绑错了」这一最需要被发现
    的情况，恰好被另一个账本的重合掩盖成正常。

    单位换算：``quantity`` 是万分之一份、``avg_price`` / ``current_price`` 是
    万分之一元；对账用人类单位（份 / 元）展示，省得前端再猜一次单位。
    """
    from app.domains.positions.models import Position
    from app.domains.users.models import User

    with user_session() as db:
        user = db.get(User, user_id)
        if user is None or not user.family_id:
            return {}
        rows = (
            db.query(
                Position.id,
                Position.symbol,
                Position.name,
                Position.quantity,
                Position.avg_price,
                Position.current_price,
            )
            .filter(Position.family_id == user.family_id, Position.ledger_id == ledger_id)
            .all()
        )
    positions: Dict[str, Dict[str, Any]] = {}
    for position_id, symbol, name, quantity, avg_price, current_price in rows:
        code = _code_key(symbol)
        if not code:
            continue
        held = (quantity or 0) / 10000.0
        price = (current_price or 0) / 10000.0
        positions[code] = {
            'position_id': position_id,
            'symbol': symbol,
            'name': name,
            'quantity': held,
            'avgPrice': (avg_price or 0) / 10000.0,
            'currentPrice': price,
            'marketValue': held * price,
        }
    return positions


def ledger_is_empty(ledger_id: int) -> bool:
    """账本是否**真正为空**：既没有任何持仓行，也没有任何流水行。

    为什么不能用「当前持仓 quantity > 0 是否为空」当判据：全清仓的账本当前持仓
    为 0、但流水满页；按持仓判空会让期初建仓写进去，份额与成本在历史之上再叠一遍。
    调用方负责先校验 ledger 归属（本函数只按 ledger_id 读，不判越权）。
    """
    from app.domains.positions.models import Position
    from app.domains.transactions.models import Transaction

    with user_session() as db:
        if db.query(Position.id).filter(Position.ledger_id == ledger_id).first() is not None:
            return False
        return db.query(Transaction.id).filter(Transaction.ledger_id == ledger_id).first() is None


def _item_field(item: Dict[str, Any], *keys: str) -> Optional[str]:
    for key in keys:
        if item.get(key):
            return str(item[key])
    return None


def _parse_holdings(
    payload: Dict[str, Any],
    *,
    list_key: str,
    code_key: str,
    name_key: str,
    summary_keys: Tuple[str, ...],
    what: str,
) -> Tuple[List[str], Dict[str, Any], List[Dict[str, Any]]]:
    """结构校验 + 上游条目抽取，返回 (结构性问题, 账户汇总, 条目)。

    只判「这份返回本身看起来正常吗」，**不做重合度**——重合度必须按账本算，
    由 :func:`reconcile_rows` 负责。

    抽字段口径来自 2026-11-29 真机 payload（15310 字符）：账户级
    ``availableFunds`` / ``totalMarketValue`` / ``totalAsset`` / ``totalLiability``；
    持仓级 ``stockCode`` / ``stockName`` / ``holdQuantity`` / ``costPrice`` /
    ``currentPrice`` / ``marketValue`` / ``holdProfit`` / ``holdDays``。
    原实现只抽 4 个（code/name/marketValue/quantity），把 ``costPrice`` 丢掉 ⇒
    成本根本没法对账，只剩「数量看着差不多」这一半信息。
    """
    reasons: List[str] = []
    entries = payload.get(list_key)
    if not isinstance(entries, list):
        reasons.append(f'返回结构里没有{what}列表（{list_key}），不像一次成功的{what}查询')
        entries = []
    summary: Dict[str, Any] = {'count': len(entries)}
    for key in summary_keys:
        value = _to_float(payload.get(key))
        summary[key] = value
        if value is None:
            reasons.append(f'缺少汇总字段（{key}）')
    items: List[Dict[str, Any]] = []
    bad_entries = 0
    # 上限 500 只防上游返回异常巨大的数组（真机 30 条）；对账要看全部，不能像
    # 预览那样截前 50——截断会让「差异恰好都在后面」这种情况完全隐形。
    for entry in entries[:500]:
        if not isinstance(entry, dict):
            bad_entries += 1
            continue
        items.append(
            {
                'code': _item_field(entry, code_key),
                'name': _item_field(entry, name_key),
                'quantity': _to_float(_item_field(entry, 'holdQuantity', 'holdAmount')),
                'costPrice': _to_float(_item_field(entry, 'costPrice')),
                'currentPrice': _to_float(_item_field(entry, 'currentPrice')),
                'marketValue': _to_float(_item_field(entry, 'marketValue')),
                'profit': _to_float(_item_field(entry, 'holdProfit')),
                'holdDays': _to_float(_item_field(entry, 'holdDays')),
            }
        )
    if bad_entries:
        reasons.append(f'{what}里有 {bad_entries} 条无法解析的条目')
    if not items:
        reasons.append(f'{what}为空（该账户可能没有{what}，或账户类型选错了）')
    return reasons, summary, items


def _cost_differs(upstream_cost: Optional[float], local_cost: Optional[float]) -> bool:
    """成本价是否超出相对容差。任一缺失时不判差异（缺字段归结构校验管）。"""
    if upstream_cost is None or local_cost is None:
        return False
    base = max(abs(upstream_cost), abs(local_cost))
    if base == 0:
        return False
    return abs(upstream_cost - local_cost) / base > COST_TOLERANCE_PCT


def _market_value_differs(upstream_value: Optional[float], local_value: Optional[float]) -> bool:
    """市值是否超出容差（连接器口径）；任一侧缺失无法证明一致，按差异展示。"""
    if upstream_value is None or local_value is None:
        return True
    base = max(abs(upstream_value), abs(local_value))
    if base == 0:
        return False
    return abs(upstream_value - local_value) > max(0.01, base * MARKET_VALUE_TOLERANCE_PCT)


def _classify_row(
    item: Dict[str, Any],
    local: Optional[Dict[str, Any]],
    mode: str,
) -> str:
    if local is None:
        return ROW_ONLY_UPSTREAM
    if mode == 'market_value':
        if _market_value_differs(item.get('marketValue'), local.get('marketValue')):
            return ROW_MARKET_VALUE_DIFF
        return ROW_MATCH
    up_qty = item.get('quantity')
    if up_qty is None or abs(up_qty - local['quantity']) > QUANTITY_TOLERANCE:
        return ROW_QUANTITY_DIFF
    return ROW_COST_DIFF if _cost_differs(item.get('costPrice'), local['avgPrice']) else ROW_MATCH


def reconcile_rows(
    upstream_items: List[Dict[str, Any]],
    local_positions: Dict[str, Dict[str, Any]],
    *,
    mode: str = 'quantity',
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """上游条目 × 该账本本地持仓 → 逐条对账行 + 计数。**不做任何写入。**

    本地 ``quantity=0`` 的行（历史清仓留下的僵尸行）不参与「本地有上游无」的
    逐条展示：一个跑了多年的账本会刷出上百条这种行，真正的差异会被淹掉。
    它们只计数（``dormant_local``）——「已清仓但持仓行还在」值得知道，
    但不是这次对账的主要信号。

    ``mode='quantity'``（MCP 持仓：数量+成本）或 ``'market_value'``（连接器：上游
    只有市值，按市值容差比对，不伪造数量/成本差异）。
    """
    rows: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {status: 0 for status in ROW_STATUSES}
    counts['upstream'] = len(upstream_items)
    counts['dormant_local'] = 0

    seen: Set[str] = set()
    for item in upstream_items:
        code = _code_key(item.get('code'))
        if not code or code in seen:
            continue
        seen.add(code)
        local = local_positions.get(code)
        status = _classify_row(item, local, mode)
        rows.append(_build_row(code, item, local, status))
        counts[status] += 1

    for code, local in local_positions.items():
        if code in seen:
            continue
        if local['quantity'] <= QUANTITY_TOLERANCE:
            counts['dormant_local'] += 1
            continue
        rows.append(_build_row(code, None, local, ROW_ONLY_LOCAL))
        counts[ROW_ONLY_LOCAL] += 1

    # 有差异的排前面，一致的压尾：用户先看该处理的
    order = {status: index for index, status in enumerate(ROW_STATUSES)}
    rows.sort(key=lambda row: (order[row['status']], row['code']))
    return rows, counts


def _delta(upstream_value: Optional[float], local_value: Optional[float], digits: int = 4) -> Optional[float]:
    """差值一律「上游 − 本地」；任一侧缺失返回 None（缺就是缺，不补 0 冒充差异）。"""
    if upstream_value is None or local_value is None:
        return None
    return round(upstream_value - local_value, digits)


def _upstream_side(up: Dict[str, Any]) -> Dict[str, Any]:
    return {
        'quantity': up.get('quantity'),
        'costPrice': up.get('costPrice'),
        'currentPrice': up.get('currentPrice'),
        'marketValue': up.get('marketValue'),
        'profit': up.get('profit'),
        'holdDays': up.get('holdDays'),
    }


def _local_side(local: Dict[str, Any]) -> Dict[str, Any]:
    return {
        'position_id': local['position_id'],
        'symbol': local['symbol'],
        'name': local['name'],
        'quantity': round(local['quantity'], 4),
        'avgPrice': round(local['avgPrice'], 4),
        'marketValue': round(local['marketValue'], 2),
    }


def _build_row(
    code: str,
    upstream: Optional[Dict[str, Any]],
    local: Optional[Dict[str, Any]],
    status: str,
) -> Dict[str, Any]:
    """组一行对账结果。两侧都可能缺（只上游 / 只本地），缺的一侧输出 None。

    ``costPct`` 用相对差（分母取两侧较大值），因为「差 0.01 元」在 1 元的票上
    和 100 元的票上完全不是一回事；前端按百分比展示才不会误导。
    """
    up = upstream or {}
    local_side = local or {}
    up_cost = up.get('costPrice')
    lo_cost = local_side.get('avgPrice')
    cost_delta = _delta(up_cost, lo_cost)
    base = max(abs(up_cost or 0), abs(lo_cost or 0))
    return {
        'code': code,
        'name': str(up.get('name') or local_side.get('name') or ''),
        'status': status,
        'upstream': _upstream_side(up) if upstream else None,
        'local': _local_side(local_side) if local else None,
        'diff': {
            'quantity': _delta(up.get('quantity'), local_side.get('quantity')),
            'costPrice': cost_delta,
            'costPct': None if not base or cost_delta is None else round(cost_delta / base, 4),
            'marketValue': _delta(up.get('marketValue'), local_side.get('marketValue'), 2),
        },
    }


def assess_reconcile(*, reasons: List[str], counts: Dict[str, int], ledger_state: str) -> str:
    """对账结论：结构性问题 / 本地空账本 / 差异率过高 → low。

    差异率只算「一边有一边没有」。数量差与成本差是**对得上的同一个标的**
    （代码能对上 = 账户没选错），只是账实不符——那是用户要处理的事，
    不是「可能绑错账本」。把两者混进差异率，会让一个正常账户因为几笔
    记录不全就被判成绑错。
    """
    if reasons:
        return 'low'
    if ledger_state == LEDGER_EMPTY:
        return 'low'
    comparable = counts['upstream'] + counts[ROW_ONLY_LOCAL]
    if not comparable:
        return 'low'  # 两边都没有：上游空仓，结构校验那一步已记 reason
    missing = counts[ROW_ONLY_UPSTREAM] + counts[ROW_ONLY_LOCAL]
    return 'low' if missing / comparable > SUSPECT_DIFF_RATIO else 'high'


# ── 审计 ──
def _write_audit(
    user_id: int,
    provider: str,
    tool: str,
    accounts: List[Dict[str, Any]],
    confidence: str,
    reasons: List[str],
    imported: bool,
    payload: Optional[Dict[str, Any]],
    ledger_id: Optional[int] = None,
    summary: Optional[Dict[str, Any]] = None,
) -> None:
    """审计行**永不抛**：留痕失败不能让对账白跑（同 call_log.persist 纪律）。

    ``ledger_id`` 是当时的比对落点（#3315 阶段②）；事后改绑不回写历史审计行。
    ``forced`` 恒记 False：2026-11-29 起同步只对账、不写账本，「低置信强制导入」
    这条路已经不存在了。``imported`` 也恒为 False，但**列保留**——历史审计行里
    的 True 记录了当年那次「假导入」，是查旧账的唯一证据，不能删。

    D140：``upstream_account_id`` 与 ``summary_json`` 都在这一行里落，与 ``payload``
    **同行**——账本页的「上游声明」由此投影而来，物理上不可能与原始报文分叉。
    ``upstream_account_id`` 从 ``accounts[0]`` 取：``validate_sync_request`` 已强制
    一次一个账户，这里不再重复校验（重复校验失败该抛，而不是静默写 NULL）。

    提交语义照 ``user_credentials._session_for_write``：请求上下文里由 teardown
    统一提交；job / CLI / 探针（非请求上下文）里 ``user_session()`` 只关闭不提交，
    **必须在这里补 commit**，否则留痕随连接关闭静默丢失（实测转红的坑）。
    """
    try:
        snapshot = json.dumps(payload, ensure_ascii=False)[:PAYLOAD_MAX_CHARS] if payload else None
        digest = json.dumps(summary, ensure_ascii=False) if summary else None
        with user_session() as db:
            try:
                db.add(
                    McpSyncAudit(
                        user_id=user_id,
                        provider=provider,
                        tool=tool,
                        accounts_json=json.dumps(accounts, ensure_ascii=False),
                        confidence=confidence,
                        reasons_json=json.dumps(reasons, ensure_ascii=False),
                        forced=False,
                        imported=imported,
                        ledger_id=ledger_id,
                        payload=snapshot,
                        upstream_account_id=str(accounts[0].get('id')) if accounts else None,
                        summary_json=digest,
                    )
                )
                from flask import has_request_context

                if not has_request_context():
                    db.commit()
            except Exception:  # noqa: BLE001 - 写失败回滚后仍不打断业务流
                db.rollback()
                raise
    except Exception:  # noqa: BLE001 - 审计失败不允许打断业务流
        from loguru import logger

        logger.exception(f'同步审计落库失败 provider={provider} tool={tool}')


def validate_sync_request(
    provider: str,
    user_id: int,
    accounts: List[Dict[str, Any]],
    ledger_id: int,
) -> str:
    """校验一次对账请求，返回要调的上游工具名（**不触上游、不写库**）。

    是「建任务之前」的唯一校验入口（``sync_task.dispatch``）：未选账户 / 类型错位 /
    账本越权必须当场变成 422；worker 里 ``run_reconcile`` 会再校验一遍。
    """
    if not accounts:
        raise SyncSelectionError('请先选择要同步的账户')
    from app.services.connectors.registry import is_connector  # noqa: PLC0415 - 避免顶层循环依赖

    if is_connector(provider):
        from app.services.mcp.connector_reconcile import validate_connector_sync  # noqa: PLC0415

        return validate_connector_sync(provider, user_id, accounts, ledger_id)
    # 顺序有语义：先按组推导工具（混族 / 未知组在这里就被拒，理由更具体），
    # 再判断「一次只能一个」——2 个跨族账户要报「不是同一类数据」，不是「只能一个」。
    tool = tool_for_accounts(accounts)
    capabilities = getattr(get_provider(provider), 'tool_capabilities', None) or {}
    if tool not in capabilities:
        raise SyncSelectionError('该服务没有这个同步工具')
    if len(accounts) != 1:
        raise SyncSelectionError('一次只能同步一个账户，请分开同步')

    from app.services.mcp.account_link import BindError, ensure_bindable  # noqa: PLC0415 - 避免循环导入

    try:
        ensure_bindable(user_id, str(accounts[0].get('group') or ''), ledger_id)
    except BindError as exc:
        raise SyncSelectionError(str(exc)) from None
    return tool


# ── 主流程 ──
def run_reconcile(
    provider: str,
    user_id: int,
    accounts: List[Dict[str, Any]],
    ledger_id: int,
) -> Dict[str, Any]:
    """执行一次对账：推导工具 → 绑定落点 → 调上游 → 与该账本逐条比对 → 审计。

    工具由所选账户的组推导（:func:`tool_for_accounts`）——交互层只暴露
    「账户类型 → 账户名称」两级选择，工具名不进请求体。
    ``ledger_id`` 是比对落点，同时作为绑定（#3315 阶段②，唯一键 upsert 幂等）：
    用户选定「这个账户对应这个账本」本身就是一次声明，绑错了可以解绑/换绑。

    **只读**：返回值 ``wrote`` 恒为 False。上游持仓是别人的账（时点余额），
    本地持仓是我的账（流水累加），两者只能对账不能相搬；写入必须生成流水，
    由「期初建仓」那条链路单独做。本次拿到的上游汇总只写进**审计行**的摘要列
    （D140），既不新建快照表、也不碰账本字段——账本页的「上次同步」由那行投影而来。
    上游异常（McpError 家族）：审计记 ``error`` 后原样上抛，视图层透出上游文案。
    """
    if not accounts:
        raise SyncSelectionError('请先选择要同步的账户')
    from app.services.connectors.registry import is_connector  # noqa: PLC0415 - 避免顶层循环依赖

    if is_connector(provider):
        from app.services.mcp.connector_reconcile import run_connector_reconcile  # noqa: PLC0415

        return run_connector_reconcile(provider, user_id, accounts, ledger_id)
    tool = validate_sync_request(provider, user_id, accounts, ledger_id)

    # 同步即绑定（#3315 阶段②）：一次一个账户，绑定唯一键幂等；批量绑另开卡。
    from app.services.mcp.account_link import BindError, bind  # noqa: PLC0415 - 避免循环导入

    acc = accounts[0]
    try:
        bind(user_id, provider, str(acc.get('group')), str(acc.get('id')), ledger_id)
    except BindError as exc:
        raise SyncSelectionError(str(exc)) from None

    args = build_tool_args(tool, accounts)
    transport, token = _transport_for(provider, user_id)
    try:
        text = transport.call_tool(tool, args, token=token, capability=f'sync_{tool}', scope=str(user_id))
        payload = _parse_json_result(text, provider, '对账结果')
    except McpError as exc:
        _write_audit(user_id, provider, tool, accounts, 'error', [exc.user_message], False, None, ledger_id)
        raise

    family = SYNC_TOOLS[tool][0]
    if family == 'stock':
        reasons, summary, items = _parse_holdings(
            payload,
            list_key='holdings',
            code_key='stockCode',
            name_key='stockName',
            summary_keys=('totalAsset', 'totalMarketValue'),
            what='持仓',
        )
    else:
        reasons, summary, items = _parse_holdings(
            payload,
            list_key='funds',
            code_key='fundCode',
            name_key='fundName',
            summary_keys=('totalAsset',),
            what='基金持仓',
        )

    local_positions = _local_positions(user_id, ledger_id)
    # 空账本 = 既无持仓行也无流水行（全清仓账本仍有历史流水，不能当空账本）
    ledger_state = LEDGER_EMPTY if ledger_is_empty(ledger_id) else LEDGER_OK
    held_local = {code: p for code, p in local_positions.items() if p['quantity'] > QUANTITY_TOLERANCE}
    rows, counts = reconcile_rows(items, local_positions)
    confidence = assess_reconcile(reasons=reasons, counts=counts, ledger_state=ledger_state)

    if confidence == 'low':
        if ledger_state == LEDGER_EMPTY:
            reasons.append('本地账本还没有持仓：本次结果可作为期初建仓的参照（不会自动写入）')
        elif counts[ROW_ONLY_UPSTREAM] + counts[ROW_ONLY_LOCAL]:
            reasons.append(
                f'上游与本地账本差异较大（{counts[ROW_ONLY_UPSTREAM]} 笔仅上游有、'
                f'{counts[ROW_ONLY_LOCAL]} 笔仅本地有），可能绑错了账本'
            )

    local_market_value = round(sum(position['marketValue'] for position in held_local.values()), 2)
    upstream_market_value = summary.get('totalMarketValue')
    result = {
        # 契约的一部分，不是注释：本次对账**没有**写账本
        'mode': 'reconcile',
        'wrote': False,
        'tool': tool,
        'provider': provider,
        'account': {'group': str(acc.get('group')), 'id': str(acc.get('id'))},
        'ledger': {'id': ledger_id, 'name': _ledger_name(ledger_id)},
        'as_of': now_shanghai().isoformat(),
        'confidence': confidence,
        'ledger_state': ledger_state,
        'reasons': reasons,
        'account_summary': {
            'upstream': {
                'availableFunds': _to_float(payload.get('availableFunds')),
                'totalMarketValue': upstream_market_value,
                'totalAsset': summary.get('totalAsset'),
                'totalLiability': _to_float(payload.get('totalLiability')),
            },
            'local': {
                'positionCount': len(held_local),
                'marketValue': local_market_value,
                'dormantCount': counts['dormant_local'],
            },
            'diff': {
                'marketValue': None
                if upstream_market_value is None
                else round(upstream_market_value - local_market_value, 2),
            },
        },
        'counts': counts,
        'rows': rows,
    }
    _write_reconcile_audit(user_id, provider, tool, accounts, confidence, reasons, payload, ledger_id, result, family)
    return result


def _write_reconcile_audit(
    user_id: int,
    provider: str,
    tool: str,
    accounts: List[Dict[str, Any]],
    confidence: str,
    reasons: List[str],
    payload: Dict[str, Any],
    ledger_id: int,
    result: Dict[str, Any],
    family: str,
) -> None:
    """把本次对账的证据写进**一行**审计：原始报文 + 上游声明摘要（D140）。

    摘要与 ``payload`` 同行，账本页的「上次同步」由这行投影而来——不另建快照表，
    也就不存在「审计有、快照空」的双写不一致。摘要里带**对账当时**的本地对照值，
    是因为上游声明是时点的：拿此刻的本地市值去减它，差额里会混进行情波动。

    单独成函数而非在 ``run_reconcile`` 里铺开：那个函数已贴着 120 行闸门，
    这里是「证据落盘」的收尾，与比对逻辑无关。
    """
    from app.services.mcp.upstream_statement import statement_digest  # noqa: PLC0415 - 避免循环导入

    summary = statement_digest(result['account_summary']['upstream'], result['account_summary']['local'], family)
    _write_audit(user_id, provider, tool, accounts, confidence, reasons, False, payload, ledger_id, summary=summary)


def _ledger_name(ledger_id: int) -> Optional[str]:
    """落点账本名（结果页要显示「对的是哪个账本」，光有 id 用户认不出）。"""
    from app.domains.ledgers.models import Ledger  # noqa: PLC0415 - 避免循环导入

    with user_session() as db:
        ledger = db.get(Ledger, ledger_id)
        return ledger.name if ledger is not None else None
