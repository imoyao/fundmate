# -*- coding: utf-8 -*-
"""基金基础行按需建档（榜单未关注基金首访）回归测试。

覆盖五条有代价的分支：

1. **已有行不改**：一次主键查询即返回 False，且**绝不触网**；
2. **无行时建行**：单只抓取 → 类型经 FundTypeResolver 映射、公司经唯一写入口建行
   → funds 落库；二次调用走快路径不再触网；
3. **抓取失败静默**：抛异常 / 空详情都降级 False、不写库、不外抛（否则整页 500）；
4. **负缓存生效**：抓不到的 code 第二次不再打外部源（否则每次冷开都白等超时）；
5. **开关关闭跳过**：FUND_PROFILE_ON_DEMAND_ENABLED=0 时零外部请求。

另有一条**根因验证**：一条全新基金按需建行后，三个详情页 build_* 不再返回 None
（视图层也就不再转 404）。

⚠️ 一律不触网：`_fetch_fund_detail` 在本文件内被 monkeypatch 替换；公司解析名录也用
本地假数据 + `reset_cache`（同 test_fund_company_backfill，避免冷进程真去抓 jjjz_gs.js）。
"""

from contextlib import closing
from datetime import date

import pytest

from app.core.cache import CacheService
from app.core.db_factory import market_session_factory
from app.domains.funds.models import Fund, FundCompany
from app.services.fund import fund_profile_on_demand as mod
from app.services.fund.fund_holdings_detail import build_fund_holdings_detail
from app.services.fund.fund_performance import build_fund_performance
from app.services.fund.fund_profile import build_fund_profile
from app.services.sync import company_resolver as resolver_module

CODE = '021179'
FULL_NAME = '易方达蓝筹精选混合型证券投资基金'


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    """每例隔离文件层负缓存 / 进程节流态，并挡住公司解析的真实网络。

    - `mod._cache` 换成独立 CacheService：模块级实例在 import 期就绑定了env 里的
      CACHE_FILE_DIR（早于 conftest 的用例级隔离），不换就会读写全局临时目录；
    - `mod.reset_state()`：清掉全局节流的 `_last_fetch_at`，避免用例间互相等待；
    - `resolver_module.reset_cache()` + 假名录：公司行解析不走真实东财列表。
    """
    monkeypatch.setattr(mod, '_cache', CacheService(namespace='test_fund_profile_on_demand'))
    monkeypatch.setattr(
        resolver_module,
        'fetch_fund_company_list',
        lambda: [{'code': '80000229', 'name': '易方达基金'}],
    )
    mod.reset_state()
    resolver_module.reset_cache()
    yield
    mod.reset_state()
    resolver_module.reset_cache()


def _market_db():
    return market_session_factory()()


def _seed_company(name='易方达基金', code='80000229'):
    """预置一条公司行，让 get_or_create_fund_company 走精确匹配快路径（不触网）。"""
    with closing(_market_db()) as db:
        row = db.query(FundCompany).filter_by(name=name).first()
        if row is None:
            row = FundCompany(name=name, code=code)
            db.add(row)
            db.commit()
        return row.id


def _fake_detail(**overrides):
    detail = {
        'fund_full_name': FULL_NAME,
        'fund_type_raw': '混合型-偏股',
        'company_name': '易方达基金',
        'risk_level': 4,
        'benchmark': '沪深300指数收益率×60%',
        'create_time': date(2018, 9, 5),
    }
    detail.update(overrides)
    return detail


def _patch_fetch(monkeypatch, result, calls):
    def _fake(code):
        calls.append(code)
        return result

    monkeypatch.setattr(mod, '_fetch_fund_detail', _fake)


# ── 路径 1：已有行零开销 ────────────────────────────────────────────────
def test_existing_row_never_fetches(monkeypatch):
    """已有 funds 行 → False，且不发起任何取数（原行一个字段都不改）。"""
    with closing(_market_db()) as db:
        db.add(Fund(fund_code=CODE, name='原本的名字', full_name='原本的全称'))
        db.commit()

    calls = []
    _patch_fetch(monkeypatch, _fake_detail(), calls)

    with closing(_market_db()) as db:
        assert mod.ensure_fund_base_row(db, CODE) is False

    assert calls == [], '已有行时不应发起外部取数'
    with closing(_market_db()) as db:
        fund = db.query(Fund).filter(Fund.fund_code == CODE).one()
        assert fund.name == '原本的名字'
        assert fund.full_name == '原本的全称'


# ── 路径 3：无行时建行 ──────────────────────────────────────────────────
def test_creates_base_row_with_type_and_company(monkeypatch):
    """无 funds 行 → 单只抓取 → 建行落库；类型/公司走既有解析入口。"""
    company_id = _seed_company()
    calls = []
    _patch_fetch(monkeypatch, _fake_detail(), calls)

    with closing(_market_db()) as db:
        assert mod.ensure_fund_base_row(db, CODE) is True

    assert calls == [CODE]
    with closing(_market_db()) as db:
        fund = db.query(Fund).filter(Fund.fund_code == CODE).one()
        assert fund.name == FULL_NAME[:80]  # name NOT NULL，详情只给全称时用它顶上
        assert fund.full_name == FULL_NAME
        assert fund.risk_level == 4
        assert fund.benchmark == '沪深300指数收益率×60%'
        assert fund.create_time == date(2018, 9, 5)
        assert fund.company_id == company_id
        assert fund.fund_type is not None and fund.fund_type.name == '混合型-偏股'
        assert fund.variety is not None and fund.variety.name == '混合型'


def test_second_call_skips_fetch_after_row_created(monkeypatch):
    """建行成功落库后，二次调用走 DB 快路径，不再打外部源。"""
    _seed_company()
    calls = []
    _patch_fetch(monkeypatch, _fake_detail(), calls)

    with closing(_market_db()) as db:
        assert mod.ensure_fund_base_row(db, CODE) is True
    with closing(_market_db()) as db:
        assert mod.ensure_fund_base_row(db, CODE) is False

    assert calls == [CODE]


# ── 失败静默 ────────────────────────────────────────────────────────────
def test_fetch_exception_degrades_without_raising(monkeypatch):
    """取数口抛异常 → 降级 False、不写库、不外抛（否则详情接口 500）。"""

    def _boom(code):
        raise RuntimeError('network down')

    monkeypatch.setattr(mod, '_fetch_fund_detail', _boom)

    with closing(_market_db()) as db:
        assert mod.ensure_fund_base_row(db, CODE) is False
    with closing(_market_db()) as db:
        assert db.query(Fund).filter(Fund.fund_code == CODE).first() is None


@pytest.mark.parametrize('detail', [{}, {'fund_full_name': '', 'company_name': ''}])
def test_empty_detail_degrades(monkeypatch, detail):
    """源返回空 / 全空字段 → 视为抓不到，降级 False、不建行。"""
    calls = []
    _patch_fetch(monkeypatch, detail, calls)

    with closing(_market_db()) as db:
        assert mod.ensure_fund_base_row(db, CODE) is False
    assert calls == [CODE]
    with closing(_market_db()) as db:
        assert db.query(Fund).filter(Fund.fund_code == CODE).first() is None


def test_write_failure_rolls_back_no_partial_row(monkeypatch):
    """写库失败 → 回滚整段，不留「类型建好了、基金没建上」的半成品。"""
    from app.domains.funds.models import FundType

    calls = []
    _patch_fetch(monkeypatch, _fake_detail(), calls)

    with closing(_market_db()) as db:
        # 只让本次会话的 commit 失败（不碰全局 Session 类，避免误伤其它测试）
        def _boom_commit():
            raise RuntimeError('db commit failed')

        db.commit = _boom_commit
        assert mod.ensure_fund_base_row(db, CODE) is False
        # 同会话内不得残留未提交的类型行（说明 rollback 生效）
        assert db.query(FundType).filter_by(name='混合型-偏股').first() is None

    with closing(_market_db()) as db:
        assert db.query(Fund).filter(Fund.fund_code == CODE).first() is None


# ── 负缓存 ──────────────────────────────────────────────────────────────
def test_miss_is_cached_so_repeat_call_skips_fetch(monkeypatch):
    """抓不到 → 进负缓存：第二次调用不再打外部源。"""
    calls = []
    _patch_fetch(monkeypatch, {}, calls)

    with closing(_market_db()) as db:
        assert mod.ensure_fund_base_row(db, CODE) is False
    assert calls == [CODE]

    def _boom(code):
        raise AssertionError('负缓存未生效：第二次仍在打外部源')

    monkeypatch.setattr(mod, '_fetch_fund_detail', _boom)
    with closing(_market_db()) as db:
        assert mod.ensure_fund_base_row(db, CODE) is False


# ── 开关 ────────────────────────────────────────────────────────────────
class TestKillSwitch:
    def test_enabled_by_default(self, monkeypatch):
        monkeypatch.delenv('FUND_PROFILE_ON_DEMAND_ENABLED', raising=False)
        assert mod.enabled() is True

    @pytest.mark.parametrize('raw', ['0', 'false', 'no', 'off', 'OFF', 'False'])
    def test_disabled_by_flag(self, monkeypatch, raw):
        monkeypatch.setenv('FUND_PROFILE_ON_DEMAND_ENABLED', raw)
        assert mod.enabled() is False

    @pytest.mark.parametrize('raw', ['', '1', 'yes', 'on', 'maybe'])
    def test_garbage_keeps_default_on(self, monkeypatch, raw):
        """空值/乱值不改变默认，避免误设空串把整条链路关掉。"""
        monkeypatch.setenv('FUND_PROFILE_ON_DEMAND_ENABLED', raw)
        assert mod.enabled() is True

    def test_disabled_skips_fetch(self, monkeypatch):
        monkeypatch.setenv('FUND_PROFILE_ON_DEMAND_ENABLED', '0')
        calls = []
        _patch_fetch(monkeypatch, _fake_detail(), calls)

        with closing(_market_db()) as db:
            assert mod.ensure_fund_base_row(db, CODE) is False
        assert calls == []
        with closing(_market_db()) as db:
            assert db.query(Fund).filter(Fund.fund_code == CODE).first() is None


# ── 根因验证：三个详情页接口不再因无 funds 行而 404 ───────────────────
def test_three_detail_builders_no_longer_return_none(monkeypatch):
    """全新基金按需建行后，profile / performance / holdings 都拿到字典（视图不转 404）。

    这里直接调 service 层断言「不返回 None」——视图层拿到 None 才 abort(404)，故等价。
    """
    _seed_company()
    calls = []
    _patch_fetch(monkeypatch, _fake_detail(), calls)

    with closing(_market_db()) as db:
        assert mod.ensure_fund_base_row(db, CODE) is True
        assert build_fund_profile(db, CODE) is not None
        assert build_fund_performance(db, CODE) is not None
        assert build_fund_holdings_detail(db, CODE) is not None

    assert calls == [CODE], '三个接口应共享一次按需建行，不应重复抓取'


def test_first_visit_three_endpoints_return_200(client, db, monkeypatch):
    """端到端（真实 HTTP 端点）：全新基金首访，三个接口都从 404 变 200。

    中间隔着 `products/views.py` 的 `_ensure_fund_base_row` 与
    `closing(market_session_factory()())`——只有从端点打进来才能证明建行的 commit
    与视图层会话管理不打架（否则 service 层全绿、端点仍 500/404）。
    """
    _seed_company()
    fresh_code = '021180'  # 独立 code，确保本例开始时 funds 表确实没有这一行
    calls = []
    _patch_fetch(monkeypatch, _fake_detail(), calls)

    for name in ('fund-profile', 'fund-performance', 'fund-holdings-detail'):
        resp = client.get(f'/api/products/{name}/?code={fresh_code}')
        assert resp.status_code == 200, (name, resp.status_code, resp.get_json())

    # 三个接口共享一次按需建行：首个建行、后两个走 DB 快路径
    assert calls == [fresh_code]
