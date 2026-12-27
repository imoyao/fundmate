# -*- coding: utf-8 -*-
"""跨渠道关联第 3 层（指数↔场外指数基金）+ A/C 份额关联（#2504）。

覆盖三件事：

1. 层 3 的两道宁缺毋滥闸门——纯数字核心名（中金300 归一成 `300`）、地域词不一致
   （广发美国房地产 → 境内 `房地产`）必须拒绝；被动 / 增强分型写进 `match_type`；
2. 份额关联的判定口径——同基础名 + 至少两个不同份额字母、两两成链、ETF 尾字母不误切；
3. 建链 job 端到端把新层一起落库，且人工关联仍被保护。
"""

from app.domains.funds.models import ChannelLink, Fund, FundCompany
from app.domains.indices.models import IndexCatalog
from app.services.sync.channel_link_layers import build_extra_links, build_index_otc_links, build_share_class_links
from app.services.sync.jobs.channel_link_job import ChannelLinkSyncJob
from app.services.sync.name_match import ChannelNameMatcher

COMPANIES = ['易方达基金', '景顺长城基金', '广发基金', '华夏基金', '国金基金']
INDEXES = [
    ('000300', '沪深300'),
    ('000905', '中证500'),
    ('931775', '房地产'),
    ('931069', '中金300'),
    ('931160', '通信设备'),
    ('H30182', '计算机'),
    ('NDX', '纳斯达克100'),
]


def _matcher() -> ChannelNameMatcher:
    return ChannelNameMatcher(COMPANIES, INDEXES)


def _seed_index_catalog(db):
    for i, name in enumerate(COMPANIES):
        db.add(FundCompany(code=f'C{i}', name=name))
    for code, name in INDEXES:
        db.add(IndexCatalog(index_code=code, name=name, exchange='CSI', source='csindex'))
    db.commit()


class _FakeAdapter:
    def fetch_etf_list(self):
        return [{'code': '510300', 'name': '沪深300ETF华泰柏瑞'}]

    def fetch_etf_list_ths(self):
        return [{'code': '510300', 'name': '华泰柏瑞沪深300ETF'}]


def test_index_otc_matches_passive_and_enhanced_with_subtype(db):
    """层 3：场外指数基金按名称匹配指数；增强型单独记 `otc_enhanced_core`。"""
    _seed_index_catalog(db)
    db.add_all(
        [
            Fund(fund_code='880001', name='易方达沪深300指数A'),  # 场外被动
            Fund(fund_code='880002', name='景顺长城沪深300指数增强A'),  # 增强
            Fund(fund_code='880003', name='华夏沪深300ETF联接A'),  # 联接基金也是场外
            Fund(fund_code='880004', name='易方达沪深300ETF'),  # 场内 ETF → 归层 1，不入层 3
            Fund(fund_code='880005', name='华夏成长混合A'),  # 非指数基金
        ]
    )
    db.commit()

    out = build_index_otc_links(db, _matcher())
    by_code = {r['to_symbol']: r for r in out}

    assert set(by_code) == {'880001', '880002', '880003'}
    assert by_code['880001']['match_type'] == 'otc_passive_core'
    assert by_code['880002']['match_type'] == 'otc_enhanced_core'
    assert by_code['880003']['match_type'] == 'otc_passive_core'
    assert all(r['link_type'] == 'index_otc' and r['from_symbol'] == '000300' for r in out)
    assert all(r['source'] == 'auto' for r in out)


def test_index_otc_rejects_numeric_core_and_region_mismatch(db):
    """两道闸门：纯数字核心名、地域限定词不一致 —— 宁缺毋滥（2026-12-26 实测错配样本）。"""
    _seed_index_catalog(db)
    db.add_all(
        [
            Fund(fund_code='880011', name='国金300指数增强C'),  # 归一为 `300` → 会错配中金300
            Fund(fund_code='880012', name='广发美国房地产指数A'),  # 会错配境内「房地产」
        ]
    )
    db.commit()

    out = build_index_otc_links(db, _matcher())
    assert out == []


def test_share_class_pairs_all_distinct_classes(db):
    """A/C 份额：同基础名两两成链（A-C、A-E、C-E 都要有，C 份额才能看到 E 兄弟）。"""
    db.add_all(
        [
            Fund(fund_code='880101', name='测试成长混合A'),
            Fund(fund_code='880102', name='测试成长混合C'),
            Fund(fund_code='880103', name='测试成长混合E'),
            Fund(fund_code='880104', name='测试稳健债券A'),  # 只有一个份额字母 → 不建链
            Fund(fund_code='880105', name='测试沪深300ETF'),  # 尾字母 F 不是份额类别 → 不建链
        ]
    )
    db.commit()

    out = build_share_class_links(db)
    pairs = {(r['from_symbol'], r['to_symbol']) for r in out}

    assert pairs == {('880101', '880102'), ('880101', '880103'), ('880102', '880103')}
    assert all(r['link_type'] == 'share_class' and r['match_type'] == 'share_class_suffix' for r in out)


def test_share_class_ignores_single_class_group(db):
    db.add(Fund(fund_code='880201', name='单份额基金A'))
    db.commit()
    assert build_share_class_links(db) == []


def test_channel_link_job_writes_extra_layers_and_preserves_manual(db):
    """job 端到端：层 3 + 份额关联一起落库；人工关联（source=manual）不被覆盖。"""
    _seed_index_catalog(db)
    db.add_all(
        [
            Fund(fund_code='880301', name='易方达沪深300指数A'),
            Fund(fund_code='880302', name='易方达沪深300指数C'),
        ]
    )
    db.add(
        ChannelLink(
            link_type='index_otc',
            from_symbol='000300',
            to_symbol='999999',
            match_type='manual',
            source='manual',
        )
    )
    db.commit()

    result = ChannelLinkSyncJob(_FakeAdapter(), db).run()
    assert result['status'] == 'success'

    otc = {(r.from_symbol, r.to_symbol) for r in db.query(ChannelLink).filter_by(link_type='index_otc', source='auto')}
    assert ('000300', '880301') in otc and ('000300', '880302') in otc
    share = {(r.from_symbol, r.to_symbol) for r in db.query(ChannelLink).filter_by(link_type='share_class')}
    assert share == {('880301', '880302')}
    assert db.query(ChannelLink).filter_by(source='manual').count() == 1


def test_job_preserves_alphanumeric_index_codes(db):
    """含字母的指数代码（H30182 / NDX）不得被 _validate_data 剥字母或丢弃（旧实现 101 条）。"""
    _seed_index_catalog(db)
    db.add_all(
        [
            Fund(fund_code='880410', name='易方达纳斯达克100指数A'),
            Fund(fund_code='880411', name='天弘中证计算机指数A'),
        ]
    )
    db.commit()

    ChannelLinkSyncJob(_FakeAdapter(), db).run()
    rows = {r.to_symbol: r.from_symbol for r in db.query(ChannelLink).filter_by(link_type='index_otc').all()}
    assert rows.get('880410') == 'NDX'
    assert rows.get('880411') == 'H30182'


def test_build_extra_links_merges_both_layers(db):
    _seed_index_catalog(db)
    db.add_all(
        [Fund(fund_code='880401', name='易方达中证500指数A'), Fund(fund_code='880402', name='易方达中证500指数C')]
    )
    db.commit()
    out = build_extra_links(db, _matcher())
    types = {r['link_type'] for r in out}
    assert types == {'index_otc', 'share_class'}
