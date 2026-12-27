# -*- coding: utf-8 -*-
"""在管基金同质性：A/C 份额去重与基金名称下发（2026-12-25）。"""

from datetime import date, timedelta

from app.domains.funds.models import Fund
from app.services.manager.manager_correlation import (
    build_correlation_block,
    dedup_share_classes,
    parse_share_class,
)


def test_parse_share_class_only_strips_real_share_suffix():
    assert parse_share_class('建信高端医疗股票A') == ('建信高端医疗股票', 'A')
    assert parse_share_class('建信高端医疗股票C') == ('建信高端医疗股票', 'C')
    assert parse_share_class('易方达蓝筹精选混合（C类）') == ('易方达蓝筹精选混合', 'C')
    assert parse_share_class('华夏沪深300ETF') == (None, None)
    assert parse_share_class('广发纳斯达克100指数(FOF)') == (None, None)
    assert parse_share_class('建信健康民生混合') == (None, None)
    assert parse_share_class(None) == (None, None)


def test_dedup_share_classes_keeps_one_representative_per_fund(db):
    funds = [
        ('004683', '建信高端医疗股票A', 19),
        ('016352', '建信高端医疗股票C', 19),
        ('008923', '建信医疗健康行业股票A', 19),
        ('008924', '建信医疗健康行业股票C', 19),
        ('000547', '建信健康民生混合A', 19),
        # 同名但不同公司：不得合并
        ('009999', '建信高端医疗股票C', 99),
    ]
    for code, name, company in funds:
        db.add(Fund(fund_code=code, name=name, company_id=company))
    db.commit()

    kept, groups, names = dedup_share_classes(
        db, [code for code, _, _ in funds], {'004683': 250, '016352': 250, '009999': 250}
    )
    assert set(kept) == {'004683', '008923', '000547', '009999'}
    assert names['004683'] == '建信高端医疗股票A'
    bases = {g['base_name'] for g in groups}
    assert bases == {'建信高端医疗股票', '建信医疗健康行业股票'}
    high = next(g for g in groups if g['base_name'] == '建信高端医疗股票')
    assert high['kept_code'] == '004683'
    assert high['excluded_codes'] == ['016352']


def test_build_correlation_block_excludes_ac_pairs_and_sends_names(db):
    funds = [
        ('004683', '建信高端医疗股票A', 19),
        ('016352', '建信高端医疗股票C', 19),
        ('000547', '建信健康民生混合A', 19),
    ]
    for code, name, company in funds:
        db.add(Fund(fund_code=code, name=name, company_id=company))
    db.commit()

    def fake_nav(_db, code, _since):
        # 40 天共同净值，用于构造可比日收益（共同交易日 < 250 ⇒ sample_short）
        return [(date(2026, 1, 1) + timedelta(days=i), 1.0 + i * 0.001) for i in range(40)]

    block = build_correlation_block(
        db,
        ['004683', '000547', '016352'],
        date(2026, 1, 1),
        load_nav_points=fake_nav,
        today=date(2026, 12, 25),
    )
    assert block['available'] is True
    assert set(block['codes']) == {'004683', '000547'}
    assert {f['code']: f['name'] for f in block['funds']} == {
        '004683': '建信高端医疗股票A',
        '000547': '建信健康民生混合A',
    }
    assert len(block['pairs']) == 1
    assert {block['pairs'][0]['a'], block['pairs'][0]['b']} == {'004683', '000547'}
    assert block['pairs'][0]['sample_short'] is True
    assert block['share_class_groups'][0]['excluded_codes'] == ['016352']
    assert 'A/C' in block['basis']
