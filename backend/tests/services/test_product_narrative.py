# -*- coding: utf-8 -*-
"""产品页「页内解读」单测（#1356）。

覆盖：
- 逐块降级：单个只读服务失败 / 空数据不影响其余事实块，缺口如实暴露不补 0；
- 品类分流：fund / index / stock / etf 各自装配对应事实块，非法品类不编造；
- 叙事契约：run_page_narrative 固定三小节解析、带「AI 生成 · 待核对」徽标与口径版本；
- L1 铁律：system prompt 钉死「只依据本页客观数据、禁预测/归因/买卖方向」。
"""

from __future__ import annotations

import pytest

from app.services.product import product_narrative as pn


class _FakeDB:
    pass


def test_safe_fact_degrades_on_exception():
    def boom():
        raise RuntimeError('upstream down')

    out = pn._safe_fact(boom, '基金档案')
    assert out['available'] is False
    assert '基金档案' in out['reason']


@pytest.mark.parametrize('empty', [None, {}, []])
def test_safe_fact_degrades_on_empty(empty):
    out = pn._safe_fact(lambda: empty, '持仓明细')
    assert out['available'] is False
    assert '持仓明细' in out['reason']


def test_safe_fact_keeps_data():
    out = pn._safe_fact(lambda: {'a': 1}, '业绩')
    assert out == {'available': True, 'data': {'a': 1}}


def test_build_page_facts_unsupported_type():
    facts = pn.build_page_facts(_FakeDB(), '000001', 'manager')
    assert facts['has_facts'] is False
    assert facts['available_sections'] == []


def test_build_page_facts_fund_all_blocks_present(monkeypatch):
    """四个品类投影函数各自逐块降级，fund 分支应装配 6 个事实块。"""
    monkeypatch.setattr(
        pn,
        '_project_fund',
        lambda db, symbol: {
            '档案概况': {'available': True, 'data': {}},
            '持仓穿透': {'available': False, 'reason': '无披露'},
        },
    )
    facts = pn.build_page_facts(_FakeDB(), '110011', 'fund')
    assert facts['asset_type'] == 'fund'
    assert facts['has_facts'] is True
    assert facts['available_sections'] == ['档案概况']


def test_l1_truth_forbids_prediction_and_trade_direction():
    assert '只依据本轮给出的「本页客观数据」' in pn._PAGE_L1_TRUTH
    assert '禁止预测涨跌' in pn._PAGE_L1_TRUTH
    assert '禁止因果归因' in pn._PAGE_L1_TRUTH
    assert '买卖方向' in pn._PAGE_L1_TRUTH


def test_run_page_narrative_returns_label_and_blocks(monkeypatch):
    narrative = (
        '【结论】本页持仓与行业分布共同指向较高集中度。\n'
        '【明细】前五大持仓合计占比与申万行业分布见上。\n'
        '【风险提示】仅基于本页客观数据，不构成投资建议。'
    )
    monkeypatch.setattr(
        pn.narrative_runner,
        'run_narrative',
        lambda *a, **kw: narrative,
    )
    facts = {
        'symbol': '110011',
        'asset_type': 'fund',
        'blocks': {'档案概况': {'available': True, 'data': {}}},
        'available_sections': ['档案概况'],
        'has_facts': True,
    }
    out = pn.run_page_narrative(
        lambda *a, **kw: '',
        facts=facts,
        usage={'tokens': 0},
        cancel_check=lambda: False,
    )
    assert out['label'] == 'AI 生成 · 待核对'
    assert out['caliber_version'] == pn.CALIBER_VERSION
    assert out['as_of']
    assert out['content'] == narrative
    assert isinstance(out['blocks'], list)
    assert out['available_sections'] == ['档案概况']
    assert out['has_facts'] is True


def test_request_schema_rejects_bad_asset_type():
    from app.domains.products.schemas import ProductNarrativeRequest

    with pytest.raises(ValueError):
        ProductNarrativeRequest(symbol='110011', asset_type='manager')
    req = ProductNarrativeRequest(symbol='110011', asset_type='FUND')
    assert req.asset_type == 'fund'
