# -*- coding: utf-8 -*-
"""产品行业背景（详情页「市场背景」卡 · 形态二）。

重点覆盖四件事：

1. **按代码对齐**：股票 / ETF 直查申万一级映射，出参 ``industry_code`` 是裸六位码
   （与拥挤度 ``item_code`` 同构），不做中文模糊匹配；
2. **体系不可混**：只有证监会（csrc）映射的标的必须回 ``None``，不能拿别的体系的
   行业码去对申万拥挤度；
3. **指数按成分聚合**：按成分股只数排序、取前若干项，``coverage`` 披露命中数 / 总数，
   未命中的成分不硬凑进占比；``note`` 明写「非指数官方行业权重」；
4. **空态诚实**：无映射 / 无成分都回 ``None``（视图回 ``data: null``，不是 404）。

⚠️ 测试数据造在 **market 域**会话：``security_industry_maps`` / ``index_constituents``
都属 market 域；代码用 ``9905xx`` 专用段，避免与真实库存量顶坏精确计数断言。
"""

from contextlib import closing
from datetime import date

import pytest

from app.core.db_factory import market_session_factory
from app.domains.indices.models import IndexConstituent
from app.domains.securities.models import SecurityIndustryMap
from app.services.product_industry_profile import build_industry_profile

# 专用测试段：实测真实库为空
STOCK = '990501'
ETF = '990502'
CSRC_ONLY = '990503'
INDEX = '990510'
C1 = '990511'
C2 = '990512'
C3 = '990513'
NO_MAP = '990519'
EMPTY_INDEX = '990520'
ALL_CODES = [STOCK, ETF, CSRC_ONLY, INDEX, C1, C2, C3, NO_MAP, EMPTY_INDEX]


def _db():
    return market_session_factory()()


def _clean():
    with closing(_db()) as db:
        db.query(SecurityIndustryMap).filter(SecurityIndustryMap.symbol.in_(ALL_CODES)).delete(
            synchronize_session=False
        )
        db.query(IndexConstituent).filter(
            (IndexConstituent.index_code.in_(ALL_CODES)) | (IndexConstituent.symbol.in_(ALL_CODES))
        ).delete(synchronize_session=False)
        db.commit()


@pytest.fixture(autouse=True)
def clean():
    _clean()
    yield
    _clean()


def _seed_map(symbol, scheme, industry_code, industry_name, source='swsresearch', effective_date=None):
    with closing(_db()) as db:
        db.add(
            SecurityIndustryMap(
                symbol=symbol,
                scheme=scheme,
                industry_code=industry_code,
                industry_name=industry_name,
                source=source,
                effective_date=effective_date,
            )
        )
        db.commit()


def _seed_constituents(index_code, symbols):
    with closing(_db()) as db:
        for symbol in symbols:
            db.add(IndexConstituent(index_code=index_code, symbol=symbol))
        db.commit()


def test_stock_direct_sw1_with_prefixed_symbol():
    _seed_map(STOCK, 'sw1', '801780', '银行', effective_date=date(2026, 1, 1))
    with closing(_db()) as db:
        out = build_industry_profile(db, 'SH' + STOCK, asset_type='stock')

    assert out is not None
    assert out['symbol'] == STOCK
    assert out['scheme'] == 'sw1'
    assert out['basis'] == 'direct'
    assert out['primary']['industry_code'] == '801780'
    assert out['industries'] == [out['primary']]
    assert out['primary']['share_pct'] == 100.0
    assert out['coverage'] == {'mapped': 1, 'total': 1}
    assert out['effective_date'] == '2026-01-01'
    assert out['note'] is None


def test_etf_direct_sw1():
    _seed_map(ETF, 'sw1', '801080', '电子')
    with closing(_db()) as db:
        out = build_industry_profile(db, ETF, asset_type='etf')

    assert out['asset_type'] == 'etf'
    assert out['primary']['industry_code'] == '801080'
    assert out['effective_date'] is None


def test_csrc_only_returns_none_not_cross_scheme():
    """只有证监会映射时不能凑一个申万行业出来——跨体系对齐是错的。"""
    _seed_map(CSRC_ONLY, 'csrc', 'A', '农、林、牧、渔业', source='cninfo')
    with closing(_db()) as db:
        out = build_industry_profile(db, CSRC_ONLY, asset_type='stock')

    assert out is None


def test_unmapped_stock_returns_none():
    with closing(_db()) as db:
        out = build_industry_profile(db, STOCK, asset_type='stock')
    assert out is None


def test_index_aggregates_by_count_and_discloses_coverage():
    _seed_map(C1, 'sw1', '801780', '银行')
    _seed_map(C2, 'sw1', '801780', '银行')
    _seed_map(C3, 'sw1', '801120', '食品饮料')
    _seed_constituents(INDEX, [C1, C2, C3, NO_MAP])

    with closing(_db()) as db:
        out = build_industry_profile(db, 'SH' + INDEX, asset_type='index')

    assert out is not None
    assert out['symbol'] == INDEX
    assert out['asset_type'] == 'index'
    assert out['basis'] == 'index_constituents'
    assert out['primary']['industry_code'] == '801780'
    assert out['primary']['constituent_count'] == 2
    assert out['primary']['share_pct'] == 66.67
    assert out['industries'][1]['industry_code'] == '801120'
    # 分母是命中映射的 3 只，不是全部 4 只；未命中的由 coverage 单独披露
    assert out['coverage'] == {'mapped': 3, 'total': 4}
    assert '非指数官方行业权重' in out['note']


def test_index_without_sw1_maps_returns_none():
    _seed_constituents(INDEX, [C1, C2])
    with closing(_db()) as db:
        out = build_industry_profile(db, INDEX, asset_type='index')
    assert out is None


def test_index_without_constituents_returns_none():
    with closing(_db()) as db:
        out = build_industry_profile(db, EMPTY_INDEX, asset_type='index')
    assert out is None


def test_blank_symbol_returns_none():
    with closing(_db()) as db:
        assert build_industry_profile(db, 'SH', asset_type='stock') is None
