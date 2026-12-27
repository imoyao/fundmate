# -*- coding: utf-8 -*-
"""任职基金「现状三列」：类型 / 规模 / 股票仓位（#4040）。

钉住四条口径，每条都对应一个容易写错的地方：

1. **两个规模源不可等价互换**：优先 `funds.scale`（当前估算、无报告期），没有才用
   `fund_scale_history.net_assets`（季报期末净资产），且必须带出报告期让界面标注；
2. **`equity_position = 0.0` 是真实值**（债基确实零仓位），只有 `None` 才是未披露；
3. **缺值一律 `None`**，不用 0 顶替（前端显示「—」）；
4. **类型只读 `fund_types.name`**，不按基金名解析——解析会出错且无法复核。
"""

from __future__ import annotations

from datetime import date

from app.domains.funds.models import Fund, FundScaleHistory, FundType
from app.services.manager.manager_fund_facts import attach_fund_facts
from app.services.manager.manager_fund_returns import managed_funds_payload


def _fund(db, code='100001', *, type_id=None, scale=None, equity=None, equity_period=None):
    fund = Fund(
        fund_code=code,
        name=f'测试基金{code}',
        fund_type_id=type_id,
        scale=scale,
        equity_position=equity,
        equity_position_period=equity_period,
    )
    db.add(fund)
    db.commit()
    return fund


def _item(code='100001'):
    return {'fund_code': code, 'name': '测试', 'is_active': True, 'is_classic': False}


def test_estimate_scale_wins_and_has_no_period(db):
    """两个源都在时用当前估算——它回答「现在多大」，季报是三个月前的数。"""
    ftype = FundType(name='混合型')
    db.add(ftype)
    db.flush()
    _fund(db, type_id=ftype.id, scale=12.34, equity=88.8, equity_period='2026Q3')
    db.add(
        FundScaleHistory(
            fund_code='100001',
            report_date=date(2026, 9, 30),
            net_assets=20.0,
        )
    )
    db.commit()

    items = [_item()]
    attach_fund_facts(db, items)
    item = items[0]
    assert item['scale'] == 12.34
    assert item['scale_as_of'] is None, '估算口径没有报告期，不能编一个出来'
    assert item['fund_type'] == '混合型'
    assert item['equity_position'] == 88.8
    assert item['equity_position_period'] == '2026Q3'


def test_quarter_assets_is_fallback_and_carries_report_date(db):
    """没有估算时退到季报期末净资产，**必须**带报告期——两个源实测差 2~15%。"""
    _fund(db, scale=None)
    for report_date, assets in ((date(2026, 6, 30), 9.0), (date(2026, 9, 30), 11.5)):
        db.add(FundScaleHistory(fund_code='100001', report_date=report_date, net_assets=assets))
    db.commit()

    items = [_item()]
    attach_fund_facts(db, items)
    assert items[0]['scale'] == 11.5, '取最近一期季报'
    assert items[0]['scale_as_of'] == '2026-09-30'


def test_zero_equity_is_a_real_value_not_missing(db):
    """债基 0% 是真实值：显示「—」会把「零仓位」说成「没数据」。"""
    _fund(db, equity=0.0, equity_period='2026Q3')
    items = [_item()]
    attach_fund_facts(db, items)
    assert items[0]['equity_position'] == 0.0
    assert items[0]['equity_position'] is not None


def test_missing_fund_gets_none_for_every_field(db):
    """库里没有这只基金（或字段未采集）→ 五个字段全 None，不填 0、不猜类型。"""
    items = [_item('999999')]
    attach_fund_facts(db, items)
    for key in ('fund_type', 'scale', 'scale_as_of', 'equity_position', 'equity_position_period'):
        assert items[0][key] is None, f'{key} 必须是 None'


def test_type_only_from_fund_types_table(db):
    """类型只认 `fund_types.name`：名称里的「混合/股票」不参与推断。"""
    _fund(db, code='100002', type_id=None)
    items = [_item('100002')]
    attach_fund_facts(db, items)
    assert items[0]['fund_type'] is None


def test_empty_items_is_noop(db):
    items = []
    attach_fund_facts(db, items)
    assert items == []


def test_payload_envelope_carries_the_three_columns(db):
    """经 `managed_funds_payload` 出参也带上三列（挂点在信封，不在 `manager_profile`）。"""
    ftype = FundType(name='股票型')
    db.add(ftype)
    db.flush()
    _fund(db, type_id=ftype.id, scale=3.5, equity=92.1, equity_period='2026Q3')

    payload = managed_funds_payload(db, 1, [_item()])
    item = payload['items'][0]
    assert item['fund_type'] == '股票型'
    assert item['scale'] == 3.5
    assert item['equity_position'] == 92.1
    # 区间收益列仍照旧贴上（同一次调用里两段附加列互不影响）
    assert 'ret_1m' in item
