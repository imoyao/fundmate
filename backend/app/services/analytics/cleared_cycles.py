# -*- coding: utf-8 -*-
"""清仓周期统计（#2131 · 账本对齐 A' 卡）——从 L1 流水聚合「首买→末卖」周期。

WHY
    单笔已实现盈亏记在流水上（`transactions.realized_pnl`，#1183），清仓时持仓行被
    delete（`position_service.process_sell_or_withdraw`），记在持仓上会随之丢失——故
    「这一轮投资整体赚了多少」只能从流水聚合。本模块回答的正是这个问题：按
    「清仓周期」（首买 → 末卖，份额归零即周期关闭）给出累计已实现盈亏 / 胜率 /
    盈亏比 / 平均持有天数 / 交易次数，并跨全部已清仓标的出汇总。

与 `analytics/behavior.py` 的分工（#994 定稿口径，勿造第二套）：

- behavior 的观察单位是 **FIFO 卖出笔**（一笔 sell 的配对盈亏记一个样本），服务
  产品详情页 Pro 卡（单 symbol）；
- 本模块的观察单位是 **清仓周期**（一个持仓生命周期记一个样本），服务全账户
  「清仓复盘」列表 + 汇总。一轮周期里可以有多笔买卖，FIFO 配对引擎同源。

口径（全部随值下发 caveats，用户换个参数要能对上账）：

1. **盈亏 = FIFO 配对自算，不读 `realized_pnl` 列**——与 behavior 口径 v2 同一
   理由：2026-10-17 真库实测存量/导入流水该列全为 0，与「真零盈亏」不可区分。
2. **周期边界**：`buy` / `dividend_reinvest`（份额>0）入队即开周期；`sell` 按 FIFO
   配对消耗份额，**队列耗尽即关周期**（与 `trade_timeline` 的 `closed=True` 同源）。
   数据末尾队列仍非空 = 仍在持有，**不产出**（只统计已清仓周期）。
3. **部分配对不编造成本**：卖出份额 > 可配份额（存量迁移形态：先卖后买、无买入
   流水）或买入批次 `amount` 缺失时，该周期标 `pnl_known=False`，仍展示但不进
   胜率/盈亏比样本（与 behavior 的 `unmatched_sell_count` 同纪律）。
4. **现金分红单列**：`dividend_cash` 与历史码 `dividend` 都认（真机两码并存，
   #2171 实测 69/66 笔），计入所属周期窗口的 `dividend_total`，**不进盈亏样本**
   （分红不是平仓决策）。
5. **`is_income` 收益行一律排除**（#863）；**类现金资产默认排除**
   （`EXCLUDED_ASSET_TYPES`：货基/逆回购/cash，与 behavior/XIRR 同一套），
   传 `include_cash_equivalents=True` 才纳入。
6. **symbol 收敛**：清仓后持仓行已删，无法经持仓侧归一（`symbol_scope` 两步法
   依赖持仓行），故分组键直接用 `symbol_identity(symbol, asset_type)`（#1662
   单一真相源，吃流水自带的 asset_type 快照）——同一标的的写法变体（实测
   `HK00700` / `00700.HK`）归为一轮；跨市场同 digits 的不同产品（如指数与股票）
   身份键不同、不合并。多账户合并（产品级口径，与 behavior/XIRR 一致）。

**两级模型（勿再造第三套口径）**：一轮周期 = 一段持仓生命周期（首买 → 份额
归零），轮内的每一笔买卖 = leg。卖出 leg 按 FIFO 配对出**该笔**已实现盈亏，份额未
归零 = 减仓、归零 = 清仓——「清仓记录」与「减仓记录」是同一张表的 `is_final` 标记，
不是两张表。`include_legs=True` 时每个周期多出 `legs`（逐笔），且**逐笔盈亏之和恒等于
周期盈亏**（同一个 FIFO 队列，同一套摊销，见 `_append_sell_leg`）。

**进行中的轮次（`include_open`）**：数据末尾队列仍非空的轮次默认不产出（上面第 2 条）。
但「减仓了但没卖完」是用户明确要看的东西，故 `include_open=True` 时另出一份
`open_cycles`——**只收 `sell_count > 0` 的**（从没卖过的纯持仓属于持仓页，不是减仓
记录），标 `is_open=True`，**不进 `summary` 的胜率/盈亏比样本**。两份分开下发而不是
混进 `cycles`，是因为汇总只算已关闭轮次：混在一起用户拿列表加总永远对不上
「累计已实现盈亏」，数字与标签对不上比空态更坏。

单位：流水侧 amount/fee 为**分**、份额为 0.0001 份整数；出参一律**元**（round 2）、
日期 ISO 字符串。

区间筛选（#2774）：`start_date` / `end_date` 按 **`last_sell_date`（末卖日）** 裁剪，
且**必须在周期聚合之后**滤——先截流水会把「首买在窗口外、末卖在窗口内」的周期
算成 partial（`pnl_known=False`），胜率样本凭空少一截。这条不是优化取舍，
是口径正确性问题：同一份数据换窗口看，周期本身的可算性不该变。

样本选择偏差（#2773，必须和本模块一起读）：本模块的胜率**只统计已清仓周期**，
套牢未卖的浮亏不在分母里，故胜率系统性偏乐观。`count_unrealized_losses` 给出的
`summary.unrealized_count`（当前持仓中仍浮亏的标的数）是与胜率并列的限定条件，
不是可选的附加洞察——单看胜率等于看一个被挑过的样本。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from loguru import logger

from app.core.money import Money
from app.core.symbol_utils import strip_exchange_prefix, symbol_identity
from app.services.analytics.cleared_cycle_ledgers import attach_ledger_names

# 入队的份额增加类型（deposit 不进队：现金类无份额概念，与 behavior 同口径）
_BUY_LOT_TYPES = frozenset({'buy', 'dividend_reinvest'})
_SELL_TYPE = 'sell'
# 现金分红：历史码 dividend + 新码 dividend_cash 并存（#2171 实测）
_DIVIDEND_TYPES = frozenset({'dividend', 'dividend_cash'})

_CENTS_PER_YUAN = 100

_CAVEATS = [
    '盈亏按 FIFO 配对自算（卖出回款−配对买入成本），不读流水 realized_pnl 列（存量库该列全 0）',
    '周期 = 首买→份额归零；数据末尾仍持有的标的未完结，不产出',
    '部分配对（先卖后买/无买入流水）的周期不进胜率与盈亏比样本',
    '现金分红单列不计入盈亏样本；symbol 按归一身份键分组（#1662，吃流水 asset_type 快照）',
    '胜率只统计已清仓周期：套牢未卖的浮亏不在分母里，故与 unrealized_count 并列看才不失真',
]


def _txn_date(txn: Any) -> Optional[date]:
    """确认日优先、交易日兜底（与 behavior/XIRR 同一语义）。"""
    d = getattr(txn, 'confirm_date', None) or getattr(txn, 'trade_date', None)
    if isinstance(d, datetime):
        d = d.date()
    return d


def _is_income_row(txn: Any) -> bool:
    # #863 收益行标记：NULL = 未标记（历史数据），仅 True 才排除
    return bool(getattr(txn, 'is_income', None))


def _group_key(txn: Any) -> str:
    """周期分组键 = symbol 归一身份键（#1662 单一真相源），异常退字面量。

    为什么不能按字面量（或只剥前缀）分组：同一标的的写法变体在流水里**真实并存**
    （端到端实测：买入写 `HK00700`、卖出写 `00700.HK`），字面量分组会把一轮周期
    劈成两半、卖出变成「无周期可归集」。清仓后持仓行已删，走不了
    `symbol_scope` 的「持仓侧两步法」，故直接用流水自带的 `asset_type` 快照做
    身份归一（与 `positions.symbol_norm` 同一个函数、同一套口径）。
    """
    raw = getattr(txn, 'symbol', None) or ''
    if not raw:
        return ''
    try:
        return symbol_identity(raw, getattr(txn, 'asset_type', None)) or raw
    except Exception:  # noqa: BLE001 — 归一失败退字面量，不让整个聚合失败
        return raw


def _yuan(cents: Optional[int]) -> Optional[float]:
    if cents is None:
        return None
    return round(cents / _CENTS_PER_YUAN, 2)


def _price_yuan(txn: Any, shares_units: int, amount_cents: int) -> Optional[float]:
    """成交单价（元/份）：优先流水 `price` 列（0.0001 元），缺失时由金额 ÷ 份额反算。

    为什么不能只用 `amount / quantity`：份额是 0.0001 份整数、金额是分，两次整除会
    把 2.000 元算成 1.99；`price` 列本身就是成交价快照，更准。但导入流水里 `price`
    常为 0，此时反算好过留空——**反算值标注来源由前端决定**，这里只保证不返回 0 冒充
    「免费成交」。

    `shares_units` 是库里的最小单位（0.0001 份），反算前必须换成份，否则价差一万倍。
    """
    raw = getattr(txn, 'price', None)
    if raw:
        return round(int(raw) / 10000, 4)
    shares = Money.min_unit_to_shares(shares_units)
    if shares > 0 and amount_cents:
        return round(amount_cents / _CENTS_PER_YUAN / shares, 4)
    return None


def _new_cycle(symbol: str, name: Optional[str], first_buy: date, number: int, identity: str) -> Dict[str, Any]:
    return {
        'symbol': symbol,
        'identity': identity,
        'name': name,
        'cycle_number': number,
        'first_buy_date': first_buy,
        'last_sell_date': None,
        'buy_count': 0,
        'sell_count': 0,
        'trade_count': 0,
        'total_buy_cents': 0,
        'total_sell_cents': 0,
        'matched_cost_cents': 0,
        'realized_pnl_cents': None,
        'dividend_cents': 0,
        'weighted_days': 0,
        'matched_shares': 0,
        'partial': False,
        'legs': [],
    }


def _append_buy_leg(cycle: Dict[str, Any], txn: Any, d: Optional[date], shares: int, amount_cents: int) -> None:
    """记一笔买入 leg：轮内第 1 笔叫「建仓」，之后叫「加仓」。

    判定用**自增后**的 `buy_count`（调用方先 `+= 1` 再调本函数），故第 1 笔恒为 1。
    """
    cycle['legs'].append(
        {
            'txn_id': getattr(txn, 'id', None),
            'date': d.isoformat() if d else None,
            'txn_type': 'buy',
            'op': '建仓' if cycle['buy_count'] == 1 else '加仓',
            # 品类快照：前端按它决定价格小数位（基金 4 位 / 股票 2 位），
            # 不能从 symbol 形态猜——场内 ETF 与股票长得一样但位数不同
            'asset_type': getattr(txn, 'asset_type', None),
            'shares': Money.min_unit_to_shares(shares),
            'price': _price_yuan(txn, shares, amount_cents),
            'amount': _yuan(amount_cents),
            'fee': _yuan(int(getattr(txn, 'fee', None) or 0)),
            'matched_cost': None,
            'realized_pnl': None,
            'pnl_pct': None,
            'is_final': False,
        }
    )


def _append_sell_leg(
    cycle: Dict[str, Any],
    txn: Any,
    d: Optional[date],
    shares: int,
    amount_cents: int,
    matched_shares: int,
    matched_cost_cents: int,
    *,
    is_final: bool,
) -> None:
    """记一笔卖出 leg：份额归零叫「清仓」，否则叫「减仓」。

    **该笔盈亏只在全额配对时给数**：`matched_shares < shares`（先卖后买 / 导入缺
    买入流水）或批次无成本时，这一笔的盈亏算不出来 → `None`，前端显示 `--`。
    这与周期级 `pnl_known` 同一条纪律（不编造成本），只是粒度落到笔上。

    恒等式：非 partial 周期里 `sum(legs.realized_pnl) == cycle.realized_pnl`。
    不成立就说明两处摊销口径漂了，是 bug 而不是取整误差。
    """
    known = matched_shares >= shares and matched_cost_cents > 0
    pnl_cents = amount_cents - matched_cost_cents if known else None
    cycle['legs'].append(
        {
            'txn_id': getattr(txn, 'id', None),
            'date': d.isoformat() if d else None,
            'txn_type': 'sell',
            'op': '清仓' if is_final else '减仓',
            'asset_type': getattr(txn, 'asset_type', None),
            'shares': Money.min_unit_to_shares(shares),
            'price': _price_yuan(txn, shares, amount_cents),
            'amount': _yuan(amount_cents),
            'fee': _yuan(int(getattr(txn, 'fee', None) or 0)),
            'matched_cost': _yuan(matched_cost_cents) if known else None,
            'realized_pnl': _yuan(pnl_cents),
            'pnl_pct': (
                round(pnl_cents / matched_cost_cents * 100, 2)
                if pnl_cents is not None and matched_cost_cents > 0
                else None
            ),
            'is_final': is_final,
        }
    )


def _aggregate(
    transactions: Sequence[Any],
    *,
    include_legs: bool = False,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """由流水序列聚合出（已关闭周期, 进行中轮次）——纯函数，不碰 db、不做资产类型过滤。

    拆成内部分两步是因为「进行中的轮次」只服务减仓视图，而 `compute_cleared_cycles`
    的既有调用方（复盘页 / 测试）只认一个列表：合并成一次返回会让它们全部改成解包，
    收益为零、风险不小。对外仍暴露 `compute_cleared_cycles`，本函数负责给
    `build_cleared_cycles` 同时拿两份。

    Args:
        transactions: 具备 ``txn_type / quantity / amount / confirm_date /
            trade_date / is_income / symbol`` 属性的对象序列（Transaction 或
            同形态 duck-type）。内部按交易日升序重排，乱序输入安全；按
            ``symbol_identity(symbol, asset_type)`` 分组，多账户合并。
        include_legs: 是否产出轮内逐笔（`legs`）。默认 False——逐笔会把响应放大
            一个量级，只有要展示「这一轮怎么赚的」的调用方才开。

    Returns:
        ``(closed, open)``：均已按日期降序。``closed`` 按 `last_sell_date`，
        ``open`` 按 `first_buy_date`（进行中的轮次没有末卖日）。``open`` 只含
        ``sell_count > 0`` 的轮次，见模块 docstring「进行中的轮次」。
    """
    ordered = sorted(
        (t for t in (transactions or []) if not _is_income_row(t) and getattr(t, 'txn_type', None)),
        key=lambda t: _txn_date(t) or date.min,
    )

    queues: Dict[str, List[Dict[str, Any]]] = {}  # group → FIFO 批次 [{'date','shares','cost'}]
    cycles: Dict[str, List[Dict[str, Any]]] = {}  # group → 已关闭周期
    open_cycle: Dict[str, Optional[Dict[str, Any]]] = {}  # group → 进行中周期
    unmatched_sells = 0

    for txn in ordered:
        txn_type = txn.txn_type
        key = _group_key(txn)
        if not key:
            continue  # symbol 缺失无法归属，跳过（不静默计入任何组）
        d = _txn_date(txn)
        cycle = open_cycle.get(key)

        if txn_type in _DIVIDEND_TYPES:
            # 现金分红：计入当前周期窗口（若有），不进配对、不进样本
            if cycle is not None:
                cycle['dividend_cents'] += int(getattr(txn, 'amount', None) or 0)
            continue

        if txn_type in _BUY_LOT_TYPES:
            shares = int(getattr(txn, 'quantity', None) or 0)
            amount = int(getattr(txn, 'amount', None) or 0)
            if shares <= 0:
                continue  # qty=0 的“买入”（异常/导入噪声）：不占份额、不开周期
            if cycle is None:
                # 开周期：首买日、序号按该 group 已关闭周期数递增
                number = len(cycles.get(key, [])) + 1
                cycle = _new_cycle(
                    getattr(txn, 'symbol', None) or key, getattr(txn, 'position_name', None), d, number, key
                )
                open_cycle[key] = cycle
            cycle['buy_count'] += 1
            cycle['trade_count'] += 1
            cycle['total_buy_cents'] += amount
            # 展示名取最近一次非空写（流水快照可能比开周期时更完整）
            cycle['name'] = getattr(txn, 'position_name', None) or cycle['name']
            cycle['symbol'] = getattr(txn, 'symbol', None) or cycle['symbol']
            cycle.setdefault('ledger_ids', set()).add(getattr(txn, 'ledger_id', None))
            queues.setdefault(key, []).append({'date': d, 'shares': shares, 'cost': amount})
            if include_legs:
                _append_buy_leg(cycle, txn, d, shares, amount)
            continue

        if txn_type != _SELL_TYPE:
            continue  # deposit/withdraw/拆分/兑付/扣税/其他：不进 share 周期口径

        sell_shares = abs(int(getattr(txn, 'quantity', None) or 0))
        if sell_shares == 0:
            # 场外转出等无份额卖出：不可配对、不关周期，也不污染周期盈亏样本（与 behavior 同口径：只进 unmatched 计数）
            unmatched_sells += 1
            continue

        if cycle is None:
            # 无进行中周期的卖出（存量迁移：先卖后买/无买入流水）→ 无周期可归集
            unmatched_sells += 1
            continue

        cycle['sell_count'] += 1
        cycle['trade_count'] += 1
        sell_cents = int(getattr(txn, 'amount', None) or 0)
        cycle['total_sell_cents'] += sell_cents
        cycle['name'] = getattr(txn, 'position_name', None) or cycle['name']
        cycle['symbol'] = getattr(txn, 'symbol', None) or cycle['symbol']
        cycle.setdefault('ledger_ids', set()).add(getattr(txn, 'ledger_id', None))

        queue = queues.setdefault(key, [])
        matched = 0
        cost = 0
        days_weighted = 0
        fully_matched = True
        while matched < sell_shares and queue:
            lot = queue[0]
            take = min(sell_shares - matched, lot['shares'])
            if lot['date'] is not None and d is not None:
                days_weighted += take * max((d - lot['date']).days, 0)
            if lot['shares'] > 0 and lot['cost'] > 0:
                # 成本按份额摊销，批次剩余成本同步扣减（behavior 同款，防重复摊销）
                take_cost = lot['cost'] * take // lot['shares']
                cost += take_cost
                lot['cost'] -= take_cost
            else:
                fully_matched = False  # 批次无成本信息 → 盈亏不可算
            matched += take
            lot['shares'] -= take
            if lot['shares'] == 0:
                queue.pop(0)

        cycle['weighted_days'] += days_weighted
        cycle['matched_shares'] += matched
        cycle['matched_cost_cents'] += cost
        if matched < sell_shares or not fully_matched:
            cycle['partial'] = True

        # 份额归零与否决定这一笔叫「清仓」还是「减仓」——leg 要在关周期**之前**记，
        # 否则末笔卖出永远标不成「清仓」
        is_final = not queue
        if include_legs:
            _append_sell_leg(cycle, txn, d, sell_shares, sell_cents, matched, cost, is_final=is_final)

        if is_final:
            # 份额归零 → 周期关闭。盈亏 = 本轮全部卖出回款 − 本轮全部配对成本
            # （非 partial 周期下每笔 sell 均全额配对，故总额口径与逐笔累计等价）
            if not cycle['partial']:
                cycle['realized_pnl_cents'] = cycle['total_sell_cents'] - cycle['matched_cost_cents']
            cycle['last_sell_date'] = d
            cycles.setdefault(key, []).append(cycle)
            open_cycle[key] = None

    closed = [_export_cycle(c, include_legs=include_legs, is_open=False) for g in cycles.values() for c in g]
    closed.sort(key=lambda c: (c['last_sell_date'] or '', c['symbol'] or ''), reverse=True)

    # 进行中：只收「卖过但没卖完」的轮次。从没卖过的纯持仓属于持仓页，不是减仓记录
    # ——把它也吐出来会让本区块变成第二个持仓列表，且用户点进去看不到任何「减仓」。
    opened: List[Dict[str, Any]] = []
    for key, c in open_cycle.items():
        if c is None or c['sell_count'] <= 0:
            continue
        remaining = sum(lot['shares'] for lot in queues.get(key, []))
        opened.append(_export_cycle(c, include_legs=include_legs, is_open=True, open_shares=remaining))
    opened.sort(key=lambda c: (c['first_buy_date'] or '', c['symbol'] or ''), reverse=True)

    logger.debug(
        f'清仓周期聚合：{len(closed)} 个已关闭周期 / {len(opened)} 个进行中轮次，未归集卖出 {unmatched_sells} 笔'
    )
    return closed, opened


def _export_cycle(
    c: Dict[str, Any],
    *,
    include_legs: bool,
    is_open: bool,
    open_shares: int = 0,
) -> Dict[str, Any]:
    """把内部聚合 dict 转成 API 出参（元 / ISO 日期 / 内部中间字段不外泄）。

    已关闭与进行中走**同一个**转换，只有三处差异：

    1. 进行中没有 `last_sell_date`（周期没关）；
    2. 进行中的 `realized_pnl` 是「**已落袋的那部分**」（已卖出的配对盈亏），
       不是整轮收益——整轮收益要等清仓才算得出来，前端必须按 `is_open` 改文案；
    3. 进行中多 `open_shares`（还剩多少份额没卖）。
    """
    if c['partial']:
        realized_cents: Optional[int] = None
    elif is_open:
        # 与关闭时的口径同一条公式（回款 − 配对成本），只是队列里还有份额
        realized_cents = c['total_sell_cents'] - c['matched_cost_cents']
    else:
        realized_cents = c['realized_pnl_cents']

    row: Dict[str, Any] = {
        'symbol': c['symbol'],
        # 归一身份键（#2774）：产品数按它去重。不能用 symbol 字面量——
        # 同一标的的写法变体（HK00700 / 00700.HK）会被数成两个产品。
        'identity': c['identity'],
        'name': c['name'],
        'cycle_number': c['cycle_number'],
        'first_buy_date': c['first_buy_date'].isoformat() if c['first_buy_date'] else None,
        'last_sell_date': c['last_sell_date'].isoformat() if c['last_sell_date'] else None,
        'buy_count': c['buy_count'],
        'sell_count': c['sell_count'],
        'trade_count': c['trade_count'],
        'total_buy_amount': _yuan(c['total_buy_cents']),
        'total_sell_amount': _yuan(c['total_sell_cents']),
        'realized_pnl': _yuan(realized_cents),
        'pnl_pct': (
            round(realized_cents / c['matched_cost_cents'] * 100, 2)
            if realized_cents is not None and c['matched_cost_cents'] > 0
            else None
        ),
        'avg_holding_days': (round(c['weighted_days'] / c['matched_shares'], 1) if c['matched_shares'] > 0 else None),
        'dividend_total': _yuan(c['dividend_cents']) if c['dividend_cents'] else None,
        'ledger_ids': sorted(filter(None, c.get('ledger_ids', ()))),  # 中间字段，见 cleared_cycle_ledgers
        'pnl_known': realized_cents is not None,
        'is_open': is_open,
        'caveats': list(_CAVEATS),
    }
    if is_open:
        row['open_shares'] = Money.min_unit_to_shares(open_shares)
    if include_legs:
        row['legs'] = [dict(leg) for leg in c.get('legs', ())]
    return row


def compute_cleared_cycles(
    transactions: Sequence[Any],
    *,
    include_legs: bool = False,
) -> List[Dict[str, Any]]:
    """已关闭周期列表（对外兼容入口）。

    `_aggregate` 同时算出了进行中的轮次，但复盘页/汇总只认已关闭的那一份，故这里
    只回第一个元素。要减仓视图请直接用 `build_cleared_cycles(..., include_open=True)`。
    """
    closed, _ = _aggregate(transactions, include_legs=include_legs)
    return closed


def summarize_cycles(
    cycles: Sequence[Dict[str, Any]],
    *,
    unrealized_count: Optional[int] = None,
) -> Dict[str, Any]:
    """跨周期汇总：胜率 / 盈亏比 / 平均持有天数 / 累计已实现盈亏。

    样本口径与 behavior 对齐：仅 `pnl_known=True` 的周期进胜率/盈亏比；
    零盈亏周期计样本不计胜负；无亏损笔时盈亏比回 None（不输出 Infinity）。

    Args:
        unrealized_count: 当前持仓中仍浮亏的标的数（#2773 的样本选择偏差对冲，
            由 `count_unrealized_losses` 查库得到）。纯函数不查库，故由调用方传入；
            ``None`` 表示**没算**（调用方没要这个数），与 ``0``（算了，一只都没浮亏）
            必须区分——前端据此决定是「并列 0」还是「不显示」，混成 0 会让
            「没查」看起来像「很健康」。
    """
    known = [c for c in (cycles or []) if c.get('pnl_known')]
    wins = [c for c in known if (c.get('realized_pnl') or 0) > 0]
    losses = [c for c in known if (c.get('realized_pnl') or 0) < 0]
    holding = [c['avg_holding_days'] for c in known if c.get('avg_holding_days') is not None]

    win_rate = round(len(wins) / len(known) * 100, 2) if known else None
    profit_loss_ratio = None
    if wins and losses:
        avg_win = sum(c['realized_pnl'] for c in wins) / len(wins)
        avg_loss = abs(sum(c['realized_pnl'] for c in losses) / len(losses))
        profit_loss_ratio = round(avg_win / avg_loss, 4) if avg_loss > 0 else None

    # 产品数（#2774）：按归一身份键去重，而非 symbol 字面量——同一标的的写法变体
    # （HK00700 / 00700.HK）在流水里真实并存，按字面量数会把 1 只数成 2 只。
    # 与 `cycle_count` 是两个不同的问题：「清过 3 轮」和「清过 3 只」不是一回事。
    identities = {(c.get('identity') or c.get('symbol') or '') for c in (cycles or [])}
    identities.discard('')

    return {
        'cycle_count': len(cycles or []),
        'product_count': len(identities),
        'sample_count': len(known),
        'win_count': len(wins),
        'loss_count': len(losses),
        'win_rate': win_rate,
        'profit_loss_ratio': profit_loss_ratio,
        'avg_holding_days': round(sum(holding) / len(holding), 1) if holding else None,
        'realized_pnl_total': round(sum(c['realized_pnl'] for c in known), 2) if known else None,
        'total_trade_count': sum(c.get('trade_count') or 0 for c in (cycles or [])),
        # 与时间窗口**无关**的点位事实（当前持仓），故不随 start_date 变化
        'unrealized_count': unrealized_count,
        'caveats': list(_CAVEATS),
    }


def _parse_iso_date(value: Optional[str], field: str) -> Optional[date]:
    """解析 YYYY-MM-DD；空值返回 None，格式错抛 ValueError（视图层转 400）。"""
    raw = (value or '').strip()
    if not raw:
        return None
    try:
        return datetime.strptime(raw, '%Y-%m-%d').date()
    except (ValueError, TypeError):
        raise ValueError(f'{field} 格式应为 YYYY-MM-DD，收到 {raw!r}') from None


def filter_cycles_by_sell_date(
    cycles: Sequence[Dict[str, Any]],
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
) -> List[Dict[str, Any]]:
    """按**末卖日**裁剪已聚合好的周期（#2774）。

    必须在 `compute_cleared_cycles` **之后**调用。先按日期截流水再聚合是错的：
    「首买在窗口外、末卖在窗口内」的周期会被算成部分配对（卖出找不到买入成本），
    于是 `pnl_known=False`、掉出胜率样本——同一轮周期，换个窗口看可算性就变了。
    先聚后滤则保证「周期怎么算」与「看哪一段」互不影响。

    `last_sell_date` 为 None 的周期（理论上不存在：周期关闭时必然写入）在任一
    边界存在时被排除——无法判断它落在窗口内，不猜。
    """
    if start_date is None and end_date is None:
        return list(cycles or [])
    lo = start_date.isoformat() if start_date else None
    hi = end_date.isoformat() if end_date else None
    kept: List[Dict[str, Any]] = []
    for c in cycles or []:
        sold = c.get('last_sell_date')
        if not sold:
            continue
        # ISO 日期字符串可直接字典序比较（零填充定长），不必再转回 date
        if lo and sold < lo:
            continue
        if hi and sold > hi:
            continue
        kept.append(c)
    return kept


# ── 清仓后涨跌幅（#2773）────────────────────────────────────────────────────
# 四个状态码互斥且穷尽；**算不出一律回 None + 状态**，禁止回 0 ——
# 「卖掉之后没涨没跌」和「根本没有净值可算」是两件事，混成 0 会让复盘结论
# 系统性地偏向「卖得都对」。
POST_CLEAR_OK = 'ok'
POST_CLEAR_NO_ANCHOR = 'no_nav_at_sell'
POST_CLEAR_NO_AFTER = 'no_nav_after'
POST_CLEAR_NOT_SUPPORTED = 'not_supported'


def _aligned_pair(
    anchor: Optional[Tuple[Optional[float], Optional[float], date]],
    latest: Optional[Tuple[Optional[float], Optional[float], date]],
) -> Optional[Tuple[float, float, date, date, str]]:
    """取**同口径**的前后两点：两边都有 acc_nav 就用 acc，否则两边都用 unit_nav。

    混用会直接算错：acc_nav 含分红再投、unit_nav 不含，一边 acc 一边 unit 时，
    中间只要分过红，看起来就像凭空涨了一截。宁可返回 None（降级成「算不出」），
    也不混口径凑一个数出来。

    返回值末位是**实际使用的口径**（``acc_nav`` / ``unit_nav``）：这个数要落进
    `post_clear_basis` 随值下发，用户才能判断「分红算没算进去」。不标口径的话，
    同一列里混着两种算法，谁也说不清某一行为什么和别人不一样。
    """
    if not anchor or not latest:
        return None
    a_unit, a_acc, a_date = anchor
    l_unit, l_acc, l_date = latest
    if a_acc is not None and l_acc is not None:
        return (a_acc, l_acc, a_date, l_date, 'acc_nav')
    if a_unit is not None and l_unit is not None:
        return (a_unit, l_unit, a_date, l_date, 'unit_nav')
    return None


def _exchange_pair(
    anchor: Optional[Tuple[Optional[float], Optional[float], date]],
    latest: Optional[Tuple[Optional[float], Optional[float], date]],
) -> Optional[Tuple[float, float, date, date, str]]:
    """场内：取前复权收盘价（``adj_close``），**不用**未复权 ``close``。

    跨分红除权时未复权价会向下跳一个分红台阶，于是「卖出后跌了 5%」可能纯属除权——
    那是把分红记成亏损，方向都错了。故场内只认前复权，缺了就报「算不出」。
    """
    if not anchor or not latest:
        return None
    a_adj, _, a_date = anchor
    l_adj, _, l_date = latest
    if a_adj is None or l_adj is None or a_adj <= 0:
        return None
    return (a_adj, l_adj, a_date, l_date, 'adj_close')


def attach_post_clear_performance(
    cycles: Sequence[Dict[str, Any]],
    anchors: Dict[Tuple[str, str], Tuple[Optional[float], Optional[float], date]],
    latest: Dict[str, Tuple[Optional[float], Optional[float], date]],
) -> List[Dict[str, Any]]:
    """给每个已清仓周期补「清仓后涨跌幅」（#2773，原地写入并返回该批 dict）。

    这个指标回答的是**卖出决策对不对**：卖掉之后它涨了还是跌了。它只对已清仓
    有意义，故不放进 `compute_cleared_cycles` 的通用出参，而是单独一趟补齐——
    取数要碰 `daily_worth` / `price_history`，纯聚合函数不该有 db 依赖。

    场所决定口径（`identity` 前缀，与周期分组同一个键）：

    - ``OTC:`` 场外基金 → `daily_worth`，acc_nav 优先、缺失回落 unit_nav；
    - ``EXCHANGE:`` 场内 → `price_history.adj_close`（前复权）；
    - ``NO_VENUE:`` 无场所实体（经理 / 投顾组合 / 指数）→ ``not_supported``，
      没有可信市价就不假装能算。

    Args:
        cycles: `compute_cleared_cycles` 的产物（元素被原地修改）。
        anchors: ``{(identity, 'YYYY-MM-DD'): (主, 备, 日期)}``。键里带日期，是因为
            同一标的可以清仓多轮，每轮锚点各不相同。场外主/备是 ``(unit, acc)``，
            场内主是 ``adj_close``、备恒为 None。
        latest: ``{identity: (主, 备, 日期)}``，库中最新一条。

    Returns:
        同一批周期 dict 组成的新列表（元素对象是同一批，便于链式调用）。

    状态语义（**禁止把算不出回成 0**）：
        - ``ok``：算出来了，同时给 ``post_clear_as_of``（最新净值日 / 交易日）与
          ``post_clear_basis``（用了哪个口径）；
        - ``no_nav_at_sell``：卖出日及之前没有可用价（场外无净值 / 场内无前复权价）。
          多为 #2343 之前清仓的周期（持仓行被物理删除、历史数据从没拉过）；
        - ``no_nav_after``：有锚点，但卖出之后没有更新的数据（净值停更 / 行情停更）。
          此时涨跌幅恒为 0，那是「没数据」不是「没涨」；
        - ``not_supported``：无交易场所的实体（经理 / 投顾组合 / 指数），或场内缺
          前复权价——不动用未复权 ``close`` 顶替。

    ``post_clear_as_of`` 只在 ``ok`` 时有值。不返回这个日期，用户会把一个可能停在
    几个月前的数当成实时值——「截至」必须跟着数一起走（#2773 验收口径）。
    """
    for c in cycles or []:
        identity = c.get('identity') or ''
        c['post_clear_pct'] = None
        c['post_clear_as_of'] = None
        c['post_clear_basis'] = None
        c['post_clear_status'] = POST_CLEAR_NOT_SUPPORTED

        is_otc = identity.startswith('OTC:')
        is_exchange = identity.startswith('EXCHANGE:')
        if not (is_otc or is_exchange):
            continue  # 无场所实体：没有可信市价，不猜

        sold = c.get('last_sell_date')
        if not sold:
            c['post_clear_status'] = POST_CLEAR_NO_ANCHOR
            continue

        anchor = anchors.get((identity, sold))
        latest_row = latest.get(identity)
        pair = _aligned_pair(anchor, latest_row) if is_otc else _exchange_pair(anchor, latest_row)
        if pair is None:
            c['post_clear_status'] = POST_CLEAR_NO_ANCHOR
            continue
        a_val, l_val, a_date, l_date, basis = pair
        if l_date <= a_date:
            c['post_clear_status'] = POST_CLEAR_NO_AFTER
            continue

        c['post_clear_pct'] = round((l_val / a_val - 1) * 100, 2)
        c['post_clear_as_of'] = l_date.isoformat()
        c['post_clear_basis'] = basis
        c['post_clear_status'] = POST_CLEAR_OK

    return list(cycles or [])


def _attach_post_clear(db, cycles: Sequence[Dict[str, Any]]) -> None:
    """取锚点与最新价，补齐「清仓后涨跌幅」（#2773 的 db 侧，原地写入）。

    查询次数：场外 = 不同清仓日数量 + 1（最新净值）；场内 = 不同清仓日数量 + 1
    （最新交易日）。同一天清仓的多只标的合并成一次批量查询。为什么不一次 SQL
    全取：每轮周期的锚点日期各不相同，而「每只取 <= 各自日期的最近一条」在一条
    SQL 里表达不出来（得用变日期子查询），退化成 N 次轻量查询反而更简单可靠——
    周期量级是几十条，且这条路径只在用户打开复盘页时走一次。

    场外与场内**分两路取数**：一个读 `daily_worth`（净值），一个读 `price_history`
    （前复权收盘价）。口径互不相通，故不能合成一次查询，也不能互相顶替。
    """
    from app.services.adj_close_lookup import get_adj_close_at_or_before, symbol_of_exchange_identity
    from app.services.nav_service import NavService

    otc_by_day: Dict[date, set] = {}
    otc_all: set = set()
    ex_by_day: Dict[date, set] = {}
    ex_all: set = set()
    for c in cycles or []:
        identity = c.get('identity') or ''
        sold = c.get('last_sell_date')
        if not sold:
            continue
        d = _parse_iso_date(sold, 'last_sell_date')
        if d is None:
            continue
        if identity.startswith('OTC:'):
            code = identity.split(':', 1)[1]
            otc_all.add(code)
            otc_by_day.setdefault(d, set()).add(code)
        else:
            symbol = symbol_of_exchange_identity(identity)
            if symbol:
                ex_all.add(symbol)
                ex_by_day.setdefault(d, set()).add(symbol)

    if not otc_all and not ex_all:
        attach_post_clear_performance(cycles, {}, {})
        return

    anchors: Dict[Tuple[str, str], Tuple[Optional[float], Optional[float], date]] = {}
    for d, codes in otc_by_day.items():
        for code, triple in NavService.get_navs_at_or_before(db, sorted(codes), d).items():
            anchors[(f'OTC:{code}', d.isoformat())] = triple
    for d, symbols in ex_by_day.items():
        for symbol, pair in get_adj_close_at_or_before(db, sorted(symbols), d).items():
            # 场内的「备」恒为 None：只有前复权一种口径，没有可回落的东西
            anchors[(f'EXCHANGE:{symbol}', d.isoformat())] = (pair[0], None, pair[1])

    latest: Dict[str, Tuple[Optional[float], Optional[float], date]] = {}
    if otc_all:
        # 最新净值：以今天为上界的「最近一条」。走同一方法是为了口径一致——
        # 两边都带 acc_nav，下游才能配对；单开一个「只返回 unit_nav」的查询
        # 会让 `_aligned_pair` 全部退化成 unit 口径，分红再投的标的就被算小。
        for code, triple in NavService.get_navs_at_or_before(db, sorted(otc_all), date.today()).items():
            latest[f'OTC:{code}'] = triple
    if ex_all:
        for symbol, pair in get_adj_close_at_or_before(db, sorted(ex_all), date.today()).items():
            latest[f'EXCHANGE:{symbol}'] = (pair[0], None, pair[1])

    attach_post_clear_performance(cycles, anchors, latest)


def _position_identity(position: Any) -> str:
    """持仓的身份键：优先读库内 `symbol_norm`，缺失时现算（#1662 单一真相源）。"""
    norm = getattr(position, 'symbol_norm', None)
    if norm:
        return norm
    try:
        return symbol_identity(getattr(position, 'symbol', None), getattr(position, 'asset_type', None))
    except Exception:  # noqa: BLE001 — 归一失败退空串，不参与计数
        return ''


def count_unrealized_losses(
    db,
    family_id: int = 1,
    *,
    ledger_id: Optional[int] = None,
    portfolio_id: Optional[int] = None,
    include_cash_equivalents: bool = False,
) -> int:
    """当前持仓中**仍在浮亏**的标的数（#2773：胜率的样本选择偏差对冲）。

    WHY 这个数字必须和胜率同时出现
        胜率只统计**已清仓**周期。卖掉赚钱的算赢，套牢不卖的浮亏还挂在账上、
        不进分母 —— 于是胜率系统性偏乐观（同类产品那个 78% 胜率就是这个产物）。
        只写一句 caveat 而不并列数字，等于让用户自己骗自己。所以这个数不是
        「附加洞察」，是**读胜率时必须同时看到的限定条件**。

    口径（宁可不数，不许编）
        - 只算 ``ownership_status='active'`` 且 ``quantity > 0``：清仓行已进周期口径，
          影子 E 账户行（shadow）不属总资产，两者都不进这里；
        - 只算 ``valuation_mode='nav'``：balance 模式（投顾/理财人工录入市值）没有
          可独立核验的市价，拿 override 与成本比出来的「浮亏」不可信；
        - 场外取**库内最新净值**（一次批量，不联网）；场内用 ``current_price`` 快照。
          **取不到价就跳过，不回落成 0** —— 把 current_price=0 当市价，会让每只
          缺价持仓都变成「浮亏」；
        - 按身份键去重（产品级口径，与 `product_count` 一致）。

    Returns:
        浮亏标的数（int，可为 0）。它是**点位事实**，与 `start_date` 窗口无关。
    """
    from app.core.asset_types import EXCLUDED_ASSET_TYPES
    from app.core.money import Money
    from app.domains.positions.models import Position
    from app.services.nav_service import NavService
    from app.services.pnl_service import position_pnl_cents
    from app.services.scope import filter_positions_by_scope

    query = db.query(Position).filter(
        Position.family_id == family_id,
        Position.ownership_status == 'active',
        Position.quantity > 0,
    )
    if not include_cash_equivalents:
        # NULL 的 asset_type 视为投资类（与 build_cleared_cycles 同口径）
        query = query.filter(Position.asset_type.is_(None) | Position.asset_type.not_in(EXCLUDED_ASSET_TYPES))
    # 账户 / 组合两档都收敛到 `scope.filter_positions_by_scope`（持仓侧唯一出口，
    # 组合档＝显式归属覆盖继承）；缓存已取出的持仓再做内存过滤，不必重查。
    scoped = filter_positions_by_scope(db, family_id, query.all(), ledger_id=ledger_id, portfolio_id=portfolio_id)
    positions = [p for p in scoped if (getattr(p, 'valuation_mode', None) or 'nav') == 'nav']
    if not positions:
        return 0

    identities = [_position_identity(p) for p in positions]
    otc_codes = sorted({i.split(':', 1)[1] for i in identities if i.startswith('OTC:')})
    navs = NavService.get_navs_at_or_before(db, otc_codes, date.today()) if otc_codes else {}

    losing: set = set()
    for position, identity in zip(positions, identities):
        if not identity:
            continue
        nav_yuan = None
        if identity.startswith('OTC:'):
            triple = navs.get(identity.split(':', 1)[1])
            if triple:
                # acc_nav 优先（含分红再投），缺失回落 unit_nav —— 与 post_clear 同口径
                nav_yuan = triple[1] if triple[1] is not None else triple[0]
        elif (getattr(position, 'current_price', None) or 0) > 0:
            nav_yuan = Money.price_units_to_yuan(position.current_price)
        if not nav_yuan or nav_yuan <= 0:
            continue  # 无可信市价 → 不判断盈亏，不把「缺数据」算成浮亏

        if position_pnl_cents(position, effective_nav_yuan=nav_yuan)['unrealized_pnl_cents'] < 0:
            losing.add(identity)

    return len(losing)


def build_cleared_cycles(
    db,
    family_id: int = 1,
    *,
    ledger_id: Optional[int] = None,
    portfolio_id: Optional[int] = None,
    symbol: Optional[str] = None,
    include_cash_equivalents: bool = False,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    include_post_clear: bool = False,
    include_legs: bool = False,
    include_open: bool = False,
) -> Dict[str, Any]:
    """db 入口：按家庭取流水，聚合清仓周期 + 汇总。

    Args:
        db: 会话（transactions/positions 同库）。
        family_id: 家庭作用域（视图层经 ``get_family_id()`` 注入）。
        ledger_id: 可选，限定单账户；不传 = 家庭全部账户合并（产品级口径）。
        portfolio_id: 可选，限定单组合（与 ``ledger_id`` 互斥；归属按持仓判定，见
            ``services/transaction_scope.py``）。
        symbol: 可选，单标的过滤。按**归一身份键**匹配（与周期分组口径一致）：
            查询 ``00700.HK`` 可命中存成 ``HK00700`` 的流水，反之亦然。
            在 Python 侧过滤而非 SQL——``transactions`` 只有字面量 symbol、
            没有 symbol_norm 列，SQL 里做不了归一（#1662 同款约束）。
        include_cash_equivalents: 是否纳入类现金资产（默认排除，同 behavior/XIRR）。
        start_date / end_date: 可选区间（YYYY-MM-DD），按**末卖日**裁剪。缺省 = 投资以来
            （与 #2131 上线时的行为完全一致，老调用方零改动）。
        include_post_clear: 是否补「清仓后涨跌幅」（#2773）。默认 False——它要额外查
            `daily_worth`（锚点 + 最新），对不需要该指标的调用方是纯开销。开启后每个
            周期多两个字段：`post_clear_pct` 与 `post_clear_status`（语义见
            `attach_post_clear_performance`）。
        include_legs: 是否产出轮内逐笔（`legs`，见模块 docstring「两级模型」）。
            默认 False：逐笔把响应放大一个量级，只有要展示「这一轮怎么赚的」才开。
        include_open: 是否额外下发 `open_cycles`（进行中但已减过仓的轮次）。
            默认 False，且**不进 summary 样本**——汇总只算已关闭轮次，混进来会让
            列表加总与「累计已实现盈亏」永远对不上。

    Returns:
        ``{'cycles': [...], 'open_cycles': [...], 'summary': {...}}``。
        ``open_cycles`` 只在 ``include_open=True`` 时非空；它**不受** ``start_date`` /
        ``end_date`` 裁剪（进行中的轮次是点位事实，没有末卖日可裁）。
        ``summary.unrealized_count`` 是当前持仓中仍浮亏的标的数（#2773，与胜率并列读，
        抵消「只统计已清仓」的偏差），它不随 ``start_date`` / ``end_date`` 变化。
    """
    from app.core.asset_types import EXCLUDED_ASSET_TYPES
    from app.domains.transactions.models import Transaction
    from app.services.transaction_scope import filter_transactions_by_scope

    # 入参校验先做：格式错在查库前就 400，不白跑一次全量流水
    lo = _parse_iso_date(start_date, 'start_date')
    hi = _parse_iso_date(end_date, 'end_date')
    if lo and hi and lo > hi:
        raise ValueError(f'start_date 不能晚于 end_date（{lo} > {hi}）')

    # 流水与浮亏计数必须是同一 scope：各写一遍迟早漂移，故在这里收成一份 kwargs
    pos_scope = {'ledger_id': ledger_id, 'portfolio_id': portfolio_id}
    query = db.query(Transaction).filter(Transaction.family_id == family_id)
    if not include_cash_equivalents:
        # NULL 的 asset_type 默认视为投资类资产，纳入计算（与 behavior 同口径）
        query = query.filter(Transaction.asset_type.is_(None) | Transaction.asset_type.not_in(EXCLUDED_ASSET_TYPES))

    transactions = filter_transactions_by_scope(db, family_id, query.all(), **pos_scope)
    if symbol:
        # 双轨匹配：身份键相等（同场所同代码，如 HK00700 ↔ 00700.HK），
        # 或剥前缀字面量相等（查询侧没有 asset_type、定不了场所，如 600519 ↔ SH600519）。
        # 代价是跨场所同 digits 的不同产品会被一起命中——与分组口径的合并范围一致，可接受。
        try:
            wanted_identity = symbol_identity(symbol) or symbol
        except Exception:  # noqa: BLE001 — 归一失败退字面量
            wanted_identity = symbol
        wanted_stripped = strip_exchange_prefix(symbol)
        transactions = [
            t
            for t in transactions
            if _group_key(t) == wanted_identity
            or strip_exchange_prefix(getattr(t, 'symbol', None) or '') == wanted_stripped
        ]
    logger.debug(f'清仓周期聚合(family={family_id}, ledger={ledger_id})：候选流水 {len(transactions)} 笔')
    cycles, open_cycles = _aggregate(transactions, include_legs=include_legs)
    # 先聚合、后按末卖日裁剪（#2774 口径，见 filter_cycles_by_sell_date）
    cycles = filter_cycles_by_sell_date(cycles, lo, hi)
    if include_post_clear:
        # 只对**裁剪后**的周期取数：窗口外的不必查净值，省掉无谓查询
        _attach_post_clear(db, cycles)
    attach_ledger_names(db, cycles, family_id)
    if not include_open:
        # 没要减仓视图就别付账户名回填的钱（这趟是逐 id 查表）
        open_cycles = []
    else:
        # 进行中的轮次不受窗口裁剪：它没有末卖日可裁，且「现在还持有多少」是点位事实
        attach_ledger_names(db, open_cycles, family_id)
    # 浮亏标的数与窗口无关（当前持仓是点位事实），故不受 lo/hi 影响，恒算
    unrealized_count = count_unrealized_losses(
        db, family_id, **pos_scope, include_cash_equivalents=include_cash_equivalents
    )
    return {
        'cycles': cycles,
        'open_cycles': open_cycles,
        # 汇总只吃已关闭周期：进行中的轮次未结算，进分母会同时改掉胜率与累计盈亏
        'summary': summarize_cycles(cycles, unrealized_count=unrealized_count),
    }
