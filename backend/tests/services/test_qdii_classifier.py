# -*- coding: utf-8 -*-
"""QDII 判定（#3592）单测：名称特征 + 官方简称查询 + 漏检回归。"""

from datetime import date

from app.services.common.qdii_classifier import (
    is_qdii_name,
    resolve_qdii_fund_types,
)
from app.services.fund.fund_confirm_date_service import compute_fund_confirm_dates


class TestQdiiNameMarkers:
    def test_qdii_and_overseas_markers(self):
        assert is_qdii_name('广发纳斯达克100ETF联接(QDII)A') is True
        assert is_qdii_name('华安海外成长股票') is True

    def test_118001_asia_selected_is_qdii(self):
        """#3592 钉子用例：旧 markers ('QDII','海外') 漏掉这只。"""
        assert is_qdii_name('易方达亚洲精选股票') is True

    def test_overseas_index_names_are_qdii(self):
        for name in (
            '易方达标普500指数人民币A',
            '嘉实美国成长股票人民币',
            '嘉实全球互联网股票人民币',
            '广发纳斯达克100ETF联接人民币(QDII)A',
        ):
            assert is_qdii_name(name) is True, name

    def test_domestic_fund_not_qdii(self):
        for name in ('易方达平稳增长混合', '富国天源沪港深平衡混合', '德邦德利货币A'):
            assert is_qdii_name(name) is False, name

    def test_missing_name_not_guessed(self):
        assert is_qdii_name(None) is False
        assert is_qdii_name('') is False


class TestResolveQdiiFundTypes:
    def test_lookup_official_name_and_normalize_code(self, db):
        from app.domains.funds.models import Fund

        db.add(Fund(fund_code='118001', name='易方达亚洲精选股票'))
        db.add(Fund(fund_code='110001', name='易方达平稳增长混合'))
        db.flush()

        flags = resolve_qdii_fund_types(['118001', 'SZ110001', '999999'], db)
        assert flags['118001'] is True
        assert flags['110001'] is False  # 带前缀的普通基金不误判
        assert flags['999999'] is False  # 名录缺失不猜

    def test_unreachable_catalog_degrades_to_non_qdii(self, db):
        flags = resolve_qdii_fund_types(['118001'], db)
        assert flags['118001'] is False


class TestConfirmDateApiUsesQdiiJudgement:
    """确认日 T+2 判定：不再依赖调用方写死 fund_type。"""

    TRADE_DATE = date(2026, 4, 14)

    def test_qdii_symbol_gets_t_plus_2_without_explicit_type(self, db):
        from app.domains.funds.models import Fund

        db.add(Fund(fund_code='118001', name='易方达亚洲精选股票'))
        db.flush()

        result = compute_fund_confirm_dates(db, self.TRADE_DATE, symbol='118001')
        assert result['fund_type'] == 'qdii'
        # 2026-04-14 是交易日，T+2 = 04-16
        assert result['confirm_date'] == '2026-04-16'

    def test_domestic_symbol_gets_t_plus_1(self, db):
        from app.domains.funds.models import Fund

        db.add(Fund(fund_code='110001', name='易方达平稳增长混合'))
        db.flush()

        result = compute_fund_confirm_dates(db, self.TRADE_DATE, symbol='110001')
        assert result['fund_type'] == 'domestic'
        assert result['confirm_date'] == '2026-04-15'

    def test_explicit_fund_type_overrides_lookup(self, db):
        """向后兼容：显式指定 fund_type 时仍按调用方（不查名录）。"""
        result = compute_fund_confirm_dates(db, self.TRADE_DATE, symbol='118001', explicit_fund_type='domestic')
        assert result['fund_type'] == 'domestic'
        assert result['confirm_date'] == '2026-04-15'

    def test_no_symbol_defaults_domestic(self, db):
        result = compute_fund_confirm_dates(db, self.TRADE_DATE)
        assert result['fund_type'] == 'domestic'
        assert result['confirm_date'] == '2026-04-15'
