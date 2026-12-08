# -*- coding: utf-8 -*-
"""相对时间归一化：把「上个月 / 近三月 / 本季度 / 去年」解析成**绝对日期区间**。

为什么必须由代码算，而不是由模型算
--------------------------------
模型做日期算术有四类稳定失败，且都以「看起来合理的数字」出现，不会报错：

1. **口径漂移**：「近三月」有时算 90 天、有时算 3 个自然月、有时是「本月+上两月」；
   「上个月」有时到月末、有时到昨日。同一句话两次问，答案可能不同。
2. **跨边界错位**：1 月问「去年」、3 月问「上个月」、闰年 2 月、季度首日——都是减法
   容易差一天的位置，而差一天在收益数字上肉眼几乎看不出来。
3. **不可测**：模型算出的日期只能事后从 trace 里反推，没有「输入文本 → 区间」的
   确定性函数可以先跑一遍用例。
4. **不可复现**：同一个 `today` 下，模型可能给出不同区间；代码不会。

故本模块只做一件事：``(period, today) -> DateSpan``。它是**纯函数**——
不读系统时间、不查库、不碰 Flask，``today`` 一律由调用方传
（业务侧唯一来源是 ``app.core.time_utils.today_shanghai``）。

口径定义（唯一定义处，别处不得再写一套）
------------------------------------
- **自然月 / 自然季度 / 自然年**：``this_*`` 从周期首日到 ``today``（含）；
  ``last_*`` 是上一个**完整**周期（1 日到月末 / 季末 / 12-31）。
- **近 N 个月**：``[today 往前 N 个日历月的次一日, today]``。例：today=2026-12-04，
  ``last_3_months`` = 2026-09-05 至 2026-12-04。是**日历月**，不是 90 天。
  需要固定天数窗口时用 ``last_30_days`` / ``last_90_days``，两者语义不同，不可混用。
- **近 N 天**：含今天在内的 N 个自然日，``last_7_days`` = ``[today-6, today]``。
- **本周 / 上周**：ISO 周（周一为首日）。
- 所有区间**两端闭区间**，与 ``start_date`` / ``end_date`` 的取数语义一致。

`custom` 是唯一的例外：它不接受相对词，必须由调用方给出显式日期（用户原话里就有
「2025 年 3 月」这类绝对表达）。校验也在这里，保证「起点 ≤ 终点 ≤ 今天」。
"""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Dict, Optional

#: 账本能回溯的最早日期。早于它的显式区间一律判非法——不是为了拦用户，
#: 而是拦「模型把 2025 写成 2015」这类笔误：少一位数字在日期上极难肉眼发现。
EARLIEST_SUPPORTED = date(1990, 1, 1)

CUSTOM = 'custom'

#: period → 中文口径名。**顺序即 prompt 里的展示顺序**（dict 保序），
#: 也是工具 schema 的 enum 顺序；改这里即同时改两处，不会出现「prompt 里有、校验里没有」。
PERIOD_LABELS: Dict[str, str] = {
    'today': '今天',
    'yesterday': '昨天',
    'last_7_days': '近 7 天',
    'last_30_days': '近 30 天',
    'last_90_days': '近 90 天',
    'this_week': '本周',
    'last_week': '上周',
    'this_month': '本月',
    'last_month': '上月',
    'last_3_months': '近 3 个月',
    'last_6_months': '近 6 个月',
    'last_12_months': '近 12 个月',
    'this_quarter': '本季度',
    'last_quarter': '上季度',
    'this_year': '今年',
    'last_year': '去年',
    CUSTOM: '指定区间',
}

#: 工具 schema 的 enum 取值（含 custom）。由 ``PERIOD_LABELS`` 派生，禁止另写一份。
PERIOD_KEYS = tuple(PERIOD_LABELS)


@dataclass(frozen=True)
class DateSpan:
    """一段已归一化的闭区间 + 它来自哪个口径。"""

    period: str
    label: str
    start: date
    end: date

    @property
    def as_params(self) -> dict:
        """转成工具参数形态（ISO 字符串，与既有 ``start_date`` 契约一致）。"""
        return {'start_date': self.start.isoformat(), 'end_date': self.end.isoformat()}

    def describe(self) -> str:
        """给叙事轮的口径说明：``上月（2026-11-01 至 2026-11-30）``。

        单日区间不写「至」——「今天（2026-12-04 至 2026-12-04）」读起来像故障。
        """
        if self.start == self.end:
            return '%s（%s）' % (self.label, self.start.isoformat())
        return '%s（%s 至 %s）' % (self.label, self.start.isoformat(), self.end.isoformat())


def days_in_month(year: int, month: int) -> int:
    """该年该月的天数（自己算，避免引入 dateutil）。"""
    if month == 12:
        return 31
    return (date(year, month + 1, 1) - date(year, month, 1)).days


def shift_months(day: date, delta: int) -> date:
    """按**日历月**平移，日超出目标月则钳到月末（3-31 往前一月 = 2-28/29）。

    钳位而不是抛错：相对时间词不该因为今天是 31 号就不可用。钳位方向是「往后不越过
    月末」，保证 ``shift_months(shift_months(d, -n), n)`` 不会跑到 ``d`` 之后——
    若改成向上取整，'2026-03-31' 往前一月得 2-28、再往后一月就成了 3-28，
    与 `近 3 个月` 的端点会漂移一天。
    """
    total = day.year * 12 + (day.month - 1) + delta
    year, month_index = divmod(total, 12)
    month = month_index + 1
    return date(year, month, min(day.day, days_in_month(year, month)))


def quarter_start(day: date) -> date:
    """所在自然季度的首日（1/4/7/10 月 1 日）。"""
    return date(day.year, ((day.month - 1) // 3) * 3 + 1, 1)


def _validate_custom(start: date, end: date, today: date) -> None:
    """显式区间校验：起点 ≤ 终点 ≤ 今天，且不早于账本可回溯范围。

    三条都是「宁可报错、不可静默纠正」：把 ``end`` 悄悄截到今天，用户会以为
    2027 年的数据已经能查；把 ``start`` 截到 1990，模型笔误就被永久掩盖。
    """
    if start > end:
        raise ValueError('时间区间非法：start_date (%s) 晚于 end_date (%s)' % (start, end))
    if end > today:
        raise ValueError(
            '时间区间非法：end_date (%s) 晚于今天 (%s)，账本没有未来数据' % (end.isoformat(), today.isoformat())
        )
    if start < EARLIEST_SUPPORTED:
        raise ValueError(
            '时间区间非法：start_date (%s) 早于账本最早支持日期 (%s)'
            % (start.isoformat(), EARLIEST_SUPPORTED.isoformat())
        )


def _parse_iso(value, field: str) -> date:
    """解析 ISO 日期；错误信息带上字段名，模型据此能直接改对。"""
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise ValueError('参数 %s=%r 不是合法日期，应为 YYYY-MM-DD' % (field, value)) from None


def resolve(
    period: str,
    today: date,
    start: Optional[str] = None,
    end: Optional[str] = None,
) -> DateSpan:
    """把口径解析成绝对区间。

    Args:
        period: ``PERIOD_LABELS`` 里的键。
        today: 业务日（东八区）。**必须由调用方传**，本模块不读系统时间。
        start / end: 仅 ``period='custom'`` 时使用，ISO 日期字符串。

    Raises:
        ValueError: 未知 period / custom 缺端点 / 显式区间不合法。
    """
    if period not in PERIOD_LABELS:
        raise ValueError('未知时间口径 %r，可选值：%s' % (period, '、'.join(PERIOD_KEYS)))

    if period == CUSTOM:
        if not start or not end:
            raise ValueError('period=custom 必须同时给出 start_date 与 end_date（YYYY-MM-DD）')
        begin, finish = _parse_iso(start, 'start_date'), _parse_iso(end, 'end_date')
        _validate_custom(begin, finish, today)
        return DateSpan(CUSTOM, PERIOD_LABELS[CUSTOM], begin, finish)

    if period == 'today':
        begin = finish = today
    elif period == 'yesterday':
        begin = finish = today - timedelta(days=1)
    elif period == 'last_7_days':
        begin, finish = today - timedelta(days=6), today
    elif period == 'last_30_days':
        begin, finish = today - timedelta(days=29), today
    elif period == 'last_90_days':
        begin, finish = today - timedelta(days=89), today
    elif period == 'this_week':
        begin, finish = today - timedelta(days=today.weekday()), today
    elif period == 'last_week':
        finish = today - timedelta(days=today.weekday() + 1)
        begin = finish - timedelta(days=6)
    elif period == 'this_month':
        begin, finish = today.replace(day=1), today
    elif period == 'last_month':
        finish = today.replace(day=1) - timedelta(days=1)
        begin = finish.replace(day=1)
    elif period in ('last_3_months', 'last_6_months', 'last_12_months'):
        months = {'last_3_months': 3, 'last_6_months': 6, 'last_12_months': 12}[period]
        begin, finish = shift_months(today, -months) + timedelta(days=1), today
    elif period == 'this_quarter':
        begin, finish = quarter_start(today), today
    elif period == 'last_quarter':
        finish = quarter_start(today) - timedelta(days=1)
        begin = quarter_start(finish)
    elif period == 'this_year':
        begin, finish = date(today.year, 1, 1), today
    elif period == 'last_year':
        begin = date(today.year - 1, 1, 1)
        finish = date(today.year - 1, 12, 31)
    else:  # pragma: no cover - PERIOD_LABELS 与上面的分支由 test_relative_time 对齐守卫钉住
        raise ValueError('时间口径 %r 尚未实现' % period)

    return DateSpan(period, PERIOD_LABELS[period], begin, finish)


def validate_open_range(
    today: date,
    start: Optional[str] = None,
    end: Optional[str] = None,
) -> None:
    """校验「只给一端或都不给」的区间（缺省端由工具自身决定，如全期）。

    为什么不复用 ``resolve(CUSTOM)``：``start_date`` 缺省在既有工具里含义是
    「从全期起点开始」（不是错误），而 ``custom`` 要求两端齐全。两种语义必须分清，
    否则改造前能跑的调用会突然开始报错。
    """
    finish = _parse_iso(end, 'end_date') if end else today
    if finish > today:
        raise ValueError(
            '时间区间非法：end_date (%s) 晚于今天 (%s)，账本没有未来数据' % (finish.isoformat(), today.isoformat())
        )
    if start:
        begin = _parse_iso(start, 'start_date')
        if begin > finish:
            raise ValueError('时间区间非法：start_date (%s) 晚于 end_date (%s)' % (begin, finish))
        if begin < EARLIEST_SUPPORTED:
            raise ValueError(
                '时间区间非法：start_date (%s) 早于账本最早支持日期 (%s)'
                % (begin.isoformat(), EARLIEST_SUPPORTED.isoformat())
            )


__all__ = [
    'CUSTOM',
    'DateSpan',
    'EARLIEST_SUPPORTED',
    'PERIOD_KEYS',
    'PERIOD_LABELS',
    'days_in_month',
    'quarter_start',
    'resolve',
    'shift_months',
    'validate_open_range',
]
