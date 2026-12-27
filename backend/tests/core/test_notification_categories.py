# -*- coding: utf-8 -*-
"""通知分类真相源（app/core/notification_categories.py）的契约测试（#875）。

钉死三件事：
1. **枚举值即历史契约**：每个 category / source_type 的字符串值必须与
   既有生产方写入的裸字符串完全一致（改值 = 破坏前端分 Tab / 分色的契约）；
2. **层级映射完备**：每个 source_type 恰好属于一个 category，无遗漏、无重复；
3. **反向查询正确**：`category_of` 能把细类映射回正确的大类。
"""

import pytest

from app.core.notification_categories import (
    CATEGORY_REBALANCE,
    CATEGORY_REPORT,
    CATEGORY_SOURCE_TYPES,
    CATEGORY_STRATEGY,
    CATEGORY_SYSTEM,
    CATEGORY_WATCHLIST,
    NotificationCategory,
    NotificationSourceType,
    category_of,
)


def test_category_枚举值与历史裸字符串一致():
    """category 字符串值不能变——前端 lay-notice 的 noticeTabs 按它分 Tab。"""
    assert NotificationCategory.SYSTEM.value == 'system'
    assert NotificationCategory.STRATEGY.value == 'strategy'
    assert NotificationCategory.WATCHLIST.value == 'watchlist'
    assert NotificationCategory.REBALANCE.value == 'rebalance'
    assert NotificationCategory.REPORT.value == 'report'


def test_source_type_枚举值与历史裸字符串一致():
    """source_type 字符串值不能变——前端按它分色 / 深链。"""
    assert NotificationSourceType.ALLOCATION_DEVIATION.value == 'allocation_deviation'
    assert NotificationSourceType.WATCHLIST_ALERT.value == 'watchlist_alert'
    assert NotificationSourceType.DIVIDEND_TAX_PENDING.value == 'dividend_tax_pending'
    assert NotificationSourceType.DIVIDEND_TAX_SUSPECT.value == 'dividend_tax_suspect'
    assert NotificationSourceType.ADVISOR_REBALANCE.value == 'advisor_rebalance'
    assert NotificationSourceType.PERIODIC_REPORT.value == 'periodic_report'


def test_兼容别名指向枚举值():
    """历史裸字符串别名（供逐点迁移过渡）与枚举值一致。"""
    assert CATEGORY_SYSTEM == NotificationCategory.SYSTEM.value
    assert CATEGORY_STRATEGY == NotificationCategory.STRATEGY.value
    assert CATEGORY_WATCHLIST == NotificationCategory.WATCHLIST.value
    assert CATEGORY_REBALANCE == NotificationCategory.REBALANCE.value
    assert CATEGORY_REPORT == NotificationCategory.REPORT.value


def test_每个细类恰好属于一个大类():
    """层级映射完备：所有 source_type 加起来的集合 == 全部 source_type，
    且互不重叠（不会出现「同一个细类挂在两个大类下」）。"""
    all_sources = set(NotificationSourceType)
    mapped = {source for sources in CATEGORY_SOURCE_TYPES.values() for source in sources}
    assert mapped == all_sources, f'映射遗漏或多余：{all_sources ^ mapped}'


def test_category_of反向查询正确():
    assert category_of(NotificationSourceType.ALLOCATION_DEVIATION) is NotificationCategory.STRATEGY
    assert category_of(NotificationSourceType.WATCHLIST_ALERT) is NotificationCategory.WATCHLIST
    assert category_of(NotificationSourceType.DIVIDEND_TAX_PENDING) is NotificationCategory.SYSTEM
    assert category_of(NotificationSourceType.DIVIDEND_TAX_SUSPECT) is NotificationCategory.SYSTEM
    assert category_of(NotificationSourceType.ADVISOR_REBALANCE) is NotificationCategory.REBALANCE
    assert category_of(NotificationSourceType.PERIODIC_REPORT) is NotificationCategory.REPORT


def test_未登记的细类抛错():
    """未知 source_type 反向查询应显式报错，而非静默回某个默认大类。"""
    with pytest.raises(ValueError):
        category_of(NotificationSourceType('nonexistent_source'))


# ===== 消息契约注册表（app/core/message_specs.py，notifications-ia.md §3）=====
#
# 这四条是「新增一种消息不需要重新设计」的机器化保证：注册表与分类表必须一一对应，
# 每个 spec 都必须能回答「点去哪 / 算不算待办」。


def test_每个细类都有消息契约():
    """枚举里每个 source_type 都必须登记 spec（漏登记在导入期就抛 RuntimeError）。"""
    from app.core import message_specs

    assert set(message_specs.MESSAGE_SPECS) == set(NotificationSourceType)


def test_契约的_category_与分类表一致():
    """两张表描述同一件事，分叉就会出现「登记是策略、生产方写系统」的静默错。"""
    from app.core import message_specs

    for source_type, spec in message_specs.MESSAGE_SPECS.items():
        assert spec.category is category_of(source_type), f'{source_type.value} 的 category 与分类表分叉'


def _dummy_key(source_type: NotificationSourceType) -> str:
    """占位业务键：只为让「路径构造器能不能返回非空」可被断言。"""
    return {
        NotificationSourceType.STRATEGY_SIGNAL: '000300:trend_following',
        NotificationSourceType.PERIODIC_REPORT: '2026-W50',
        NotificationSourceType.ADVISOR_REBALANCE: 'demo',
    }.get(source_type, '000300')


def test_每个契约都有落地页与动作文案():
    """没有可去的地方的消息不允许产生未读——这里把「可去」钉在测试里。"""
    from app.core import message_specs

    for source_type, spec in message_specs.MESSAGE_SPECS.items():
        assert spec.action_label.strip(), f'{source_type.value} 缺少 action_label'
        assert spec.path(_dummy_key(source_type)) is not None, f'{source_type.value} 构造不出落地页'


def test_报告就绪通知指向真实报告页():
    """#4150 异步报告就绪：落地页必须是 /manager/<mgrCode>/report，无键拒发。"""
    from app.core import message_specs

    spec = message_specs.MESSAGE_SPECS[NotificationSourceType.MANAGER_REPORT_READY]
    assert spec.category is NotificationCategory.REPORT
    assert (
        message_specs.action_path(NotificationSourceType.MANAGER_REPORT_READY.value, 'MGR_4202A53A90FB')
        == '/manager/MGR_4202A53A90FB/report'
    )
    assert message_specs.action_path(NotificationSourceType.MANAGER_REPORT_READY.value, '') is None


def test_待办类不允许一键已读():
    """待办的终态是「处理完」：它的 source_type 必须从全部已读里排除（notifications-ia.md §4）。"""
    from app.core import message_specs

    todos = set(message_specs.todo_source_types())
    assert todos == {
        NotificationSourceType.ADVISOR_REBALANCE.value,
        NotificationSourceType.DIVIDEND_TAX_PENDING.value,
        NotificationSourceType.DIVIDEND_TAX_SUSPECT.value,
    }
