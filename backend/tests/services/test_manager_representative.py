# -*- coding: utf-8 -*-
"""基金经理代表作口径（#1864）回归网。

钉住四条口径（owner 2026-12-21 拍板）与它们的失效形态：

1. **只取权益类** —— 债基/货基即使年化最高也不参与（否则「代表作是只债基」）；
2. **在任 + 满 1 年** —— 已卸任的段、不足 365 天的段都不参与；
3. **任期年化 = 区间净值年化** —— 取 ``daily_worth`` 区间两端算，点不足回 ``None``
   （不补 0、不拿累计回报顶替）；
4. **年化差 ≤ 3pp 时独管优先** —— 超过 3pp 仍按年化排（阈值是判据不是偏好）。

另外钉两个易静默失效的点：
- 无合格候选 → 固定契约空态（``fund_code=None``），**不返回 None** 让前端整块崩；
- 同一批输入两次调用结果一致（候选截断前有定序，不靠数据库返回顺序）。
"""

from contextlib import closing
from datetime import date, timedelta

from app.core.db_factory import market_session_factory
from app.domains.funds.models import (
    DailyWorth,
    Fund,
    FundCompany,
    FundVariety,
    Manager,
    ManagerTenure,
)
from app.services.manager.representative_fund import (
    CO_MANAGED_GAP,
    MIN_REPRESENTATIVE_DAYS,
    build_manager_representative,
    pick_manager_representative,
)

AS_OF = date(2026, 12, 21)


def _seed_variety(name: str) -> int:
    with closing(market_session_factory()()) as db:
        row = db.query(FundVariety).filter(FundVariety.name == name).first()
        if row is None:
            row = FundVariety(name=name)
            db.add(row)
            db.commit()
        return row.id


def _seed_fund(fund_code: str, variety_name: str) -> int:
    variety_id = _seed_variety(variety_name)
    with closing(market_session_factory()()) as db:
        fund = db.query(Fund).filter(Fund.fund_code == fund_code).first()
        if fund is None:
            fund = Fund(fund_code=fund_code, name=f'基金{fund_code}', fund_variety_id=variety_id)
            db.add(fund)
            db.commit()
        else:
            fund.fund_variety_id = variety_id
            db.commit()
        return fund.id


def _seed_manager(mgr_code: str, name: str) -> int:
    with closing(market_session_factory()()) as db:
        mgr = db.query(Manager).filter(Manager.mgr_code == mgr_code).first()
        if mgr is None:
            company = db.query(FundCompany).first()
            if company is None:
                company = FundCompany(code='Z9001', name='测试公司')
                db.add(company)
                db.commit()
            mgr = Manager(mgr_code=mgr_code, name=name, company_id=company.id)
            db.add(mgr)
            db.commit()
        return mgr.id


def _seed_tenure(mgr_id: int, fund_id: int, start: date, end: date | None = None) -> None:
    with closing(market_session_factory()()) as db:
        db.add(
            ManagerTenure(
                mgr_id=mgr_id,
                fund_id=fund_id,
                start_date=start,
                end_date=end,
                current=end is None,
                source='test',
            )
        )
        db.commit()


def _seed_nav(fund_code: str, points: list[tuple[date, float]]) -> None:
    with closing(market_session_factory()()) as db:
        for day, nav in points:
            db.add(DailyWorth(fund_code=fund_code, date=day, unit_nav=nav, acc_nav=nav))
        db.commit()


def _flat_growth(code: str, start: date, end: date, total_return: float) -> None:
    """在 ``[start, end]`` 首尾各放一个净值点，使区间收益 = ``total_return``。"""
    _seed_nav(code, [(start, 1.0), (end, 1.0 + total_return)])


# ── 口径 1：只取权益类 ───────────────────────────────────────────


def test_bond_fund_is_excluded_even_with_best_return():
    """债基年化更高也不当代表作 —— 口径 1。"""
    mgr = _seed_manager('rp000001', '口径一经理')
    start = AS_OF - timedelta(days=800)
    bond = _seed_fund('6C9101', '债券型')
    equity = _seed_fund('6C9102', '股票型')
    _seed_tenure(mgr, bond, start)
    _seed_tenure(mgr, equity, start)
    _flat_growth('6C9101', start, AS_OF, 0.50)
    _flat_growth('6C9102', start, AS_OF, 0.10)

    with closing(market_session_factory()()) as db:
        picked = pick_manager_representative(db, mgr, as_of=AS_OF)

    assert picked['fund_code'] == '6C9102'
    assert picked['fund_variety'] == '股票型'


# ── 口径 2/3：在任 + 满 1 年 + 区间净值年化 ──────────────────────


def test_short_tenure_is_ignored():
    """不足 365 天的段不参与（年化会被短期波动放大）。"""
    mgr = _seed_manager('rp000002', '短任期经理')
    short_start = AS_OF - timedelta(days=MIN_REPRESENTATIVE_DAYS - 1)
    short = _seed_fund('6C9201', '股票型')
    _seed_tenure(mgr, short, short_start)
    _flat_growth('6C9201', short_start, AS_OF, 0.80)

    with closing(market_session_factory()()) as db:
        assert pick_manager_representative(db, mgr, as_of=AS_OF) is None


def test_closed_tenure_is_ignored():
    """已卸任（end_date 非空）的段不参与。"""
    mgr = _seed_manager('rp000003', '卸任经理')
    start = AS_OF - timedelta(days=900)
    closed = _seed_fund('6C9301', '混合型')
    _seed_tenure(mgr, closed, start, end=AS_OF - timedelta(days=30))
    _flat_growth('6C9301', start, AS_OF, 0.60)

    with closing(market_session_factory()()) as db:
        assert pick_manager_representative(db, mgr, as_of=AS_OF) is None


def test_annualized_comes_from_nav_window_not_from_cumulative():
    """年化是**区间净值年化**：两年翻倍 ⇒ 年化 ≈ 41.4%，不是 100%。"""
    mgr = _seed_manager('rp000004', '年化经理')
    start = AS_OF - timedelta(days=730)
    fund = _seed_fund('6C9401', '指数型')
    _seed_tenure(mgr, fund, start)
    _flat_growth('6C9401', start, AS_OF, 1.00)

    with closing(market_session_factory()()) as db:
        picked = pick_manager_representative(db, mgr, as_of=AS_OF)

    assert picked['fund_code'] == '6C9401'
    assert 0.40 < picked['annualized_return'] < 0.43
    assert picked['tenure_days'] == 730


def test_missing_nav_is_not_faked_as_zero():
    """净值为空/不足 2 点 → 该候选不参与（不补 0 当业绩）。"""
    mgr = _seed_manager('rp000005', '无净值经理')
    start = AS_OF - timedelta(days=800)
    fund = _seed_fund('6C9501', '股票型')
    _seed_tenure(mgr, fund, start)
    _seed_nav('6C9501', [(start, 1.0)])

    with closing(market_session_factory()()) as db:
        assert pick_manager_representative(db, mgr, as_of=AS_OF) is None


# ── 口径 4：年化差 ≤ 3pp 时独管优先 ──────────────────────────────


def test_prefers_solo_when_gap_within_threshold():
    """共管年化略高、但独管落后 ≤3pp ⇒ 选独管。"""
    mgr = _seed_manager('rp000006', '共管优先经理')
    other = _seed_manager('rp000007', '共管同伴')
    start = AS_OF - timedelta(days=800)
    solo = _seed_fund('6C9601', '股票型')
    shared = _seed_fund('6C9602', '股票型')
    _seed_tenure(mgr, solo, start)
    _seed_tenure(mgr, shared, start)
    _seed_tenure(other, shared, start)  # 共管
    _flat_growth('6C9601', start, AS_OF, 0.20)
    _flat_growth('6C9602', start, AS_OF, 0.22)  # 高约 1pp，落在阈值内

    with closing(market_session_factory()()) as db:
        picked = pick_manager_representative(db, mgr, as_of=AS_OF)

    assert picked['fund_code'] == '6C9601'
    assert picked['is_co_managed'] is False


def test_co_managed_wins_when_gap_exceeds_threshold():
    """共管年化明显更高（差 > 3pp）⇒ 仍按年化排序，选共管那只。"""
    mgr = _seed_manager('rp000008', '共管高收益经理')
    other = _seed_manager('rp000009', '共管同伴二')
    start = AS_OF - timedelta(days=800)
    solo = _seed_fund('6C9701', '股票型')
    shared = _seed_fund('6C9702', '股票型')
    _seed_tenure(mgr, solo, start)
    _seed_tenure(mgr, shared, start)
    _seed_tenure(other, shared, start)
    _flat_growth('6C9701', start, AS_OF, 0.10)
    _flat_growth('6C9702', start, AS_OF, 0.80)

    with closing(market_session_factory()()) as db:
        picked = pick_manager_representative(db, mgr, as_of=AS_OF)

    assert picked['fund_code'] == '6C9702'
    assert picked['is_co_managed'] is True
    assert CO_MANAGED_GAP == 0.03


# ── 空态契约与可复现性 ──────────────────────────────────────────


def test_empty_contract_has_all_keys_and_null_fund_code():
    """无合格候选：出参 key 齐全、``fund_code`` 为 ``None``、``basis`` 仍下发。"""
    mgr = _seed_manager('rp000010', '空态经理')
    with closing(market_session_factory()()) as db:
        out = build_manager_representative(db, mgr, as_of=AS_OF)

    assert set(out) == {
        'fund_code',
        'fund_name',
        'fund_variety',
        'start_date',
        'tenure_days',
        'annualized_return',
        'is_co_managed',
        'basis',
    }
    assert out['fund_code'] is None
    assert out['basis']


def test_same_input_gives_same_answer_twice():
    """同值候选下两次调用必须一致（不依赖数据库返回顺序）。"""
    mgr = _seed_manager('rp000011', '可复现经理')
    start = AS_OF - timedelta(days=800)
    for code in ('6C9801', '6C9802'):
        fund = _seed_fund(code, '混合型')
        _seed_tenure(mgr, fund, start)
        _flat_growth(code, start, AS_OF, 0.30)

    with closing(market_session_factory()()) as db:
        first = pick_manager_representative(db, mgr, as_of=AS_OF)
        second = pick_manager_representative(db, mgr, as_of=AS_OF)

    assert first['fund_code'] == second['fund_code']


def test_profile_carries_representative_field():
    """``manager-profile`` 出参必须带 ``representative``，且契约与空态一致。"""
    mgr = _seed_manager('rp000012', '档案经理')
    start = AS_OF - timedelta(days=800)
    fund = _seed_fund('6C9901', '股票型')
    _seed_tenure(mgr, fund, start)
    _flat_growth('6C9901', start, AS_OF, 0.25)

    from app.services.manager.manager_profile import build_manager_profile

    with closing(market_session_factory()()) as db:
        profile = build_manager_profile(db, 'rp000012', as_of=AS_OF)

    assert 'representative' in profile
    assert profile['representative']['fund_code'] == '6C9901'
