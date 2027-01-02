# -*- coding: utf-8 -*-
"""规模与份额判据（`manager_scale`）+ F10 解析（`em_f10_scale`）。

两处最容易静默错的地方：

1. **净赎回分母是期初份额**，不是当前份额。用当前份额做分母，在"已经赎掉一半"之后
   比例会被算小——恰好把最严重的情形掩盖掉，而且数字看起来完全正常。
2. **F10 表按表头文案匹配列**，不按列序号。上游后来加过「净资产变动率」这一列，
   按序号匹配会让「申购」读成「赎回」，方向反了。
"""

from datetime import date

import pytest

from app.services.adapters.em_f10_scale import parse_scale_history
from app.services.manager.manager_scale import (
    MIN_POOL_SIZE,
    ScalePoint,
    redeem_stat,
    scale_percentile,
)


def _point(d, total, sub=None, red=None, assets=None):
    return ScalePoint(
        report_date=date.fromisoformat(d),
        net_assets=assets,
        total_shares=total,
        subscribe_shares=sub,
        redeem_shares=red,
    )


class TestRedeemStat:
    def test_denominator_is_opening_shares(self):
        """期初 10 亿份，两季合计申购 0.5、赎回 3.5 → 净赎回 30%。

        若用**当前**份额（7 亿）做分母会得到 42.8%——两个数都能算出来，
        但只有前一个与「这个窗口流失了多少」对应。
        """
        points = [
            _point('2026-09-30', 7.0, sub=0.2, red=1.8),
            _point('2026-06-30', 8.6, sub=0.3, red=1.7),
            _point('2026-03-31', 10.0, sub=0.4, red=1.0),  # 窗口起点（期初）
            _point('2025-12-31', 10.6, sub=0.1, red=0.9),
        ]
        stat = redeem_stat(points)
        assert stat.ratio == pytest.approx((3.5 - 0.5) / 10.0 * 100)
        assert stat.opening_shares == 10.0

    def test_net_inflow_is_negative(self):
        points = [
            _point('2026-09-30', 12.0, sub=1.0, red=0.1),
            _point('2026-06-30', 11.1, sub=1.1, red=0.3),
            _point('2026-03-31', 10.0, sub=0.2, red=0.2),
        ]
        assert redeem_stat(points).ratio < 0

    def test_insufficient_periods_is_unavailable(self):
        points = [_point('2026-09-30', 7.0, sub=0.2, red=1.8)]
        stat = redeem_stat(points)
        assert stat.ratio is None
        assert '不足' in stat.reason

    def test_missing_opening_shares_is_unavailable(self):
        points = [
            _point('2026-09-30', 7.0, sub=0.2, red=1.8),
            _point('2026-06-30', 8.6, sub=0.3, red=1.7),
            _point('2026-03-31', None, sub=0.4, red=1.0),
        ]
        stat = redeem_stat(points)
        assert stat.ratio is None
        assert '期初份额' in stat.reason


class TestScalePercentile:
    def test_percentile_position(self):
        pool = [float(v) for v in range(1, MIN_POOL_SIZE + 1)]
        result = scale_percentile(pool, self_assets=10.0)
        assert result.available is True
        assert result.pool_size == MIN_POOL_SIZE
        assert result.percentile == pytest.approx(9 / MIN_POOL_SIZE * 100)

    def test_small_pool_is_unavailable(self):
        """池子不足 → 不可用，**不是**「分位 100% = 过载」。"""
        result = scale_percentile([1.0, 2.0, 3.0], self_assets=3.0)
        assert result.available is False
        assert result.pool_size == 3
        assert '样本不足' in result.reason

    def test_missing_self_assets_is_unavailable(self):
        result = scale_percentile([float(v) for v in range(30)], self_assets=None)
        assert result.available is False
        assert '自身规模' in result.reason


class TestPoolAssetsForTier:
    """同市值档池：批量判档必须与逐只 `build_fund_cap_tier` 同口径。"""

    def test_batch_pool_matches_per_fund_judgement(self, db):
        from app.domains.funds.models import FundHolding, FundScaleHistory
        from app.domains.indices.models import IndexConstituent
        from app.domains.securities.models import Security
        from app.services.manager.manager_cap_tier import (
            TIER_LARGE,
            TIER_MICRO,
            build_fund_cap_tier,
        )
        from app.services.manager.manager_scale import (
            latest_net_assets,
            load_scale_history,
            pool_assets_for_tier,
        )

        large_stocks = [f'{600000 + i}' for i in range(13)]  # 13 × 5% = 65% 沪深300 → 大盘
        for code in large_stocks:
            db.add(Security(symbol=f'SH{code}', name=f'股{code}', market='SH', type='stock'))
            db.add(IndexConstituent(index_code='000300', symbol=f'SH{code}'))
        # 小微盘标的：在册但不在任何成分表（3800 名之后）
        micro_stocks = [f'{601000 + i}' for i in range(13)]
        for code in micro_stocks:
            db.add(Security(symbol=f'SH{code}', name=f'微盘{code}', market='SH', type='stock'))

        cases = (
            ('900001', date(2026, 6, 30), 100.0, large_stocks),
            ('900002', date(2026, 9, 30), 300.0, large_stocks),
            ('900003', date(2026, 9, 30), 999.0, micro_stocks),
        )
        for fund_code, report_date, assets, stocks in cases:
            db.add(
                FundScaleHistory(
                    fund_code=fund_code,
                    report_date=report_date,
                    net_assets=assets,
                    total_shares=assets,
                    source='test',
                )
            )
            for i, stock_code in enumerate(stocks):
                db.add(
                    FundHolding(
                        fund_code=fund_code,
                        report_period='2026Q2',
                        report_date=report_date,
                        holding_basis='top10',
                        stock_code=stock_code,
                        ratio=5.0,
                        rank=i + 1,
                        source='test',
                    )
                )
        db.commit()

        cutoff = date(2026, 1, 1)
        pool = sorted(pool_assets_for_tier(db, TIER_LARGE, as_of=cutoff))
        assert pool == [100.0, 300.0]

        # 逐只单算作为基准：同档 + 最新一期净资产（验证批量路径未走样）
        expected = []
        for fund_code, *_ in cases:
            result = build_fund_cap_tier(db, fund_code)
            if result is not None and result.tier == TIER_LARGE:
                expected.append(latest_net_assets(load_scale_history(db, fund_code, limit=1)))
        assert pool == sorted(expected)
        assert pool_assets_for_tier(db, TIER_MICRO, as_of=cutoff) == [999.0]
        assert pool_assets_for_tier(db, None, as_of=cutoff) == []


class TestF10Parse:
    _HTML = (
        "var gmbd_apidata={ content:\"<table class='w782 comm gmbd'><thead><tr>"
        "<th class='first'>日期</th><th>期间申购（亿份）</th><th>期间赎回（亿份）</th>"
        '<th>期末总份额（亿份）</th><th>期末净资产（亿元）</th>'
        "<th class='last'>净资产变动率</th></tr></thead><tbody>"
        "<tr><td>2026-09-30</td><td class='tor'>0.70</td><td class='tor'>0.04</td>"
        "<td class='tor'>1.85</td><td class='tor'>6.86</td><td class='tor'>49.51%</td></tr>"
        "<tr><td>2026-06-30</td><td class='tor'>0.44</td><td class='tor'>0.09</td>"
        "<td class='tor'>1.19</td><td class='tor'>4.59</td><td class='tor'>86.35%</td></tr>"
        '</tbody></table>" };'
    )

    def test_parses_by_header_text(self):
        rows = parse_scale_history(self._HTML)
        assert len(rows) == 2
        assert rows[0]['report_date'] == '2026-09-30'
        assert rows[0]['subscribe_shares'] == pytest.approx(0.70)
        assert rows[0]['redeem_shares'] == pytest.approx(0.04)
        assert rows[0]['net_assets'] == pytest.approx(6.86)
        assert rows[0]['nav_change_rate'] == pytest.approx(49.51)

    def test_new_column_does_not_shift_fields(self):
        """上游加一列（插在中间）时，按表头匹配仍能对上；按序号会整体错位。

        错位的表现是「申购」被读成「赎回」——方向反了，数值却完全正常。
        """
        html = self._HTML.replace(
            '<th>期末总份额（亿份）</th>',
            '<th>期末总份额（亿份）</th><th>新增未知列</th>',
        ).replace(
            "<td class='tor'>1.85</td>",
            "<td class='tor'>1.85</td><td class='tor'>999</td>",
        )
        rows = parse_scale_history(html)
        assert rows[0]['total_shares'] == pytest.approx(1.85)
        assert rows[0]['net_assets'] == pytest.approx(6.86)

    def test_unrecognized_header_returns_empty(self):
        """表头全变了 → 返回空并 warn，**不猜列序**。"""
        assert parse_scale_history('<table><tr><th>甲</th><th>乙</th></tr><tr><td>1</td><td>2</td></tr></table>') == []

    def test_dash_cell_becomes_none(self):
        html = self._HTML.replace("<td class='tor'>0.70</td>", "<td class='tor'>--</td>")
        rows = parse_scale_history(html)
        assert rows[0]['subscribe_shares'] is None

    def test_footnote_row_is_skipped(self):
        """F10 某些基金表尾带「说明：…」脚注行，不能被当成报告期写进库。"""
        html = self._HTML.replace(
            '</tbody></table>',
            "<tr><td colspan='6'>说明：* 表示该日数据为 A 和 B 份额之和。</td></tr></tbody></table>",
        )
        rows = parse_scale_history(html)
        assert [r['report_date'] for r in rows] == ['2026-09-30', '2026-06-30']
