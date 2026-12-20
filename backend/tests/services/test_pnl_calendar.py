# -*- coding: utf-8 -*-
"""每日收益日历派生口径测试（#1812）。

重点验证三件事：
1. **资金流免疫**——存取款当日不产生虚假日盈亏（这是选用 `total_pnl` 日差分
   而非 `net_worth` 日环比的根本理由）；
2. **四态可区分**——「无价格序列」不画成 0（balance 模式账户的关键诉求）；
3. **恒等式**——家庭级日盈亏 = Σ 各账户级日盈亏。
"""

import datetime as dt

import pytest

from app.core.money import Money
from app.domains.funds.models import DailyWorth
from app.services.pnl.pnl_calendar import (
    GRANULARITY_DAY,
    GRANULARITY_MONTH,
    GRANULARITY_QUARTER,
    GRANULARITY_WEEK,
    GRANULARITY_YEAR,
    STATE_CLOSED,
    STATE_NO_DATA,
    STATE_NO_POSITION,
    STATE_NO_PRICE,
    STATE_PARTIAL,
    STATE_UPDOWN,
    STATE_ZERO,
    _collect_fund_nav,
    _period_key,
    build_daily_pnl_series,
    build_pnl_series,
)


def _add_nav(db, fund_code, date, unit_nav):
    db.add(DailyWorth(fund_code=fund_code, date=date, unit_nav=unit_nav))
    db.commit()


def _state_of(result, day):
    return next((d['state'] for d in result['days'] if d['date'] == day.isoformat()), None)


def _pnl_of(result, day):
    return next((d['daily_pnl'] for d in result['days'] if d['date'] == day.isoformat()), None)


def test_资金流免疫_追加投入不产生虚假日盈亏(db, make_position, make_transaction):
    """追加买入当日：份额与成本同步增加 ⇒ 日盈亏应为 0，而非凭空跳增。

    这是本卡选用 `total_pnl` 日差分的核心依据。若误用 `net_worth` 日环比，
    追加投入当天会显示为「赚了一笔」，那就是假盈利。
    """
    d1 = dt.date(2026, 1, 5)
    d2 = dt.date(2026, 1, 6)

    pos = make_position(symbol='000001', name='测试基金', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d1,
        symbol='000001',
    )
    # d2 追加买入：份额 1000→2000，成本 1.0→1.0，市值不变 ⇒ 盈亏仍为 0
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d2,
        symbol='000001',
    )
    _add_nav(db, '000001', d1, 1.0)
    _add_nav(db, '000001', d2, 1.0)

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-07')

    # d2 当日：净值持平、份额翻倍但成本同步翻倍 ⇒ 盈亏必须为 0
    assert _pnl_of(result, d2) == 0, f'追加投入当日应盈亏 0，实际 {_pnl_of(result, d2)}'
    assert _state_of(result, d2) == STATE_ZERO


def test_净值下跌产生负收益(db, make_position, make_transaction):
    """净值从 1.2 跌到 1.1 ⇒ 当日负收益，且金额等于 (1.1-1.2)×份额。"""
    d1 = dt.date(2026, 1, 5)
    d2 = dt.date(2026, 1, 6)

    pos = make_position(symbol='000002', name='下跌基金', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d1,
        symbol='000002',
    )
    _add_nav(db, '000002', d1, 1.2)
    _add_nav(db, '000002', d2, 1.1)

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-07')

    # 份额 1000份，净值跌 0.1 元 ⇒ -100 元
    assert _pnl_of(result, d2) == pytest.approx(-100.0, abs=0.01)
    assert _state_of(result, d2) == STATE_UPDOWN


def test_无价格序列标记为no_price而非零收益(db, make_position, make_transaction):
    """balance 模式（银行理财等）无历史价格 ⇒ 整段 no_price，绝不能画成 0。"""
    d1 = dt.date(2026, 1, 5)
    pos = make_position(
        symbol='ZH0001',
        name='银行理财',
        quantity=0,
        avg_price=0,
        asset_type='portfolio',
        valuation_mode='balance',
        market_value_override=Money.yuan_to_cents(50000),
    )

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-07')

    assert result['has_any_price'] is False
    for day in (d1, dt.date(2026, 1, 6), dt.date(2026, 1, 7)):
        assert _state_of(result, day) == STATE_NO_PRICE, f'{day} 应为 no_price'
        assert _pnl_of(result, day) is None, f'{day} 无价格序列时盈亏须为 None（区别于 0）'


def test_零收益与无数据可区分(db, make_position, make_transaction):
    """净值持平 ⇒ zero 态且盈亏 0；**开盘日却一条新鲜报价都没有** ⇒ no_data 且盈亏 None。

    #1942 细化：#1917 的 C 方案把这种「全体都没出真报价」的日子按前值回填后
    照常出 0.00。但 0.00 是一句关于收益的断言，而当天的事实是**根本没取到估值**
    ——2026-01-07 是周三（开盘日），把「净值没同步」说成「今天没赚没亏」，
    与把「没同步」说成「休市」是同一类错。故按开盘日历分派：
    开盘日 → `no_data`（用户可去跑同步）/ 非开盘日 → `closed`（只能等开盘）。
    差分恰为 0，不出数不会丢钱；基准仍无条件推进（#1917 的 A 方案不变）。
    """
    d1 = dt.date(2026, 1, 5)
    d2 = dt.date(2026, 1, 6)
    d3 = dt.date(2026, 1, 7)

    pos = make_position(symbol='000003', name='持平基金', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d1,
        symbol='000003',
    )
    _add_nav(db, '000003', d1, 1.0)
    _add_nav(db, '000003', d2, 1.0)
    # d3 故意不写净值 ⇒ 模拟未同步

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-07')

    assert _state_of(result, d2) == STATE_ZERO
    assert _pnl_of(result, d2) == 0
    # d3（周三，A 股开盘日）没有任何新鲜报价 ⇒ 是「没同步」，不是「0 收益」，
    # 更不是「休市」。这与「部分有价部分没价」（partial，见
    # test_部分标的断档时标partial且仍出数）分开处理。
    assert _state_of(result, d3) == STATE_NO_DATA
    assert _pnl_of(result, d3) is None


def test_部分标的断档时标partial且仍出数(db, make_position, make_transaction):
    """回归 #1812：一部分标的有当日价、一部分断档 ⇒ 日总额不完整，差分是错的。

    实测（真实库 2026-09-30）：只有 13/57 笔有价，若照常出数，
    缺失标的的市值被当成 0，日净资产凭空少 20.8 万。
    按 design.md「缺数据不可画成 0」，这类日子标closed（数据不全）而不是给出错数。
    """
    d1 = dt.date(2026, 1, 5)
    d2 = dt.date(2026, 1, 6)

    a = make_position(symbol='000041', name='有价标的', quantity=1000, avg_price=1.0, asset_type='fund')
    b = make_position(symbol='000042', name='断档标的', quantity=1000, avg_price=1.0, asset_type='fund')
    for pos, sym in ((a, '000041'), (b, '000042')):
        make_transaction(
            position_id=pos.id,
            ledger_id=pos.ledger_id,
            txn_type='buy',
            quantity=1000,
            price=1.0,
            confirm_date=dt.date(2025, 12, 1),
            symbol=sym,
        )
    # d1 两只都有；d2 只有 A 出净值（模拟 B 断档）
    _add_nav(db, '000041', d1, 1.0)
    _add_nav(db, '000042', d1, 1.0)
    _add_nav(db, '000041', d2, 1.1)

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-07')

    # d2 覆盖不全 ⇒ 不出数（而不是把B 的市值当成 0 算出个假盈亏）
    # #1917 的 C 方案：断档日**照常给出数值**，另标 `partial` 告知数据不完整。
    assert _state_of(result, d2) == STATE_PARTIAL, '部分标的断档应标 partial'
    assert _pnl_of(result, d2) == pytest.approx(100.0, abs=0.01)


def test_月合计等于区间内日序列求和(db, make_position, make_transaction):
    """验收项：月合计与区间内日盈亏求和一致（含边界日）。"""
    d1 = dt.date(2026, 1, 5)
    days = [dt.date(2026, 1, 5) + dt.timedelta(days=i) for i in range(4)]

    pos = make_position(symbol='000004', name='合计基金', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d1,
        symbol='000004',
    )
    for i, day in enumerate(days):
        _add_nav(db, '000004', day, 1.0 + i * 0.01)

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-08')

    s = sum(d['daily_pnl'] for d in result['days'] if d['daily_pnl'] is not None)
    assert result['month_total'] == pytest.approx(s, abs=0.02)


def test_家庭级等于各账户级之和(db, make_position, make_transaction):
    """恒等式：家庭级 daily_pnl = Σ 各账户级 daily_pnl。"""
    d1 = dt.date(2026, 1, 5)
    d2 = dt.date(2026, 1, 6)

    p1 = make_position(
        symbol='000011', name='账户A基金', account_name='证券账户', quantity=1000, avg_price=1.0, asset_type='fund'
    )
    p2 = make_position(
        symbol='000012', name='账户B基金', account_name='银行账户', quantity=2000, avg_price=2.0, asset_type='fund'
    )
    for pos, qty in ((p1, 1000), (p2, 2000)):
        make_transaction(
            position_id=pos.id,
            ledger_id=pos.ledger_id,
            txn_type='buy',
            quantity=qty,
            price=1.0,
            confirm_date=d1,
            symbol=pos.symbol,
        )
    _add_nav(db, '000011', d1, 1.0)
    _add_nav(db, '000011', d2, 1.05)
    _add_nav(db, '000012', d1, 2.0)
    _add_nav(db, '000012', d2, 2.10)

    family = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-07')
    led_a = build_daily_pnl_series(
        db, family_id=1, start_date='2026-01-05', end_date='2026-01-07', ledger_id=p1.ledger_id
    )
    led_b = build_daily_pnl_series(
        db, family_id=1, start_date='2026-01-05', end_date='2026-01-07', ledger_id=p2.ledger_id
    )

    assert family['scope'] == 'family'
    assert led_a['scope'] == 'ledger'
    assert family['month_total'] == pytest.approx(led_a['month_total'] + led_b['month_total'], abs=0.02)
    # 逐日对账。区间首日无前一日基准，三级都必须同为 None（都不可算），
    # 否则「账户级首日有值、家庭级首日无值」这种分叉会伪装成口径不一致。
    for day in (d1, d2):
        fam_v = _pnl_of(family, day)
        a_v = _pnl_of(led_a, day)
        b_v = _pnl_of(led_b, day)
        if fam_v is None:
            assert a_v is None and b_v is None, f'{day} 首日：三级应同为 None'
        else:
            assert fam_v == pytest.approx(a_v + b_v, abs=0.02)


def test_改持仓后历史自动重算(db, make_position, make_transaction):
    """本卡核心诉求：后补的建仓流水会改变 as-of 历史（快照方案做不到这点）。"""
    d1 = dt.date(2026, 1, 5)
    d2 = dt.date(2026, 1, 6)

    pos = make_position(symbol='000021', name='后补建仓', quantity=1000, avg_price=1.0, asset_type='fund')
    _add_nav(db, '000021', d1, 1.0)
    _add_nav(db, '000021', d2, 1.1)

    # 场景 A：起初没流水 ⇒ d2 无价格序列变化可算
    before = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-07')
    assert before['has_any_price'] is False

    # 场景 B：补录 d1 的建仓流水 ⇒ d2 立刻能算出 +100 元
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d1,
        symbol='000021',
    )
    after = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-07')

    assert after['has_any_price'] is True
    assert _pnl_of(after, d2) == pytest.approx(100.0, abs=0.01)


def test_窗口前建仓的持仓必须计入份额(db, make_position, make_transaction):
    """回归 #1812 上线首日的真实缺陷：整月空白。

    背景：`_as_of_shares` 返回的是「按日增量」，而日循环原本只推进 [start, end]。
    2026-01 建的仓位，其 1 月增量永远不会被应用 ⇒ shares 恒为 0 ⇒ 整月 no_price。
    原有用例全部「买在窗口第 1 天」，测不到这条路径 —— 真实库有 151 个持仓、
    绝大多数早于查询窗口，测试却全绿。

    本例显式在**窗口之前**建仓，断言区间内必须有真实盈亏。
    """
    buy_day = dt.date(2025, 12, 20)  # 远早于查询窗口
    d1 = dt.date(2026, 1, 5)
    d2 = dt.date(2026, 1, 6)

    pos = make_position(symbol='000777', name='窗口前建仓', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=buy_day,
        symbol='000777',
    )
    _add_nav(db, '000777', buy_day, 1.0)
    _add_nav(db, '000777', d1, 1.0)
    _add_nav(db, '000777', d2, 1.1)

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-07')

    assert result['has_any_price'] is True, '窗口前建仓的持仓必须计入，否则整月空白'
    # 1/6 净值 1.0→1.1，1000 份 ⇒ +100
    assert _pnl_of(result, d2) == pytest.approx(100.0, abs=0.01)
    assert _state_of(result, d2) == STATE_UPDOWN


def test_区间首日不应因缺基准而显示为休市(db, make_position, make_transaction):
    """区间首日要有前一日基准（实现多取一天），否则每月 1 号都被误判成休市。"""
    d0 = dt.date(2026, 1, 4)
    d1 = dt.date(2026, 1, 5)

    pos = make_position(symbol='000888', name='首日基准', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=dt.date(2025, 12, 1),
        symbol='000888',
    )
    _add_nav(db, '000888', d0, 1.0)
    _add_nav(db, '000888', d1, 1.05)

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-06')

    # 首日即应给出真实盈亏，而不是 None/closed
    assert _pnl_of(result, d1) == pytest.approx(50.0, abs=0.01), f'首日应可算，实得 {_pnl_of(result, d1)}'
    assert _state_of(result, d1) == STATE_UPDOWN


def test_空态能区分数据缺口与持仓无估值(db, make_position, make_transaction):
    """无价格数据时，coverage/latest_price_date 要能让人区分成因。"""
    pos = make_position(symbol='000999', name='无价账户', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=dt.date(2025, 12, 1),
        symbol='000999',
    )

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-06')

    assert result['has_any_price'] is False
    assert result['coverage']['total_positions'] == 1
    assert result['coverage']['priced_positions'] == 0
    assert result['latest_price_date'] is None, '取不到任何价格 ⇒ 应报缺口，让前端说「本月无数据」'


def test_家庭级部分断档时账户级判定天一致(db, make_position, make_transaction):
    """#1916 回归：家庭级因某账户断档丢天时，账户级不得各自出数。

    场景：账户甲的基金 1/5~1/7 都有净值；账户乙的基金仅 1/5 有、1/6 起断档。
    家庭级 1/6、1/7 触发「覆盖不全不出数」⇒ closed/None（#1812 既有行为）。
    若账户级按各自持仓判定：账户甲 1/6 会照常算出 +50 ⇒ Σ账户级 ≠ 家庭级。
    真实库实测：份额口径修正后该缺口放大到 3502.91，根因即丢天集合不一致。

    修法：状态判定集恒为家庭级全量——各作用域丢同一批天、同步推进差分基准；
    而 day_total 按持仓可加（份额/已实现均按持仓归集），故恒等式成立。
    """
    d1 = dt.date(2026, 1, 5)
    d2 = dt.date(2026, 1, 6)
    d3 = dt.date(2026, 1, 7)

    a = make_position(
        symbol='000051', name='甲基金', account_name='甲账户', quantity=1000, avg_price=1.0, asset_type='fund'
    )
    b = make_position(
        symbol='000052', name='乙基金', account_name='乙账户', quantity=1000, avg_price=2.0, asset_type='fund'
    )
    for pos, sym, px in ((a, '000051', 1.0), (b, '000052', 2.0)):
        make_transaction(
            position_id=pos.id,
            ledger_id=pos.ledger_id,
            txn_type='buy',
            quantity=1000,
            price=px,
            confirm_date=dt.date(2025, 12, 1),
            symbol=sym,
        )
    # 甲：三天都有净值；乙：仅 d1 有，d2/d3 断档（超出回填窗）
    _add_nav(db, '000051', d1, 1.0)
    _add_nav(db, '000051', d2, 1.05)
    _add_nav(db, '000051', d3, 1.05)
    _add_nav(db, '000052', d1, 2.0)

    family = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-07')
    led_a = build_daily_pnl_series(
        db, family_id=1, start_date='2026-01-05', end_date='2026-01-07', ledger_id=a.ledger_id
    )
    led_b = build_daily_pnl_series(
        db, family_id=1, start_date='2026-01-05', end_date='2026-01-07', ledger_id=b.ledger_id
    )

    # #1917 的 A+C：基准无条件推进 ⇒ 断档日**照常出数**（标 partial），不再「丢天」。
    for day in (d2, d3):
        assert _state_of(family, day) == STATE_PARTIAL, f'{day} 应标 partial'
        assert _pnl_of(family, day) is not None, f'{day} 应给出数值'

    # #1916 核心保证不受影响：账户级与家庭级用同一批判定天（decision_positions），
    # 逐日可加 ⇒ 月合计精确相等。
    for day in (d2, d3):
        for led in (led_a, led_b):
            assert _state_of(led, day) == STATE_PARTIAL, f'{day} 账户级判定天须一致'

    assert family['month_total'] == pytest.approx(led_a['month_total'] + led_b['month_total'], abs=0.02)


def test_流水与持仓账户不一致时按持仓归集(db, make_position, make_transaction):
    """#1916：流水记在账户乙、持仓在账户甲 ⇒ 账户甲视图必须算进份额。

    真实库 42 笔流水的 ledger_id 与其持仓不一致（账户迁移遗留：持仓搬走了、
    流水没搬）。口径按权威先例 `get_ledger_pnl`（#1220）「按持仓归集」：
    份额来自全家庭流水、按 position_id 归组，与流水记在哪个账户无关。
    若仍按 Transaction.ledger_id 过滤：账户甲视图 shares=0 ⇒ 整月 closed。
    """
    d1 = dt.date(2026, 1, 5)
    d2 = dt.date(2026, 1, 6)

    # 乙账户仅放一笔零份额占位持仓，用来产生一个真实 ledger_id
    donor = make_position(
        symbol='000062', name='乙账户占位', account_name='乙账户', quantity=0, avg_price=0, asset_type='fund'
    )
    pos = make_position(
        symbol='000061', name='甲账户基金', account_name='甲账户', quantity=1000, avg_price=1.0, asset_type='fund'
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=donor.ledger_id,  # ← 流水归属乙账户，持仓在甲账户（复现 42 笔错位）
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=dt.date(2025, 12, 1),
        symbol='000061',
    )
    _add_nav(db, '000061', d1, 1.0)
    _add_nav(db, '000061', d2, 1.1)

    family = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-06')
    led = build_daily_pnl_series(
        db, family_id=1, start_date='2026-01-05', end_date='2026-01-06', ledger_id=pos.ledger_id
    )

    # 甲账户视图：份额必须来自这笔（归属错位的）流水，d2 净值 1.0→1.1 ⇒ +100
    assert _state_of(led, d2) == STATE_UPDOWN
    assert _pnl_of(led, d2) == pytest.approx(100.0, abs=0.01)
    assert led['month_total'] == pytest.approx(family['month_total'], abs=0.02)


# ─────────────────────────────────────────────────────────────────────────────
# #1925 日 / 月 / 年三视图
# ─────────────────────────────────────────────────────────────────────────────
# #1942：休市必须来自交易日历，不能拿「当天取不到价格」当判据
# ─────────────────────────────────────────────────────────────────────────────


def test_非开盘日报道休市_开盘日缺数据报未同步(db, make_position, make_transaction):
    """#1942 核心回归：2026-01-10/11 是周末（休市），01-13 是周二（没同步）。

    旧实现把「当天取不到价」当成休市判据，于是这两天都报同一个「非交易日」态、
    UI 一律显示「休市」。用户的直接观感是「9 月一半都是休市，与实际不符」——
    市场没关门，是每日净值没同步。两者处置方式相反：一个等开盘，一个要去跑同步。
    """
    from app.core.trading_calendar import is_trading_day

    thu = dt.date(2026, 1, 8)
    fri = dt.date(2026, 1, 9)
    sat = dt.date(2026, 1, 10)
    sun = dt.date(2026, 1, 11)
    mon = dt.date(2026, 1, 12)
    tue = dt.date(2026, 1, 13)

    # 前提钉：这三个日期的开闭状态由交易日历给定（本用例的判据基准）
    assert is_trading_day(sat) is False and is_trading_day(sun) is False
    assert is_trading_day(tue) is True, '2026-01-13 是周二，A 股开盘'

    pos = make_position(symbol='000071', name='交易日历基金', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=dt.date(2025, 12, 1),
        symbol='000071',
    )
    _add_nav(db, '000071', thu, 1.0)
    _add_nav(db, '000071', fri, 1.0)
    _add_nav(db, '000071', mon, 1.05)
    # tue 故意不写净值：开盘日但没同步

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-09', end_date='2026-01-13')

    assert _state_of(result, fri) == STATE_ZERO, '有真净值且持平 ⇒ 真实零收益'
    assert _pnl_of(result, fri) == 0

    for day in (sat, sun):
        assert _state_of(result, day) == STATE_CLOSED, f'{day} 是周末 ⇒ 休市'
        assert _pnl_of(result, day) is None

    assert _state_of(result, mon) == STATE_UPDOWN
    assert _pnl_of(result, mon) == pytest.approx(50.0, abs=0.01)

    assert _state_of(result, tue) == STATE_NO_DATA, '开盘日一条估值都没有 ⇒ 未同步，不是休市'
    assert _pnl_of(result, tue) is None


def test_周末恒报休市_未来日回填耗尽也不是no_price(db, make_position, make_transaction):
    """#2277 回归 1：周六、周日固定休市——判定前移到状态链最顶。

    形态（真实库 2026-10-17 实测，10/24、10/25、10/31）：**未来周末日**前值
    回填窗（7 天）耗尽 ⇒ 可计价持仓全部取不到价，而 balance 模式持仓恒在
    ⇒ 旧状态链命中 `no_price` 分支。它不是「无价格序列」（那是持仓属性），
    是周六。前端曾据「周末出现非 closed 态」切回 7 列，10 月日历又排出
    周末两列——与「周六、周日固定休市」的拍板直接冲突。
    """
    fri = dt.date(2026, 1, 9)
    sat = dt.date(2026, 1, 10)  # 距 fri 8 天 > 回填窗 7 天
    sun = dt.date(2026, 1, 11)

    # 普通基金：净值只到周五（周六起无新行，回填窗在 sat 当天耗尽）
    pos = make_position(symbol='000081', name='回填耗尽基金', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=dt.date(2025, 12, 1),
        symbol='000081',
    )
    _add_nav(db, '000081', fri, 1.0)
    # balance 模式持仓：恒无价格序列（旧代码里它正是把周末推进 no_price 的那一个）
    make_position(
        symbol='ZH0002',
        name='银行理财',
        quantity=0,
        avg_price=0,
        asset_type='portfolio',
        valuation_mode='balance',
        market_value_override=Money.yuan_to_cents(50000),
    )

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-09', end_date='2026-01-11')

    for day in (sat, sun):
        assert _state_of(result, day) == STATE_CLOSED, f'{day} 是周末 ⇒ 必须 closed（曾误报 no_price）'
        assert _pnl_of(result, day) is None, '休市日不出数'


def test_周末有估值行也报休市_不再触发前端7列兜底(db, make_position, make_transaction):
    """#2277 回归 2：周末发布估值的标的（货基周六也有净值行）不得把周末判成 partial。

    旧状态链把 `partial` 排在交易日判定之前：周末部分标的有真报价、部分没有
    ⇒ `partial` ⇒ 前端「周末出现非 closed 态 ⇒ 切 7 列」。周六、周日固定休市：
    水平值照常推进（收益并入下一开盘日差分），当日不出数、不占格。
    """
    thu = dt.date(2026, 1, 8)
    fri = dt.date(2026, 1, 9)
    sat = dt.date(2026, 1, 10)
    mon = dt.date(2026, 1, 12)

    # 货基式标的：周六也有净值行（真实库货基周末发布估值）
    money = make_position(symbol='000082', name='周末估值货基', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=money.id,
        ledger_id=money.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=dt.date(2025, 12, 1),
        symbol='000082',
    )
    # 普通基金：净值只到周五
    plain = make_position(symbol='000083', name='普通基金', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=plain.id,
        ledger_id=plain.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=dt.date(2025, 12, 1),
        symbol='000083',
    )
    _add_nav(db, '000082', thu, 1.0)
    _add_nav(db, '000082', fri, 1.0)
    _add_nav(db, '000082', sat, 1.01)  # 周六真有估值行
    _add_nav(db, '000082', mon, 1.01)
    _add_nav(db, '000083', thu, 1.0)
    _add_nav(db, '000083', fri, 1.0)
    _add_nav(db, '000083', mon, 1.0)

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-09', end_date='2026-01-12')

    assert _state_of(result, sat) == STATE_CLOSED, '周末即使有标的出估值也报休市（曾误报 partial）'
    assert _pnl_of(result, sat) is None, '休市日不出数；估值变动并入下一开盘日差分'
    # 周一差分不受影响：仍只反映在场标的的市值变动
    assert _state_of(result, mon) == STATE_UPDOWN
    assert _pnl_of(result, mon) == pytest.approx(10.0, abs=0.01)


def test_区间右端越过今天时不出未来日(db, make_position, make_transaction):
    """#2793：未来日不是历史——区间右端必须截到今天。

    真实库 2026-11-01 的形态（163 笔持仓）：前端按整月请求 `[11-01, 11-30]`，
    后端不截断，未来日照算。场外取价靠前值 carry，而 carry 有寿命
    （`_is_stale` 超过 5 个交易日判陈旧、把持仓剔出市值），虚拟日期每推一天
    就有一批「过期」：被剔持仓的**浮亏从累计水平值里消失**，差分把它读成当日
    盈利 ⇒ 11/06 报 +197.34、11/09 报 +8,909.18，全月合计 9,106.52 全是编的。

    用例按「今天」构造函数化日期（不写死月份），复刻真实库的出数路径：

    · **A：场外浮亏持仓**。最后净值日早于判定窗左端 ⇒ 进 `no_price_ids`
      （状态判定集被整段短路），但 `_collect_fund_nav` 的前扩窗口仍取得到它 ⇒
      会 carry，并在若干开盘日后越界被剔；
    · **B：场内停牌持仓**。停牌价冻结、不判陈旧 ⇒ 提供「当天有价」，
      让状态链不会落到 `no_price` 上把假值兜住——真实库 11/09 正是这条路径
      （场外被剔 + 场内 carry ⇒ `updown` 带着假盈利出数）。

    ⚠️ **变异验证**：把 `_clamp_to_today` 改成恒等（原样返回入参），本用例必须
    转红——`month_total` 会变成 A 的浮亏 200.00，末日也会越过今天。
    """
    from app.core.time_utils import now_shanghai
    from app.domains.price_history.models import PriceHistory
    from app.domains.securities.models import Security

    today = now_shanghai().date()
    start = today - dt.timedelta(days=3)
    end = today + dt.timedelta(days=12)

    # A：场外浮亏。最后净值日 = start−2，落在 `_price_presence` 窗口 [start−1, end]
    # 之外（⇒ 进 no_price_ids），但在 `_collect_fund_nav` 的前扩窗口之内（⇒ 取得到价）。
    pos_a = make_position(symbol='000001', name='浮亏基金', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos_a.id,
        ledger_id=pos_a.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=start - dt.timedelta(days=30),
        symbol='000001',
    )
    _add_nav(db, '000001', start - dt.timedelta(days=2), 0.8)

    # B：场内停牌，报价只到建仓日 —— 之后全靠 carry 冻结，不判陈旧
    sec = Security(symbol='SH600100', name='停牌测试股', market='CN_A', type='stock')
    db.add(sec)
    db.commit()
    pos_b = make_position(symbol='SH600100', name='停牌测试股', quantity=1000, avg_price=10.0, asset_type='stock')
    make_transaction(
        position_id=pos_b.id,
        ledger_id=pos_b.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=10.0,
        confirm_date=start - dt.timedelta(days=30),
        symbol='SH600100',
    )
    db.add(PriceHistory(security_id=sec.id, symbol='SH600100', trade_date=start - dt.timedelta(days=30), close=10.0))
    db.commit()

    result = build_daily_pnl_series(db, family_id=1, start_date=start.isoformat(), end_date=end.isoformat())

    dates = [d['date'] for d in result['days']]
    assert dates, '今天之前的行必须照常给出（截断不能把已发生的日子也砍掉）'
    # 先断言「不出假盈利」：这是本卡的核心症状。非零 = 持仓越界被剔、
    # 浮亏被读成当日盈利（真实库 11/06 +197.34、11/09 +8,909.18）。
    assert result['month_total'] == 0.0, (
        f'净值全程未变，区间合计必须是 0，实得 {result["month_total"]}'
        '（非零 = 持仓越界被剔、浮亏被读成当日盈利，#2793）'
    )
    assert dates[-1] == today.isoformat(), f'日序列必须停在今天，实得末日 {dates[-1]}'
    assert result['end_date'] == today.isoformat(), f'响应区间右端应为今天，实得 {result["end_date"]}'
    assert all(d <= today.isoformat() for d in dates), '不得出现未来日'


def test_月粒度不产出未来月份(db, make_position, make_transaction):
    """#2793 的聚合侧：期间视图也不得越过今天。

    不截断时月粒度会为今年剩余月份各生成一个期间格（`zero` / 0.00），
    读起来像「未来每个月都已经确定不赚不亏」；年粒度的各年格子同理。
    截断后期间序列必须止于**今天所在月**。
    """
    from app.core.time_utils import now_shanghai

    today = now_shanghai().date()
    pos = make_position(symbol='000002', name='当期基金', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        # 建仓在上一年年末：今年全年都在持有期内，任何月份都该占一个期间格
        confirm_date=dt.date(today.year - 1, 12, 1),
        symbol='000002',
    )
    _add_nav(db, '000002', today, 1.0)

    result = build_pnl_series(
        db,
        family_id=1,
        start_date=f'{today.year}-01-01',
        end_date=f'{today.year}-12-31',
        granularity=GRANULARITY_MONTH,
    )

    keys = [p['period'] for p in result['periods']]
    current = f'{today.year}-{today.month:02d}'
    assert keys, '至少要有到本月为止的期间'
    assert keys[-1] == current, f'期间序列必须止于今天所在月 {current}，实得末日 {keys[-1]}'
    assert all(k <= current for k in keys), f'不得出现未来月份，实得 {keys}'


def test_建仓前的日子报无持仓而不是休市(db, make_position, make_transaction):
    """没有持仓 ≠ 休市，也 ≠ 没数据（#1942）。建仓前的一整段应能自证原因。"""
    buy = dt.date(2026, 1, 8)

    pos = make_position(symbol='000072', name='尚未建仓', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=buy,
        symbol='000072',
    )
    _add_nav(db, '000072', buy, 1.0)

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-06', end_date='2026-01-08')

    for day in (dt.date(2026, 1, 6), dt.date(2026, 1, 7)):
        assert _state_of(result, day) == STATE_NO_POSITION, f'{day} 尚无仓位 ⇒ 报无持仓'
        assert _pnl_of(result, day) is None


def test_回报投资以来起点_供年视图取全区间(db, make_position, make_transaction):
    """#1942：年视图要「投资以来每一年占一格」，起点必须来自数据而不是固定年数窗口。

    起点 = 最早一笔**改变份额**的流水生效日（买 / 卖 / 转入 / 转出）；
    无持仓（空态）时为 None，前端据此回落到「今年」。
    """
    buy = dt.date(2024, 3, 15)
    pos = make_position(symbol='000073', name='投资以来', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=buy,
        symbol='000073',
    )
    _add_nav(db, '000073', dt.date(2026, 1, 5), 1.0)

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-06')

    assert result['first_txn_date'] == buy.isoformat()

    # 空态（该家庭没有任何持仓）同样要给字段，保持响应形状一致
    empty = build_daily_pnl_series(db, family_id=99, start_date='2026-01-05', end_date='2026-01-06')
    assert empty['first_txn_date'] is None


def test_终点锚校准量不污染投资以来起点(db, make_position, make_transaction):
    """D80 终点锚：校准量注入 1970-01-01，它是技术手段、不是流水。

    `positions.quantity` 与流水净额不一致时必有 correction 注入锚点日；
    若 `first_txn_date` 取到它，年视图「投资以来」会从 1970 年开始，
    画出几十个空年份（真实库实测 first_txn_date=1970-01-01）。
    """
    buy = dt.date(2024, 3, 15)
    pos = make_position(symbol='000075', name='份额分叉', quantity=1500, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=buy,
        symbol='000075',
    )
    _add_nav(db, '000075', dt.date(2026, 1, 5), 1.0)

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-06')

    assert result['first_txn_date'] == buy.isoformat()


def test_整月未同步的期间状态是no_data(db, make_position, make_transaction):
    """整月一条净值都没有 ⇒ 期间报「未同步」，不是「休市」（#1942 聚合层）。"""
    pos = make_position(symbol='000074', name='整月没同步', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=dt.date(2025, 12, 1),
        symbol='000074',
    )
    # 只在窗口第一天（scan_start，1/31 前一天=12/31）有净值，1 月整月全无
    _add_nav(db, '000074', dt.date(2025, 12, 31), 1.0)

    res = build_pnl_series(db, 1, '2026-01-01', '2026-01-31', granularity=GRANULARITY_MONTH)
    period = res['periods'][0]

    assert period['period'] == '2026-01'
    assert period['state'] == STATE_NO_DATA
    assert period['pnl'] is None


def test_建仓前整月的期间状态是无持仓(db, make_position, make_transaction):
    """整月没有仓位 ⇒ 期间报「无持仓」，而不是被周末的 `closed` 盖过去。"""
    pos = make_position(symbol='000075', name='下月才建仓', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=dt.date(2026, 2, 2),
        symbol='000075',
    )
    # 该基金 1 月有净值（用户在看它），但 2 月才建仓
    _add_nav(db, '000075', dt.date(2026, 1, 15), 1.0)

    res = build_pnl_series(db, 1, '2026-01-01', '2026-01-31', granularity=GRANULARITY_MONTH)
    period = res['periods'][0]

    assert period['period'] == '2026-01'
    assert period['state'] == STATE_NO_POSITION
    assert period['pnl'] is None


# ─────────────────────────────────────────────────────────────────────────────


def _seed_cross_month_cash(db):
    """种一行 0 余额现金（D98：没有现金行时 `rate` / `range_rate` 必须回 None）。

    本用例断言的是「区间收益率 = 18.18%」，前提是分母里有现金这一项；0 余额
    不改变任何数值，只把「现金未知」变成「现金已知且为 0」。
    """
    from app.core.asset_types import MAJOR_CATEGORY_CASH
    from app.domains.assets.models import Asset

    if (
        db.query(Asset)
        .filter(Asset.family_id == 1, Asset.major_category == MAJOR_CATEGORY_CASH, Asset.ledger_id.is_(None))
        .first()
    ):
        return
    db.add(
        Asset(
            family_id=1,
            major_category=MAJOR_CATEGORY_CASH,
            name='测试现金',
            amount=0,
            currency='CNY',
            status='active',
            start_date=dt.date(2020, 1, 1),
        )
    )
    db.commit()


def _seed_跨月收益(db, make_position, make_transaction):
    """1/28 建仓 → 1/29、1/30 各 +100 → 2/2 再 +100（中间靠前值回填）。

    末次净值 2/2，故只查到 2/9（≤ _STALE_CARRY_DAYS），避免测到「回填窗口耗尽」的
    另一回事上。
    """
    _seed_cross_month_cash(db)
    pos = make_position(symbol='000031', name='跨月基金', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=dt.date(2026, 1, 28),
        symbol='000031',
    )
    _add_nav(db, '000031', dt.date(2026, 1, 28), 1.0)
    _add_nav(db, '000031', dt.date(2026, 1, 29), 1.1)
    _add_nav(db, '000031', dt.date(2026, 1, 30), 1.2)
    _add_nav(db, '000031', dt.date(2026, 2, 2), 1.3)
    return pos


def test_月年粒度是同一条日序列的切法_单月恒等式(db, make_position, make_transaction):
    """月/年视图不得另起算法：其期间值必须与日视图同区间合计完全相等。

    这是三视图「口径唯一」的可执行化——只要这条在，日视图改成什么样都
    不会让月/年视图对不上。
    """
    _seed_跨月收益(db, make_position, make_transaction)
    day = build_daily_pnl_series(db, 1, '2026-01-28', '2026-02-03')
    year = build_pnl_series(db, 1, '2026-01-28', '2026-02-03', granularity=GRANULARITY_YEAR)

    assert [p['period'] for p in year['periods']] == ['2026']
    assert year['periods'][0]['pnl'] == pytest.approx(day['month_total'], abs=0.01)
    assert year['month_total'] == pytest.approx(day['month_total'], abs=0.01)
    # 聚合下推：期间视图不回日明细（否则一次年视图要回 1800+ 行）
    assert year['days'] == []
    assert year['granularity'] == GRANULARITY_YEAR


def test_年粒度等于其各月期间之和(db, make_position, make_transaction):
    """同一份日序列按月切、按年切，加起来必须一致（200 + 100 = 300）。"""
    _seed_跨月收益(db, make_position, make_transaction)
    jan = build_pnl_series(db, 1, '2026-01-28', '2026-01-31', granularity=GRANULARITY_MONTH)
    feb = build_pnl_series(db, 1, '2026-02-01', '2026-02-03', granularity=GRANULARITY_MONTH)
    year = build_pnl_series(db, 1, '2026-01-28', '2026-02-03', granularity=GRANULARITY_YEAR)

    assert [p['period'] for p in jan['periods']] == ['2026-01']
    assert [p['period'] for p in feb['periods']] == ['2026-02']
    assert jan['periods'][0]['pnl'] == pytest.approx(200.0, abs=0.01)
    assert feb['periods'][0]['pnl'] == pytest.approx(100.0, abs=0.01)
    assert year['periods'][0]['pnl'] == pytest.approx(jan['periods'][0]['pnl'] + feb['periods'][0]['pnl'], abs=0.01)


# ── 周期粒度（week / quarter，#875 周期报告）─────────────────────────────────


def test_期间键_周粒度用ISO周序_跨年周归ISO年():
    """周键 = `YYYY-Www`（严格 ISO 周序，#875 owner 拍板）。

    跨年周（2026-12-28 周一 ~ 2027-01-03 周日）按 ISO 8601 归给「天数更多的
    那一年」——这里 4 天在 2026 ⇒ 归 2026-W53；而 2027-01-04（周一）才轮到
    2027-W01。这是标准，与「周一所在年」的直觉不同，故单独钉死。
    """
    assert _period_key('2026-11-23', GRANULARITY_WEEK) == '2026-W48'  # 11-23 是周一
    assert _period_key('2026-11-29', GRANULARITY_WEEK) == '2026-W48'  # 周日仍同周
    assert _period_key('2026-12-31', GRANULARITY_WEEK) == '2026-W53'  # 跨年周归 2026
    assert _period_key('2027-01-01', GRANULARITY_WEEK) == '2026-W53'  # 仍属上一 ISO 年
    assert _period_key('2027-01-04', GRANULARITY_WEEK) == '2027-W01'  # 新 ISO 周


def test_期间键_季度粒度用自然季度():
    """季键 = `YYYY-Qn`（自然季度 Q1~Q4）。"""
    assert _period_key('2026-01-15', GRANULARITY_QUARTER) == '2026-Q1'
    assert _period_key('2026-03-31', GRANULARITY_QUARTER) == '2026-Q1'
    assert _period_key('2026-04-01', GRANULARITY_QUARTER) == '2026-Q2'
    assert _period_key('2026-07-01', GRANULARITY_QUARTER) == '2026-Q3'
    assert _period_key('2026-10-01', GRANULARITY_QUARTER) == '2026-Q4'
    assert _period_key('2026-12-31', GRANULARITY_QUARTER) == '2026-Q4'


def test_季键与月键同长但可正则区分():
    """季键 `2026-Q1` 与月键 `2026-01` 都是 7 字符——前端必须按
    `\\d{4}-\\d{2}` 判月键，绝不能靠「长度 == 7」（#875 扩粒度的撞车点）。"""
    assert len(_period_key('2026-01-01', GRANULARITY_MONTH)) == 7
    assert len(_period_key('2026-01-01', GRANULARITY_QUARTER)) == 7
    assert _period_key('2026-01-01', GRANULARITY_MONTH) != _period_key('2026-01-01', GRANULARITY_QUARTER)


def test_周季粒度是同一条日序列的切法_区间合计恒等(db, make_position, make_transaction):
    """周/季视图不得另起算法：其期间值必须与日视图同区间合计完全相等。"""
    _seed_跨月收益(db, make_position, make_transaction)
    day = build_daily_pnl_series(db, 1, '2026-01-28', '2026-02-03')
    week = build_pnl_series(db, 1, '2026-01-28', '2026-02-03', granularity=GRANULARITY_WEEK)
    quarter = build_pnl_series(db, 1, '2026-01-28', '2026-02-03', granularity=GRANULARITY_QUARTER)

    # 1/28~2/3 横跨 2026-W05 与 2026-W06 两周（1/28 周三、2/2 周一）
    week_keys = [p['period'] for p in week['periods']]
    assert week_keys == ['2026-W05', '2026-W06']
    # 周期间合计 == 区间合计（口径唯一）
    week_total = sum(p['pnl'] for p in week['periods'])
    assert week_total == pytest.approx(day['month_total'], abs=0.01)

    # 1/28~2/3 全落在 2026-Q1
    assert [p['period'] for p in quarter['periods']] == ['2026-Q1']
    assert quarter['periods'][0]['pnl'] == pytest.approx(day['month_total'], abs=0.01)

    # 聚合下推：期间视图不回日明细
    assert week['days'] == [] and quarter['days'] == []
    assert week['granularity'] == GRANULARITY_WEEK
    assert quarter['granularity'] == GRANULARITY_QUARTER


# ─────────────────────────────────────────────────────────────────────────────
# 建仓日口径（2026-11-04，D77）
# ─────────────────────────────────────────────────────────────────────────────


def test_建仓日按买入成本计入当日盈亏(db, make_position, make_transaction):
    """建仓当天也要算收益：今天买的，今天涨跌就是今天的。

    前值水平值是「未持有」的 0 ⇒ `level = 市值 − 买入成本`，
    建仓日收益 = (当日净值 − 买入价) × 份额。
    旧实现把整笔剔除并强制 0，这笔钱要等卖出那天才以已实现形式出现（归期错误）。
    """
    d1 = dt.date(2026, 1, 5)  # 建仓前一日
    d2 = dt.date(2026, 1, 6)  # 建仓日

    pos = make_position(symbol='000088', name='当日建仓', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d2,
        symbol='000088',
    )
    _add_nav(db, '000088', d1, 1.0)
    _add_nav(db, '000088', d2, 1.1)

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-07')

    assert _state_of(result, d1) == STATE_NO_POSITION
    assert _state_of(result, d2) == STATE_UPDOWN, '建仓日有真实浮动，不是 zero'
    # (1.1 − 1.0) × 1000 = +100，相对买入价起算
    assert _pnl_of(result, d2) == pytest.approx(100.0, abs=0.01)


def test_建仓日成本缺失时仍剔除收益(db, make_position, make_transaction):
    """成本未回填（`avg_price=0`）时，建仓日必须退回剔除。

    否则 `level = 市值 − 0 = 整笔市值`，买入金额会被当成当天盈利
    （1/5 实测过的假盈亏）。判据是 `_has_usable_cost`，值与状态共用同一条。
    """
    d1 = dt.date(2026, 1, 5)
    d2 = dt.date(2026, 1, 6)

    pos = make_position(symbol='000089', name='成本缺失', quantity=1000, avg_price=0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d2,
        symbol='000089',
    )
    _add_nav(db, '000089', d1, 1.0)
    _add_nav(db, '000089', d2, 1.1)

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-07')

    assert _state_of(result, d2) == STATE_ZERO
    assert _pnl_of(result, d2) == 0, '成本不可用时不得把整笔市值算成收益'


def test_期间收益率分母取上一期间末净资产(db, make_position, make_transaction):
    """首期间的分基线是「区间前一天」，由 build_pnl_series 多取的那一天提供。"""
    _seed_跨月收益(db, make_position, make_transaction)
    feb = build_pnl_series(db, 1, '2026-02-01', '2026-02-09', granularity=GRANULARITY_MONTH)
    period = feb['periods'][0]

    # 基线日 1/31：1000 份 × 1.2 元 = 1200 元；2 月盈亏 +100 ⇒ 100/1200 = 8.33%
    assert period['rate'] == pytest.approx(8.33, abs=0.01)
    assert period['net_worth'] == pytest.approx(1300.0, abs=0.01)
    # 多取的基线日不计入区间合计，也不出现在输出里
    assert feb['start_date'] == '2026-02-01'
    assert feb['month_total'] == pytest.approx(100.0, abs=0.01)


def test_无价格序列的期间pnl为None而非零(db, make_position):
    """「缺数据绝不可画成 0」这条红线在聚合层同样成立。"""
    make_position(
        symbol='ZH0001',
        name='银行理财',
        quantity=0,
        avg_price=0,
        asset_type='portfolio',
        valuation_mode='balance',
        market_value_override=Money.yuan_to_cents(50000),
    )
    res = build_pnl_series(db, 1, '2026-01-01', '2026-01-31', granularity=GRANULARITY_MONTH)
    period = res['periods'][0]

    assert period['state'] == STATE_NO_PRICE
    assert period['pnl'] is None
    assert period['rate'] is None
    assert res['has_any_price'] is False


def test_周末为主的整月不会被聚合判成数据不全(db, make_position, make_transaction):
    """周末本来就是 closed，聚合时不应把它算作「数据断档」的证据。"""
    _seed_跨月收益(db, make_position, make_transaction)
    jan = build_pnl_series(db, 1, '2026-01-28', '2026-01-31', granularity=GRANULARITY_MONTH)
    # 1/31 是周六，state=closed，但整个期间仍有可算日 ⇒ 期间必须出数
    assert jan['periods'][0]['state'] == STATE_UPDOWN
    assert jan['periods'][0]['pnl'] == pytest.approx(200.0, abs=0.01)


def test_日粒度不产出期间列表(db, make_position, make_transaction):
    """day 粒度的逐日明细即 `days`，再聚一份期间是同义反复。"""
    _seed_跨月收益(db, make_position, make_transaction)
    res = build_pnl_series(db, 1, '2026-01-28', '2026-01-31', granularity=GRANULARITY_DAY)

    assert res['granularity'] == GRANULARITY_DAY
    assert res['periods'] == []
    assert len(res['days']) == 4  # 日粒度仍然回逐日明细


def test_非法粒度抛值错误(db):
    with pytest.raises(ValueError):
        build_pnl_series(db, 1, '2026-01-01', '2026-01-31', granularity='hour')


# ── 净值查询必须按持有代码过滤（#1925 性能根因的防回潮锚点）─────────────────


def test_空代码集合直接返回空_不退化成查全库(db):
    """空 targets 的语义是「跳过」，不是「全表」（AGENTS.md 数据策略硬约束 §3）。"""
    db.add(DailyWorth(fund_code='999999', date=dt.date(2026, 1, 5), unit_nav=1.0))
    db.commit()
    assert _collect_fund_nav(db, dt.date(2026, 1, 1), dt.date(2026, 1, 31), set()) == {}


def test_净值查询只取指定代码(db):
    """回潮成「只按日期查」= 把全市场 754 万行捞进内存（实测 13.7s）。"""
    db.add(DailyWorth(fund_code='000001', date=dt.date(2026, 1, 5), unit_nav=1.0))
    db.add(DailyWorth(fund_code='110011', date=dt.date(2026, 1, 5), unit_nav=2.0))
    db.commit()

    got = _collect_fund_nav(db, dt.date(2026, 1, 1), dt.date(2026, 1, 31), {'000001'})

    assert set(got) == {'000001'}
    assert '110011' not in got
    assert got['000001'][dt.date(2026, 1, 5)] == Money.yuan_to_price_units(1.0)


def test_断档日仍推进差分基准(db, make_position, make_transaction):
    """#1917 的 A 方案核心守卫：**基准无条件推进**，与「能否出数」解耦。

    这是消灭「同一日在不同区间得不同盈亏」的唯一关键。旧行为「数据不全就不写基准」
    会让基准冻结在更早的日子 ⇒ 释放那天的差分跨越不连续的几天 ⇒ 实测真实库
    2026-09-19（周六，全市场休市）报出 4756.40，而它真实值是 0.00；同一日在小区间
    里因起点不同、基准推进次数不同，答案是 0.00。

    本例构造「断档两天后恢复」：d4 的盈亏必须只反映 d3→d4 这一天，
    绝不能把断档期间（或更早）的涨跌一次性算进来。
    """
    d1 = dt.date(2026, 1, 5)
    d2 = dt.date(2026, 1, 6)
    d3 = dt.date(2026, 1, 7)
    d4 = dt.date(2026, 1, 8)

    a = make_position(symbol='000091', name='全程有价', quantity=1000, avg_price=1.0, asset_type='fund')
    b = make_position(symbol='000092', name='断档两天', quantity=1000, avg_price=1.0, asset_type='fund')
    for pos, sym in ((a, '000091'), (b, '000092')):
        make_transaction(
            position_id=pos.id,
            ledger_id=pos.ledger_id,
            txn_type='buy',
            quantity=1000,
            price=1.0,
            confirm_date=dt.date(2025, 12, 1),
            symbol=sym,
        )
    # A 逐日有价；B 仅 d1 有，d2/d3 断档，d4 恢复
    _add_nav(db, '000091', d1, 1.0)
    _add_nav(db, '000091', d2, 1.1)
    _add_nav(db, '000091', d3, 1.2)
    _add_nav(db, '000091', d4, 1.2)
    _add_nav(db, '000092', d1, 1.0)
    _add_nav(db, '000092', d4, 1.0)

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-09')

    # d2/d3 部分断档 ⇒ partial，且**仍出数**（A 方案：断档那几笔对称抵消）
    for day in (d2, d3):
        assert _state_of(result, day) == STATE_PARTIAL, f'{day} 应标 partial'
        assert _pnl_of(result, day) is not None, f'{day} 应出数'

    # 关键：A 在 d4 的净值与 d3 相同 ⇒ d4 的真实盈亏是 0。
    # 若基准冻结在 d1/d2，d4 就会报出一个累积的假值。
    assert _pnl_of(result, d4) == pytest.approx(0.0, abs=0.01), (
        f'd4 应为 0（净值未变），实得 {_pnl_of(result, d4)} —— 基准可能冻结了'
    )


def test_同一日在不同区间下必须得到相同结果(db, make_position, make_transaction):
    """**核心不变量**（#1917）：日盈亏只依赖该日及其前一日，不依赖查询区间。

    实测缺陷：2026-09-19 在整月区间得 4756.40、在小区间得 0.00——
    同一笔数据的两个答案。根因是「数据不全就不写基准」的旧判据让基准日不推进，
    次日差分跨越不连续的两天，而能推进几步取决于区间起点。
    """
    d1 = dt.date(2026, 1, 5)
    d2 = dt.date(2026, 1, 6)
    d3 = dt.date(2026, 1, 7)
    d4 = dt.date(2026, 1, 8)

    a = make_position(symbol='000081', name='稳定有价', quantity=1000, avg_price=1.0, asset_type='fund')
    b = make_position(symbol='000082', name='断档后恢复', quantity=1000, avg_price=1.0, asset_type='fund')
    for pos, sym in ((a, '000081'), (b, '000082')):
        make_transaction(
            position_id=pos.id,
            ledger_id=pos.ledger_id,
            txn_type='buy',
            quantity=1000,
            price=1.0,
            confirm_date=dt.date(2025, 12, 1),
            symbol=sym,
        )
    _add_nav(db, '000081', d1, 1.0)
    _add_nav(db, '000081', d2, 1.1)
    _add_nav(db, '000081', d3, 1.2)
    _add_nav(db, '000082', d1, 1.0)
    _add_nav(db, '000082', d3, 1.05)

    wide = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-09')
    narrow = build_daily_pnl_series(db, family_id=1, start_date='2026-01-06', end_date='2026-01-09')

    for day in (d2, d3, d4):
        assert _state_of(wide, day) == _state_of(narrow, day), (
            f'{day} 状态随区间变化：整月={_state_of(wide, day)} 小区间={_state_of(narrow, day)}'
        )
        assert _pnl_of(wide, day) == _pnl_of(narrow, day), (
            f'{day} 盈亏随区间变化：整月={_pnl_of(wide, day)} 小区间={_pnl_of(narrow, day)}'
        )


# ─────────────────────────────────────────────────────────────────────────────
# #1942 ②：区间收益率（前端「金额 / 收益率」切换的合计行数据源）
# ─────────────────────────────────────────────────────────────────────────────


def test_区间收益率的分母是区间前一天净资产(db, make_position, make_transaction):
    """#1942 ②：`range_rate` = 区间盈亏 ÷ **区间前一天**净资产，日 / 月两条路径同值。

    区间取 1/30~2/9（跨月）：基准日前一天 1/29 净资产 = 1000 份 × 1.1 = 1100 元，
    区间盈亏 = 1/30 的 +100 与 2/2 的 +100 ⇒ 200/1100 = 18.18%。
    日粒度的 `days` 与月粒度的 `periods` 必须给出同一个数——否则
    「金额 / 收益率」一切换就随粒度变形。

    **前提：基准日（区间前一天）必须取得到价格**。少了它，首个区间日会把
    累计浮盈当成当日盈亏（真实库实测 2026-06 单月合计虚增 8115.71，见 #1953），
    那是另一个缺陷，不在本用例的表达范围内。
    """
    _seed_跨月收益(db, make_position, make_transaction)

    day = build_daily_pnl_series(db, 1, '2026-01-30', '2026-02-09')
    month = build_pnl_series(db, 1, '2026-01-30', '2026-02-09', granularity=GRANULARITY_MONTH)

    assert day['range_rate'] == pytest.approx(18.18, abs=0.01)
    assert month['range_rate'] == pytest.approx(18.18, abs=0.01)
    # 首期间（1/30~1/31，+100）的 `rate` 与区间收益率同分母 ⇒ 也必须一致
    assert month['periods'][0]['rate'] == pytest.approx(9.09, abs=0.01)


def test_无持仓时区间收益率为None(db):
    """空载荷的 `range_rate` 必须是 None——前端据此显示「—」，不能显示 0.00%。"""
    res = build_daily_pnl_series(db, family_id=1, start_date='2026-01-01', end_date='2026-01-31')

    assert res['range_rate'] is None
    assert res['month_total'] == 0.0


def test_整段无可算日时区间收益率为None而非零(db, make_position):
    """#1942 ②：「不可算」与「零收益」必须分开（「缺数据绝不画成 0」的红线）。

    balance 模式持仓有市值、无日估值序列 ⇒ 整段无可算日。此时 `month_total` 本就是
    0 元（无可算日），若再顺手报一个 0.00% 的区间收益率，会被读成
    「这段时间没涨没跌」——而真相是「这段时间算不出来」。
    """
    make_position(
        symbol='ZH0003',
        name='银行理财',
        quantity=0,
        avg_price=0,
        asset_type='portfolio',
        valuation_mode='balance',
        market_value_override=Money.yuan_to_cents(50000),
    )

    res = build_pnl_series(db, 1, '2026-01-01', '2026-01-31', granularity=GRANULARITY_MONTH)

    assert res['periods'][0]['state'] == STATE_NO_PRICE
    assert res['range_rate'] is None


def test_区间前一天为非交易日时单月与宽区间逐日相等(db, make_position, make_transaction):
    """#1953 回归：区间前一天（scan_start）落在非交易日/无净值时，首个区间日不得
    把整笔累计浮盈吞成当日盈亏；同一批日期在「单月区间」与「宽区间」下必须逐日相等。

    构造：基金 1/2 建仓（cost 1.0），5/29 起净值 1.2（已涨 20%），5/31 周日无净值；
    宽区间 scan_start=4/30 补 4/30 nav 使其有价。修复前，单月区间的 scan_start=5/31
    价格窗口不含 5/29，回填取不到价 ⇒ prev_total_pnl 低估 ⇒ 6/1 把累计浮盈当当日盈亏，
    与宽区间 6/1 不一致（单月合计虚增，违反区间无关性）；修复后两者逐日相等。
    """
    pos = make_position(symbol='000001', name='测试基金', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=dt.date(2026, 1, 2),
        symbol='000001',
    )
    # 净值：4/30=1.2（宽区间基准日有价）、5/29=1.2（单月区间可回填到的最后价）、
    # 6/1~6/3=1.2；5/31 周日刻意不加（区间前一天无净值，正是 #1953 触发条件）
    for nav_date in (
        dt.date(2026, 4, 30),
        dt.date(2026, 5, 29),
        dt.date(2026, 6, 1),
        dt.date(2026, 6, 2),
        dt.date(2026, 6, 3),
    ):
        _add_nav(db, '000001', nav_date, 1.2)

    single = build_daily_pnl_series(db, family_id=1, start_date='2026-06-01', end_date='2026-06-03')
    wide = build_daily_pnl_series(db, family_id=1, start_date='2026-05-01', end_date='2026-06-03')

    for day in (dt.date(2026, 6, 1), dt.date(2026, 6, 2), dt.date(2026, 6, 3)):
        s = _pnl_of(single, day)
        w = _pnl_of(wide, day)
        assert s is not None and w is not None, f'{day} 两区间都应可算'
        assert s == w, f'{day} 单月({s})与宽区间({w})应逐日相等（#1953 区间无关性）'


# ── #2277 第三轮：场内停牌冻结在最后成交价 ─────────────────────────────────


def test_场内停牌冻结在最后成交价而非消失(db, make_position, make_transaction):
    """#2277：场内标的停牌期间价格冻结在最后成交价，市值不消失、状态不 partial。

    真实库 SH601198 自 2026-09-14 停牌，修复前两个症状：
    1. 前值回填窗（7 天）耗尽后 `_price_for` 返回 None ⇒ 持仓市值从总额里
       整个消失，翻转日的差分吞一次性假跳变（浮盈凭空蒸发）；
    2. 无真报价的每一天都进缺席集合 ⇒ 整月 partial，观感「9 月数据永远
       不完整」——而停牌是市场事实，不是数据缺口。
    修复后：场内取价 = ≤ 当日的最后已知价（bisect，无回看上限）；有价格
    水平的场内标的恒判「在场」。
    """
    from app.domains.price_history.models import PriceHistory
    from app.domains.securities.models import Security

    sec = Security(symbol='SH600100', name='停牌测试股', market='CN_A', type='stock')
    db.add(sec)
    db.commit()

    mon, tue, wed, thu, fri = (
        dt.date(2026, 1, 12),
        dt.date(2026, 1, 13),
        dt.date(2026, 1, 14),
        dt.date(2026, 1, 15),
        dt.date(2026, 1, 16),
    )
    pos = make_position(symbol='SH600100', name='停牌测试股', quantity=1000, avg_price=10.0, asset_type='stock')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=10.0,
        confirm_date=mon,
        symbol='SH600100',
    )
    # 报价只到周二：周三起停牌
    db.add(PriceHistory(security_id=sec.id, symbol='SH600100', trade_date=mon, close=10.0))
    db.add(PriceHistory(security_id=sec.id, symbol='SH600100', trade_date=tue, close=10.2))
    db.commit()

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-12', end_date='2026-01-16')

    assert _pnl_of(result, tue) == 200.0, f'周二应有 0.2×1000=200 收益，实得 {_pnl_of(result, tue)}'
    for day in (wed, thu, fri):
        state = _state_of(result, day)
        assert state == STATE_ZERO, f'{day} 停牌冻结日应按 0 收益出数（zero），实得 {state}'
        assert _pnl_of(result, day) == 0, f'{day} 冻结价 ⇒ 日盈亏 0，实得 {_pnl_of(result, day)}'


def test_场内停牌跨窗口仍按锚点冻结出数(db, make_position, make_transaction):
    """锚点路径：查询窗口内一条报价都没有（停牌已超取价窗口），持仓市值
    必须仍按窗口前最后一条报价冻结——不得从总额里消失、不得报 no_price。"""
    from app.domains.price_history.models import PriceHistory
    from app.domains.securities.models import Security

    sec = Security(symbol='SZ000200', name='长期停牌股', market='CN_A', type='stock')
    db.add(sec)
    db.commit()

    mon, tue = dt.date(2026, 1, 12), dt.date(2026, 1, 13)
    pos = make_position(symbol='SZ000200', name='长期停牌股', quantity=1000, avg_price=10.0, asset_type='stock')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=10.0,
        confirm_date=mon,
        symbol='SZ000200',
    )
    db.add(PriceHistory(security_id=sec.id, symbol='SZ000200', trade_date=mon, close=10.0))
    db.add(PriceHistory(security_id=sec.id, symbol='SZ000200', trade_date=tue, close=10.5))
    db.commit()

    # 窗口 01-26~30：报价全部落在窗口外（fetch_start=01-17 之后无任何行）
    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-26', end_date='2026-01-30')

    for day in (dt.date(2026, 1, 26), dt.date(2026, 1, 30)):
        state = _state_of(result, day)
        assert state == STATE_ZERO, f'{day} 停牌冻结日应出 0 收益（zero），实得 {state}'
        assert _pnl_of(result, day) == 0


def test_国庆长假后场外净值沿用前值_不归零(db, make_position, make_transaction):
    """#2733：国庆 8 天假超过旧的 7 天回填窗 ⇒ 假后首日场外持仓市值被算成 0。

    真实库实测 2025-10-08 净值 −8,458.78、次日 +8,870.50 反弹。根因是场外仍走
    `_price_for` 的 7 天硬回填窗（场内 #2277 早已改成「≤ 当日的最后已知价」）。
    修复后取价统一走最后已知价，**是否陈旧改按开盘日距离判定**：长假里一个开盘日
    都没有 ⇒ 不算陈旧；真停更 5 个开盘日 ⇒ 照旧落回 `no_price`
    （见 `test_pnl_snapshot_store.py::test_净值停更后沿用到期_之后正确判为no_price`）。

    这一段就是本卡的**反向探针**：把 `_is_stale` / `last_known` 换回旧的 7 天
    自然日回填窗，`worth_of(2025-10-08)` 会掉成 0.0 与本用例转红。
    """
    buy_day = dt.date(2025, 9, 25)
    pos = make_position(symbol='000001', name='长假测试基金', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=buy_day,
        symbol='000001',
    )
    _add_nav(db, '000001', dt.date(2025, 9, 29), 1.0)
    _add_nav(db, '000001', dt.date(2025, 9, 30), 1.0)  # 长假前最后一个净值
    _add_nav(db, '000001', dt.date(2025, 10, 9), 1.1)  # 假后首日才更新，涨 10%
    _add_nav(db, '000001', dt.date(2025, 10, 10), 1.1)

    result = build_daily_pnl_series(db, 1, '2025-10-01', '2025-10-14')

    def worth_of(day):
        return next(x['net_worth'] for x in result['days'] if x['date'] == day.isoformat())

    holiday = dt.date(2025, 10, 8)  # 长假最后一天（休市）
    assert worth_of(holiday) == 1000.0, '长假期间应沿用 9/30 的净值，市值不得归零'
    assert _state_of(result, holiday) == STATE_CLOSED

    first_day_back = dt.date(2025, 10, 9)
    assert _pnl_of(result, first_day_back) == 100.0, '假后首日才是真涨：1000 份 ×（1.1 − 1.0）'
    assert _state_of(result, first_day_back) == STATE_UPDOWN


def _worth_of(result, day):
    return next((d['net_worth'] for d in result['days'] if d['date'] == day.isoformat()), 'NO_ROW')


def test_有持仓但一笔都取不到价_净资产为None而非0(db, make_position):
    """#2733 C：净资产 0 只表示「当天没持仓」，不能同时表示「算不出来」。

    旧实现里 `day_net_worth` 从 0 起累加，一笔都加不上去时仍是 0 ⇒ 净值曲线
    掉到地板再弹回。本用例是**反向探针**：把 row 的 net_worth 改回恒写
    `day_net_worth`，这里立刻从 None 变成 0.0 而转红。
    """
    make_position(
        symbol='ZH0001',
        name='银行理财',
        quantity=0,
        avg_price=0,
        asset_type='portfolio',
        valuation_mode='balance',
        market_value_override=Money.yuan_to_cents(50000),
    )

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-07')

    for day in (dt.date(2026, 1, 5), dt.date(2026, 1, 6), dt.date(2026, 1, 7)):
        assert _state_of(result, day) == STATE_NO_PRICE
        # 有仓位（份额/估值都在），只是取不到价 ⇒ 净值未知，不是 0 元
        assert _worth_of(result, day) is None, f'{day} 有持仓却零贡献时必须报 None；0.00 会被读成「账户归零」'


def test_当天没有持仓时净资产仍为0(db, make_position, make_transaction):
    """对照组：真正没有持仓的日子（建仓前）净资产就是 0，不能被 NULL 吞掉。

    这一条守的是 C 的**边界**——修「假归零」很容易顺手把「真 0」也改没了，
    那会让「开户但还没买」的区间在图上凭空消失。
    """
    d_buy = dt.date(2026, 1, 8)
    pos = make_position(symbol='000001', name='测试基金', quantity=1000, avg_price=1.0, asset_type='fund')
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d_buy,
        symbol='000001',
    )
    _add_nav(db, '000001', d_buy, 1.0)

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-09')

    before = dt.date(2026, 1, 6)  # 建仓前
    assert _state_of(result, before) == STATE_NO_POSITION
    assert _worth_of(result, before) == 0.0, '没持仓时的 0 是真值，不是缺数据'

    after = dt.date(2026, 1, 8)
    assert _worth_of(result, after) == 1000.0, '有价的持仓日照常给出市值'


# ─────────────────────────────────────────────────────────────────────────────
# 快照锚点（2026-11-04，源「账户页基金 30 万、首页十几万」）
# ─────────────────────────────────────────────────────────────────────────────


def test_快照锚点份额计入日历市值与收益(db, make_position):
    """导入的当前持仓（只有快照、没有买入流水）必须计入市值与收益。

    `positions.quantity` = `snapshot_quantity + Σ(锚点后流水)`，而 `_as_of_shares`
    曾只累计流水 ⇒ 快照型持仓份额恒为 0，日历 / 首页整笔不计市值。真实库实测：
    账户页基金 30 万+、首页只十几万，差额全是这类持仓。
    """
    d1 = dt.date(2026, 1, 5)
    d2 = dt.date(2026, 1, 6)

    pos = make_position(symbol='000090', name='快照持仓', quantity=1000, avg_price=1.0, asset_type='fund')
    pos.snapshot_quantity = Money.shares_to_min_unit(1000)
    pos.snapshot_avg_price = Money.yuan_to_price_units(1.0)
    pos.snapshot_date = d1
    db.commit()

    _add_nav(db, '000090', d1, 1.0)
    _add_nav(db, '000090', d2, 1.1)

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-07')

    assert _state_of(result, d2) == STATE_UPDOWN
    assert _worth_of(result, d2) == pytest.approx(1100.0, abs=0.01), '快照份额必须计入市值'
    # 常日按快照成本起算：d1 = 0（建仓日），d2 = +100
    assert _pnl_of(result, d2) == pytest.approx(100.0, abs=0.01)


def test_锚点日及之前的流水不重复计份额(db, make_position, make_transaction):
    """锚点日（含）之前的流水已被快照包含，不能再加一遍。

    重复计就是 012708「精确 2 倍」那个老病：快照已有 1000 份，
    同日确认的买入流水再 +1000 ⇒ 2000 份，市值凭空翻倍。
    """
    d1 = dt.date(2026, 1, 5)
    d2 = dt.date(2026, 1, 6)

    pos = make_position(symbol='000091', name='快照+同日流水', quantity=1000, avg_price=1.0, asset_type='fund')
    pos.snapshot_quantity = Money.shares_to_min_unit(1000)
    pos.snapshot_avg_price = Money.yuan_to_price_units(1.0)
    pos.snapshot_date = d1
    db.commit()

    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d1,
        symbol='000091',
    )
    _add_nav(db, '000091', d1, 1.0)
    _add_nav(db, '000091', d2, 1.0)

    result = build_daily_pnl_series(db, family_id=1, start_date='2026-01-05', end_date='2026-01-07')

    assert _worth_of(result, d2) == pytest.approx(1000.0, abs=0.01), '锚点日流水不得重复计份额'
    assert _pnl_of(result, d2) == pytest.approx(0.0, abs=0.01)


def test_已清仓账户历史区间仍算出每日收益(db, make_position, make_transaction):
    """清仓是账户终态，不是收益作废：历史区间必须仍能看到当日盈亏。

    真库账户 26（招商证券）形态：112 条 cleared 持仓、594 笔流水、末笔
    2024-06-20。改动前账户级日历在任何区间都返回空载荷，历史收益全不可见。
    """
    d1 = dt.date(2024, 1, 8)
    d2 = dt.date(2024, 1, 12)
    pos = make_position(
        symbol='000092',
        name='已清仓基金',
        quantity=0,
        avg_price=1.0,
        asset_type='fund',
        ownership_status='cleared',
        account_name='清仓账户',
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d1,
        symbol='000092',
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='sell',
        quantity=1000,
        price=1.1,
        confirm_date=d2,
        symbol='000092',
    )
    _add_nav(db, '000092', d1, 1.0)
    _add_nav(db, '000092', dt.date(2024, 1, 10), 1.05)
    _add_nav(db, '000092', d2, 1.1)

    kwargs = dict(family_id=1, start_date='2024-01-08', end_date='2024-01-15')
    result = build_daily_pnl_series(db, ledger_id=pos.ledger_id, **kwargs)
    family = build_daily_pnl_series(db, **kwargs)

    assert result['coverage']['total_positions'] == 1, '历史区间必须纳入已清仓持仓'
    assert result['first_txn_date'] == '2024-01-08'
    assert _pnl_of(result, dt.date(2024, 1, 10)) is not None, '历史每日收益不能是 NULL'
    assert _state_of(result, dt.date(2024, 1, 10)) in (STATE_UPDOWN, STATE_ZERO, STATE_PARTIAL)
    assert _state_of(result, dt.date(2024, 1, 15)) == STATE_NO_POSITION, '清仓后不得继续产生假盈亏'
    assert family['month_total'] == pytest.approx(result['month_total']), '#1916 家庭级 = Σ账户级'


def test_已清仓账户当期空载荷仍带投资起点(db, make_position, make_transaction):
    """看当期时不该纳入早年清完的持仓，但年视图要靠 first_txn_date 展开到历史。"""
    d1 = dt.date(2024, 1, 5)
    pos = make_position(
        symbol='000093',
        name='早年清仓基金',
        quantity=0,
        avg_price=1.0,
        asset_type='fund',
        ownership_status='cleared',
        account_name='早年账户',
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d1,
        symbol='000093',
    )

    result = build_daily_pnl_series(
        db,
        family_id=1,
        start_date='2026-11-01',
        end_date='2026-11-09',
        ledger_id=pos.ledger_id,
    )

    assert result['days'] == []
    assert result['has_any_price'] is False
    assert result['first_txn_date'] == '2024-01-05', '年视图据此展开到投资以来'


def test_投资起点不随请求区间漂移(db, make_position, make_transaction):
    """年视图是「投资以来」：冷启动当月与历史区间必须回同一个 first_txn_date。

    真库副本实测：旧实现从本次 `positions` 归组取最小值，历史复盘让
    `positions` 随 start 裁剪 ⇒ 当月回 2021-06-01、年视图回 2020-08-28，
    前端按当月那个展开年视图就会丢掉 2020 年。
    """
    d1 = dt.date(2020, 8, 28)
    d2 = dt.date(2024, 6, 20)
    pos = make_position(
        symbol='000094',
        name='跨年清仓基金',
        quantity=0,
        avg_price=1.0,
        asset_type='fund',
        ownership_status='cleared',
        account_name='跨年账户',
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d1,
        symbol='000094',
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='sell',
        quantity=1000,
        price=1.1,
        confirm_date=d2,
        symbol='000094',
    )

    cold = build_daily_pnl_series(
        db,
        family_id=1,
        start_date='2026-11-01',
        end_date='2026-11-09',
        ledger_id=pos.ledger_id,
    )
    hist = build_daily_pnl_series(
        db,
        family_id=1,
        start_date='2020-01-01',
        end_date='2020-12-31',
        ledger_id=pos.ledger_id,
    )

    assert cold['first_txn_date'] == '2020-08-28'
    assert hist['first_txn_date'] == cold['first_txn_date']


def test_有可算日判据不把partial当成空态():
    """全区间 partial 但照常出数时，旧判据（只看 updown/zero）会误报空态。

    真库副本实测：物化缓存命中时 243 天全被判 partial，has_any_price=False
    ⇒ 前端把有数字的日历整卡替换成空态占位。
    """
    from app.services.pnl.pnl_calendar import _has_computable_days

    days = [
        {'date': '2026-01-06', 'state': STATE_PARTIAL, 'daily_pnl': 100.0},
        {'date': '2026-01-07', 'state': STATE_PARTIAL, 'daily_pnl': 0.0},
    ]
    assert _has_computable_days(days) is True, 'partial 照常出数，不该整卡空态'

    no_data = [
        {'date': '2026-01-06', 'state': STATE_CLOSED, 'daily_pnl': None},
        {'date': '2026-01-07', 'state': STATE_NO_PRICE, 'daily_pnl': None},
    ]
    assert _has_computable_days(no_data) is False, '缺数据态仍应走空态，绝不补 0'


def test_清仓当日不再记成反向假亏损(db, make_position, make_transaction):
    """清仓持仓的水平值必须保留「已实现 − 买入费」，否则清仓当天反向记一次亏损。

    旧实现 `held_shares <= 0` 直接 `continue`：清仓当日该持仓从
    `市值 − 成本 + 已实现` 整段退出水平值，差额被差分记成**当日亏损**，
    方向与该笔已实现完全相反。账户里还有别的持仓时（`day_held_count > 0`）
    这笔记错直接进当日合计——真库账本 26 的 15 个清仓日全是这种形态，
    最终各年合计精确抵消为 0（流水 realized ¥21,040.38，日历合计 ¥0.00，
    而「累计盈亏」是 +¥20,846.55）。所以这里刻意放一笔**不清仓**的底仓：
    只有它在场，清仓日的差分才会被真正写出来，否则整账户清完会落到
    `no_position` 把数藏起来，测不到这条路径。
    """
    d1 = dt.date(2024, 3, 1)
    d2 = dt.date(2024, 3, 5)
    d3 = dt.date(2024, 3, 8)

    closed = make_position(
        symbol='000101',
        name='清仓基金',
        quantity=0,
        avg_price=1.0,
        asset_type='fund',
        ownership_status='cleared',
        account_name='元旦账户',
    )
    # 底仓：全程持有、净值不变 ⇒ 任何非零日盈亏都只能来自上面那笔清仓
    holder = make_position(
        symbol='000102',
        name='底仓基金',
        quantity=100,
        avg_price=10.0,
        asset_type='fund',
        account_name='元旦账户',
    )
    make_transaction(
        position_id=holder.id,
        ledger_id=holder.ledger_id,
        txn_type='buy',
        quantity=100,
        price=10.0,
        confirm_date=d1,
        symbol='000102',
    )
    make_transaction(
        position_id=closed.id,
        ledger_id=closed.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d1,
        symbol='000101',
    )
    # 分两次卖：第一笔留下 500 份浮盈，第二笔才清空——差值里同时含
    # 「当日涨跌」与「已实现」，只清一次的话两者会互相抵消，测不出方向错误。
    make_transaction(
        position_id=closed.id,
        ledger_id=closed.ledger_id,
        txn_type='sell',
        quantity=500,
        price=1.1,
        realized_pnl=5000,
        confirm_date=d2,
        symbol='000101',
    )
    make_transaction(
        position_id=closed.id,
        ledger_id=closed.ledger_id,
        txn_type='sell',
        quantity=500,
        price=1.1,
        realized_pnl=5000,
        confirm_date=d3,
        symbol='000101',
    )
    for symbol, nav in (('000101', 1.0), ('000102', 10.0)):
        _add_nav(db, symbol, d1, nav)
    _add_nav(db, '000101', d2, 1.1)
    _add_nav(db, '000101', d3, 1.1)
    _add_nav(db, '000102', d2, 10.0)
    _add_nav(db, '000102', d3, 10.0)

    result = build_daily_pnl_series(
        db,
        family_id=1,
        start_date='2024-03-01',
        end_date='2024-03-08',
        ledger_id=closed.ledger_id,
    )

    assert _pnl_of(result, d2) == pytest.approx(100.0, abs=0.01), '卖出日应记当日涨跌 + 已实现'
    assert _pnl_of(result, d3) == pytest.approx(0.0, abs=0.01), '清仓当日不得出现反向亏损'
    assert result['month_total'] == pytest.approx(100.0, abs=0.01), '区间合计 = Σ 已实现'


def test_分红等非份额流水的已实现盈亏必须进日历(db, make_position, make_transaction):
    """分红不改变份额，但它的 `realized_pnl` 是「累计已实现」的一部分。

    旧实现在 `_as_of_shares` 里对非份额流水直接 `continue`，分红因此从未进过
    日历——合计永远比「累计盈亏」少一笔分红（真库账本 26 实测：29 笔分红
    realized 合计 ¥573.00）。清仓后再来的分红还额外覆盖状态链的「清仓当日」
    分支：账户已无份额，但那天的差分是真收益，不能判成 `no_position`。
    """
    d1 = dt.date(2024, 3, 1)
    d3 = dt.date(2024, 3, 8)
    d5 = dt.date(2024, 3, 15)

    pos = make_position(
        symbol='000103',
        name='分红基金',
        quantity=0,
        avg_price=1.0,
        asset_type='fund',
        ownership_status='cleared',
        account_name='分红账户',
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        confirm_date=d1,
        symbol='000103',
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='sell',
        quantity=1000,
        price=1.1,
        realized_pnl=10000,
        confirm_date=d3,
        symbol='000103',
    )
    # 清仓之后的现金分红：份额恒为 0，只有 realized 变化
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='dividend',
        quantity=0,
        price=0,
        amount=20.0,
        realized_pnl=2000,
        confirm_date=d5,
        symbol='000103',
    )
    _add_nav(db, '000103', d1, 1.0)
    _add_nav(db, '000103', d3, 1.1)

    result = build_daily_pnl_series(
        db,
        family_id=1,
        start_date='2024-03-01',
        end_date='2024-03-15',
        ledger_id=pos.ledger_id,
    )

    assert _pnl_of(result, d3) == pytest.approx(100.0, abs=0.01), '清仓当日应记已实现收益'
    assert _pnl_of(result, d5) == pytest.approx(20.0, abs=0.01), '分红必须进当日盈亏'
    assert _state_of(result, d5) == STATE_UPDOWN, '清仓后的分红日不能被判成 no_position'
    assert result['month_total'] == pytest.approx(120.0, abs=0.01), '合计 = 已实现 100 + 分红 20'
