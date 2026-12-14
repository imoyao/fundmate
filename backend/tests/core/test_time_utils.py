# -*- coding: utf-8 -*-
"""`latest_weekday` 的单一真相源（探针用「更最近的交易日」近似）。

## 为什么要抽这一份

`thermometer/industry_crowding` 与 `thermometer/wind_turnover` 各写过一遍同样算法，
而且都用**进程本地 `date.today()`**：服务器跑 UTC 时，北京时间 08:00 之前算出的
「今天」还是昨天 ⇒ 缓存新鲜度会莫名判成过期、每次请求都回源重拉。

本文件钉两件事：

1. 周末折返算法（周六/周日 → 上一个周五）；
2. **不接受进程本地日期**：不传参时取东八区业务日 —— 这条用「跨时区行为一致」
   来钉，避免有人改回 `date.today()`。

⚠️ 它**不是交易日历**：节假日不识别，调用方一律再叠「今天 - 3 天」放宽。
精确交易日请用 `core.trading_calendar`。
"""

from datetime import date

from app.core.time_utils import latest_weekday


class TestLatestWeekday:
    def test_weekday_returns_itself(self):
        # 2026-12-09 是周三
        assert latest_weekday(date(2026, 12, 9)) == date(2026, 12, 9)
        # 2026-12-11 是周五（边界：周五当天不再往前折）
        assert latest_weekday(date(2026, 12, 11)) == date(2026, 12, 11)

    def test_weekend_folds_back_to_friday(self):
        # 2026-12-12 周六 / 12-13 周日 → 都折回 12-11 周五
        assert latest_weekday(date(2026, 12, 12)) == date(2026, 12, 11)
        assert latest_weekday(date(2026, 12, 13)) == date(2026, 12, 11)

    def test_folds_by_at_most_two_days(self):
        # 折返幅度只可能是 0/1/2 天，永不为负（写错 weekday 算术最容易在这里翻车）
        for offset in range(14):
            base = date(2026, 12, 1) + __import__('datetime').timedelta(days=offset)
            delta = (base - latest_weekday(base)).days
            assert delta in (0, 1, 2)


def test_defaults_to_shanghai_business_day_not_local_date(monkeypatch):
    """不传参时必须走东八区业务日 —— 钉住「有人改回 `date.today()`」这个回归。

    做法：把 `now_shanghai()` 钉在一个**离真实今天很远**的时刻（2026-03-07 周六
    凌晨），于是「按注入时刻算」与「按进程本地日期算」必然给出不同答案。
    用 `date.today()` 的实现会返回真实今天（跑测时刻），本断言立刻转红。
    """
    from datetime import datetime

    from app.core import time_utils as tu

    monkeypatch.setattr(tu, 'now_shanghai', lambda: datetime(2026, 3, 7, 2, 0, tzinfo=tu.SHANGHAI_TZ))
    assert latest_weekday() == date(2026, 3, 6), '周六 03-07 必须折回周五 03-06'
