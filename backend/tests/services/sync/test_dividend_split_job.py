# backend/tests/services/sync/test_dividend_split_job.py
"""#1179 / #541 回归：分红、送转、配股抓取 Job 的转换、幂等与降级。

#2372 起口径变更（本文件同步更新）：
- 记录按持仓行**逐户**发出（``_events_to_records`` 内层循环），各带该行自己的
  ``ledger_id`` / ``account_name``；份额/金额按该行持仓测算，不再取家庭汇总的
  单一主账户；
- 去重键 ``import_hash`` → ``(ledger_id, import_hash)``（跨账户同 hash 是两笔）；
- 测试桩从 ``_position_context``（家庭汇总单账户）改打 ``_position_rows``（逐行）。

#541 修的是「链路在跑、数据静默丢」的三段，因此用例的重点不在「跑通」，而在
**每段丢失路径都有一条红灯用例**：
- 基金分红必须带每份金额（否则整批被导入校验剔除）；
- 股票混合方案必须拆成现金 + 送转两条；
- 配股必须能按比例 + 配股价算出缴款与份额；
- 幂等键不得随持有份额漂移。
"""

import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from app.core.money import Money
from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.domains.transactions.models import Transaction
from app.services.sync.jobs.dividend_split_job import DividendSplitSyncJob

TODAY = date.today()
RECENT = TODAY - timedelta(days=30)


class _FakeAdapter:
    def fetch_stock_dividend(self, symbol):
        return [
            {
                'symbol': symbol,
                'ex_date': RECENT,
                'bonus_ratio': 0.0,
                'transfer_ratio': 0.0,
                'cash_ratio': 2.0,
                'desc': '10派2元',
            }
        ]

    def fetch_fund_dividend(self, symbol):
        return [{'symbol': symbol, 'ex_date': RECENT, 'per_share': 0.01, 'desc': '每10份派现金0.1元'}]

    def fetch_fund_split(self, symbol):
        return []

    def fetch_stock_rights_issue(self, symbols):
        return []


def _make_job(db, held='1000', reinvest=False, account_name='默认证券账户', ledger_id=1):
    """造一只有买入流水证据的持仓行；分红 job 按除息日净份额测算（见 dividend_buy_evidence）。"""
    job = DividendSplitSyncJob(_FakeAdapter(), db)
    job.stats = {'total': 0, 'success': 0, 'skipped': 0, 'failed': 0, 'errors': []}
    # 桩打在 _position_rows 上（逐户口径下生产代码取持仓行的唯一入口）。
    # #2372 前桩打在 _position_context（家庭汇总单账户）——合并后代码不再走它，
    # 桩在那儿会绕不过去：_position_rows 直接查库，空库返回 []，一条记录都不发。
    # 2026-12-18 起分红记账必须先有带份额买入流水（021180 闸门），故落真实持仓 + 买入流水。
    ledger = Ledger(name=f'{account_name}-{uuid.uuid4().hex[:8]}', ledger_type='investment', family_id=1)
    db.add(ledger)
    db.flush()
    symbol = f'TEST{uuid.uuid4().hex[:8]}'
    row = Position(
        symbol=symbol,
        symbol_norm=f'NO_VENUE:{symbol}',
        name='测试股',
        market='CN_A',
        asset_type='stock',
        family_id=1,
        ledger_id=ledger.id,
        account_name=account_name,
        quantity=Money.shares_to_min_unit(Decimal(held)),
        avg_price=Money.yuan_to_price_units(Decimal('10')),
        current_price=Money.yuan_to_price_units(Decimal('10')),
    )
    db.add(row)
    db.flush()
    buy_day = RECENT - timedelta(days=30)
    db.add(
        Transaction(
            position_id=row.id,
            ledger_id=ledger.id,
            family_id=1,
            txn_type='buy',
            symbol=symbol,
            position_name='测试股',
            account_name=account_name,
            quantity=Money.shares_to_min_unit(Decimal(held)),
            price=Money.yuan_to_price_units(Decimal('10')),
            amount=Money.yuan_to_cents(Decimal('10') * Decimal(held)),
            confirm_date=buy_day,
            trade_date=datetime.combine(buy_day, time.min),
            status='success',
        )
    )
    db.commit()
    job._position_rows = lambda s: [row]
    job._is_reinvest = lambda s: reinvest
    return job


# ── ① 股票混合方案必须拆两条（#541 第 2 段） ─────────────────────────────


def test_mixed_stock_plan_yields_cash_and_split(db):
    """「10送3股派0.6元」→ 现金分红 + 送转股票 两条。

    修复前 `business_type = 'split' if is_split else 'dividend'` 只留送股，
    那 0.6 元派息被整笔吞掉——「股票分红记不全」的根因。
    """
    job = _make_job(db)
    recs = job._events_to_records(
        {
            'symbol': 'SH600000',
            'ex_date': RECENT,
            'bonus_ratio': 3.0,
            'transfer_ratio': 0.0,
            'cash_ratio': 0.6,
            'desc': '10送3股派0.6元',
        }
    )
    kinds = sorted(r.business_type for r in recs)
    assert kinds == ['dividend_cash', 'split'], f'混合方案必须拆两条，实际 {kinds}'

    cash = next(r for r in recs if r.business_type == 'dividend_cash')
    split = next(r for r in recs if r.business_type == 'split')
    assert cash.amount == Decimal('60.00')  # 1000 / 10 × 0.6
    assert cash.shares == Decimal('0')
    assert split.shares == Decimal('300')  # 1000 / 10 × 3
    assert split.amount == Decimal('0')


def test_pure_cash_plan_yields_single_dividend(db):
    job = _make_job(db)
    recs = job._events_to_records({'symbol': 'SH600000', 'ex_date': RECENT, 'cash_ratio': 2.0, 'desc': '10派2元'})
    assert [r.business_type for r in recs] == ['dividend_cash']
    assert recs[0].amount == Decimal('200')


def test_pure_split_plan_yields_single_split(db):
    job = _make_job(db)
    recs = job._events_to_records(
        {'symbol': 'SH600000', 'ex_date': RECENT, 'transfer_ratio': 10.0, 'desc': '10转增10股'}
    )
    assert [r.business_type for r in recs] == ['split']
    assert recs[0].shares == Decimal('1000')


# ── ② 基金分红必须带每份金额（#541 第 1 段） ─────────────────────────────


def test_fund_dividend_amount_is_computed_from_per_share(db):
    """基金分红要算出真实金额；修复前只拿到公告日 → amount=0 → 被导入校验整批剔除。"""
    job = _make_job(db)
    recs = job._events_to_records({'symbol': '000001', 'ex_date': RECENT, 'per_share': 0.01})
    assert len(recs) == 1
    rec = recs[0]
    assert rec.business_type == 'dividend_cash'
    assert rec.amount == Decimal('10.00')  # 1000 份 × 0.01
    assert job._validate_data([{'symbol': '000001', 'ex_date': RECENT, 'per_share': 0.01}]), '不得被校验剔除'


def test_fund_dividend_follows_position_preference(db):
    """分红方式取持仓的 dividend_preference，命中则落 dividend_reinvest。"""
    job = _make_job(db, reinvest=True)
    recs = job._events_to_records({'symbol': '000001', 'ex_date': RECENT, 'per_share': 0.01})
    assert recs[0].business_type == 'dividend_reinvest'


def test_fund_dividend_without_per_share_is_bad_event_not_zero(db):
    """拿不到每份分红时**跳过**，绝不落 0 金额流水（0 会被当成「不分红」静默吞掉）。"""
    job = _make_job(db)
    assert job._events_to_records({'symbol': '000001', 'ex_date': RECENT}) == []
    assert job._validate_data([{'symbol': '000001', 'ex_date': RECENT}]) == []


def test_fund_split_adds_shares_without_cost(db):
    job = _make_job(db, held='1000')
    recs = job._events_to_records({'symbol': '000001', 'ex_date': RECENT, 'split_ratio': 2.0})
    assert len(recs) == 1
    assert recs[0].business_type == 'split'
    assert recs[0].shares == Decimal('1000.0000')  # 1:2 → 多出一倍份额
    assert recs[0].amount == Decimal('0')


# ── ③ 配股（#541 第 3 段，用户拍板「能自动抓就直接抓」） ────────────────


def test_rights_issue_creates_payment_with_shares_and_cost(db):
    """配股 → 一条「缴款买入」：份额按比例增加、金额按配股价算出。"""
    job = _make_job(db, held='1000')
    recs = job._events_to_records(
        {
            'symbol': 'SH600000',
            'ex_date': RECENT - timedelta(days=5),
            'rights_ratio': 3.0,
            'rights_price': 5.0,
            'pay_start': RECENT - timedelta(days=4),
            'pay_end': RECENT - timedelta(days=2),
            'desc': '10配3，配股价5元',
        }
    )
    assert len(recs) == 1
    rec = recs[0]
    assert rec.business_type == 'buy'
    assert rec.shares == Decimal('300.0000')  # 1000 / 10 × 3
    assert rec.amount == Decimal('1500.00')  # 300 × 5
    assert rec.nav == Decimal('5')
    # 缴款日优先取缴款截止日：钱是那天划走的
    assert rec.confirm_date == RECENT - timedelta(days=2)
    assert rec.raw_op_type == '配股缴款'


def test_rights_issue_without_price_is_skipped_not_guessed(db):
    """缺配股价 → 不记（宁可漏记，也不写猜出来的金额）。"""
    job = _make_job(db)
    assert (
        job._events_to_records({'symbol': 'SH600000', 'ex_date': RECENT, 'rights_ratio': 3.0, 'rights_price': 0}) == []
    )


# ── ④ 幂等键不得随持有份额漂移（#541 的关键设计） ────────────────────────


def test_import_hash_stable_across_position_changes(db):
    """同一事件在「加仓前后」必须算出同一个 import_hash。

    `compute_record_hash` 默认把 shares/nav 算进 key；分红金额恰恰由持有份额决定，
    用户加仓就会算出新 hash → **同一笔分红被记第二遍**。故本 job 把幂等键钉在事件上。

    ⚠️ 单看这一条**测不出关键点**：现金分红事件的 shares/nav 本就是 0，
    默认哈希恰好不含份额。真正咬住幂等键的是下方送转/配股两条用例。
    """
    event = {'symbol': 'SH600000', 'ex_date': RECENT, 'cash_ratio': 2.0, 'desc': '10派2元'}
    before = _make_job(db, held='1000')._events_to_records(event)[0]
    after = _make_job(db, held='9000')._events_to_records(event)[0]
    assert before.amount != after.amount  # 金额确实随份额变
    assert before.import_hash == after.import_hash, '幂等键不得随持有份额漂移'

    other_day = dict(event, ex_date=RECENT - timedelta(days=1))
    assert _make_job(db)._events_to_records(other_day)[0].import_hash != before.import_hash, '不同事件必须不同键'


def test_deduplicate_within_batch(db):
    job = _make_job(db)
    recs = job._events_to_records({'symbol': 'SH600000', 'ex_date': RECENT, 'cash_ratio': 2.0})
    assert len(job._deduplicate(recs * 2)) == 1


# ── ⑤ 持仓查询失败不得写成 0 金额流水（#1833 既有约束） ──────────────────


def test_holding_query_failure_skips_event_instead_of_zero_amount(db):
    """持仓查询失败 → 跳过该事件，**不落库**。

    早先实现是 `except: return Decimal('0')`，于是持仓一查不到就写出 amount=0 的
    分红流水；而幂等去重之后会把这条脏记录当重复跳过 —— **永久不可自愈**。
    """

    class _Boom:
        def query(self, *_a, **_k):
            raise RuntimeError('db down')

        def add(self, *_a, **_k):
            pass

    job = DividendSplitSyncJob(_FakeAdapter(), db)
    job.db = _Boom()
    job.stats = {'errors': []}
    assert job._position_rows('SH600000') is None  # #holding query failure ⇒ None
    assert any(e.get('stage') == 'holding_query' for e in job.stats['errors'])
    assert job._events_to_records({'symbol': 'SH600000', 'ex_date': RECENT, 'cash_ratio': 2.0}) == []


def test_future_and_stale_events_are_ignored(db):
    job = _make_job(db)
    future = {'symbol': 'SH600000', 'ex_date': TODAY + timedelta(days=30), 'cash_ratio': 2.0}
    stale = {'symbol': 'SH600000', 'ex_date': TODAY - timedelta(days=800), 'cash_ratio': 2.0}
    assert job._events_to_records(future) == []
    assert job._events_to_records(stale) == []


# ── ⑥ 上游 NaN 不得让事件静默消失（#541 实测踩坑） ──────────────────────


def test_nan_ratio_does_not_swallow_event(db):
    """上游缺失值是 NaN（pandas 常态：送股比例为空）。

    `float('nan')` 是真值，`str(nan)` → 'nan'，`Decimal('nan')` 参与比较**不抛错也不为真**
    （NaN 的一切比较都是 False）——于是整条事件被静默跳过，「有分红但一条没记」。
    """
    job = _make_job(db)
    recs = job._events_to_records(
        {
            'symbol': 'SH600000',
            'ex_date': RECENT,
            'bonus_ratio': float('nan'),
            'transfer_ratio': float('nan'),
            'cash_ratio': 2.0,
            'desc': '10派2元',
        }
    )
    assert len(recs) == 1, 'NaN 送股比例不得把现金分红一起吞掉'
    assert recs[0].business_type == 'dividend_cash'
    assert recs[0].amount == Decimal('200')


def test_num_helper_treats_nan_and_garbage_as_zero(db):
    job = _make_job(db)
    assert job._num(float('nan')) == Decimal('0')
    assert job._num(None) == Decimal('0')
    assert job._num('--') == Decimal('0')
    assert job._num('2.5') == Decimal('2.5')


# ── ⑦ 抓取分流按持仓类型，不按代码段（#541 实测撞上） ─────────────────────


class _AssetType:
    def __init__(self, asset_type):
        self.asset_type = asset_type


def test_fetch_branch_follows_position_asset_type_not_code(db):
    """`000001` 既是平安银行也是华夏成长混合——分流必须听持仓的，不能听代码段。

    修复前按代码段推断，手里是华夏成长却去抓了平安银行的历年股票分红，
    抓到的事件全部因「每 10 股」口径算成 0 元被剔除：一条不落库，也没有任何报错。
    """
    assert DividendSplitSyncJob._fetch_as_stock('000001', [_AssetType('fund')]) is False
    assert DividendSplitSyncJob._fetch_as_stock('000001', [_AssetType('stock')]) is True
    assert DividendSplitSyncJob._fetch_as_stock('SZ000001', [_AssetType('fund')]) is False
    # 无持仓 → 退回代码段推断（000001 在 A 股代码空间里是深市主板股票）
    assert DividendSplitSyncJob._fetch_as_stock('SZ000001', []) is True


def test_fetch_branch_refuses_to_guess_on_conflicting_asset_types(db):
    """同一代码在库内有多种 asset_type（脏数据）→ 不抓，别猜。"""
    assert DividendSplitSyncJob._fetch_as_stock('000001', [_AssetType('fund'), _AssetType('stock')]) is False


def test_split_import_hash_stable_across_position_changes(db):
    """送转的幂等键同样不得随份额漂移。

    **这条是上一版用例的补丁**：现金分红事件的 shares/nav 本来就是 0，默认哈希
    `source|日期|代码|类型|shares|nav` 恰好不含份额，于是一条「现金分红幂等键稳定」
    的用例在删掉 transaction_id 之后**仍然全绿**（探针 MISSED，测了个寂寞）。
    真正会漂移的是带份额的事件：送转、配股。
    """
    event = {'symbol': 'SH600000', 'ex_date': RECENT, 'bonus_ratio': 3.0, 'desc': '10送3股'}
    before = _make_job(db, held='1000')._events_to_records(event)[0]
    after = _make_job(db, held='2000')._events_to_records(event)[0]
    assert before.shares != after.shares  # 份额确实随持有量变
    assert before.import_hash == after.import_hash, '送转的幂等键不得随持有份额漂移'


def test_rights_import_hash_stable_across_position_changes(db):
    event = {
        'symbol': 'SH600000',
        'ex_date': RECENT,
        'rights_ratio': 3.0,
        'rights_price': 5.0,
        'desc': '10配3',
    }
    before = _make_job(db, held='1000')._events_to_records(event)[0]
    after = _make_job(db, held='2000')._events_to_records(event)[0]
    assert before.shares != after.shares
    assert before.import_hash == after.import_hash, '配股的幂等键不得随持有份额漂移'


# ── ⑧ 查询成功但无持仓：不产记录、不算错误（#2372 逐户口径） ──────────────


def test_no_holding_yields_no_records_and_no_error(db):
    """持仓查询成功但确实没有持仓行：不产生记录，也不算错误。"""
    job = _make_job(db)
    job._position_rows = lambda s: []
    job.stats = {}
    records = job._events_to_records({'symbol': 'SH600000', 'ex_date': RECENT, 'cash_ratio': 2.0})
    assert records == []
    assert job.stats.get('errors', []) == []


# ── ⑩ 未归属账户不得产生分红（2026-11-28 幻影重复流水回归） ────────────────
#
# 用户判断：没有绑定账户时不应产生分红信息。账本是分红归属的唯一权威键；
# `ledger_id IS NULL` 意味着这笔钱还没被认领到任何账户，此时补一个默认账本
# 就是替用户做归属决策，会把同一笔分红记进不相干的账本（018737 实测重复 5 组）。


def test_shadow_row_yields_no_records(db, make_position):
    """E 账户对账镜像行（ownership_status='shadow'、ledger_id 恒 NULL）不是账户。

    它是「E 账户说有这笔、系统还没认领」的待核对项，不是用户开的户；
    把它当成持仓，分红会按它再算一遍，再被下游猜一个账本落下去。
    """
    make_position(
        symbol='018737',
        name='景顺长城景颐裕利债券C',
        account_name='基金E账户',
        ledger_id=None,
        asset_type='fund',
        quantity=8809.02,
        avg_price=1.0,
        current_price=1.0,
        ownership_status='shadow',
    )
    job = DividendSplitSyncJob(_FakeAdapter(), db)
    job.stats = {}
    assert job._position_rows('018737') == []  # shadow 行在查询层就被排掉
    recs = job._events_to_records({'symbol': '018737', 'ex_date': RECENT, 'per_share': 0.0372})
    assert recs == []


def test_active_plus_shadow_same_event_only_one_record(db, make_position, make_transaction):
    """同一标的 active + shadow 各有一行、同一分红事件 ⇒ 只出一条（来自 active 行）。

    修复前两行都算，shadow 那条的 ledger_id=None 又被补进另一个账本——
    同一笔分红落进两个账本。
    """
    active = make_position(
        symbol='018737',
        name='景顺长城景颐裕利债券C',
        account_name='天天基金',
        asset_type='fund',
        quantity=8809.02,
        avg_price=1.0,
        current_price=1.0,
    )
    buy_day = RECENT - timedelta(days=200)
    make_transaction(
        position_id=active.id,
        ledger_id=active.ledger_id,
        txn_type='buy',
        quantity=8809.02,
        price=1.0,
        symbol='018737',
        confirm_date=buy_day,
        trade_date=datetime.combine(buy_day, time.min),
    )
    make_position(
        symbol='018737',
        name='景顺长城景颐裕利债券C',
        account_name='基金E账户',
        ledger_id=None,
        asset_type='fund',
        quantity=8809.02,
        avg_price=1.0,
        current_price=1.0,
        ownership_status='shadow',
    )
    db.commit()
    job = DividendSplitSyncJob(_FakeAdapter(), db)
    job.stats = {}
    recs = job._events_to_records({'symbol': '018737', 'ex_date': RECENT, 'per_share': 0.0372})
    assert len(recs) == 1
    assert recs[0].ledger_id == active.ledger_id
    assert recs[0].account_name == '天天基金'
    assert recs[0].amount == Decimal('327.70')  # 8809.02 × 0.0372


def test_active_position_without_ledger_yields_no_records(db, make_position):
    """没有绑定账户（active 但 ledger_id NULL）⇒ 不产生记录，并计入 skipped_unassigned。

    与 shadow 行同一个判据：无归属决策就没有可记的账本，
    宁可这轮不记，等用户在对账工作台归属后再跑。
    """
    make_position(
        symbol='018737',
        name='景顺长城景颐裕利债券C',
        account_name='未归档',
        ledger_id=None,
        asset_type='fund',
        quantity=8809.02,
        avg_price=1.0,
        current_price=1.0,
    )
    job = DividendSplitSyncJob(_FakeAdapter(), db)
    job.stats = {}
    recs = job._events_to_records({'symbol': '018737', 'ex_date': RECENT, 'per_share': 0.0372})
    assert recs == []
    assert job.stats['skipped_unassigned'] == 1


def test_cleared_position_yields_no_records(db, make_position):
    """已清仓行（ownership_status='cleared'、份额归零）不产生分红，也不能被拿来补账本。"""
    make_position(
        symbol='018737',
        name='景顺长城景颐裕利债券C',
        account_name='支付宝',
        asset_type='fund',
        quantity=0,
        avg_price=1.0,
        current_price=1.0,
        ownership_status='cleared',
    )
    job = DividendSplitSyncJob(_FakeAdapter(), db)
    job.stats = {}
    recs = job._events_to_records({'symbol': '018737', 'ex_date': RECENT, 'per_share': 0.0372})
    assert recs == []


def test_active_position_cleared_by_flows_yields_no_records(db, make_position, make_transaction):
    """卖出流水已挂回持仓、但持仓行仍是 active（020106 实踩）：除息日在卖出后 ⇒ 不记分红。

    悬空流水 reattach 时 ``recompute=false`` 不会驱动清仓；E 账户快照锚点甚至可能晚于
    卖出日，于是 job 只看「active + 份额 > 0」就会把清仓后的分红又算一遍。
    """
    pos = make_position(
        symbol='018737',
        name='景顺长城景颐裕利债券C',
        account_name='支付宝',
        asset_type='fund',
        quantity=1000,  # 故意保留旧份额，模拟未清仓的持仓行
        avg_price=1.0,
        current_price=1.0,
    )
    buy_day = RECENT - timedelta(days=200)
    sell_day = RECENT - timedelta(days=100)
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        symbol='018737',
        confirm_date=buy_day,
        trade_date=datetime.combine(buy_day, time.min),
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='sell',
        quantity=1000,
        price=1.2,
        symbol='018737',
        confirm_date=sell_day,
        trade_date=datetime.combine(sell_day, time.min),
    )
    job = DividendSplitSyncJob(_FakeAdapter(), db)
    job.stats = {}
    job._position_rows = lambda s: [pos]  # 绕过 active_holdings，模拟 reattach 后仍 active
    recs = job._events_to_records({'symbol': '018737', 'ex_date': RECENT, 'per_share': 0.0372})
    assert recs == []


def test_active_position_with_partial_sell_still_yields_records(db, make_position, make_transaction):
    """只卖了一部分 ⇒ 除息日仍持有，分红照记（守卫不得过度吞掉真实分红）。"""
    pos = make_position(
        symbol='018737',
        account_name='支付宝',
        asset_type='fund',
        quantity=600,
        avg_price=1.0,
        current_price=1.0,
    )
    buy_day = RECENT - timedelta(days=200)
    sell_day = RECENT - timedelta(days=100)
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        symbol='018737',
        confirm_date=buy_day,
        trade_date=datetime.combine(buy_day, time.min),
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='sell',
        quantity=400,
        price=1.2,
        symbol='018737',
        confirm_date=sell_day,
        trade_date=datetime.combine(sell_day, time.min),
    )
    job = DividendSplitSyncJob(_FakeAdapter(), db)
    job.stats = {}
    job._position_rows = lambda s: [pos]
    recs = job._events_to_records({'symbol': '018737', 'ex_date': RECENT, 'per_share': 0.0372})
    assert len(recs) == 1
    assert recs[0].amount == Decimal('22.32')  # 600 × 0.0372


def test_stale_snapshot_anchor_cannot_revive_cleared_position(db, make_position, make_transaction):
    """快照锚点晚于卖出日时是陈旧证据：不得把已清仓持仓在除息日"复活"（020106 十月分红）。"""
    pos = make_position(
        symbol='018737',
        account_name='天天基金',
        asset_type='fund',
        quantity=480.2,
        avg_price=1.0,
        current_price=1.0,
        snapshot_quantity=Money.shares_to_min_unit(Decimal('480.2')),
        snapshot_date=RECENT - timedelta(days=50),  # 晚于卖出日
        anchor_kind='external',
    )
    buy_day = RECENT - timedelta(days=200)
    sell_day = RECENT - timedelta(days=100)
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='buy',
        quantity=1000,
        price=1.0,
        symbol='018737',
        confirm_date=buy_day,
        trade_date=datetime.combine(buy_day, time.min),
    )
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        txn_type='sell',
        quantity=1000,
        price=1.2,
        symbol='018737',
        confirm_date=sell_day,
        trade_date=datetime.combine(sell_day, time.min),
    )
    job = DividendSplitSyncJob(_FakeAdapter(), db)
    job.stats = {}
    job._position_rows = lambda s: [pos]
    recs = job._events_to_records({'symbol': '018737', 'ex_date': RECENT, 'per_share': 0.0372})
    assert recs == []


# ── ⑨ 失败语义：「空」与「没拿到」必须分开（#1179 收尾） ──────────────────
#
# #1179 评论实测的形态：上游接口腐烂后 `fetch_*` 把异常吞成 `return []`，
# job 于是报 success、数据一条不进，调度日志一片绿。下面三条用例分别钉住
# 「全失败要红」「空但成功要绿」「部分失败仍算成功但留痕」。


class _AllFailAdapter:
    """四个数据源全部抛异常（模拟上游结构变更 / 接口下线）。"""

    def fetch_stock_dividend(self, symbol):
        raise RuntimeError('upstream broken')

    def fetch_fund_dividend(self, symbol):
        raise RuntimeError('upstream broken')

    def fetch_fund_split(self, symbol):
        raise RuntimeError('upstream broken')

    def fetch_stock_rights_issue(self, symbols):
        raise RuntimeError('upstream broken')


class _EmptyAdapter:
    """四个数据源都成功，但确实没有任何事件（大多数年份的真实形态）。"""

    def fetch_stock_dividend(self, symbol):
        return []

    def fetch_fund_dividend(self, symbol):
        return []

    def fetch_fund_split(self, symbol):
        return []

    def fetch_stock_rights_issue(self, symbols):
        return []


class _PartialAdapter(_EmptyAdapter):
    """一个标的正常、另一个抛错。"""

    def fetch_stock_dividend(self, symbol):
        if '600001' in str(symbol):
            raise RuntimeError('upstream broken')
        return []


def test_all_fetch_failures_mark_job_failed(db):
    """全部目标抓取失败 → job 必须 failed，不能报 success。"""
    job = DividendSplitSyncJob(_AllFailAdapter(), db)
    job._position_rows = lambda s: []

    result = job.run(targets=['600000'])

    assert result['status'] == 'failed', '上游全挂仍报 success 就是 #1179 的假成功'
    assert result['stats']['fetch_failed'] == 1
    assert result['stats']['fetch_ok'] == 0


def test_empty_but_successful_fetch_stays_success(db):
    """抓取成功但零事件（确实没分红）→ 仍 success。空 ≠ 没拿到。"""
    job = DividendSplitSyncJob(_EmptyAdapter(), db)
    job._position_rows = lambda s: []

    result = job.run(targets=['600000'])

    assert result['status'] == 'success'
    assert result['stats']['fetch_ok'] == 1
    assert result['stats']['fetch_failed'] == 0


def test_partial_failure_stays_success_but_reports_counts(db):
    """部分标的失败、部分成功 → 成功（本轮有可用结果），但失败数必须可见。"""
    job = DividendSplitSyncJob(_PartialAdapter(), db)
    job._position_rows = lambda s: []

    result = job.run(targets=['600000', '600001'])

    assert result['status'] == 'success'
    assert result['stats']['fetch_ok'] == 1
    assert result['stats']['fetch_failed'] == 1
    assert any(e.get('code') for e in result['stats']['errors'])
