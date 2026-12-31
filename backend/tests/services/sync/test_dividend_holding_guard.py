# backend/tests/services/sync/test_dividend_holding_guard.py
"""除息日持仓守卫 ``held_shares_on`` 回归：三态语义 + 金额取除息日净额。

两条实测故障（2026-12-08 真库普查）：

1. **SZ000568 2026-01-30 的分红在 2026-11-16 才被写入**，而它 2026-04-22 的
   买入流水 2026-11-30 才导入 —— 记录日早于首笔买入。旧实现
   ``if not events: return True`` 把「买入流水全在除息日之后」当成「没有份额
   证据」放行，于是 job 用 400 天窗口抓到的历史除息事件被按快照份额补记。
2. **012708 除息日 16626.44 份，金额却按今天的 5543.22 份算**（少记三分之二）。
   旧实现只返回布尔，金额仍取 ``position.quantity``。

本文件的回退探针（把修复改回去，对应用例必须转红）：
- ``held_shares_on`` 的 ``return 0 if rows else None`` 改回 ``return None``
  ⇒ ``test_all_flows_after_ex_date_returns_zero`` 与
  ``test_job_skips_dividend_before_first_buy`` 转红；
- 把 ``return 0 if rows else None`` 改成无条件 ``return 0``
  ⇒ ``test_no_share_evidence_returns_none`` 转红（纯快照持仓会被误判成未持有，
  吞掉真实分红）；
- 把 ``has_share_qty`` 判据改成 ``True`` ⇒
  ``test_amount_only_buy_without_shares_returns_none`` 转红（001010 形态：买入流水
  只有金额、没有份额，被误判成未持有）；
- job 里把 ``held_units`` 换回 ``p.quantity``
  ⇒ ``test_job_amount_uses_shares_at_ex_date`` 转红；
- 2026-12-18 起 dividend job 走买入证据闸门（``dividend_buy_evidence``）：
  ``test_job_skips_pure_snapshot_without_buy_flow`` 钉住「无买入流水不记分红」，
  把闸门去掉（回退到 ``p.quantity``）即转红——这正是 021180 的根因；
- 2026-12-26 锚点重置口径（快照锚点是基线、不是增量，真实案例 012708 p253 翻倍）：
  把 ``held_shares_on`` 里的锚点 ``net = delta`` 改回 ``net += delta``
  ⇒ ``test_anchor_resets_baseline_not_additive`` 与
  ``test_job_amount_not_doubled_by_snapshot_anchor`` 转红；
- 去掉 ``if not cleared`` 分支（锚点无条件重置）⇒
  ``test_anchor_after_clearing_flows_does_not_revive`` 转红（陈旧锚点复活已清仓持仓）。
"""

from datetime import date, timedelta
from decimal import Decimal

from app.core.money import Money
from app.services.sync.dividend_holding_guard import held_shares_on, was_held_on
from app.services.sync.jobs.dividend_split_job import DividendSplitSyncJob

# 相对日期：窗口上限 400 天，用「今天 - N 天」保证用例不会随时间过期。
EX = date.today() - timedelta(days=60)  # 除息日
BUY_BEFORE = date.today() - timedelta(days=90)  # 除息日之前建仓
BUY_AFTER = date.today() - timedelta(days=30)  # 除息日之后才建仓


def _make_position(make_position, **kwargs):
    kwargs.setdefault('symbol', 'SZ000568')
    kwargs.setdefault('name', '泸州老窖')
    kwargs.setdefault('account_name', '券商A')
    return make_position(**kwargs)


def _make_job(db, rows):
    class _NoAdapter:
        def fetch_stock_dividend(self, symbol):  # pragma: no cover - 只用 _events_to_records
            return []

    job = DividendSplitSyncJob(_NoAdapter(), db)
    job.stats = {'total': 0, 'success': 0, 'skipped': 0, 'failed': 0, 'errors': []}
    job._position_rows = lambda s: rows
    job._is_reinvest = lambda s: False
    return job


# ── 三态语义：None / 0 / > 0 ─────────────────────────────────────────────


def test_no_share_evidence_returns_none(db, make_position):
    """纯快照导入（无流水、无锚点）⇒ 无法判定，返回 None 让调用方沿用持仓现状。

    这是旧口径唯一还该保留的分支：E 账户只导快照时，本地没有任何份额流水，
    「查不到」不等于「当时没持有」，不能凭空证据吞掉真实分红。
    """
    p = _make_position(make_position, quantity=200)
    assert held_shares_on(db, p, EX) is None
    assert was_held_on(db, p, EX) is True


def test_all_flows_after_ex_date_returns_zero(db, make_position, make_transaction):
    """有买入流水、但全部晚于除息日 ⇒ 0（账本明确显示当时还没建仓）。

    SZ000568 的成因：券商快照先给了 200 股，历史买入流水后来才导入。
    """
    p = _make_position(make_position, quantity=200)
    make_transaction(p.id, p.ledger_id, txn_type='buy', quantity=200, price=50, confirm_date=BUY_AFTER, symbol=p.symbol)
    assert held_shares_on(db, p, EX) == 0
    assert was_held_on(db, p, EX) is False


def test_cleared_before_ex_date_returns_zero(db, make_position, make_transaction):
    """清仓在除息日之前 ⇒ 0（020106 的形态：持仓行仍 active 但份额已归零）。"""
    p = _make_position(make_position, quantity=0)
    make_transaction(
        p.id, p.ledger_id, txn_type='buy', quantity=100, price=10, confirm_date=BUY_BEFORE, symbol=p.symbol
    )
    make_transaction(
        p.id,
        p.ledger_id,
        txn_type='sell',
        quantity=100,
        price=10,
        confirm_date=BUY_BEFORE + timedelta(days=5),
        symbol=p.symbol,
    )
    assert held_shares_on(db, p, EX) == 0


def test_returns_shares_at_ex_date_not_today(db, make_position, make_transaction):
    """除息日 100 股、今天 200 股 ⇒ 返回 100 股（金额不得用今天的份额）。"""
    p = _make_position(make_position, quantity=200)
    make_transaction(
        p.id, p.ledger_id, txn_type='buy', quantity=100, price=10, confirm_date=BUY_BEFORE, symbol=p.symbol
    )
    make_transaction(p.id, p.ledger_id, txn_type='buy', quantity=100, price=10, confirm_date=BUY_AFTER, symbol=p.symbol)
    assert held_shares_on(db, p, EX) == Money.shares_to_min_unit(Decimal('100'))


def test_amount_only_buy_without_shares_returns_none(db, make_position, make_transaction):
    """买入流水有金额但 quantity=0（份额没记）⇒ 无法判定，返回 None。

    真库实测 001010：三条买入全是 amount 有值、quantity=0，持仓份额只来自 E 账户
    锚点。若把「流水全在除息日之后」一律判 0，就会把它的真实分红吞掉——这是本
    判据唯一要放行的形态。
    """
    p = _make_position(make_position, quantity=70.4)
    make_transaction(
        p.id, p.ledger_id, txn_type='buy', quantity=0, amount=11256.6, confirm_date=BUY_BEFORE, symbol=p.symbol
    )
    make_transaction(
        p.id, p.ledger_id, txn_type='buy', quantity=0, amount=11697.92, confirm_date=BUY_AFTER, symbol=p.symbol
    )
    assert held_shares_on(db, p, EX) is None


def test_amount_only_buy_before_ex_with_future_share_buy_returns_none(db, make_position, make_transaction):
    """除息日前只有金额型买入、带份额买入晚于除息日（丰山转债 SH113649 形态）⇒ None 不是 0。

    旧实现用全量 rows 的 ``_has_share_quantity``，被 2026 年带份额买入误判成「当天未持有」；
    day 之前既然有买入事实，就只能说「缺份额证据、无法判定」，不能断言未持有。
    """
    p = _make_position(make_position, quantity=0)
    make_transaction(
        p.id, p.ledger_id, txn_type='buy', quantity=0, amount=4110.21, confirm_date=BUY_BEFORE, symbol=p.symbol
    )
    make_transaction(p.id, p.ledger_id, txn_type='buy', quantity=100, price=1, confirm_date=BUY_AFTER, symbol=p.symbol)
    assert held_shares_on(db, p, EX) is None


def test_stale_anchor_does_not_revive_cleared_position(db, make_position, make_transaction):
    """锚点晚于卖出日时是陈旧证据，不得复活已清仓持仓（020106 的 10 月分红）。"""
    p = _make_position(
        make_position,
        quantity=0,
        snapshot_quantity=Money.shares_to_min_unit(Decimal('1234')),
        snapshot_date=EX + timedelta(days=30),
    )
    make_transaction(
        p.id, p.ledger_id, txn_type='buy', quantity=100, price=10, confirm_date=BUY_BEFORE, symbol=p.symbol
    )
    make_transaction(
        p.id,
        p.ledger_id,
        txn_type='sell',
        quantity=100,
        price=10,
        confirm_date=BUY_BEFORE + timedelta(days=5),
        symbol=p.symbol,
    )
    assert held_shares_on(db, p, EX) == 0


def test_anchor_with_small_sell_keeps_real_dividend(db, make_position, make_transaction):
    """锚点 1234 份 + 一笔小额卖出 ⇒ 仍持有 1200 份，真实分红不得被吞。"""
    p = _make_position(
        make_position,
        quantity=1200,
        snapshot_quantity=Money.shares_to_min_unit(Decimal('1234')),
        snapshot_date=BUY_BEFORE,
    )
    make_transaction(
        p.id,
        p.ledger_id,
        txn_type='sell',
        quantity=34,
        price=10,
        confirm_date=BUY_BEFORE + timedelta(days=10),
        symbol=p.symbol,
    )
    assert held_shares_on(db, p, EX) == Money.shares_to_min_unit(Decimal('1200'))


# ── 锚点 = 基线重置（不是增量叠加）──────────────────────────────────────


def test_anchor_resets_baseline_not_additive(db, make_position, make_transaction):
    """锚点前的买入已含在快照里：锚点日把净额重置为快照份额，不得与之相加翻倍。

    口径与持仓表一致：``quantity = snapshot_quantity + Σ(confirm_date > snapshot_date)``。
    修复前把锚点当增量叠加，012708 p253 的真实份额 11083.2244 被算成 22166.4444。
    """
    anchor_day = BUY_BEFORE + timedelta(days=20)
    p = _make_position(
        make_position,
        quantity=1108.3224,
        snapshot_quantity=Money.shares_to_min_unit(Decimal('1108.3224')),
        snapshot_date=anchor_day,
    )
    make_transaction(p.id, p.ledger_id, txn_type='buy', quantity=500, price=1, confirm_date=BUY_BEFORE, symbol=p.symbol)
    assert held_shares_on(db, p, EX) == Money.shares_to_min_unit(Decimal('1108.3224'))


def test_anchor_reset_then_later_flow_applies_on_top(db, make_position, make_transaction):
    """锚点重置之后，锚点日的净额增减继续生效（1000 快照 − 100 卖出 = 900）。"""
    anchor_day = BUY_BEFORE + timedelta(days=20)
    p = _make_position(
        make_position,
        quantity=1000,
        snapshot_quantity=Money.shares_to_min_unit(Decimal('1000')),
        snapshot_date=anchor_day,
    )
    make_transaction(p.id, p.ledger_id, txn_type='buy', quantity=400, price=1, confirm_date=BUY_BEFORE, symbol=p.symbol)
    make_transaction(
        p.id,
        p.ledger_id,
        txn_type='sell',
        quantity=100,
        price=1,
        confirm_date=anchor_day + timedelta(days=5),
        symbol=p.symbol,
    )
    assert held_shares_on(db, p, EX) == Money.shares_to_min_unit(Decimal('900'))


def test_anchor_after_clearing_flows_does_not_revive(db, make_position, make_transaction):
    """锚点在清仓流水之后（仍早于除息日）：陈旧锚点不得复活已清仓持仓。

    020124 p339 形态：买入/卖出份额相抵后清仓，晚于卖出日的 E 账户锚点仍早于
    后续除息日，若无 ``if not cleared`` 这层，会被当成「重新持有」放行分红。
    """
    p = _make_position(
        make_position,
        quantity=0,
        snapshot_quantity=Money.shares_to_min_unit(Decimal('1234')),
        snapshot_date=BUY_BEFORE + timedelta(days=10),
    )
    make_transaction(
        p.id, p.ledger_id, txn_type='buy', quantity=100, price=10, confirm_date=BUY_BEFORE, symbol=p.symbol
    )
    make_transaction(
        p.id,
        p.ledger_id,
        txn_type='sell',
        quantity=100,
        price=10,
        confirm_date=BUY_BEFORE + timedelta(days=5),
        symbol=p.symbol,
    )
    assert held_shares_on(db, p, EX) == 0


# ── job 端到端：建仓前不记、金额按除息日份额 ─────────────────────────────


def test_job_skips_dividend_before_first_buy(db, make_position, make_transaction):
    """端到端：除息日早于首笔买入 ⇒ 一条记录都不发（SZ000568 形态）。"""
    p = _make_position(make_position, quantity=200)
    make_transaction(p.id, p.ledger_id, txn_type='buy', quantity=200, price=50, confirm_date=BUY_AFTER, symbol=p.symbol)
    job = _make_job(db, [p])
    recs = job._events_to_records({'symbol': p.symbol, 'ex_date': EX, 'cash_ratio': 13.58, 'desc': '10派13.58元'})
    assert recs == [], '除息日当天还没建仓，不得补记分红'


def test_job_amount_uses_shares_at_ex_date(db, make_position, make_transaction):
    """端到端：除息日 100 股、今天 200 股 ⇒ 金额按 100 股算（10派13.58 → 135.80）。"""
    p = _make_position(make_position, quantity=200)
    make_transaction(
        p.id, p.ledger_id, txn_type='buy', quantity=100, price=10, confirm_date=BUY_BEFORE, symbol=p.symbol
    )
    make_transaction(p.id, p.ledger_id, txn_type='buy', quantity=100, price=10, confirm_date=BUY_AFTER, symbol=p.symbol)
    job = _make_job(db, [p])
    recs = job._events_to_records({'symbol': p.symbol, 'ex_date': EX, 'cash_ratio': 13.58, 'desc': '10派13.58元'})
    assert len(recs) == 1
    assert recs[0].amount == Decimal('135.80')


def test_job_skips_pure_snapshot_without_buy_flow(db, make_position):
    """纯快照持仓（无买入流水）⇒ 不记分红（2026-12-18 用户口径，替代旧 fallback）。

    旧口径「无份额证据→沿用 quantity」正是 021180 的成因：三笔分红记在唯一买入
    之前、金额还按当前份额算。现在必须先把买入流水补上，才知道该不该记、按多少记。
    """
    p = _make_position(make_position, quantity=1000)
    job = _make_job(db, [p])
    recs = job._events_to_records({'symbol': p.symbol, 'ex_date': EX, 'cash_ratio': 2.0, 'desc': '10派2元'})
    assert recs == [], '无买入流水不得补记分红'


def test_job_amount_not_doubled_by_snapshot_anchor(db, make_position, make_transaction):
    """端到端：012708 p253 形态——锚点前买入 + 快照锚点，金额按快照份额算不翻倍。

    修复前 additive 语义把锚点叠在买入上（11083.2244 → 14408.7711 份），每份 0.004 元
    算成 57.64；修复后按锚点重置为 11083.2244 份 → 44.33。
    """
    anchor_day = BUY_BEFORE + timedelta(days=20)
    p = _make_position(
        make_position,
        symbol='012708',
        quantity=11083.2244,
        snapshot_quantity=Money.shares_to_min_unit(Decimal('11083.2244')),
        snapshot_date=anchor_day,
    )
    make_transaction(
        p.id, p.ledger_id, txn_type='buy', quantity=1838.4627, price=1, confirm_date=BUY_BEFORE, symbol=p.symbol
    )
    make_transaction(
        p.id,
        p.ledger_id,
        txn_type='buy',
        quantity=1487.0840,
        price=1,
        confirm_date=anchor_day - timedelta(days=10),
        symbol=p.symbol,
    )
    job = _make_job(db, [p])
    recs = job._events_to_records({'symbol': '012708', 'ex_date': EX, 'per_share': 0.004, 'desc': '基金分红'})
    assert len(recs) == 1
    assert recs[0].amount == Decimal('44.33')
