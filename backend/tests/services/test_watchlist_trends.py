# -*- coding: utf-8 -*-
"""自选迷你走势取数（`services/watchlist/watchlist_trends.py`，源 CNB #1864）。

## 根因回顾（本文件的判据来自它）

端点此前写的是：

    fund_symbols = [s for s in symbols if s.upper().startswith('OF.')]

而自选表存的是**裸 6 位码**（`core/venues.py`：OTC → 裸码），前端传的也是裸码 ⇒
该 filter **永远匹配不到** ⇒ `daily_worth` 一次都没查 ⇒ 场外基金走势列恒为 `--`。

故本组用例钉三件事：
1. 裸码的场外基金**必须**能取到净值序列（回归根因）；
2. 键就是调用方传的 symbol（不再拼 `OF.` 前缀——前端按 symbol 回查）；
3. 场内行不被当成基金去查 `daily_worth`（按**行声明的场所**判，不按代码形态猜，
   裸码跨码空间会撞号）。
"""

from datetime import date, timedelta

from app.domains.funds.models import DailyWorth
from app.domains.positions.models import Position
from app.domains.watchlist.models import WatchlistItem
from app.services.watchlist.watchlist_trends import build_trends


def _nav(db, code, days_ago_list, **kwargs):
    today = date.today()
    for i, value in enumerate(days_ago_list):
        db.add(
            DailyWorth(
                fund_code=code,
                date=today - timedelta(days=len(days_ago_list) - 1 - i),
                unit_nav=value,
                acc_nav=kwargs.get('acc_nav', value),
            )
        )


class TestOtcFundTrends:
    def test_bare_code_fund_gets_nav_series(self, db):
        """裸码场外基金（自选存储形态）必须取到净值序列 —— 根因回归。"""
        db.add(WatchlistItem(symbol='001414', market='CN_A', asset_type='fund', venue='OTC', status='WATCHING'))
        _nav(db, '001414', [1.10, 1.11, 1.12])
        db.commit()

        out = build_trends(db, ['001414'], 90)
        assert out == {'001414': [1.10, 1.11, 1.12]}

    def test_key_is_caller_symbol_not_prefixed(self, db):
        """键用**调用方传入的 symbol**（前端按 symbol 回查），不拼 OF. 前缀。"""
        db.add(WatchlistItem(symbol='110022', market='CN_A', asset_type='fund', venue='OTC', status='WATCHING'))
        _nav(db, '110022', [2.5, 2.6])
        db.commit()

        out = build_trends(db, ['110022'], 90)
        assert set(out) == {'110022'}
        assert not any(k.startswith('OF.') for k in out)

    def test_uses_acc_nav_first_falls_back_to_unit_nav(self, db):
        """优先累计净值（分红除息不让曲线跳空），缺失回退单位净值。"""
        db.add(WatchlistItem(symbol='004369', market='CN_A', asset_type='fund', venue='OTC', status='WATCHING'))
        today = date.today()
        db.add(DailyWorth(fund_code='004369', date=today - timedelta(days=1), unit_nav=1.2, acc_nav=2.4))
        db.add(DailyWorth(fund_code='004369', date=today, unit_nav=1.3, acc_nav=None))
        db.commit()

        out = build_trends(db, ['004369'], 90)
        assert out['004369'] == [2.4, 1.3]

    def test_fund_only_in_positions_also_covered(self, db):
        """只在持仓里（自选表没这行）的场外基金也要出序列。"""
        db.add(
            Position(
                symbol='003095',
                name='中欧医疗',
                asset_type='fund',
                account_name='支付宝',
                quantity=100,
                avg_price=2.0,
                current_price=2.0,
            )
        )
        _nav(db, '003095', [2.0, 2.1])
        db.commit()

        out = build_trends(db, ['003095'], 90)
        assert out['003095'] == [2.0, 2.1]

    def test_asset_type_alone_identifies_otc_fund(self, db):
        """自选行没写 venue 列（存量数据）时，按 asset_type=fund 也能认出场外。"""
        db.add(WatchlistItem(symbol='002001', market='CN_A', asset_type='fund', status='WATCHING'))
        _nav(db, '002001', [1.5])
        db.commit()

        out = build_trends(db, ['002001'], 90)
        assert out['002001'] == [1.5]


class TestNonFundNotMisread:
    def test_stock_bare_looking_code_not_queried_as_fund(self, db):
        """场内股票行**不**去查 daily_worth（裸码跨码空间会撞号，如 000651 格力 vs 某货基）。"""
        db.add(WatchlistItem(symbol='000651', market='SZ', asset_type='stock', venue='EXCHANGE', status='WATCHING'))
        # 同码在 daily_worth 里有一条「别的产品」的净值：不得被当成这只股票的走势
        _nav(db, '000651', [9.9])
        db.commit()

        out = build_trends(db, ['000651'], 90)
        assert out == {}

    def test_empty_symbols_returns_empty(self, db):
        assert build_trends(db, [], 90) == {}

    def test_unknown_symbol_absent_from_result(self, db):
        """查不到数据的 symbol 不出键（前端降级 --，不写 0）。"""
        assert build_trends(db, ['NOTEXIST'], 90) == {}

    def test_window_filters_old_rows(self, db):
        """窗口外的净值不返回（days 语义）。"""
        db.add(WatchlistItem(symbol='001594', market='CN_A', asset_type='fund', venue='OTC', status='WATCHING'))
        today = date.today()
        db.add(DailyWorth(fund_code='001594', date=today - timedelta(days=200), unit_nav=0.5, acc_nav=0.5))
        db.add(DailyWorth(fund_code='001594', date=today - timedelta(days=1), unit_nav=1.1, acc_nav=1.1))
        db.commit()

        out = build_trends(db, ['001594'], 90)
        assert out['001594'] == [1.1]
