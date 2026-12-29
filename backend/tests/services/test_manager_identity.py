# -*- coding: utf-8 -*-
"""同名经理身份候选与人工确认测试（#4197）。

硬口径：**同名不自动合并**。本文件逐条钉住：
- 唯一姓名自动确认（自身一人）；同名多行只落 pending 候选、``person_id`` 保持 NULL；
- confirm 才绑定并同步任职段，写审计；reject 解绑；conflict 只留痕不改状态；
- 重复 bootstrap / confirm 幂等。
"""

from contextlib import closing
from datetime import date

from app.core import db_factory
from app.domains.funds.models import (
    FundCompany,
    Manager,
    ManagerIdentityAudit,
    ManagerIdentityCandidate,
    ManagerPerson,
    ManagerStint,
)
from app.services.manager import manager_identity as identity


def _seed():
    """唯一姓名「张坤」1 行；同名「李雷」2 行（分属两家公司，任段重叠）。"""
    with closing(db_factory.market_session_factory()()) as db:
        c1 = FundCompany(code='10000001', name='易方达基金')
        c2 = FundCompany(code='10000002', name='博时基金')
        db.add_all([c1, c2])
        db.flush()
        m1 = Manager(mgr_code='MGR_ZHANG', name='张坤', company_id=c1.id)
        m2 = Manager(mgr_code='MGR_LI_1', name='李雷', company_id=c1.id)
        m3 = Manager(mgr_code='MGR_LI_2', name='李雷', company_id=c2.id)
        db.add_all([m1, m2, m3])
        db.flush()
        db.add_all(
            [
                ManagerStint(
                    stint_key='zhang|a|2018-01-01',
                    mgr_id=m1.id,
                    company_id=c1.id,
                    company_name='易方达基金',
                    start_date=date(2018, 1, 1),
                    is_current=True,
                ),
                ManagerStint(
                    stint_key='li1|a|2020-01-01',
                    mgr_id=m2.id,
                    company_id=c1.id,
                    company_name='易方达基金',
                    start_date=date(2020, 1, 1),
                    end_date=date(2023, 1, 1),
                ),
                ManagerStint(
                    stint_key='li2|b|2020-06-01',
                    mgr_id=m3.id,
                    company_id=c2.id,
                    company_name='博时基金',
                    start_date=date(2020, 6, 1),
                    end_date=date(2024, 1, 1),
                ),
            ]
        )
        db.commit()
        return {'zhang': m1.id, 'li1': m2.id, 'li2': m3.id}


def _read():
    with closing(db_factory.market_session_factory()()) as db:
        return {
            'managers': {m.mgr_code: m for m in db.query(Manager).all()},
            'persons': db.query(ManagerPerson).all(),
            'candidates': db.query(ManagerIdentityCandidate).all(),
            'audits': db.query(ManagerIdentityAudit).all(),
            'stints': {s.stint_key: s for s in db.query(ManagerStint).all()},
        }


def test_bootstrap_links_unique_name_and_keeps_ambiguous_pending(app):
    _seed()
    with closing(db_factory.market_session_factory()()) as db:
        stats = identity.bootstrap(db, actor='test')
        db.commit()
    assert stats['unique_linked'] == 1
    assert stats['persons_created'] == 1
    assert stats['ambiguous_groups'] == 1
    assert stats['candidates_created'] == 1

    got = _read()
    assert got['managers']['MGR_ZHANG'].person_id is not None
    # 同名两人保持 NULL：绝不自动合并
    assert got['managers']['MGR_LI_1'].person_id is None
    assert got['managers']['MGR_LI_2'].person_id is None
    assert len(got['persons']) == 1
    zhang_person = got['persons'][0]
    assert zhang_person.canonical_name == '张坤' and zhang_person.status == 'confirmed'
    # 任职段同步到了自然人
    assert got['stints']['zhang|a|2018-01-01'].person_id == zhang_person.id

    cand = got['candidates'][0]
    assert cand.name == '李雷' and cand.status == 'pending'
    assert sorted(cand.mgr_codes) == ['MGR_LI_1', 'MGR_LI_2']
    assert cand.evidence['overlapping'] is True
    assert cand.evidence['conflict_signal'] is True
    # 唯一性/候选创建留审计
    assert [a.action for a in got['audits']] == ['bootstrap']


def test_bootstrap_dry_run_and_idempotent(app):
    _seed()
    with closing(db_factory.market_session_factory()()) as db:
        dry = identity.bootstrap(db, dry_run=True)
        db.rollback()
    assert dry['unique_linked'] == 0 and dry['candidates_created'] == 0
    got = _read()
    assert got['persons'] == [] and got['candidates'] == []

    with closing(db_factory.market_session_factory()()) as db:
        identity.bootstrap(db)
        db.commit()
    with closing(db_factory.market_session_factory()()) as db:
        second = identity.bootstrap(db)
        db.commit()
    assert second['unique_linked'] == 0
    assert second['candidates_created'] == 0
    assert second['candidates_unchanged'] == 1
    got = _read()
    assert len(got['persons']) == 1 and len(got['candidates']) == 1
    assert [a.action for a in got['audits']] == ['bootstrap'], '幂等复跑不重复写审计'


def test_confirm_binds_person_and_syncs_stints(app):
    _seed()
    with closing(db_factory.market_session_factory()()) as db:
        identity.bootstrap(db)
        db.commit()
    with closing(db_factory.market_session_factory()()) as db:
        cand = db.query(ManagerIdentityCandidate).one()
        cand_id = cand.id

    with closing(db_factory.market_session_factory()()) as db:
        result = identity.confirm(db, candidate_id=cand_id, actor='imoyao', note='同名同履历')
        db.commit()
    assert result['status'] == 'confirmed'
    assert result['linked_managers'] == 2
    assert result['linked_stints'] == 2
    assert result['person_id'] is not None

    got = _read()
    assert got['managers']['MGR_LI_1'].person_id == result['person_id']
    assert got['managers']['MGR_LI_2'].person_id == result['person_id']
    assert got['stints']['li1|a|2020-01-01'].person_id == result['person_id']
    assert got['stints']['li2|b|2020-06-01'].person_id == result['person_id']
    assert got['candidates'][0].status == 'confirmed'
    assert got['candidates'][0].decided_by == 'imoyao'
    assert got['candidates'][0].decided_at is not None
    actions = [a.action for a in got['audits']]
    assert 'confirm' in actions

    # 重复 confirm → 幂等（无新审计、无变化）
    with closing(db_factory.market_session_factory()()) as db:
        again = identity.confirm(db, candidate_id=cand_id, actor='imoyao')
        db.commit()
    assert again['changed'] is False
    with closing(db_factory.market_session_factory()()) as db:
        assert db.query(ManagerIdentityAudit).filter(ManagerIdentityAudit.action == 'confirm').count() == 1


def test_reject_unlinks_and_records_audit(app):
    _seed()
    with closing(db_factory.market_session_factory()()) as db:
        identity.bootstrap(db)
        db.commit()
        cand_id = db.query(ManagerIdentityCandidate).one().id
        identity.confirm(db, candidate_id=cand_id, actor='imoyao')
        db.commit()

    with closing(db_factory.market_session_factory()()) as db:
        result = identity.reject(db, candidate_id=cand_id, actor='imoyao', note='其实不是同一人')
        db.commit()
    assert result['status'] == 'rejected'
    assert result['unlinked_managers'] == 2

    got = _read()
    assert got['managers']['MGR_LI_1'].person_id is None
    assert got['managers']['MGR_LI_2'].person_id is None
    assert got['stints']['li1|a|2020-01-01'].person_id is None
    assert got['candidates'][0].status == 'rejected'
    assert [a.action for a in got['audits']].count('reject') == 1

    # 已否决的组不可直接 confirm
    with closing(db_factory.market_session_factory()()) as db:
        try:
            identity.confirm(db, candidate_id=cand_id, actor='imoyao')
            raise AssertionError('已否决的候选组不应允许直接确认')
        except ValueError:
            pass


def test_conflict_only_appends_audit(app):
    _seed()
    with closing(db_factory.market_session_factory()()) as db:
        identity.bootstrap(db)
        db.commit()
        cand_id = db.query(ManagerIdentityCandidate).one().id

    with closing(db_factory.market_session_factory()()) as db:
        out = identity.record_conflict(db, candidate_id=cand_id, actor='imoyao', note='履历相左，待核实')
        db.commit()
    assert out['recorded'] is True and out['status'] == 'pending'
    got = _read()
    assert got['candidates'][0].status == 'pending'
    conflicts = [a for a in got['audits'] if a.action == 'conflict']
    assert len(conflicts) == 1 and conflicts[0].note == '履历相左，待核实'


def test_list_candidates_orders_by_score_and_status(app):
    _seed()
    with closing(db_factory.market_session_factory()()) as db:
        identity.bootstrap(db)
        db.commit()
        rows = identity.list_candidates(db, status='pending')
    assert len(rows) == 1
    assert rows[0]['name'] == '李雷' and rows[0]['score'] is not None
    assert identity.list_candidates  # sanity
    with closing(db_factory.market_session_factory()()) as db:
        assert identity.list_candidates(db, status='confirmed') == []
