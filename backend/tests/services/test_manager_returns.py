# -*- coding: utf-8 -*-
"""收益序列 / 相关矩阵 / 回撤锚点（`manager_returns`）离线单测。

钉方向性错误，不钉实现细节。两条最贵的：

1. **分红日不能产出假负收益**——必须用累计净值差分。用 `unit_nav` 时除权日会跳一个
   等于分红幅度的台阶；两只基金分红日不同就凭空生成一段负相关，方向都错了。
2. **相关矩阵不能取全池交集**——会把新成立的那只基金变成全员的「样本不足」。
"""

from datetime import date, timedelta

import pytest

from app.services.manager.manager_returns import (
    MIN_SAMPLE_DAYS,
    correlation_matrix,
    deep_drawdown_anchor,
    drawdown_series,
    drawdown_stat,
    to_return_series,
)


def _days(n, start=date(2024, 1, 1)):
    return [start + timedelta(days=i) for i in range(n)]


def _make_points(navs, dates=None):
    dates = dates or _days(len(navs))
    return list(zip(dates, navs))


class TestReturnSeries:
    def test_dividend_day_does_not_create_fake_loss(self):
        """除权日：单位净值从 1.50 掉到 1.30（分红 0.2），累计净值不变 → 收益应为 0。

        用 unit_nav 差分这条会得到 −13.3%，两只基金分红日不同就会生成一段假负相关。
        """
        dates = _days(3)
        acc = [1.40, 1.50, 1.50]  # 累计净值：分红后不变
        rets = to_return_series(list(zip(dates, acc)))
        assert rets[dates[2]] == pytest.approx(0.0)

    def test_gap_clears_previous_value(self):
        """断档（None）之后不得跨过去连乘——否则缺失期的整段涨跌被压进一天。"""
        dates = _days(4)
        navs = [1.0, 2.0, None, 4.0]
        rets = to_return_series(list(zip(dates, navs)))
        assert rets[dates[1]] == pytest.approx(1.0)
        assert dates[3] not in rets  # 断档后第一个点没有前值

    def test_non_positive_nav_skipped(self):
        dates = _days(3)
        rets = to_return_series(list(zip(dates, [1.0, 0.0, 2.0])))
        assert rets == {}

    def test_string_dates_normalized_to_date(self):
        """适配器回的是字符串日期，库里是 `date`。不归一 → 两条腿 key 类型不同 →
        交集为空 → 回归 n=0 且**不报错**（静默给出 α=None）。这条是这个陷阱的探针。

        混合形态也必须落到同一批 key 上，否则「基金用 date、因子用 str」两边各算一套。
        """
        rows = [('2024-01-02', 1.0), ('2024-01-03', 2.0)]
        rets = to_return_series(rows)
        assert list(rets.keys()) == [date(2024, 1, 3)]
        assert rets[date(2024, 1, 3)] == pytest.approx(1.0)

        mixed = [(date(2024, 1, 2), 1.0), ('2024-01-03', 2.0)]
        assert list(to_return_series(mixed).keys()) == [date(2024, 1, 3)]

    def test_decimal_nav_accepted(self):
        """库里的净值列走 `SafeNumeric`，取出来是 `Decimal`。

        按 `isinstance(x, (int, float))` 判会把它全部滤掉 → 序列空、回归 n=0、α=None，
        且**不抛任何异常**。这条是那个静默失败的探针。
        """
        from decimal import Decimal

        dates = _days(3)
        rets = to_return_series(list(zip(dates, [Decimal('1.0'), Decimal('1.1'), Decimal('1.21')])))
        assert rets[dates[1]] == pytest.approx(0.1)
        assert rets[dates[2]] == pytest.approx(0.1)


class TestCorrelation:
    def test_pairwise_not_global_intersection(self):
        """老基金之间用长窗口、新基金之间用短窗口，各格 n 不同。

        取全池交集时，最新那只只有 30 天，会让**所有**格子的 n 都掉到 30 →
        整张图变成「样本不足」。这条用例就是这个错误的探针。
        """
        d = _days(400)
        long_a = {day: 0.001 for day in d}
        long_b = {day: 0.001 for day in d}
        new_c = {day: 0.001 for day in d[-30:]}
        res = correlation_matrix({'A': long_a, 'B': long_b, 'C': new_c})
        assert res.get('A', 'B').days == 400
        assert res.get('A', 'B').sample_short is False
        assert res.get('A', 'C').days == 30
        assert res.get('A', 'C').sample_short is True

    def test_short_sample_still_returns_value(self):
        """n < 250 仍给数值——阈值管「能不能下结论」，不管「能不能算」。"""
        d = _days(100)
        a = {day: (0.01 if i % 2 else -0.005) for i, day in enumerate(d)}
        b = {day: (0.008 if i % 2 else -0.004) for i, day in enumerate(d)}
        res = correlation_matrix({'A': a, 'B': b})
        pair = res.get('A', 'B')
        assert pair.sample_short is True
        assert pair.corr == pytest.approx(1.0)
        assert pair.days == 100

    def test_constant_series_yields_none_not_zero(self):
        """方差为 0 时相关系数无定义 → None。返回 0 会被读成「完全不相关」。"""
        d = _days(300)
        flat = {day: 0.0 for day in d}
        moving = {day: (0.01 if i % 2 else -0.01) for i, day in enumerate(d)}
        res = correlation_matrix({'A': flat, 'B': moving})
        assert res.get('A', 'B').corr is None

    def test_insufficient_series_listed_separately(self):
        d = _days(10)
        res = correlation_matrix({'A': {day: 0.001 for day in d}, 'B': {d[0]: 0.001}})
        assert res.insufficient == ['B']
        assert res.codes == ['A']

    def test_min_sample_days_exposed(self):
        res = correlation_matrix({'A': {}, 'B': {}})
        assert res.min_sample_days == MIN_SAMPLE_DAYS


class TestSanitize:
    def test_outlier_dropped_and_recorded(self):
        """脏点必须被剔除**并留下记录**。

        实测 `885001.WI` 有一条 2025-09-29 单日 −91.56%（源侧「未给收盘锚」），
        一条就能把 `beta_market` 从 0.8 压到 0.04——静默剔除等于让这个数据缺陷永远查不出来。
        """
        from app.services.manager.manager_returns import build_return_series

        dates = _days(4)
        navs = [1.0, 1.05, 0.05, 0.06]  # 第 3 点 = −95.2%
        rep = build_return_series(list(zip(dates, navs)))
        assert dates[2] not in rep.series
        assert len(rep.dropped) == 1
        assert rep.dropped[0][0] == dates[2]
        assert rep.dropped[0][1] < -0.9
        # 脏点不能当下一天的分母：dates[3] 也不该产出收益
        assert dates[3] not in rep.series

    def test_real_plunge_not_dropped(self):
        """2024-02 微盘单日 −13.7% 是**真实行情**，阈值必须高于它。"""
        from app.services.manager.manager_returns import DEFAULT_MAX_ABS_RETURN, build_return_series

        assert DEFAULT_MAX_ABS_RETURN > 0.137
        dates = _days(2)
        rep = build_return_series(list(zip(dates, [1.0, 0.863])))
        assert len(rep.dropped) == 0
        assert dates[1] in rep.series

    def test_guard_can_be_disabled(self):
        from app.services.manager.manager_returns import build_return_series

        dates = _days(2)
        rep = build_return_series(list(zip(dates, [1.0, 0.05])), max_abs_return=None)
        assert len(rep.dropped) == 0
        assert dates[1] in rep.series


class TestDrawdown:
    def test_max_and_current_drawdown(self):
        navs = [1.0, 1.2, 0.6, 0.9, 1.3]
        stat = drawdown_stat(_make_points(navs))
        assert stat.max_drawdown == pytest.approx(0.6 / 1.2 - 1)
        assert stat.trough_date == _days(5)[2]
        assert stat.recovery_date == _days(5)[4]
        assert stat.recover_days == 2
        assert stat.current_drawdown == pytest.approx(0.0)

    def test_unrecovered_gives_none_not_zero(self):
        """未收复前高时 `recovery_date` 必须是 None——写 0 或「至今」会让「修复用了多久」
        这个数字凭空出现。"""
        stat = drawdown_stat(_make_points([1.0, 1.2, 0.6, 0.7]))
        assert stat.recovery_date is None
        assert stat.recover_days is None
        assert stat.current_drawdown == pytest.approx(0.7 / 1.2 - 1)


class TestDeepDrawdownAnchor:
    def test_anchor_records_further_loss_and_occurrences(self):
        """首次跌到 −35% 之后继续跌到 −50%，并统计触及次数。

        `occurrences` 是这条结论能否当规律的唯一依据（n=1 是叙事不是统计），
        丢了它这张图就会被读成「历史上每次都这样」。
        """
        # 1.00 → 1.20 → 0.70（−41.7%）→ 0.60（−50%）→ 回到 0.75
        navs = [1.00, 1.20, 0.70, 0.60, 0.75]
        anchor = deep_drawdown_anchor(_make_points(navs), threshold=-0.35)
        assert anchor.first_date == _days(5)[2]
        assert anchor.further_drawdown == pytest.approx(0.60 / 0.70 - 1)
        assert anchor.occurrences == 1
        # 0.75 ≥ 0.70（锚点日净值），故第 2 天就收复
        assert anchor.days_to_recover == 2

    def test_no_anchor_when_never_deep_enough(self):
        anchor = deep_drawdown_anchor(_make_points([1.0, 1.1, 1.0]), threshold=-0.35)
        assert anchor.first_date is None
        assert anchor.occurrences == 0
        assert anchor.return_1y is None

    def test_returns_one_year_later_use_on_or_before(self):
        """1 年后的收益取「当日或之前最近一条」，不跨到未来。"""
        start = date(2024, 1, 1)
        dates = [start, start + timedelta(days=10), start + timedelta(days=370), start + timedelta(days=371)]
        navs = [1.0, 0.6, 0.5, 1.2]
        anchor = deep_drawdown_anchor(list(zip(dates, navs)), threshold=-0.35)
        assert anchor.first_date == start + timedelta(days=10)
        # 目标日 = first_date + 365 = start+375（超出序列）→ 取最后一条 1.2
        assert anchor.return_1y == pytest.approx(1.2 / 0.6 - 1)


class TestDrawdownSeries:
    def test_running_peak_and_min_matches_drawdown_stat(self):
        """曲线用**运行最高**算回撤，且最低点必须等于 `drawdown_stat` 的最大回撤。

        两条路径各写一遍必然出现「曲线最低点 ≠ 标注的最大回撤」，是读者一眼能
        发现的矛盾；这里把一致性钉死。
        """
        points = _make_points([1.0, 1.2, 0.9, 1.1, 0.6, 0.8])
        curve = drawdown_series(points)
        assert [v for _, v in curve] == pytest.approx(
            [0.0, 0.0, 0.9 / 1.2 - 1, 1.1 / 1.2 - 1, 0.6 / 1.2 - 1, 0.8 / 1.2 - 1]
        )
        assert min(v for _, v in curve) == pytest.approx(drawdown_stat(points).max_drawdown)
        assert [d for d, _ in curve] == [d for d, _ in points]

    def test_uses_same_cleaning_as_stat(self):
        """`None` / 非正值按同一口径剔除，不把缺数画成 −100% 断崖。"""
        points = _make_points([1.0, None, 1.2, 0.0, 0.6])
        curve = drawdown_series(points)
        assert [d for d, _ in curve] == [points[0][0], points[2][0], points[4][0]]
        assert curve[-1][1] == pytest.approx(0.6 / 1.2 - 1)
