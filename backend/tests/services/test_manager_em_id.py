# -*- coding: utf-8 -*-
"""天天基金官方经理 ID 回填与按 ID 确定性归并测试（#4197 方案 A）。

钉住四条口径：
1. 名录解析只认行前缀 ``[id, 姓名, 公司内码, 公司简称]``，按 ID 去重，不改写原值；
2. 回填**精确键匹配**（姓名 + 公司简称），同键多 ID / 本地多行 / 已有不同 ID /
   ID 被他行占用 / 匹配不上 —— 一律跳过并计数报告，**不模糊匹配、不覆盖**；
3. 回填默认 dry-run 不写库，重复执行幂等；
4. ``manager_identity.bootstrap`` 按 ``em_manager_id`` 自动归并（证据源
   ``ttfund_manager_id`` + 审计留痕），不同 ID 的同名行绝不合并，无 ID 落单保持 NULL，
   旧 pending 候选在成员变化后标 ``superseded``。
"""

from contextlib import closing

from app.core import db_factory
from app.domains.funds.models import (
    FundCompany,
    Manager,
    ManagerIdentityAudit,
    ManagerIdentityCandidate,
    ManagerPerson,
)
from app.services.adapters.manager_directory import parse_directory_page
from app.services.manager import manager_em_id as em_ids
from app.services.manager import manager_identity as identity

_JS = (
    'var returnjson= {data:['
    '["30777698","艾邦妮","80000222","华夏基金","000001,华夏成长","华夏成长混合",],'
    '["30189744","张坤","80000222","易方达基金","005827,易方达蓝筹精选",],'
    '["30048332","傅鹏博","80000123","睿远基金","007119,睿远成长价值",],'
    '["30048332","傅鹏博","80000123","睿远基金","007120,睿远均衡",],'
    '],record:4,pages:2,curpage:1}'
)


def test_parse_directory_page_dedups_and_reads_meta():
    parsed = parse_directory_page(_JS)
    assert parsed['record'] == 4
    assert parsed['pages'] == 2
    assert parsed['curpage'] == 1
    assert len(parsed['records']) == 3, '同 ID 重复行要去重'
    first = parsed['records'][0]
    assert first == {
        'em_manager_id': '30777698',
        'name': '艾邦妮',
        'em_company_id': '80000222',
        'company_name': '华夏基金',
    }


def _seed_local():
    """本地：张坤(易方达) / 傅鹏博(睿远 ×2 行同公司) / 李雷(易方达+博时同名) / 已有 ID 行。"""
    with closing(db_factory.market_session_factory()()) as db:
        c1 = FundCompany(code='10000001', name='易方达基金')
        c2 = FundCompany(code='10000002', name='睿远基金')
        c3 = FundCompany(code='10000003', name='博时基金')
        db.add_all([c1, c2, c3])
        db.flush()
        db.add_all(
            [
                Manager(mgr_code='MGR_ZHANG', name='张坤', company_id=c1.id),
                Manager(mgr_code='MGR_FU_1', name='傅鹏博', company_id=c2.id),
                Manager(mgr_code='MGR_FU_2', name='傅鹏博', company_id=c2.id),
                Manager(mgr_code='MGR_LI_1', name='李雷', company_id=c1.id),
                Manager(mgr_code='MGR_LI_2', name='李雷', company_id=c3.id),
                Manager(mgr_code='MGR_OLD', name='王五', company_id=c1.id, em_manager_id='30000001'),
                Manager(mgr_code='MGR_WANG6', name='王六', company_id=c1.id),
            ]
        )
        db.commit()


def _records():
    return [
        {'em_manager_id': '30189744', 'name': '张坤', 'em_company_id': '1', 'company_name': '易方达基金'},
        # 同键两个 ID（接口自身重复，实测「陈涵 / 工银瑞信基金」）→ 不选
        {'em_manager_id': '30048332', 'name': '傅鹏博', 'em_company_id': '2', 'company_name': '睿远基金'},
        {'em_manager_id': '30048333', 'name': '傅鹏博', 'em_company_id': '2', 'company_name': '睿远基金'},
        # 公司名对不上同名本地行 → 不模糊匹配
        {'em_manager_id': '31000001', 'name': '李雷', 'em_company_id': '9', 'company_name': '华夏基金'},
        # 名录有人本地无 → unmatched_api
        {'em_manager_id': '32000001', 'name': '赵六', 'em_company_id': '1', 'company_name': '易方达基金'},
        # 已有同 ID → already_set
        {'em_manager_id': '30000001', 'name': '王五', 'em_company_id': '1', 'company_name': '易方达基金'},
    ]


def test_build_match_plan_exact_keys_and_conflicts(app):
    _seed_local()
    with closing(db_factory.market_session_factory()()) as db:
        plan = em_ids.build_match_plan(db, _records())
    assign = {a['mgr_code']: a['em_manager_id'] for a in plan['assign']}
    assert assign == {'MGR_ZHANG': '30189744'}
    assert plan['already_set'] == 1
    assert len(plan['ambiguous_api']) == 1
    assert plan['ambiguous_api'][0]['name'] == '傅鹏博'
    # 公司名不同键 → unmatched_api（不模糊匹配同名）
    unmatched_names = sorted(u['name'] for u in plan['unmatched_api'])
    assert unmatched_names == ['李雷', '赵六']
    # 本地李雷(易方达)/(博时) 与 王六(易方达) 名录没有 → unmatched_local_count
    assert plan['unmatched_local_count'] == 3


def test_build_match_plan_skips_existing_conflict_and_reused_id(app):
    _seed_local()
    with closing(db_factory.market_session_factory()()) as db:
        # 给张坤一个不同的旧 ID，且李雷两行同公司同名 → ambiguous_local
        zhang = db.query(Manager).filter(Manager.mgr_code == 'MGR_ZHANG').one()
        zhang.em_manager_id = '39999999'
        li2 = db.query(Manager).filter(Manager.mgr_code == 'MGR_LI_2').one()
        li2.company_id = zhang.company_id
        # 复用他人 ID：把已有 ID 行「王五」的 ID 塞给另一个键
        db.commit()
        records = [
            {'em_manager_id': '30189744', 'name': '张坤', 'company_name': '易方达基金'},
            {'em_manager_id': '30000001', 'name': '李雷', 'company_name': '易方达基金'},
            {'em_manager_id': '30000001', 'name': '王六', 'company_name': '易方达基金'},
        ]
        plan = em_ids.build_match_plan(db, records)
    assert plan['assign'] == []
    assert len(plan['conflict_existing']) == 1
    assert plan['conflict_existing'][0]['mgr_code'] == 'MGR_ZHANG'
    assert len(plan['ambiguous_local']) == 1
    assert plan['ambiguous_local'][0]['name'] == '李雷'
    # 王六匹配到 30000001，但该 ID 已被 MGR_OLD 占用 → 冲突不写
    assert len(plan['id_reuse_conflict']) == 1
    assert plan['id_reuse_conflict'][0]['mgr_code'] == 'MGR_WANG6'
    assert plan['id_reuse_conflict'][0]['owned_by'] == ['MGR_OLD']


def test_backfill_dry_run_then_apply_idempotent(app):
    _seed_local()
    with closing(db_factory.market_session_factory()()) as db:
        dry = em_ids.backfill_em_manager_ids(db, records=_records(), dry_run=True)
        db.rollback()
    assert dry['assignable'] == 1 and dry['updated'] == 0
    with closing(db_factory.market_session_factory()()) as db:
        assert db.query(Manager).filter(Manager.mgr_code == 'MGR_ZHANG').one().em_manager_id is None

    with closing(db_factory.market_session_factory()()) as db:
        out = em_ids.backfill_em_manager_ids(db, records=_records(), dry_run=False)
        db.commit()
    assert out['updated'] == 1 and out['assignable'] == 1
    with closing(db_factory.market_session_factory()()) as db:
        assert db.query(Manager).filter(Manager.mgr_code == 'MGR_ZHANG').one().em_manager_id == '30189744'

    # 重复执行幂等：已是目标 ID → already_set，不再 assign
    with closing(db_factory.market_session_factory()()) as db:
        again = em_ids.backfill_em_manager_ids(db, records=_records(), dry_run=False)
        db.commit()
    assert again['assignable'] == 0 and again['updated'] == 0
    assert again['already_set'] == 2


def test_backfill_uses_injected_fetch_and_reports_counts(app):
    _seed_local()
    with closing(db_factory.market_session_factory()()) as db:
        out = em_ids.backfill_em_manager_ids(db, fetch=lambda: _records(), dry_run=False)
        db.commit()
    assert out['record_total'] == 6
    assert out['updated'] == 1
    assert out['ambiguous_api_count'] == 1
    assert out['unmatched_api_count'] == 2
    assert sorted(s['name'] for s in out['unmatched_api_samples']) == ['李雷', '赵六']


def test_bootstrap_groups_by_em_id_and_avoids_false_merge(app):
    """同 ID 跨公司 → 同一 person；不同 ID 同名 → 各自 person，不出候选。"""
    with closing(db_factory.market_session_factory()()) as db:
        c1 = FundCompany(code='10000001', name='易方达基金')
        c2 = FundCompany(code='10000002', name='睿远基金')
        db.add_all([c1, c2])
        db.flush()
        db.add_all(
            [
                # 同 ID 跨公司（同一人跳槽，如傅鹏博）
                Manager(mgr_code='MGR_FU_A', name='傅鹏博', company_id=c1.id, em_manager_id='30048332'),
                Manager(mgr_code='MGR_FU_B', name='傅鹏博', company_id=c2.id, em_manager_id='30048332'),
                # 同名不同 ID / 不同人（实测「吴昊」6 个 ID）
                Manager(mgr_code='MGR_WU_1', name='吴昊', company_id=c1.id, em_manager_id='30000011'),
                Manager(mgr_code='MGR_WU_2', name='吴昊', company_id=c2.id, em_manager_id='30000012'),
            ]
        )
        db.commit()

    with closing(db_factory.market_session_factory()()) as db:
        dry = identity.bootstrap(db, dry_run=True)
        db.rollback()
    assert dry['em_groups'] == 3 and dry['em_linked'] == 0

    with closing(db_factory.market_session_factory()()) as db:
        stats = identity.bootstrap(db, actor='test')
        db.commit()
    assert stats['em_groups'] == 3
    assert stats['em_groups_bound'] == 3
    assert stats['em_linked'] == 4
    assert stats['em_persons_created'] == 3
    assert stats['ambiguous_groups'] == 0 and stats['candidates_created'] == 0

    with closing(db_factory.market_session_factory()()) as db:
        managers = {m.mgr_code: m for m in db.query(Manager).all()}
        assert managers['MGR_FU_A'].person_id == managers['MGR_FU_B'].person_id
        assert managers['MGR_WU_1'].person_id != managers['MGR_WU_2'].person_id
        persons = db.query(ManagerPerson).all()
        assert len(persons) == 3
        fu_person = db.query(ManagerPerson).filter(ManagerPerson.id == managers['MGR_FU_A'].person_id).one()
        assert fu_person.evidence['source'] == 'ttfund_manager_id'
        assert fu_person.evidence['em_manager_id'] == '30048332'
        audits = db.query(ManagerIdentityAudit).all()
        assert [a.action for a in audits] == ['bootstrap']
        assert audits[0].payload['source'] == 'ttfund_manager_id'

    # 幂等复跑：不再建人、不再绑行、不重复写审计
    with closing(db_factory.market_session_factory()()) as db:
        again = identity.bootstrap(db, actor='test')
        db.commit()
    assert again['em_linked'] == 0 and again['em_persons_created'] == 0
    assert again['em_groups_bound'] == 0
    with closing(db_factory.market_session_factory()()) as db:
        assert db.query(ManagerIdentityAudit).count() == 1


def test_bootstrap_keeps_no_id_same_name_null_and_supersedes_stale_candidate(app):
    """同名组里：一行有 ID、一行无 ID → 有 ID 的落位，无 ID 的保持 NULL 且不猜。"""
    with closing(db_factory.market_session_factory()()) as db:
        c1 = FundCompany(code='10000001', name='易方达基金')
        c2 = FundCompany(code='10000002', name='博时基金')
        db.add_all([c1, c2])
        db.flush()
        db.add_all(
            [
                Manager(mgr_code='MGR_LI_1', name='李雷', company_id=c1.id),
                Manager(mgr_code='MGR_LI_2', name='李雷', company_id=c2.id),
            ]
        )
        db.commit()

    # 先跑一轮无 ID 的 bootstrap → 两行落 pending 候选
    with closing(db_factory.market_session_factory()()) as db:
        first = identity.bootstrap(db)
        db.commit()
    assert first['candidates_created'] == 1
    with closing(db_factory.market_session_factory()()) as db:
        cand_id = db.query(ManagerIdentityCandidate).one().id

    # 回填给其中一行 ID 后再 bootstrap：该行落位，另一行保持 NULL，旧候选作废
    with closing(db_factory.market_session_factory()()) as db:
        db.query(Manager).filter(Manager.mgr_code == 'MGR_LI_1').one().em_manager_id = '30555001'
        db.commit()
    with closing(db_factory.market_session_factory()()) as db:
        second = identity.bootstrap(db)
        db.commit()
    assert second['em_linked'] == 1
    assert second['unresolved_single_no_id'] == 1
    assert second['candidates_created'] == 0
    assert second['candidates_superseded'] == 1

    with closing(db_factory.market_session_factory()()) as db:
        managers = {m.mgr_code: m for m in db.query(Manager).all()}
        assert managers['MGR_LI_1'].person_id is not None
        assert managers['MGR_LI_2'].person_id is None, '无 ID 行不得猜成任何一人'
        cand = db.query(ManagerIdentityCandidate).filter(ManagerIdentityCandidate.id == cand_id).one()
        assert cand.status == 'superseded'
        assert db.query(ManagerPerson).count() == 1
