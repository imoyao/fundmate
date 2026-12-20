# -*- coding: utf-8 -*-
"""用户持仓拥挤度 / 集中度（CNB `#37` / GitHub #967）。

钉住的硬口径（每条对应一个实测会错的地方）：

1. **按申万一级代码对齐，不按行业名**：只有同码的行业拥挤度才参与加权；
2. **基金腿按 ``fund_holdings.ratio`` 加权 + 直持腿全额归类**，且两侧并入同一行业表；
3. **现金等价物不参与**（它没有股票敞口，算成行业暴露是错的，也不是缺口）；
4. **两种拥挤度口径不混用**：综合拥挤度一个值都没有时才整体降级到成交额占比分位；
5. **覆盖率如实披露**：未覆盖逐条带 ``reason``，不拿 0 顶替、不假装 100%；
6. **空库 / 无持仓不抛异常**，值恒为 None（不是 0 分）。
"""

from datetime import date

from sqlalchemy import text

from app.domains.funds.models import FundHolding
from app.domains.securities.models import SecurityIndustryMap
from app.domains.temperature.models import MarketMultiItem
from app.services.thermometer import portfolio_crowding as pc

REPORT_DATE = date(2026, 6, 30)
MONEY = '990901'
FUND = '990902'
STOCK = '990903'
ETF = '990904'
NO_MAP = '990905'
FOOD_STOCK = '990906'
ALL_CODES = [MONEY, FUND, STOCK, ETF, NO_MAP, FOOD_STOCK]
CROWD_CODES = ['801780', '801120']


def _add_mapping(db, symbol, industry_code, industry_name):
    db.add(
        SecurityIndustryMap(
            symbol=symbol,
            scheme='sw1',
            industry_code=industry_code,
            industry_name=industry_name,
            source='swsresearch',
        )
    )


def _add_holding(db, fund_code, stock_code, ratio, *, basis='full'):
    db.add(
        FundHolding(
            fund_code=fund_code,
            report_period='2026Q2',
            report_date=REPORT_DATE,
            holding_basis=basis,
            stock_code=stock_code,
            stock_name='测试持仓',
            ratio=ratio,
            source='eastmoney',
        )
    )


def _crowding(db, code, name, *, crowding_pct=None, amount_pct_rank=None, day=None, stale=False):
    db.add(
        MarketMultiItem(
            source=pc.CROWDING_SOURCE,
            item_type='industry',
            item_code=code,
            item_name=name,
            data={'crowding_pct': crowding_pct, 'amount_pct_rank': amount_pct_rank},
            collected_at=day or date.today(),
            stale=stale,
        )
    )


def _clean(db):
    db.query(FundHolding).filter(FundHolding.fund_code.in_(ALL_CODES)).delete(synchronize_session=False)
    db.query(SecurityIndustryMap).filter(SecurityIndustryMap.symbol.in_(ALL_CODES)).delete(synchronize_session=False)
    db.query(MarketMultiItem).filter(MarketMultiItem.source == pc.CROWDING_SOURCE).delete(synchronize_session=False)
    db.commit()


def _wipe_positions(db):
    db.execute(text('DELETE FROM positions'))
    db.commit()


def _seed(db, make_position):
    """基金 50@2.0=100（银行 60%、食品饮料 30%、未映射 10%）+ 直持股票 100@1.0=10 + 货基 5@1.0。"""
    make_position(symbol=FUND, asset_type='fund', name='基金甲', quantity=50, current_price=2.0)
    make_position(symbol=STOCK, asset_type='stock', name='直持甲', quantity=10, current_price=1.0)
    make_position(symbol=MONEY, asset_type='money_fund', name='货基甲', quantity=5, current_price=1.0)
    _add_mapping(db, STOCK, '801780', '银行')
    _add_holding(db, FUND, STOCK, 60.0)
    _add_holding(db, FUND, NO_MAP, 10.0)
    db.add(
        SecurityIndustryMap(
            symbol='801120',
            scheme='sw1',
            industry_code='801120',
            industry_name='食品饮料',
            source='swsresearch',
        )
    )
    db.commit()


def _by_code(result):
    return {row['code']: row for row in result['industries']}


def test_industry_aggregation_weights_fund_and_direct(db, make_position):
    """基金按 ratio 加权、直持全额归类，两侧并入同一行业表；行业占比之和为 1。"""
    _clean(db)
    _wipe_positions(db)
    _seed(db, make_position)
    # 基金甲的食品饮料腿（30%）用同一只股票的映射读不到——造一只独立股票落 two industry
    _add_mapping(db, FOOD_STOCK, '801120', '食品饮料')
    _add_holding(db, FUND, FOOD_STOCK, 30.0)
    db.commit()

    result = pc.build_portfolio_crowding(db, family_id=1)

    rows = _by_code(result)
    # 银行：基金 100×60% = 60 + 直持 10 = 70
    assert rows['801780']['value_cny'] == 70.0
    # 食品饮料：基金 100×30% = 30（无直持）
    assert rows['801120']['value_cny'] == 30.0
    assert result['mapped_ratio'] == round(100 / 115, 4)
    assert round(sum(row['share'] for row in result['industries']), 4) == 1.0
    # 未映射股票（10%）计入 unmapped_stock，非缺口是「已披露但无映射」
    assert result['unmapped_stock_cny'] == 10.0
    # 基金披露的 100% 股票部分、非权益为 0；货基不进映射也不算缺口
    assert result['cash_equivalent_cny'] == 5.0
    assert all(gap['symbol'] != MONEY for gap in result['gaps'])


def test_crowding_weighted_by_industry_share(db, make_position):
    """拥挤度 = 行业占比加权的拥挤度分位（同口径内加权）。"""
    _clean(db)
    _wipe_positions(db)
    _seed(db, make_position)
    _add_mapping(db, FOOD_STOCK, '801120', '食品饮料')
    _add_holding(db, FUND, FOOD_STOCK, 30.0)
    _crowding(db, '801780', '银行', crowding_pct=80.0)
    _crowding(db, '801120', '食品饮料', crowding_pct=20.0)
    db.commit()

    result = pc.build_portfolio_crowding(db, family_id=1)
    crowd = result['crowding']

    # 银行 70/100 × 80 + 食品饮料 30/100 × 20 = 62
    assert crowd['value'] == 62.0
    assert crowd['basis'] == pc.BASIS_CROWDING
    assert crowd['covered_ratio'] == 1.0
    assert crowd['zone'] == '高温'


def test_basis_never_mixed(db, make_position):
    """综合拥挤度一个值都没有时整体降级到成交额占比分位，不一部分用综合、一部分用成交额。"""
    _clean(db)
    _wipe_positions(db)
    _seed(db, make_position)
    _add_mapping(db, FOOD_STOCK, '801120', '食品饮料')
    _add_holding(db, FUND, FOOD_STOCK, 30.0)
    _crowding(db, '801780', '银行', crowding_pct=80.0, amount_pct_rank=10.0)
    _crowding(db, '801120', '食品饮料', crowding_pct=None, amount_pct_rank=40.0)
    db.commit()

    result = pc.build_portfolio_crowding(db, family_id=1)
    crowd = result['crowding']

    # 综合分位只有银行有值 ⇒ 只用银行一个 (80)，绝不把食品饮料的成交额分位混进来
    assert crowd['basis'] == pc.BASIS_CROWDING
    assert crowd['value'] == 80.0
    assert crowd['covered_ratio'] == round(70 / 100, 4)


def test_basis_falls_back_when_no_crowding_pct_at_all(db, make_position):
    """主口径全空 ⇒ 整体降级到成交额占比分位（并带口径名，避免读错尺子）。"""
    _clean(db)
    _wipe_positions(db)
    _seed(db, make_position)
    _add_mapping(db, FOOD_STOCK, '801120', '食品饮料')
    _add_holding(db, FUND, FOOD_STOCK, 30.0)
    _crowding(db, '801780', '银行', crowding_pct=None, amount_pct_rank=10.0)
    _crowding(db, '801120', '食品饮料', crowding_pct=None, amount_pct_rank=40.0)
    db.commit()

    result = pc.build_portfolio_crowding(db, family_id=1)
    crowd = result['crowding']

    assert crowd['basis'] == pc.BASIS_AMOUNT
    assert crowd['value'] == 19.0  # 70×10 + 30×40 = 1900 → /100
    assert crowd['basis_label'] == '成交额占比分位'
    assert crowd['zone'] == '超低温'


def test_no_crowding_rows_reports_none_not_zero(db, make_position):
    """市场拥挤度一条都取不到 ⇒ 值是 None（不是 0 分「超低温」）。"""
    _clean(db)
    _wipe_positions(db)
    _seed(db, make_position)
    db.commit()

    result = pc.build_portfolio_crowding(db, family_id=1)

    assert result['crowding']['value'] is None
    assert result['crowding']['zone'] == ''
    assert '取不到任何拥挤度分位' in result['crowding']['note']


def test_gaps_are_enumerated_with_reason(db, make_position):
    """未覆盖逐条带枚举 reason：无映射 / 无持仓明细 / 现金等价物分开。"""
    _clean(db)
    _wipe_positions(db)
    make_position(symbol=NO_MAP, asset_type='stock', name='无映射股', quantity=10, current_price=1.0)
    make_position(symbol=FUND, asset_type='fund', name='无明细基金', quantity=10, current_price=1.0)
    make_position(symbol=MONEY, asset_type='money_fund', name='货基甲', quantity=1, current_price=1.0)
    db.commit()

    result = pc.build_portfolio_crowding(db, family_id=1)

    reasons = {gap['symbol']: gap['reason'] for gap in result['gaps']}
    assert reasons[NO_MAP] == pc.REASON_INDUSTRY_MAP_MISSING
    assert reasons[FUND] == pc.REASON_FUND_HOLDINGS_MISSING
    assert MONEY not in reasons
    assert result['cash_equivalent_cny'] == 1.0
    assert result['industries'] == []
    assert result['crowding']['value'] is None
    assert result['concentration'] is None


def test_etf_without_holdings_uses_its_own_sw1_map(db, make_position):
    """场内 ETF 没有 fund_holdings，但它自己有 sw1 映射 ⇒ 按映射归类，不记成缺口。"""
    _clean(db)
    _wipe_positions(db)
    make_position(symbol=ETF, asset_type='etf', name='ETF甲', quantity=100, current_price=2.0)
    _add_mapping(db, ETF, '801780', '银行')
    _crowding(db, '801780', '银行', crowding_pct=30.0)
    db.commit()

    result = pc.build_portfolio_crowding(db, family_id=1)

    assert [row['code'] for row in result['industries']] == ['801780']
    assert result['crowding']['value'] == 30.0
    assert result['gaps'] == []


def test_concentration_hhi_and_top(db, make_position):
    """集中度：HHI = Σ(占比²) + Top 行业及占比（只算已映射部分）。"""
    _clean(db)
    _wipe_positions(db)
    _seed(db, make_position)
    _add_mapping(db, FOOD_STOCK, '801120', '食品饮料')
    _add_holding(db, FUND, FOOD_STOCK, 30.0)
    db.commit()

    result = pc.build_portfolio_crowding(db, family_id=1)
    conc = result['concentration']

    assert conc['top_industry'] == '银行'
    assert conc['top_share'] == 0.7
    assert conc['hhi'] == round(0.7**2 + 0.3**2, 4)
    assert conc['industry_count'] == 2


def test_empty_portfolio_returns_none_values(db):
    """无持仓：不抛异常，值为 None / 各项 0，不拿 0 冒充温度。"""
    _clean(db)
    _wipe_positions(db)
    db.commit()

    result = pc.build_portfolio_crowding(db, family_id=1)

    assert result['total_cny'] == 0.0
    assert result['crowding']['value'] is None
    assert result['concentration'] is None
    assert result['industries'] == []
    assert pc.summarise(result)['value'] is None


def test_crowding_updates_as_portfolio_changes(db, make_position):
    """持仓变了，加权拥挤度跟着变（不是缓存住的静态数）。"""
    _clean(db)
    _wipe_positions(db)
    make_position(symbol=STOCK, asset_type='stock', name='直持甲', quantity=10, current_price=1.0)
    _add_mapping(db, STOCK, '801780', '银行')
    _crowding(db, '801780', '银行', crowding_pct=80.0)
    db.commit()
    assert pc.build_portfolio_crowding(db, family_id=1)['crowding']['value'] == 80.0

    # 再持一只到食品饮料（拥挤度 20）⇒ 50/50 加权 = 50
    make_position(symbol=ETF, asset_type='etf', name='ETF甲', quantity=10, current_price=1.0)
    _add_mapping(db, ETF, '801120', '食品饮料')
    _crowding(db, '801120', '食品饮料', crowding_pct=20.0)
    db.commit()
    assert pc.build_portfolio_crowding(db, family_id=1)['crowding']['value'] == 50.0
