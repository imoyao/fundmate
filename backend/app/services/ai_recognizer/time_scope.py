# -*- coding: utf-8 -*-
"""工具边界的**时间参数归一化**：把模型给的 ``period`` 换成显式起止日。

为什么归一化放在工具边界，而不是改每个 service
--------------------------------------------
下游（``build_benchmark_comparison`` / ``build_trading_behavior`` /
``compute_range_attribution``）的契约是「收 ISO 日期」。若让它们各自去理解
``period``，同一套口径会在三处各写一遍，将来加一个周期就要改三遍——这正是
「补漏洞」的形态。归一化只发生在 ``ToolExecutor.run`` 进 schema 校验之前：
下游签名零改动，所有日期类工具自动获得同一套口径。

三条裁决（都不许静默）
------------------
1. **period 与显式日期同时给**：以 ``period`` 为准，日期被丢弃并记进 ``ignored``。
   理由不是「谁更权威」，而是**日期是模型算出来的，period 是意图的符号化表达**——
   前者正是本模块要消灭的东西。丢弃要留痕（scope.ignored + 日志），不静默。
2. **只给日期、没给 period**：不报错，但按 ``custom`` 口径校验（起点 ≤ 终点 ≤ 今天）。
   兼容改造前的调用方，同时把「模型自己算日期」纳入可观测范围。
   ``normalized=False`` 是给评测用的信号：这条路径还依赖模型算术。
3. **一端缺失**：``start_date`` 缺省的含义是「从全期起点开始」（既有语义），
   不能套用 custom 的「两端必须齐全」，故只校验已有的一端。
"""

import re
from typing import Optional, Tuple

from loguru import logger

from app.core import relative_time
from app.core.time_utils import today_shanghai

#: 接受时间区间的工具。**新增日期类工具必须登记在这里**，否则模型填 ``period``
#: 会被 ``_validate_params`` 当未知参数拒绝（比静默按全期算要好，但仍是一次失败）。
DATE_TOOLS = frozenset(
    {
        'get_portfolio_vs_benchmark',
        'get_trading_behavior',
        'get_return_attribution',
        'list_transactions',
    }
)

_DATE_KEYS = ('start_date', 'end_date')
_ISO_DATE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def _iso_only(dates: dict) -> bool:
    """给定日期是否全是 ``YYYY-MM-DD`` 形态。

    形态非法不在本层报错：工具 schema 的 ``pattern`` 会给出「不匹配格式」——那是模型
    能直接照着改的措辞。这里若抢先抛「不是合法日期」，既换了既有契约消息
    （``test_return_attribution`` 实测），也让模型看不出该改格式还是改日期。
    """
    return all(isinstance(v, str) and _ISO_DATE.match(v) for v in dates.values())


#: 日期类工具**共用**的时间参数 schema 片段，由 ``tools.TOOLS_METADATA`` 展开引用。
#: 为什么集中定义：同一段「仅 period=custom 时填」的约束若抄三个工具，改一处就漏两处，
#: 而模型对「该填哪个参数」的犹豫正是来自这些描述之间的细微不一致。
PERIOD_PARAMS = {
    'period': {
        'type': 'string',
        'enum': list(relative_time.PERIOD_KEYS),
        'description': '相对时间口径（首选），取值见 system prompt「时间区间表」；'
        '服务端据此换算绝对起止日，不要自己算日期',
    },
    'start_date': {
        'type': 'string',
        'pattern': r'^\d{4}-\d{2}-\d{2}$',
        'description': '区间起始日 YYYY-MM-DD；**仅 period=custom 时填**（用户原话给了明确日期），'
        '否则不填。缺省为全期（最早一笔流水确认日）',
    },
    'end_date': {
        'type': 'string',
        'pattern': r'^\d{4}-\d{2}-\d{2}$',
        'description': '区间结束日 YYYY-MM-DD；**仅 period=custom 时填**，否则不填。缺省为今日',
    },
}


def normalize(
    tool_name: str,
    params: dict,
    today=None,
) -> Tuple[dict, Optional[dict]]:
    """把 ``period`` 归一化为 ``start_date`` / ``end_date``。

    Returns:
        ``(new_params, scope)``。非日期工具或完全没有时间参数时 ``scope`` 为 ``None``；
        其余情况 ``scope`` 描述「最终采用的区间」，由调用方回传给叙事轮与 trace。

    Raises:
        ValueError: 口径未知 / custom 缺端点 / 区间不合法（交由 ``ToolExecutor`` 统一
            转成 ``err_kind=invalid``，模型据此自行修正）。
    """
    if tool_name not in DATE_TOOLS:
        return params, None

    day = today or today_shanghai()
    raw_period = params.get('period')
    given_dates = {k: params[k] for k in _DATE_KEYS if params.get(k)}
    ignored = []

    if given_dates and (raw_period is None or raw_period == relative_time.CUSTOM) and not _iso_only(given_dates):
        # 形态非法：不归一化，原样交给 schema 报「不匹配格式」（见 ``_iso_only``）
        return params, None

    if raw_period is None:
        if not given_dates:
            # 缺省区间由工具自己定（多数是「全期」），与改造前逐字一致
            return params, None
        relative_time.validate_open_range(day, given_dates.get('start_date'), given_dates.get('end_date'))
        scope = {
            'period': None,
            'label': None,
            'start_date': given_dates.get('start_date'),
            'end_date': given_dates.get('end_date'),
            'today': day.isoformat(),
            'normalized': False,
            'ignored': [],
        }
        return params, scope

    if raw_period != relative_time.CUSTOM and given_dates:
        # 见模块头裁决 1：以 period 为准，模型算的日期全部丢弃
        ignored = sorted(given_dates)
        logger.info(
            '[agent.time] period-overrides-dates tool={} period={} ignored={}',
            tool_name,
            raw_period,
            ignored,
        )

    span = relative_time.resolve(
        raw_period,
        day,
        start=given_dates.get('start_date'),
        end=given_dates.get('end_date'),
    )
    new_params = {k: v for k, v in params.items() if k not in _DATE_KEYS and k != 'period'}
    new_params.update(span.as_params)
    scope = {
        'period': span.period,
        'label': span.label,
        'start_date': span.as_params['start_date'],
        'end_date': span.as_params['end_date'],
        'today': day.isoformat(),
        'normalized': True,
        'ignored': ignored,
    }
    return new_params, scope


def describe(scope: Optional[dict]) -> str:
    """给叙事轮的一句话口径（空 scope 返回空串，调用方无需判空）。"""
    if not scope:
        return ''
    start, end = scope.get('start_date'), scope.get('end_date')
    if not start and not end:
        return ''
    label = scope.get('label')
    if label:
        if start and end:
            when = '%s 至 %s' % (start, end) if start != end else start
        else:
            when = start or end
        return '本次统计区间：%s（%s）。' % (label, when)
    if start and end:
        return '本次统计区间：%s 至 %s。' % (start, end)
    return ''


def period_table() -> str:
    """决策轮 system prompt 里的「时间区间表」（静态文本）。

    放在 ``prompt_time.today_line()`` **之前**：日期每天变，必须留在最末尾才能让
    前缀缓存只损失日期自己那一行（见 ``prompt_time`` 模块头）。本表每天相同，
    属于稳定前缀，位置固定即可命中。
    """
    items = '、'.join(
        '%s=%s' % (key, label) for key, label in relative_time.PERIOD_LABELS.items() if key != relative_time.CUSTOM
    )
    return (
        '\n时间区间表（凡是「上个月 / 近三月 / 本季度 / 去年 / 最近」这类相对时间，'
        '一律用工具参数 period 表达，**不要自己计算日期**）：\n' + items + '。\n'
        '规则：① 「近 3 个月 / 近半年」用 last_3_months / last_6_months（日历月），'
        '「近 90 天」才用 last_90_days；'
        '② 「最近 / 这段时间 / 前段时间」**没有明确跨度时先 ask_clarification 追问**'
        '（例如「你想看近 3 个月、近半年，还是今年以来？」），**不要替用户代选口径**——'
        '无跨度的「最近」在收益上是歧义句，猜一个口径答出来的数字会被当成用户要的答案；'
        '③ start_date / end_date 只在 period=custom（用户原话给出了明确日期）时填写，'
        '其余情况一律不填——由服务端按上面口径算出绝对区间。\n'
    )


__all__ = ['DATE_TOOLS', 'describe', 'normalize', 'period_table']
