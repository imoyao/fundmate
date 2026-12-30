# -*- coding: utf-8 -*-
"""经理深度分析聚合（S3）判据。

覆盖四件事：

1. **指纹缓存**：同输入二次调用零重算（`cached=True`）；雷达数据源前进一步即 miss；
   `refresh=True` 绕过读缓存但仍写缓存。
2. **逐块降级**：缺指数腿 ⇒ 回归/象限各自 `available=False` + reason，**不整块 500**；
   净值不足 ⇒ 只出能出的块。缺块比错块便宜。
3. **口径**：回归结果直接从 `manager_attribution` 透传（不在服务层重算一遍）；
   相关矩阵带 `days` / `sample_short`；回撤带 `occurrences`（n=1 的外推是叙事不是统计）。
4. **不存在**：未知 mgr_code 返回 `None`（视图转 404），不抛异常。
"""

from datetime import date, timedelta

import pytest

from app.domains.funds.models import (
    DailyWorth,
    Fund,
    FundCompany,
    FundHolding,
    FundManager,
    Manager,
    ManagerAnalysisCache,
)
from app.domains.indices.models import IndexConstituent, IndexDaily
from app.domains.securities.models import Security
from app.domains.users.models import ManagerCapTierOverride
from app.services.manager import manager_deep_analysis as svc

MGR = 'a1b2c3d4e5f6'
FUND_A = '100001'
FUND_B = '100002'

#: 序列**锚定到今天**而不是某个固定过去日期：相关矩阵窗口是「近 365 天」，
#: 固定在过去会让相关性块恒为「可算净值的基金不足 2 只」，而那与实现无关
_TODAY = date.today()
_START = _TODAY - timedelta(days=419)


def _seed_manager(db):
    comp = FundCompany(code='T9001', name='测试基金')
    db.add(comp)
    db.flush()
    mgr = Manager(mgr_code=MGR, name='测试经理', company_id=comp.id)
    db.add(mgr)
    db.flush()
    # 两只不同基金：名称不带 A/C 份额后缀（份额去重另见 test_manager_correlation.py）
    for code, name in ((FUND_A, '测试成长混合'), (FUND_B, '测试价值混合')):
        fund = Fund(fund_code=code, name=name)
        db.add(fund)
        db.flush()
        db.add(FundManager(fund_id=fund.id, mgr_id=mgr.id))
    db.commit()
    return mgr


def _seed_navs(db, fund_code, days, daily=0.001, div_day=None):
    """造净值。`div_day` 那天让单位净值掉、累计净值不变——用来验证「用 acc_nav」。"""
    nav, acc = 1.0, 1.0
    for i in range(days):
        d = _TODAY - timedelta(days=days - 1 - i)
        nav = nav * (1 + daily)
        if div_day == i:
            nav -= 0.05  # 分红除权
        acc += 0.0 if div_day == i else nav * 0  # acc 只随收益增长
        acc = acc * (1 + daily)
        if div_day == i:
            acc -= 0.05 * 0  # 累计净值不因分红下降
        db.add(DailyWorth(fund_code=fund_code, date=d, unit_nav=round(nav, 6), acc_nav=round(acc, 6)))
    db.commit()


def _seed_index(db, code, days, daily):
    value = 1000.0
    for i in range(days):
        value = value * (1 + daily)
        db.add(
            IndexDaily(
                index_code=code,
                trade_date=_TODAY - timedelta(days=days - 1 - i),
                close=round(value, 4),
                source='wind',
                price_mode='raw',
            )
        )
    db.commit()


def _seed_all_factors(db, days=420):
    _seed_index(db, svc.BENCH_MARKET, days, 0.0004)
    _seed_index(db, svc.LEG_SMALL, days, 0.0006)
    _seed_index(db, svc.LEG_GROWTH, days, 0.0005)
    _seed_index(db, svc.LEG_VALUE, days, 0.0003)


class TestFingerprintCache:
    def test_second_call_hits_cache(self, db):
        _seed_manager(db)
        _seed_navs(db, FUND_A, 420)
        _seed_all_factors(db)

        first = svc.build_manager_deep_analysis(db, MGR)
        assert first['cached'] is False
        assert db.query(ManagerAnalysisCache).count() == 1

        second = svc.build_manager_deep_analysis(db, MGR)
        assert second['cached'] is True
        assert db.query(ManagerAnalysisCache).count() == 1
        # 缓存命中必须给出原始计算时刻，否则界面无法回答「这是什么时候算的」
        assert second['computed_at']

    def test_new_data_point_invalidates(self, db):
        """任一数据源前进一步 ⇒ 指纹变 ⇒ 必须重算。

        这是本表与 `manager_score`（不过期）最关键的区别：本表存的是算出来的值，
        口径/输入一改，旧值不是「旧」而是**错**。
        """
        _seed_manager(db)
        _seed_navs(db, FUND_A, 420)
        _seed_all_factors(db)
        svc.build_manager_deep_analysis(db, MGR)

        # 基金净值多一天 → 指纹里该标的最新日期变化
        last = db.query(DailyWorth.date).order_by(DailyWorth.date.desc()).first()[0]
        db.add(DailyWorth(fund_code=FUND_A, date=last + timedelta(days=1), unit_nav=1.5, acc_nav=1.5))
        db.commit()

        again = svc.build_manager_deep_analysis(db, MGR)
        assert again['cached'] is False
        assert db.query(ManagerAnalysisCache).count() == 2

    def test_refresh_bypasses_read_but_still_writes(self, db):
        _seed_manager(db)
        _seed_navs(db, FUND_A, 420)
        _seed_all_factors(db)
        svc.build_manager_deep_analysis(db, MGR)
        forced = svc.build_manager_deep_analysis(db, MGR, refresh=True)
        assert forced['cached'] is False
        # 同指纹重写不应产生第二行（唯一键幂等）
        assert db.query(ManagerAnalysisCache).count() == 1

    def test_algo_version_in_fingerprint(self, db):
        """算法版本必须进指纹：改口径不 bump 就是让旧值冒充新值。"""
        inputs_a = svc.AnalysisInputs(MGR, FUND_A, _START, date(2026, 1, 1), {})
        fp1 = svc.build_fingerprint(inputs_a)
        base = svc.ALGO_VERSION
        try:
            svc.ALGO_VERSION = 'v999'  # type: ignore[misc]
            fp2 = svc.build_fingerprint(svc.AnalysisInputs(MGR, FUND_A, _START, date(2026, 1, 1), {}))
        finally:
            svc.ALGO_VERSION = base  # type: ignore[misc]
        assert fp1 != fp2


class TestBlocks:
    def _build(self, db, days=420):
        _seed_manager(db)
        _seed_navs(db, FUND_A, days)
        _seed_navs(db, FUND_B, days)
        _seed_all_factors(db)
        return svc.build_manager_deep_analysis(db, MGR)

    def test_attribution_and_quadrants_available(self, db):
        payload = self._build(db)
        attribution = payload['attribution']
        assert attribution['available'] is True
        assert attribution['n'] > 0
        assert set(attribution['betas']) == {'market', 'size', 'style'}
        assert payload['quadrants']['available'] is True
        assert len(payload['quadrants']['cells']) == 4

    def test_correlation_only_between_available_funds(self, db):
        payload = self._build(db)
        corr = payload['correlation']
        assert corr['available'] is True
        assert set(corr['codes']) == {FUND_A, FUND_B}
        pair = corr['pairs'][0]
        assert pair['days'] > 0
        # 样本不足必须标注但**数值照给**（阈值管能不能下结论，不管能不能算）
        assert 'sample_short' in pair

    def test_drawdown_reports_occurrences(self, db):
        payload = self._build(db)
        drawdown = payload['drawdown']
        assert drawdown['available'] is True
        assert 'occurrences' in drawdown['anchor']

    def test_missing_factor_leg_degrades_not_crashes(self, db):
        """缺一条指数腿 ⇒ 回归/象限各自降级，其他块照常。

        回归系数少一条腿就没有解释力，宁可不出也不能拿两条腿硬拟合。
        """
        _seed_manager(db)
        _seed_navs(db, FUND_A, 420)
        _seed_index(db, svc.BENCH_MARKET, 420, 0.0004)  # 只给市场腿

        payload = svc.build_manager_deep_analysis(db, MGR)
        assert payload['attribution']['available'] is False
        assert '风格参照' in payload['attribution']['reason']
        assert '因子腿' not in payload['attribution']['reason']
        assert payload['quadrants']['available'] is False
        assert payload['drawdown']['available'] is True  # 回撤不需要指数腿

    def test_short_nav_history_degrades(self, db):
        _seed_manager(db)
        _seed_navs(db, FUND_A, 10)
        _seed_all_factors(db)
        payload = svc.build_manager_deep_analysis(db, MGR)
        assert payload['attribution']['available'] is False

    def test_unknown_manager_returns_none(self, db):
        assert svc.build_manager_deep_analysis(db, 'not-exist') is None

    def test_prefixed_symbol_resolves(self, db):
        """入参是 `MGR_<code>`（自选/搜索 symbol）时必须能解析到同一位经理。

        2026-12-23 实测：`manager-profile` 走 `bare_manager_code` 返回 200，本端点
        漏剥前缀 ⇒ `mgr_code == 'mgr_…'` 零命中 ⇒ 每个经理详情页 404。
        """
        _seed_manager(db)
        _seed_navs(db, FUND_A, 420)
        _seed_all_factors(db)

        payload = svc.build_manager_deep_analysis(db, f'MGR_{MGR}'.upper())
        assert payload is not None
        assert payload['mgr_code'] == MGR
        assert payload['name'] == '测试经理'


class TestAsOf:
    """「数据截至」必须是纯日期，不能是 fact marks 的复合指纹串。"""

    def _seed(self, db):
        _seed_manager(db)
        _seed_navs(db, FUND_A, 420)
        _seed_all_factors(db)

    def test_plain_date_not_fingerprint_mark(self, db):
        """回归：`marks['matrix:<mgr>']` 是 `'|'.join([...])`，ASCII `|` 比数字大，
        对 marks 整体取 max 会把 `||2026-09-30|…` 当「数据截至」显示。"""
        self._seed(db)
        payload = svc.build_manager_deep_analysis(db, MGR)
        assert payload['as_of'] == _TODAY.isoformat()
        assert '|' not in payload['as_of']

    def test_cached_payload_self_heals_as_of(self, db):
        """旧缓存行里被污染的 as_of，缓存命中时也要用本次算出的纯日期覆盖。"""
        self._seed(db)
        svc.build_manager_deep_analysis(db, MGR)
        row = db.query(ManagerAnalysisCache).first()
        polluted = dict(row.payload_json)
        polluted['as_of'] = '||2026-09-30|2026-09-30'
        row.payload_json = polluted
        db.commit()

        again = svc.build_manager_deep_analysis(db, MGR)
        assert again['cached'] is True
        assert again['as_of'] == _TODAY.isoformat()


class TestCapTierBlock:
    def _seed_holdings(self, db, tier='large'):
        """造持仓 + 成分 + 名录，让市值档能判出来。"""
        codes = [f'{600000 + i}' for i in range(10)]
        index_code, layer_value = ('000300', '000300') if tier == 'large' else ('932000', '932000')
        for code in codes:
            db.add(IndexConstituent(index_code=index_code, symbol=code))
            db.add(Security(symbol=f'SH{code}', name='测试股', market='SH', type='stock'))
            db.add(
                FundHolding(
                    fund_code=FUND_A,
                    report_period='2026Q2',
                    report_date=date(2026, 6, 30),
                    holding_basis='top10',
                    stock_code=code,
                    ratio=8.0,
                    source='test',
                )
            )
        db.commit()

    def test_large_tier_from_holdings(self, db):
        _seed_manager(db)
        _seed_navs(db, FUND_A, 60)
        self._seed_holdings(db, tier='large')
        payload = svc.build_manager_deep_analysis(db, MGR)
        cap = payload['cap_tier']
        assert cap['available'] is True
        assert cap['tier'] == 'large'

    def test_no_holdings_degrades_with_reason(self, db):
        _seed_manager(db)
        _seed_navs(db, FUND_A, 60)
        payload = svc.build_manager_deep_analysis(db, MGR)
        assert payload['cap_tier']['available'] is False
        assert payload['cap_tier']['reason']


class TestTierOverride:
    """市值档的人工认定（S3.5）：允许与数据冲突，但必须分开呈现、进指纹。"""

    def _seed(self, db):
        _seed_manager(db)
        _seed_navs(db, FUND_A, 60)
        codes = [f'{600000 + i}' for i in range(10)]
        for code in codes:
            db.add(IndexConstituent(index_code='000300', symbol=code))
            db.add(Security(symbol=f'SH{code}', name='测试股', market='SH', type='stock'))
            db.add(
                FundHolding(
                    fund_code=FUND_A,
                    report_period='2026Q2',
                    report_date=date(2026, 6, 30),
                    holding_basis='top10',
                    stock_code=code,
                    ratio=8.0,
                    source='test',
                )
            )
        db.commit()

    def test_override_becomes_effective_with_user_source(self, db):
        self._seed(db)
        payload = svc.build_manager_deep_analysis(
            db, MGR, tier_override={'tier': 'micro', 'note': '看过中报全量', 'updated_at': '2026-12-23T00:00:00'}
        )
        cap = payload['cap_tier']
        assert cap['tier'] == 'large'  # 数据推定仍然如实保留
        assert cap['effective'] == 'micro'
        assert cap['source'] == 'user'
        assert cap['user_note'] == '看过中报全量'

    def test_conflict_flagged_with_evidence(self, db):
        """用户与数据冲突必须**明确写出依据**，而不是一句「你的选择可能不对」。

        允许保存是刻意的（我们只有前十大口径），但提示必须指向证据，
        否则用户无从判断该信谁。
        """
        self._seed(db)
        payload = svc.build_manager_deep_analysis(db, MGR, tier_override={'tier': 'micro', 'updated_at': 'x'})
        cap = payload['cap_tier']
        assert cap['conflict'] is True
        assert 'large' in cap['conflict_note']
        assert 'micro' in cap['conflict_note']

    def test_no_conflict_when_data_cannot_decide(self, db):
        """数据判不出来时用户选档是**补信息**，不是冲突——混淆两者会让提示变成噪音。"""
        _seed_manager(db)
        _seed_navs(db, FUND_A, 60)  # 无持仓 ⇒ 数据无档
        payload = svc.build_manager_deep_analysis(db, MGR, tier_override={'tier': 'small', 'updated_at': 'x'})
        cap = payload['cap_tier']
        assert cap['source'] == 'user'
        assert cap['effective'] == 'small'
        assert cap['conflict'] is False

    def test_override_changes_fingerprint(self, db):
        """改档位必须让缓存失效。

        档位若不在指纹里，用户改完打开页面还是旧结论——`refresh` 兜底成
        「返旧值」的同一个坑，换了个入口。
        """
        self._seed(db)
        first = svc.build_manager_deep_analysis(db, MGR)
        assert first['cached'] is False

        with_override = svc.build_manager_deep_analysis(
            db, MGR, tier_override={'tier': 'micro', 'updated_at': '2026-12-23T00:00:00'}
        )
        assert with_override['cached'] is False, '档位变了却命中缓存 = 静默返旧值'
        assert db.query(ManagerAnalysisCache).count() == 2

    def test_same_override_hits_cache(self, db):
        self._seed(db)
        ov = {'tier': 'micro', 'updated_at': '2026-12-23T00:00:00'}
        svc.build_manager_deep_analysis(db, MGR, tier_override=ov)
        again = svc.build_manager_deep_analysis(db, MGR, tier_override=dict(ov))
        assert again['cached'] is True


class TestOverrideService:
    def test_set_get_clear(self, db):
        from app.services.manager import manager_cap_tier_override as ov

        assert ov.get_override(db, 1, MGR) is None
        saved = ov.set_override(db, 1, MGR, 'small', note='依据', suggested_tier='micro')
        assert saved['tier'] == 'small'
        assert saved['suggested_tier'] == 'micro'
        assert ov.get_override(db, 1, MGR)['note'] == '依据'
        # 家庭隔离：另一个家庭看不到
        assert ov.get_override(db, 2, MGR) is None
        assert ov.clear_override(db, 1, MGR) is True
        assert ov.get_override(db, 1, MGR) is None
        assert ov.clear_override(db, 1, MGR) is False

    def test_invalid_tier_rejected(self, db):
        from app.services.manager import manager_cap_tier_override as ov

        with pytest.raises(ValueError):
            ov.set_override(db, 1, MGR, '小盘')  # 中文不算取值

    def test_set_is_idempotent_upsert(self, db):
        from app.services.manager import manager_cap_tier_override as ov

        ov.set_override(db, 1, MGR, 'small')
        ov.set_override(db, 1, MGR, 'micro')
        rows = db.query(ManagerCapTierOverride).filter(ManagerCapTierOverride.family_id == 1).all()
        assert len(rows) == 1
        assert rows[0].tier == 'micro'

    def test_prefixed_symbol_reads_same_row(self, db):
        """`MGR_<code>` 与裸 code 必须命中同一行（前端详情页传的是带前缀 symbol）。"""
        from app.services.manager import manager_cap_tier_override as ov

        symbol = f'MGR_{MGR}'.upper()
        ov.set_override(db, 1, symbol, 'small')
        assert ov.get_override(db, 1, MGR)['tier'] == 'small'
        assert ov.get_override(db, 1, symbol)['tier'] == 'small'
        assert ov.clear_override(db, 1, MGR) is True
        assert ov.get_override(db, 1, symbol) is None
