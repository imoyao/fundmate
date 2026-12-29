# -*- coding: utf-8 -*-
"""``manager_fund_history`` 写入器 + 公司归属解析 + 任职段派生（#4197）。

用 ``app`` 夹具（激活 conftest 对 ``market_session_factory`` 的 monkeypatch），
所有读写都走 ``market_session_factory()``：新表都是 market 域。

钉住四条：
1. 幂等键 ``(manager_name, source_company_name, fund_code, start_date)`` 重复跑不变；
2. 经理归属按「页面管理人 → 公司 id」解析；公司归属解析不到 → **留 NULL 不猜**；
3. 同名歧义且解析不到公司 → 跳过，**绝不擅自合并**；
4. 派生公司任职段：跨公司两段、本公司在任、他司已卸任；未知公司不成段。
"""

from contextlib import closing
from datetime import date

from app.core import db_factory
from app.domains.funds.models import (
    Fund,
    FundCompany,
    Manager,
    ManagerFundHistory,
    ManagerStint,
)
from app.services.manager.manager_company_resolver import CompanyResolver
from app.services.sync.jobs.manager_history_writer import save_manager_history


def _seed():
    """建两家公司 + 一只本地基金 + 两个同名经理（分属不同公司），返回 id dict。"""
    with closing(db_factory.market_session_factory()()) as db:
        c1 = FundCompany(code='10000001', name='易方达基金', full_name='易方达基金管理有限公司')
        c2 = FundCompany(code='10000002', name='博时基金', full_name='博时基金管理有限公司')
        db.add_all([c1, c2])
        db.flush()
        fund = Fund(fund_code='005827', name='易方达蓝筹精选混合', company_id=c1.id)
        db.add(fund)
        mgr = Manager(mgr_code='MGR_001', name='张坤', company_id=c1.id)
        dup1 = Manager(mgr_code='MGR_101', name='同名经理', company_id=c1.id)
        dup2 = Manager(mgr_code='MGR_102', name='同名经理', company_id=c2.id)
        db.add_all([mgr, dup1, dup2])
        db.commit()
        return {'c1': c1.id, 'c2': c2.id, 'mgr': mgr.id, 'dup1': dup1.id, 'dup2': dup2.id}


def _seg(name, code, fname, ftype, start, end=None):
    return {
        'manager_name': name,
        'fund_code': code,
        'fund_name': fname,
        'fund_type': ftype,
        'start_date': start,
        'end_date': end,
        'is_current': end is None,
        'days_text': '1天',
        'return_text': '--',
        'peer_avg_text': '1%',
        'peer_rank_text': '1|10',
    }


def _page(company, rows, fund_code='005827'):
    return {'fund_code': fund_code, 'company_name': company, 'table_b': rows}


def _pages():
    return [
        _page(
            '易方达基金',
            [
                # 本公司、在任：落 c1（funds.company_id）
                _seg('张坤', '005827', '易方达蓝筹精选混合', '混合型-偏股', date(2018, 9, 5)),
                # 跨公司、已卸任：名称前缀命中「博时」→ c2（name_match）
                _seg('张坤', '000085', '博时主题行业混合', '混合型-偏股', date(2014, 1, 1), date(2015, 6, 1)),
                # 解析不到公司 → fund_company 留 NULL
                _seg('张坤', '999999', '未知产品', '混合型-偏股', date(2016, 1, 4), date(2016, 12, 30)),
                # 同名经理：页面公司易方达 → 命中 dup1（按公司 id，不歧义）
                _seg('同名经理', '005827', '易方达蓝筹精选混合', '混合型-偏股', date(2020, 1, 2)),
            ],
        ),
        _page(
            '查无此公司',
            [
                # 同名经理且页面公司解析不到 → 两个候选，跳过不猜
                _seg('同名经理', '005827', '易方达蓝筹精选混合', '混合型-偏股', date(2021, 1, 4)),
            ],
            fund_code='005828',
        ),
    ]


def test_save_is_idempotent_and_resolves_company(app):
    ids = _seed()
    with closing(db_factory.market_session_factory()()) as db:
        first = save_manager_history(db, _pages())
        db.commit()
    assert first['pages'] == 2
    assert first['inserted'] == 4
    assert first['skipped_unresolved_manager'] == 1
    # 张坤：易方达（在任）+ 博时（已卸任）；同名经理 dup1：易方达（在任）= 3 段；未知公司不成段
    assert first['stints_inserted'] == 3

    with closing(db_factory.market_session_factory()()) as db:
        rows = {(r.manager_name, r.fund_code): r for r in db.query(ManagerFundHistory).all()}
        zhang = {r.fund_code: r for (name, _code), r in rows.items() if name == '张坤'}
        assert zhang['005827'].fund_company_id == ids['c1']
        assert zhang['005827'].company_source == 'funds_company_id'
        assert zhang['000085'].fund_company_id == ids['c2']
        assert zhang['000085'].company_source == 'name_match'
        assert zhang['999999'].fund_company_id is None
        assert zhang['999999'].company_source == 'unknown'
        assert zhang['005827'].mgr_id == ids['mgr']
        # 同名经理只写了按公司命中的那一行（dup1）
        dup_rows = [r for r in rows.values() if r.manager_name == '同名经理']
        assert len(dup_rows) == 1 and dup_rows[0].mgr_id == ids['dup1']

        stints = (
            db.query(ManagerStint).filter(ManagerStint.mgr_id == ids['mgr']).order_by(ManagerStint.start_date).all()
        )
        assert len(stints) == 2
        by_company = {s.company_id: s for s in stints}
        c1_stint = by_company[ids['c1']]
        assert c1_stint.start_date == date(2018, 9, 5)
        assert c1_stint.end_date is None and c1_stint.is_current is True
        c2_stint = by_company[ids['c2']]
        assert c2_stint.start_date == date(2014, 1, 1)
        assert c2_stint.end_date == date(2015, 6, 1) and c2_stint.is_current is False
        assert all(s.mgr_id == ids['mgr'] for s in stints)
        assert all(s.source == 'derived_fund_history' for s in stints)
        # 同名经理 dup1 只保留按公司命中的那段
        dup_stints = db.query(ManagerStint).filter(ManagerStint.mgr_id == ids['dup1']).all()
        assert len(dup_stints) == 1 and dup_stints[0].company_id == ids['c1']
        assert db.query(ManagerStint).filter(ManagerStint.mgr_id == ids['dup2']).count() == 0

    # 第二轮：同输入同值不写（幂等）
    with closing(db_factory.market_session_factory()()) as db:
        second = save_manager_history(db, _pages())
        db.commit()
    assert second['inserted'] == 0
    assert second['updated'] == 0
    assert second['unchanged'] == 4
    assert second['stints_inserted'] == 0


def test_writer_never_guesses_manager_when_company_unresolved(app):
    """同名经理 + 页面公司解析不到：**绝不**写 ``mgr_id``（既不挑第一个也不合并）。"""
    _seed()
    with closing(db_factory.market_session_factory()()) as db:
        stats = save_manager_history(db, _pages()[1:])
        db.commit()
        assert stats['rows'] == 1
        assert stats['skipped_unresolved_manager'] == 1
        assert db.query(ManagerFundHistory).count() == 0


def test_end_date_can_be_updated(app):
    """在任 → 带卸任日复抓：``end_date`` 必须能改（只插不改会让卸任永不生效）。"""
    ids = _seed()
    with closing(db_factory.market_session_factory()()) as db:
        save_manager_history(
            db,
            [_page('易方达基金', [_seg('张坤', '005827', '易方达蓝筹精选混合', '混合型-偏股', date(2018, 9, 5))])],
        )
        db.commit()
    with closing(db_factory.market_session_factory()()) as db:
        stats = save_manager_history(
            db,
            [
                _page(
                    '易方达基金',
                    [_seg('张坤', '005827', '易方达蓝筹精选混合', '混合型-偏股', date(2018, 9, 5), date(2026, 5, 22))],
                )
            ],
        )
        db.commit()
        assert stats['updated'] == 1
        row = db.query(ManagerFundHistory).one()
        assert row.end_date == date(2026, 5, 22)
        stint = db.query(ManagerStint).filter(ManagerStint.mgr_id == ids['mgr']).one()
        # 本公司段仍算在任（managers 表只存现任）——但结束日已落在段上
        assert stint.is_current is True
        assert stint.end_date is None


def test_resolver_priority_and_company_name_lookup(app):
    ids = _seed()
    with closing(db_factory.market_session_factory()()) as db:
        resolver = CompanyResolver(db)
        # 本地 funds.company_id 优先
        ref = resolver.resolve('005827', '博时主题行业混合')
        assert ref.company_id == ids['c1'] and ref.source == 'funds_company_id'
        # 名称前缀匹配（最长前缀；无本地基金行也可解析）
        ref2 = resolver.resolve('000085', '博时主题行业混合')
        assert ref2.company_id == ids['c2'] and ref2.source == 'name_match'
        # 解析不到 → unknown，不猜
        ref3 = resolver.resolve('999999', '未知产品')
        assert ref3.company_id is None and ref3.company_name is None and ref3.source == 'unknown'
        # 简称 / 全称都能反查 id
        assert resolver.by_name('易方达基金') == ids['c1']
        assert resolver.by_name('易方达基金管理有限公司') == ids['c1']
        assert resolver.by_name('') is None
