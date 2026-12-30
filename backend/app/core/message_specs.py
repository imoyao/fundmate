# -*- coding: utf-8 -*-
"""站内消息契约注册表（设计文档 `docs/design/notifications-ia.md` §3）。

WHY 需要这张表
--------------
`source_type` 此前只是一个自由字符串：标题怎么写、点去哪、算不算待办、怎么折叠，
全部由各生产方自己拍。加第二种消息时又重写一套，第三次就没人记得口径了。

本模块把「一条消息长什么样」收敛成一张声明表。新增一种消息 = 在这里加一条 spec，
呈现层（`services/notification/notification_presenter.py`）与前端都由这张表驱动，前端零改动。

**最关键的一条约束**：`path` 返回 None 的消息**不允许发出**——
`notification_service.emit_many` 会抛 `ValueError`。理由是同一条设计判据：
没有可去的地方，就没有可做的事，它只会在未读里等着被点掉，最终把消息盒子变成垃圾场。

新增消息类型的填空清单见设计文档 §3.3。本文件只登记契约，不负责措辞拼接。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Literal, Optional
from urllib.parse import quote

from app.core.notification_categories import NotificationCategory, NotificationSourceType

#: 待办：用户需要动手才能消掉（不参与「全部已读」）。
KIND_TODO = 'todo'
#: 提醒：知道即可，读到就算完。
KIND_FYI = 'fyi'

MessageKind = Literal['todo', 'fyi']
PathBuilder = Callable[[Optional[str]], Optional[str]]
CollapseKey = Callable[[Optional[str]], str]


@dataclass(frozen=True)
class MessageSpec:
    """一种站内消息的完整契约。

    `action_label` / `path` / `kind` / `collapse` 四者共同构成消息的「四要素」：
    前端只读这四个字段，不再认识任何业务类别（`deeplink.ts` 的 category switch 已删）。
    """

    source_type: NotificationSourceType
    category: NotificationCategory
    kind: MessageKind
    level: str
    action_label: str
    path: PathBuilder
    collapse: CollapseKey
    ttl_days: Optional[int] = None


def _q(value: str) -> str:
    """URL 路径段 / 查询值转义（与前端 `encodeURIComponent` 对齐）。"""
    return quote(value, safe='')


def _strategy_path(source_key: Optional[str]) -> Optional[str]:
    """`symbol:strategy_code` → 策略配置页（带高亮参数，页面已支持 #3557）。

    用 `rfind(':')` 而不是 `split(':')`：策略 code 将来若含冒号，`split` 会把代码截成
    半截，页面拿着半截去筛，筛出空列表且不报错。
    """
    raw = (source_key or '').strip()
    sep = raw.rfind(':')
    if sep <= 0:
        return None
    symbol = raw[:sep].strip()
    code = raw[sep + 1 :].strip()
    if not symbol or not code:
        return None
    return f'/asset/strategies?symbol={_q(symbol)}&strategy={_q(code)}'


def _symbol_path(source_key: Optional[str]) -> Optional[str]:
    """纯标的键 → 策略配置页按标的筛选。"""
    symbol = (source_key or '').strip()
    return f'/asset/strategies?symbol={_q(symbol)}' if symbol else None


def _watchlist_path(source_key: Optional[str]) -> Optional[str]:
    """兜底自选页（未知品类）；真实落点由 notification_context 补成产品详情页区块。"""
    return '/watchlist' if (source_key or '').strip() else None


def _thermometer_path(_source_key: Optional[str]) -> Optional[str]:
    return '/explore?view=detail'


def _nt_signal_path(_source_key: Optional[str]) -> Optional[str]:
    """国家队信号 → 探市「国家队ETF」档（信号监控子视图）。"""
    return '/explore?view=etf'


def _report_path(_source_key: Optional[str]) -> Optional[str]:
    return '/analysis'


def _manager_report_path(source_key: Optional[str]) -> Optional[str]:
    """经理深度报告就绪 → `/manager/<mgrCode>/report`（路由真实存在，无键不许发）。"""
    mgr_code = (source_key or '').strip()
    return f'/manager/{_q(mgr_code)}/report' if mgr_code else None


def _rebalance_path(source_key: Optional[str]) -> Optional[str]:
    """组合调仓 → 组合详情「主理人调仓」区；历史多 code 聚合行落第一个组合。"""
    codes = [c.strip() for c in (source_key or '').split(',') if c.strip()]
    if not codes:
        return None
    return f'/portfolio/{_q(codes[0])}?section=advisor-adjusts'


def _reconcile_path(source_key: Optional[str]) -> Optional[str]:
    """对账中心。页面当前不读 query，故不带 focus 参数（带了也定位不到，等于假落点）。"""
    return '/investment/reconcile-workbench' if (source_key or '').strip() else None


def _same_source_key(source_key: Optional[str]) -> str:
    """折叠键 = 业务键本身：同一标的的反复跃迁折成一条。"""
    return (source_key or '').strip()


def _global_key(_source_key: Optional[str]) -> str:
    """全局类（温度计跨档）：同一时间窗内只留一条。"""
    return 'global'


def _sorted_codes(source_key: Optional[str]) -> str:
    """多组合：排序后拼接，避免「A,B」与「B,A」被当成两件事。"""
    codes = sorted(c.strip() for c in (source_key or '').split(',') if c.strip())
    return ','.join(codes)


MESSAGE_SPECS: dict[NotificationSourceType, MessageSpec] = {
    NotificationSourceType.STRATEGY_SIGNAL: MessageSpec(
        source_type=NotificationSourceType.STRATEGY_SIGNAL,
        category=NotificationCategory.STRATEGY,
        kind=KIND_FYI,
        level='P1',
        action_label='去策略配置',
        path=_strategy_path,
        collapse=_same_source_key,
        ttl_days=7,
    ),
    NotificationSourceType.ALLOCATION_DEVIATION: MessageSpec(
        source_type=NotificationSourceType.ALLOCATION_DEVIATION,
        category=NotificationCategory.STRATEGY,
        kind=KIND_FYI,
        level='P1',
        action_label='去策略配置',
        path=_symbol_path,
        collapse=_same_source_key,
        ttl_days=7,
    ),
    NotificationSourceType.THERMOMETER_SHIFT: MessageSpec(
        source_type=NotificationSourceType.THERMOMETER_SHIFT,
        category=NotificationCategory.STRATEGY,
        kind=KIND_FYI,
        level='P2',
        action_label='看市场温度',
        path=_thermometer_path,
        collapse=_global_key,
        ttl_days=3,
    ),
    NotificationSourceType.WATCHLIST_ALERT: MessageSpec(
        source_type=NotificationSourceType.WATCHLIST_ALERT,
        category=NotificationCategory.WATCHLIST,
        kind=KIND_FYI,
        level='P1',
        action_label='看详情',
        path=_watchlist_path,
        collapse=_same_source_key,
        ttl_days=7,
    ),
    NotificationSourceType.ADVISOR_REBALANCE: MessageSpec(
        source_type=NotificationSourceType.ADVISOR_REBALANCE,
        category=NotificationCategory.REBALANCE,
        kind=KIND_TODO,
        level='P0',
        action_label='去组合详情',
        path=_rebalance_path,
        collapse=_sorted_codes,
        ttl_days=None,
    ),
    NotificationSourceType.DIVIDEND_TAX_PENDING: MessageSpec(
        source_type=NotificationSourceType.DIVIDEND_TAX_PENDING,
        category=NotificationCategory.SYSTEM,
        kind=KIND_TODO,
        level='P0',
        action_label='去对账中心',
        path=_reconcile_path,
        collapse=_same_source_key,
        ttl_days=None,
    ),
    NotificationSourceType.DIVIDEND_TAX_SUSPECT: MessageSpec(
        source_type=NotificationSourceType.DIVIDEND_TAX_SUSPECT,
        category=NotificationCategory.SYSTEM,
        kind=KIND_TODO,
        level='P0',
        action_label='去对账中心',
        path=_reconcile_path,
        collapse=_same_source_key,
        ttl_days=None,
    ),
    NotificationSourceType.PERIODIC_REPORT: MessageSpec(
        source_type=NotificationSourceType.PERIODIC_REPORT,
        category=NotificationCategory.REPORT,
        kind=KIND_FYI,
        level='P2',
        action_label='看报告',
        path=_report_path,
        collapse=_same_source_key,
        ttl_days=30,
    ),
    NotificationSourceType.NT_SIGNAL: MessageSpec(
        source_type=NotificationSourceType.NT_SIGNAL,
        category=NotificationCategory.STRATEGY,
        kind=KIND_FYI,
        level='P2',
        action_label='看国家队信号',
        path=_nt_signal_path,
        collapse=_same_source_key,
        ttl_days=7,
    ),
    NotificationSourceType.MANAGER_REPORT_READY: MessageSpec(
        source_type=NotificationSourceType.MANAGER_REPORT_READY,
        category=NotificationCategory.REPORT,
        kind=KIND_FYI,
        level='P2',
        action_label='看报告',
        path=_manager_report_path,
        collapse=_same_source_key,
        ttl_days=7,
    ),
}

#: 枚举里每一个 source_type 都必须有契约。漏登记时**在导入期就炸**，而不是等到某天
#: 某条消息在界面上「点了没反应」。这是「加消息类型必须同时声明契约」的强制点之一。
_MISSING = [item for item in NotificationSourceType if item not in MESSAGE_SPECS]
if _MISSING:  # pragma: no cover - 正常代码路径不会命中，由新增枚举值时触发
    raise RuntimeError(
        '以下 source_type 缺少消息契约（请在 app/core/message_specs.py 的 MESSAGE_SPECS 登记）: '
        + ', '.join(item.value for item in _MISSING)
    )


def get_spec(source_type: str) -> Optional[MessageSpec]:
    """按 `source_type` 字符串取契约；未登记返回 None（调用方决定拒发还是降级）。"""
    try:
        return MESSAGE_SPECS.get(NotificationSourceType(source_type))
    except ValueError:
        return None


def action_path(source_type: str, source_key: Optional[str]) -> Optional[str]:
    """在库消息 → 落地页路径。历史行与新行走同一张表，不靠写入时快照。"""
    spec = get_spec(source_type)
    if spec is None:
        return None
    return spec.path(source_key)


def collapse_key(source_type: str, source_key: Optional[str]) -> str:
    """折叠键；未登记时退到「不折叠」（用业务键本身，保证每条独立）。"""
    spec = get_spec(source_type)
    if spec is None:
        return f'raw:{(source_key or "").strip()}'
    return spec.collapse(source_key)


def todo_source_types() -> list[str]:
    """所有「待办」类 source_type。

    `mark_all_read` 用它把自己从「全部已读」里排除：待办不是读掉就算完的事，
    它的终态是「处理完」（设计文档 §4）。列表来自注册表，新增待办类型自动生效。
    """
    return [spec.source_type.value for spec in MESSAGE_SPECS.values() if spec.kind == KIND_TODO]


#: 名称短于这个长度时不足以独立识别（「国债ETF」可能对应多只），标题需补代码。
_SUBJECT_MIN_CHARS = 4


def subject_label(name: Optional[str], symbol: Optional[str]) -> str:
    """标题主体（设计文档 §6）：长名只放名称，短名 / 无名补代码。

    WHY 不一律带代码：标题是给人扫的，30 字上限里塞进 6 位数字，每条都变长、
    扫读速度掉一半。同花顺、支付宝的消息列表也都只显示名称。
    WHY 又必须留代码：代码是核对用的，缺了它用户没法确认消息说的是哪一只。
    故代码常驻**摘要行尾**（由生产方拼 preview 时带上），标题只在名称不足以识别时补。
    """
    label = (name or '').strip()
    code = (symbol or '').strip()
    if not label:
        return code
    if not code or len(label) >= _SUBJECT_MIN_CHARS:
        return label
    return f'{label}（{code}）'
