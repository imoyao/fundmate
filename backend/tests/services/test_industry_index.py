# -*- coding: utf-8 -*-
"""个股 → 申万一级行业指数（#3803）的解析判据。

四件事必须钉住：

1. **按代码对齐**：`security_industry_maps(scheme='sw1').industry_code` 与申万行业指数代码
   同构，一次等值匹配出 `801730.SI`，不靠中文名（实测两边写法不同：Wind 回
   `电力设备(申万)`，`bias/constants` 写 `电气设备`）；
2. **唯一命中才返回代码**：问句里的代码 / 简称认不出或有多候选时回「缺」，不挑一个交出去；
3. **失败态可分辨**：无 sw1 映射 / 行业码不在名录 各有独立状态，不被压成同一个 None；
4. **名录单源**：31 个 2021 版行业，直接来自 `bias/constants`，不另抄一份。

⚠️ 测试数据造在 **market 域**（`securities` / `security_industry_maps` 都在注册表里），
代码用 `9901xx` 专用段，避免与真实库存量顶坏精确断言。
"""

import pytest

from app.domains.securities.models import Security, SecurityIndustryMap
from app.services.bias.constants import SW_LEVEL1_INDUSTRIES
from app.services.industry import industry_index

STOCK = '990101'  # 有 sw1 映射
CSRC_ONLY = '990102'  # 只有证监会门类
ODD_INDUSTRY = '990103'  # sw1 行业码不在名录
DUP_NAME_A = '990104'  # 与下一个同名（存量脏数据形态）
DUP_NAME_B = '990105'
WITH_PREFIX = '990106'  # 映射里行业码带 .SI 后缀
ALL_SYMBOLS = [STOCK, CSRC_ONLY, ODD_INDUSTRY, DUP_NAME_A, DUP_NAME_B, WITH_PREFIX]


@pytest.fixture()
def seeded(db):
    db.add_all(
        [
            Security(symbol=f'SH{STOCK}', name='测试绿能', market='CN_A', type='stock'),
            Security(symbol=f'SH{CSRC_ONLY}', name='只证监公司', market='CN_A', type='stock'),
            Security(symbol=f'SH{ODD_INDUSTRY}', name='名录外公司', market='CN_A', type='stock'),
            Security(symbol=f'SH{DUP_NAME_A}', name='重名样例', market='CN_A', type='stock'),
            Security(symbol=f'SH{DUP_NAME_B}', name='重名样例', market='CN_A', type='stock'),
            SecurityIndustryMap(
                symbol=STOCK, scheme='sw1', industry_code='801730', industry_name='电力设备', source='swsresearch'
            ),
            SecurityIndustryMap(
                symbol=CSRC_ONLY, scheme='csrc', industry_code='C', industry_name='制造业', source='wind'
            ),
            SecurityIndustryMap(
                symbol=ODD_INDUSTRY,
                scheme='sw1',
                industry_code='800000',
                industry_name='不存在的行业',
                source='swsresearch',
            ),
            SecurityIndustryMap(
                symbol=DUP_NAME_A, scheme='sw1', industry_code='801120', industry_name='食品饮料', source='swsresearch'
            ),
            SecurityIndustryMap(
                symbol=WITH_PREFIX,
                scheme='sw1',
                industry_code='801730.SI',
                industry_name='电力设备',
                source='swsresearch',
            ),
        ]
    )
    db.commit()
    yield db
    db.query(SecurityIndustryMap).filter(SecurityIndustryMap.symbol.in_(ALL_SYMBOLS)).delete(synchronize_session=False)
    db.query(Security).filter(Security.symbol.in_([f'SH{sym}' for sym in ALL_SYMBOLS])).delete(
        synchronize_session=False
    )
    db.commit()


# ── 名录：单源、31 个、代码即指数代码 ───────────────────────────────────────


def test_catalog_comes_from_single_source_and_covers_31_industries():
    catalog = industry_index.sw1_index_catalog()
    assert len(catalog) == len(SW_LEVEL1_INDUSTRIES) == industry_index.EXPECTED_SW1_COUNT
    assert catalog['801730'] == '电气设备'  # 名称以 bias/constants 为准（Wind 侧写法不同）
    assert all(len(code) == 6 and code.isdigit() for code in catalog)


def test_catalog_snapshot_is_a_copy_not_the_module_constant():
    catalog = industry_index.sw1_index_catalog()
    catalog['801730'] = '被改坏了'
    assert industry_index.SW1_INDEX_CATALOG['801730'] != '被改坏了'


# ── 解析：唯一命中才返回代码 ───────────────────────────────────────────────


def test_resolve_returns_wind_code_for_mapped_stock(seeded):
    res = industry_index.resolve_industry_index(seeded, STOCK)
    assert res.ok is True
    assert res.status == industry_index.STATUS_OK
    assert res.industry_code == '801730'
    assert res.wind_code == '801730.SI'
    assert res.name == '电气设备'


def test_resolve_accepts_prefixed_and_suffixed_symbols(seeded):
    for raw in (f'SH{STOCK}', f'{STOCK}.SH'):
        assert industry_index.resolve_industry_index(seeded, raw).wind_code == '801730.SI'


def test_mapping_with_dot_si_suffix_still_resolves(seeded):
    """来源侧可能原样存 `801730.SI`（申万行情系统标记），去后缀后仍要命中名录。"""
    assert industry_index.resolve_industry_index(seeded, WITH_PREFIX).wind_code == '801730.SI'


def test_csrc_only_stock_has_no_industry_index(seeded):
    res = industry_index.resolve_industry_index(seeded, CSRC_ONLY)
    assert res.status == industry_index.STATUS_NO_INDUSTRY_MAPPING
    assert res.ok is False
    assert res.wind_code is None


def test_industry_code_outside_catalog_is_reported_not_guessed(seeded):
    res = industry_index.resolve_industry_index(seeded, ODD_INDUSTRY)
    assert res.status == industry_index.STATUS_INDUSTRY_CATALOG_MISS
    assert res.industry_code == '800000'
    assert res.wind_code is None


def test_empty_symbol_is_no_security(db):
    assert industry_index.resolve_industry_index(db, '').status == industry_index.STATUS_NO_SECURITY


# ── 问句里的标的识别：代码优先、名称唯一 ────────────────────────────────────


def test_find_stock_mention_by_code(seeded):
    assert industry_index.find_stock_mention(seeded, f'{STOCK} 所属行业指数') == (STOCK, STOCK)


def test_find_stock_mention_by_unique_name(seeded):
    assert industry_index.find_stock_mention(seeded, '测试绿能所属行业指数') == (STOCK, '测试绿能')


def test_find_stock_mention_refuses_duplicate_names(seeded):
    """唯一命中才返回：`securities` 里同名多码（实测「平安银行」挂 3 个代码）一律不挑。"""
    assert industry_index.find_stock_mention(seeded, '重名样例所属行业指数') == (None, None)


def test_find_stock_mention_ignores_unknown_text(seeded):
    assert industry_index.find_stock_mention(seeded, '某不存在的公司所属行业指数') == (None, None)
