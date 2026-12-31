# -*- coding: utf-8 -*-
"""流水「有效日」口径回归网（#2914）。

缺陷背景（真实库 1,930 笔实测）：1,491 笔 `trade_date` 为 NULL（历史导入只填确认日），
导致三个静默错误：

1. **时间筛选整批漏行**：`trade_date >= start` 把只有确认日的行全部漏掉——
   「近 30 天」实测少 28/61 笔、「近 365 天」少 660/916 笔。用户看着列表里有日期
   （`TransactionTable` 印的就是确认日兜底），按时间筛出来却没有，账对不上。
2. **区间上界漏当天**：`trade_date <= '2026-01-20'` 与带时分秒的存量行
   （`2026-01-20 00:00:00.000000`，159 笔）比较恒 False，选「到 1 月 20 日」
   20 号当天的账不显示。
3. **无日期行仍会被写出来**：手工/孤儿路径不兜底，NULL 排最前、被筛选漏掉。

修复：排序 / 筛选 / 写入兜底统一收进 `app/domains/transactions/dates.py`，
本文件钉住三件事——筛选含确认日行、闭区间两端含当天、写入侧必产日期。
"""

from datetime import date, datetime, timedelta

from app.core.time_utils import today_shanghai
from app.domains.positions.state import derive_state_from_txns
from app.domains.transactions.dates import (
    order_by_effective_day,
    resolve_trade_date,
    txn_day,
)
from app.domains.transactions.models import Transaction
from app.services.transaction.transaction_service import build_transaction_list


def _list(db, **filters):
    payload = build_transaction_list(db, family_id=1, page=1, per_page=50, filters=filters)
    return payload['data']


def _make_confirm_only_row(make_position, make_transaction, *, symbol, confirm_day, position=None, **kw):
    """造一条「历史导入」形态的流水：`trade_date` NULL、只有确认日。

    传 ``position`` 时复用已有持仓，否则为该 symbol 新建一行。
    """
    if position is None:
        position = make_position(symbol=symbol, quantity=100, avg_price=10, account_name='测试账户')
    return make_transaction(
        position_id=position.id,
        ledger_id=position.ledger_id,
        symbol=symbol,
        txn_type=kw.pop('txn_type', 'buy'),
        quantity=10,
        price=10,
        confirm_date=confirm_day,
        allow_null_trade_date=True,
        **kw,
    )


def test_近30天包含只有确认日的行(db, make_position, make_transaction):
    """修复前：`trade_date >= today-30` 会把确认日落在窗口内的行整批漏掉（真实库少 28/61 笔）。"""
    recent = today_shanghai() - timedelta(days=5)
    _make_confirm_only_row(make_position, make_transaction, symbol='000100', confirm_day=recent)
    # 更早的确认日行不应命中近 30 天
    _make_confirm_only_row(
        make_position, make_transaction, symbol='000200', confirm_day=today_shanghai() - timedelta(days=40)
    )

    rows = _list(db, time_range='1m')
    assert [r['symbol'] for r in rows] == ['000100']


def test_custom区间上界含当天(db, make_position, make_transaction):
    """`<= end` 撞上带时分秒的行恒 False（159 笔存量形态），上界必须改半开区间。"""
    end_day = date(2026, 1, 20)
    pos = make_position(symbol='600000', quantity=100, avg_price=10, account_name='测试账户')
    # 存量导入形态：trade_date 带时分秒、恰好落在 end 当天
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        symbol='600000',
        txn_type='buy',
        quantity=10,
        price=10,
        trade_date=datetime(2026, 1, 20, 0, 0, 0),
        created_at=datetime(2026, 1, 21),
    )
    # 只有确认日的行、也在 end 当天
    _make_confirm_only_row(make_position, make_transaction, symbol='600100', confirm_day=end_day)
    # end 之后一天的两类行都不应命中
    make_transaction(
        position_id=pos.id,
        ledger_id=pos.ledger_id,
        symbol='600200',
        txn_type='buy',
        quantity=10,
        price=10,
        trade_date=datetime(2026, 1, 21, 0, 0, 0),
        created_at=datetime(2026, 1, 22),
    )

    rows = _list(db, time_range='custom', start_date='2026-01-01', end_date='2026-01-20')
    assert sorted(r['symbol'] for r in rows) == ['600000', '600100']


def test_custom区间坏参数不筛空(db, make_position, make_transaction):
    """start/end 解析失败时忽略该端（不因一个坏参数把整张表筛空，也不 500）。"""
    _make_confirm_only_row(make_position, make_transaction, symbol='000300', confirm_day=date(2026, 3, 1))
    rows = _list(db, time_range='custom', start_date='不是日期', end_date='')
    assert len(rows) == 1


# ── 写入侧：TransactionService.create 是唯一汇点，缺日期必须兜底 ──────────────────


def _create_via_service(db, **kw):
    # 汇点现在校验「非空 ledger_id 必须指向本家庭真实账本」，故夹具补建 id=1。
    # #2875 撤掉的只是「NULL 即报错」的硬拦，NULL 仍是合法形态。
    from app.domains.ledgers.models import Ledger
    from app.services.transaction.trading import TransactionService

    if db.query(Ledger).filter_by(id=1).first() is None:
        db.add(Ledger(id=1, name='测试账户', ledger_type='fund', family_id=1))
        db.flush()
    kw.setdefault('ledger_id', 1)
    txn = TransactionService.create(db=db, symbol='000400', txn_type='buy', quantity=0, price=0, amount=0, **kw)
    db.flush()
    return txn


def test_create缺trade_date时不得用confirm_date冒充(db):
    """只给确认日 ⇒ trade_date 保持 NULL，确认日不能被写成「交易日期」。"""
    cd = date(2026, 10, 15)
    txn = _create_via_service(db, confirm_date=cd, status='success')
    assert txn.trade_date is None
    assert txn.confirm_date == cd


def test_create两个日期都没有时兜底今天(db):
    """两个都没有 ⇒ 今天（东八区业务日）。

    不能留 NULL：``COALESCE(NULL, NULL)`` 兜不住，这类行会被日期窗口统计与范围筛选
    静默漏掉（#3396 CI 实测：手工建仓不带日期 ⇒ ``get_trading_behavior`` 计 0 笔）。
    「无日期行不再新增」仍是硬约束。
    """
    txn = _create_via_service(db, status='success')
    assert txn.trade_date is not None
    assert getattr(txn.trade_date, 'date', lambda: txn.trade_date)() == today_shanghai()


def test_create显式trade_date不被覆盖(db):
    """用户/文件给了交易日 ⇒ 原样保留（兜底只对缺失生效，不篡改事实）。"""
    td = datetime(2023, 6, 1, 9, 30, 0)
    txn = _create_via_service(db, trade_date=td, confirm_date=date(2023, 6, 2), status='success')
    assert txn.trade_date == td


def test_汇点不拦合法NULL(db):
    """#2875 定案（owner 2026-11-05）：唯一构造汇点不硬拦 NULL。

    全仓十余处 create 调用里手工建仓 / API 等合法路径不带账本，汇点硬拦会让
    它们 400（CI 实测 65 例回归）。现在汇点校验的是**另一件事**：非空 id 必须
    指向本家庭真实账本（防止导入预览行 / 红利税继承复制已删账本的悬空 id），
    见 test_ledger_ref_guard.py。本例钉住「NULL 仍可写」，两者不冲突。
    """
    txn = _create_via_service(db, status='success', ledger_id=None)
    assert txn.trade_date is not None  # 汇点不硬拦 NULL，但也不留真·空日期
    db.rollback()


def test_resolve_trade_date空字符串视同缺失():
    """导入器解析失败会传 `''`（orchestrator_parse 历史行为），必须与 None 同等对待。"""
    cd = date(2026, 5, 5)
    assert resolve_trade_date('', cd) is None
    assert resolve_trade_date(None, cd) is None
    assert resolve_trade_date('', '') == today_shanghai()
    assert resolve_trade_date(None, None) == today_shanghai()


# ── 排序：与展示同一把键；移动加权必须按有效日升序喂入 ───────────────────────────


def test_排序不因id顺序而乱(db, make_position, make_transaction):
    """无日期行的顺序必须由确认日决定，不能退化成 id 顺序（将来补录历史流水即触发）。"""
    pos = make_position(symbol='000500', quantity=100, avg_price=10, account_name='测试账户')
    # 按确认日**倒序**插入（id 越大日期越早——补录历史流水的典型形态）
    for day in (date(2026, 3, 10), date(2026, 2, 1), date(2026, 1, 5)):
        _make_confirm_only_row(make_position, make_transaction, symbol='000500', confirm_day=day, position=pos)

    rows = order_by_effective_day(db.query(Transaction).filter(Transaction.position_id == pos.id), descending=False)
    confirm_order = [t.confirm_date for t in rows.all()]
    assert confirm_order == sorted(confirm_order), '累加顺序必须按确认日升序，与插入顺序无关'


def test_移动加权下卖出不改剩余均价且顺序敏感(make_position, make_transaction):
    """`derive_state_from_txns` 走移动加权：卖出按当时均价结转，故剩余均价不因卖出变化。

    ## 为什么不再是「顺序无关」

    旧用例名 `test_派生份额与累加顺序无关`，注释写着「若引入顺序敏感逻辑，本用例转红，
    就必须先回到这里讨论口径」。D81 拍板持仓成本 = 移动加权（用户选 C：主列持仓成本、
    副列券商摊薄），卖出必须按**当时**均价结转成本 ⇒ 天然顺序敏感，该不变量正式失效。

    ## 旧用例是假绿

    它传 `price=10`，而 price 的单位是 0.0001 元 ⇒ 0.001 元，乘 100 份仍不足 1 分，
    `Money.multiply_price_quantity` 截断成 0，于是新旧口径都得到 `avg=0`、断言恒真。
    这里改成真实量纲（1 元 = 10000 units），让成本计算真正参与。

    ## 钉住的新契约

    1. 正序（有效日升序）= 移动加权正确值：1600 元 / 150 份 = 10.6667，卖 30 份后不变；
    2. 反序结果**必然不同**（卖出先于建仓时无份额可结转）⇒ `txns` 有序传入是硬约束。
    """

    class _T:  # 轻量桩：derive 只读 txn_type / quantity / price
        def __init__(self, txn_type, quantity, price):
            self.txn_type = txn_type
            self.quantity = quantity
            self.price = price

    unit = 10_000  # 1 元 = 10000 price_units；1 份 = 10000 min_units
    txns = [
        _T('buy', 100 * unit, 10 * unit),
        _T('buy', 50 * unit, 12 * unit),
        _T('sell', 30 * unit, 11 * unit),
    ]

    net_qty, avg = derive_state_from_txns(txns, 0, 0)
    assert net_qty == 120 * unit  # 100 + 50 - 30
    assert avg == 106667  # 1600 元 / 150 份 = 10.6667 元，卖出后不变

    # 顺序敏感：反序时卖出先于建仓（无份额可结转），1600 元摊到 120 份 = 13.3333
    assert derive_state_from_txns(list(reversed(txns)), 0, 0)[1] == 133333


def test_卖超导致的负成本不得污染后续买入():
    """卖超是脏数据（真实份额不可能为负），它会把成本额压成负数。

    `cost -= 结转额` 对超卖部分是照算的：1000 元 / 100 份卖 150 份 ⇒ 结转 1500 元 ⇒
    成本 -500 元、份额 -50。若不在净份额 ≤ 0 时清零，这笔负成本会被后续买入抵消——
    买入 100 份 @20 元本该是 2000 元 / 50 份 = 40 元，却会算成 1500 元 / 50 份 = 30 元。
    对账工作台会暴露负份额，但暴露不等于修好；这里钉住「暴露之后价格也不能错」。
    """

    class _T:
        def __init__(self, txn_type, quantity, price):
            self.txn_type = txn_type
            self.quantity = quantity
            self.price = price

    unit = 10_000
    txns = [
        _T('buy', 100 * unit, 10 * unit),
        _T('sell', 150 * unit, 10 * unit),  # 卖超 50 份 ⇒ 成本 -500 元、份额 -50
        _T('buy', 100 * unit, 20 * unit),  # 补回 100 份 ⇒ 应只剩这一笔的成本
    ]
    net_qty, avg = derive_state_from_txns(txns, 0, 0)
    assert net_qty == 50 * unit
    assert avg == 40 * unit, '负成本未清零 ⇒ 均价会被错算成 30 元'


# ── txn_day：归属日的 Python 版（confirm 优先、trade 兜底，SQL 侧同 confirm_day_expr）──
#
# 为什么单独钉：赎回费 FIFO 原来写的是 `if not txn.confirm_date: continue` —— 只有交易日
# 的买入批次被整笔跳过，少算这批费用，还会让后续批次顶上来配对（份额不够时直接报
# 「持仓份额不足」）。归属日必须有唯一实现，别再各写一份。


def _stub(**kw):
    from types import SimpleNamespace

    return SimpleNamespace(**{'confirm_date': None, 'trade_date': None, **kw})


def test_txn_day_prefers_confirm_date():
    """份额哪天真正变动看确认日，哪怕交易日更早。"""
    assert txn_day(_stub(confirm_date=date(2026, 1, 5), trade_date=datetime(2026, 1, 2))) == date(2026, 1, 5)


def test_txn_day_falls_back_to_trade_date_part():
    """确认日缺失 ⇒ 交易日的**日期部分**：不转 date 的话 date - datetime 直接 TypeError。"""
    assert txn_day(_stub(trade_date=datetime(2026, 1, 2, 15, 30))) == date(2026, 1, 2)


def test_txn_day_returns_none_when_both_missing():
    """两列都缺返回 None，**不得**回落今天——那会把历史流水伪装成今天的交易。"""
    assert txn_day(_stub()) is None


def test_txn_day_accepts_dict_rows():
    """dict 形态的流水也要能算归属日（`reconciliation_theory` 的理论值核对按字典传）。

    这条曾经是第五份副本的**唯一**理由：「本地那份支持 dict，公共那份不支持」。
    支持方式必须是**读同名键**，而不是把 dict 当无属性对象直接返回 None ——
    后者会让对账的理论份额静默少掉一笔卖出。
    """
    assert txn_day({'confirm_date': date(2026, 1, 5), 'trade_date': date(2026, 1, 2)}) == date(2026, 1, 5)
    assert txn_day({'trade_date': datetime(2026, 1, 2, 15, 30)}) == date(2026, 1, 2)
    assert txn_day({}) is None
    # 键在但值为 None 时同样回落，不能因「键存在」就认它
    assert txn_day({'confirm_date': None, 'trade_date': date(2026, 1, 2)}) == date(2026, 1, 2)


def test_txn_day_does_not_parse_strings():
    """字符串**不解析**（返回 None，不是猜一个日期）。

    边界是刻意的：ORM 列读出来已经是 date/datetime，字符串只可能来自未解析的原始行；
    替它猜格式会让「缺日期」与「格式坏」混成一件事。要解析字符串请用 `as_day`。
    """
    assert txn_day(_stub(confirm_date='2026-01-05')) is None
    assert txn_day({'trade_date': '2026-01-02'}) is None


class TestEarliestConfirmDay:
    def test_uses_confirm_date_and_ignores_null_trade_dates(self, db, make_transaction, make_position):
        """起点取**最早确认日**，不受「大量流水 trade_date 为 NULL」影响。

        用 trade_date 求最小值会跳过只有确认日的历史行，把区间起点推到第一笔有交易日的
        流水，区间凭空少一段（真实库 1927 笔里 1211 笔 trade_date 为空）。
        """
        from app.domains.transactions.dates import earliest_confirm_day

        assert earliest_confirm_day(db, family_id=1) is None
        pos = make_position(symbol='000001', quantity=100, avg_price=10, account_name='测试账户')
        make_transaction(
            position_id=pos.id,
            ledger_id=pos.ledger_id,
            symbol='000001',
            confirm_date=date(2026, 3, 4),
            allow_null_trade_date=True,
        )
        make_transaction(
            position_id=pos.id,
            ledger_id=pos.ledger_id,
            symbol='000001',
            trade_date=datetime(2025, 1, 2, 9, 30),
            confirm_date=date(2025, 1, 3),
        )
        assert earliest_confirm_day(db, family_id=1) == '2025-01-03'
