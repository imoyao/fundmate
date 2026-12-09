# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/10/6
# File : pnl_calendar.py
"""每日收益日历：as-of 派生日盈亏（#1812）。

为什么不用 `asset_snapshots`（issue 原方案）
------------------------------------------
`write_asset_snapshot`（`summary_service.py:752`）的取数链无日期过滤——
`get_distributions(db, family_id)` 不带日期参数、`_load_user_assets` 直接
`db.query(Position).filter(family_id, ownership_status='active').all()`。
它记的是**落库当日那一刻的当前状态**，不是「截至某日」的状态。后果有两条：

1. 历史快照永久冻结：全仓无失效/重算钩子（grep `recompute|invalidate|
   AssetSnapshot.*delete` 零命中），用户改持仓后日历历史数字不动；
2. 回填是**主动写错**而非写旧：今天跑 `write_asset_snapshot(db, fid, '2026-09-01')`
   会把今天的持仓市值贴上 9/1 的标签（docstring 称「用于历史回填」，实现不支持）。

故本模块另起派生路径：从 `transactions` 的 as-of 份额 × 历史价格现算日盈亏。
**持仓一改，历史自动跟着变** —— 这正是 #1812 的核心诉求。

口径（口径唯一，前端不做二次计算）
----------------------------------
    shares_asof(pos, D) = Σ transactions.quantity  (confirm_date <= D, buy/deposit +, sell/withdraw −)
    daily_pnl(D)        = total_pnl_asof(D) − total_pnl_asof(D−')
                         其中 D−' = **上一 A 股开盘日**（非开盘日冻结基准，#2277：
                         周六 / 周日 / 节假日当日不出数，其间估值变动——货基周末
                         净值行、落在非交易日的当日预估——并入下一开盘日）；
                         total_pnl_asof(D) = Σ_pos [ mv_asof(D) − cost_basis_asof(D) + realized_asof(D) − buy_fee_asof(D) ]
                         （份额归零的持仓不退场，只留残值 `realized − buy_fee`；分红等
                          非份额流水的 `realized_pnl` 照样计入 —— 口径见 pnl_cleared_residual）

**建仓日按买入成本起算（2026-11-04 用户裁定）**：份额由 0 变正的那天，前值
水平值是「未持有」的 0，当日 `level = 市值 − 买入成本`——这正是「今天买的
场内标的今天涨跌」。旧实现把整笔建仓浮盈从当日差分里剔掉，导致这笔收益要等
**卖出那天**才以已实现的形式出现（不丢钱，但归期全错）。
成本缺失（`positions.avg_price` 为 0，买入流水未回填）时仍退回剔除，否则
`level` 会是整笔市值（实测 1/5 建仓日冒出的假盈亏），判据见 `_has_usable_cost`。

**为什么用 `total_pnl` 的日差分而不是 `net_worth` 日环比**：
`total_pnl` 是累计盈亏，买入建仓瞬间 `unrealized = 市值 − 成本 = 0`，追加投入不改变
盈亏总额 ⇒ 它的日差分**天然免疫资金流**。反之 `net_worth` 日环比会被存取款污染
（存入 ¥10,000 当天凭空「赚」10,000）。此约束须写进 UI 口径说明，否则用户看到假盈利。

七态（缺数据绝不能画成 0，见设计文档 §2.3；#1917 加 partial、#1942 拆休市）
--------------------------------------------------------------------------
    updown       真实盈亏（含**清仓残值变动日**，口径见 pnl_cleared_residual）
    zero         有价格序列但当日盈亏恰为 0
    partial      **部分断档**：当天有标的有真报价、也有标的没有 ⇒ 照常出数，
                 但标注「数据不完整」（#1917 的 C 方案，见状态判定处注释）
    no_price     无价格序列 —— `valuation_mode='balance'`（银行理财/投顾/实物），
                 其市值来自 `market_value_override` **单值非序列**，天然无历史；
                 切到这类账户若不区分，用户会以为功能坏了
    no_data      **A 股开盘日**却一个可用价都取不到（净值未出 / 快照任务没跑）
    no_position  当天没有持仓（建仓前 / 清仓后），与「休市」「没数据」都无关
    closed       **非 A 股开盘日**（周末 / 法定节假日 / 调休补班的周末）。
                 判定优先级**最高**：先问交易日历，再问价格（2026-10-17 #2277，
                 周末曾因 no_price / partial 分支排在前而被误判，前端 7 列兜底
                 随之把周六周日又排回日历）

`closed` 的判据是 `core/trading_calendar.is_trading_day()`（唯一权威出口，#1217），
**不是**「当天取不到价格」。#1942 之前，凡净值没同步到的交易日都被压成同一种
`closed`、UI 一律显示「休市」，用户看到「9 月一半都是休市」（真实库实测 30 天里
20 天无可用价），与真实开盘日历不符；更糟的是把「数据没同步」（用户该去跑同步任务）
误报成「市场关门」（用户只能干等），无从处置。现在两者必须可辨：
**有值但不全 → `partial`；一个值都没有 → 开盘日 `no_data` / 非开盘日 `closed`。**

跨域说明
--------
`positions` / `transactions` 属 user 域，`daily_worth` / `price_history` 属 market 域
（`core/db_factory.py:175-192`），两引擎无法 SQL JOIN。本模块先取键列表再用 `in_`
批量取价（AGENTS.md 数据域硬规则 §3 两步法），**不做 N+1**。
"""

import datetime as dt
from bisect import bisect_right
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from typing import Callable, Dict, Iterable, List, NamedTuple, Optional, Tuple

from loguru import logger
from sqlalchemy import func, tuple_
from sqlalchemy.orm import Session

from app.core.constants import EXCHANGE_RATES
from app.core.money import Money
from app.core.request_memo import memoized
from app.core.time_utils import now_shanghai
from app.core.trading_calendar import is_trading_day
from app.core.venues import EXCHANGE, OTC, venue_of_row
from app.domains.funds.models import DailyWorth, FundValuationDaily
from app.domains.positions.models import Position
from app.domains.price_history.models import PriceHistory
from app.domains.transactions.models import Transaction
from app.services import pnl_snapshot_store
from app.services.asset_class import CLASS_ORDER, class_of_position
from app.services.pnl_cleared_residual import ResidualBook, cleared_residual_day
from app.services.pnl_fees import fee_delta_cents
from app.services.pnl_service import (
    _DIVEST_TXN_TYPES,
    _INVEST_TXN_TYPES,
)
from app.services.scope import INCEPTION, filter_positions_by_scope, first_investment_date, resolve_scope_label

# 终点锚校准量的注入日（D80）：它不是流水，只是把 `positions.quantity` 与
# 流水净额之间的差额折进起始份额的技术手段。`first_txn_date`（「投资以来」起点）
# 必须排除它，否则年视图会把 1970 年当成第一笔建仓，画出几十个空年份。
_SHARE_ANCHOR_EPOCH = dt.date(1970, 1, 1)


class _TxnRow(NamedTuple):
    """`_as_of_shares` 用到的流水字段（列投影行）。

    属性名与 `Transaction` 一致 ⇒ `_effective_date` / `_build_per_pos` 逐字复用，
    口径零变化。真实库 1261 行：整实体水合 81ms → 列投影 14.3ms（5.7×）。
    首页今日收益 / 收益日历 / 收益归因三条路径都走这里。
    """

    position_id: Optional[int]
    txn_type: Optional[str]
    quantity: Optional[int]
    realized_pnl: Optional[int]
    confirm_date: Optional[dt.date]
    trade_date: Optional[dt.date]
    fee: Optional[int] = None


# 单价精度：场内 adj_close 为「元」浮点，需放大到 0.0001 元整数再喂 Money.multiply_price_quantity
_PRICE_SCALE = Decimal('10000')
_PRICE_QUANTITY_DIVISOR = Decimal('1000000')

# quantize 的目标常量：热路径里每调一次就 `Decimal('1')` 一次实测要 1.8µs，
# 全市场 9.3 万行净值就是 0.16 秒白花，故提到模块级只构造一次。
_PRICE_UNITS_ONE = Decimal('1')

# DailyWorth.unit_nav 是 SafeNumeric(18,6)（元），转 0.0001 元整数单位
_NAV_SCALE = Decimal('10000')

# 日历状态
STATE_UPDOWN = 'updown'
STATE_ZERO = 'zero'
STATE_NO_PRICE = 'no_price'
STATE_CLOSED = 'closed'
# #1942 起与 `STATE_CLOSED` 分家：开盘日**一个可用价都没有** = 数据没同步（no_data），
# 非开盘日 = 休市（closed）。混用会让「同步任务没跑」伪装成「市场关门」。
STATE_NO_DATA = 'no_data'
# 当天没有持仓（建仓前 / 清仓后）。既不是休市，也不是缺数据。
STATE_NO_POSITION = 'no_position'
# 部分断档（#1917 的 C 方案）：当天确有标的有真报价，另有标的当日无报价。
# **照常给出数值**（断档那几笔对 Σmv 与 Σcost 的影响在基准与当日之间对称抵消），
# 但用独立状态告知用户「该日数据不全」。不可与 `closed` 合并——那是「无数据」，
# 与「有数据但不完整」对用户是完全不同的含义。
#
# 与 #1942 的 `no_data` 分工：`partial` = 有真报价、只是不全（**照常出数**）；
# `no_data` = 一条真报价都没有（**不出数**）。两者都不可与 `closed`（真休市）混用。
STATE_PARTIAL = 'partial'

# 前值回填的**取数前扩天数**（#1812 引入，语义在 #2733 改过一次）。
#
# 历史：这里原本是「最多向前沿用 7 天价格」的**硬上限**。7 天刚够覆盖普通周末，
# 覆盖不了春节 / 国庆这类 8~10 天的长假——假后首日取不到前值，那笔持仓市值按 0 计，
# 净值曲线掉到地板再弹回（实测 2025-10-08 −8,458.78、次日 +8,870.50）。
#
# 现在：#2733 起取价改成「≤ 当日的最后已知净值」，**没有回看上限**——节假日 carry
# 本来就该诚实，基金真停发净值由 `no_price` 状态单独表达，不该用「归零」冒充。
# 这个常量因此只剩两个职责：
#   ① 取数窗口向前扩这么多天，保证**区间首日**也能取到前值（否则首日的答案取决于
#      查询起点，物化读与现算读会分叉，见 `fetch_start` 处的注释）；
#   ② 作为物化新鲜窗的基数：新价格的影响半径 = 到下一个已知净值的那一天，最长就是
#      一个长假。
# 16 天 = 春节 / 国庆最长 10 天 + 前后各一个周末，留余量。
_STALE_CARRY_DAYS = 16

# 陈旧阈值（#2733）：某标的最后已知价之后**走过了几个开盘日**还没出新价，就判它陈旧
# ⇒ 该持仓当天按缺价处理（回 `no_price` / `partial`，市值不计入）。
# 5 个开盘日 ≈ 一周的交易时间：足够容纳「净值晚发布一两天」的常态，又能在一周没有
# 新净值时把信号交还给状态码。与 `_STALE_CARRY_DAYS` 分工明确：
# 前者管**取数前扩 / 新鲜窗**（自然日），后者管**要不要继续采信这条旧价**（交易日）。
_STALE_TRADING_DAYS = 5

# ── 物化新鲜窗（#1926）────────────────────────────────────────────────────────
# `>= 今天 - PRICE_FRESH_DAYS` 的日期**永不落库**、读时恒现算，其行也就从不被写出去。
#
# 为什么这样能免掉「价格同步」的失效钩子：日常增量同步写的是今天 / 近几天的净值，
# 而新到的价格最多被 `_STALE_CARRY_DAYS` 天的前值回填**向前**吃到 7 天——
# 新数据可能改变的日子，正好被这 8 天窗覆盖。于是「同一行先算完、后到新价格」
# 这件事在结构上不可能发生，不必靠钩子去补。
#
# 代价是每次读都要重算末尾 8 天（近 30 天的视图 ≈8/30），远小于整窗重算。
# 例外是**历史回填**（`sync --job fund_nav --full-sync`）：它改的是窗口外的老日期，
# 由 sync 编排器在成功后调 `pnl_snapshot_store.purge_all()` 整表作废。
#
# 取值必须 ≥ `_STALE_CARRY_DAYS + 1`：新价格对 T 日的影响沿前值回填传播到
# T + _STALE_CARRY_DAYS，窗比传播半径短一天就会漏掉尾巴。
PRICE_FRESH_DAYS = _STALE_CARRY_DAYS + 1

# 聚合粒度（#1925 三视图 → #875 周期报告扩为五粒度）：day=逐日明细回 `days`；
# week/month/quarter/year=期间聚合回 `periods`。
# 口径唯一出口仍是后端——前端只做呈现，禁止二次盈亏计算（见本文件顶部口径说明）。
GRANULARITY_DAY = 'day'
GRANULARITY_WEEK = 'week'
GRANULARITY_MONTH = 'month'
GRANULARITY_QUARTER = 'quarter'
GRANULARITY_YEAR = 'year'
GRANULARITIES = (
    GRANULARITY_DAY,
    GRANULARITY_WEEK,
    GRANULARITY_MONTH,
    GRANULARITY_QUARTER,
    GRANULARITY_YEAR,
)


def _to_price_units(value) -> int:
    """元（Decimal/float/str）→ 0.0001 元整数单位，与 Position.current_price 同尺度。

    `DailyWorth.unit_nav` 是 `DECIMAL(18,6)`，读出来**已经是 Decimal**——先 `str()`
    再 `Decimal()` 纯属往返（实测 10.19µs → 3.40µs/次），9.3 万行净值差出 6 秒。
    只有 `PriceHistory.adj_close` 那种真 float 才必须走字符串规避二进制误差。
    """
    if value is None:
        return 0
    scaled = value * _PRICE_SCALE if isinstance(value, Decimal) else Decimal(str(value)) * _PRICE_SCALE
    return int(scaled.quantize(_PRICE_UNITS_ONE, rounding=ROUND_HALF_UP))


def _effective_date(txn) -> Optional[dt.date]:
    """流水生效日：优先 confirm_date，缺失回退 trade_date 的日期部分。

    `trade_date` 列型是 `DateTime`（到分钟），但**flush 之中**读到的未必是方言
    解析后的 `datetime`——`pnl_snapshot_store._before_flush` 在 flush 里读属性，
    拿到的可能是写入时塞进去的 `date` 对象（`.date()` 会 `AttributeError`）。
    日历自身只读已提交的行、拿不到这个形态，故这层判断是**失效钩子接上后**
    才暴露的；两种类型都收，语义不变。
    """
    if txn.confirm_date:
        return txn.confirm_date
    trade = txn.trade_date
    if not trade:
        return None
    return trade.date() if hasattr(trade, 'date') else trade


def _as_of_shares(
    db: Session,
    family_id: int,
    start: dt.date,
    ledger_id: Optional[int] = None,
) -> Tuple[Dict[int, Dict[dt.date, int]], Dict[int, List[_TxnRow]]]:
    """as-of 份额与原始流水：{position_id: {date: 增量份额}} + {position_id: [txn...]}。

    份额取 `transactions.quantity`（0.0001 份/单位，与 Position.quantity 同尺度）。

    ## 必须同时认「快照锚点」（2026-11-04 实测：30 万基金只算出十几万）

    `positions.quantity` 是**派生值**：
    `snapshot_quantity + Σ(confirm_date > snapshot_date 的流水净额)`，唯一入口是
    `position_service.compute_anchored_state`。只累计流水会漏掉整个快照——用户通过
    「导入当前持仓」建立的仓位（`upsert_from_holding` 写快照 + 锚点日，没有对应买入
    流水）在这里份额恒为 0 ⇒ 日历 / 首页**整笔不计市值**；账户页按 `positions.quantity`
    算，两个数正好差一个快照。这是「账户页基金 30 万、首页十几万」的根因。

    边界与 `compute_anchored_state` 完全一致：`confirm_date <= snapshot_date` 的流水
    视为「已被快照包含」，不再计入份额（重复计就是 012708 精确 2 倍的旧病）；
    但它的 `realized_pnl` 仍要累计——它是「累计已实现」的组成，跳过会让
    `mv − cost + realized` 配不平。
    `ownership_status == 'shadow'`（E 账户影子行）不走锚点：影子记录只写
    `position_import_meta`，没有 positions 层锚点（同一判据见 `compute_anchored_state`）。

    **口径：按持仓归集，流水不按 `ledger_id` 过滤**（#1916）。
    既有权威口径 `get_ledger_pnl`（#1220）就是 `key = p.ledger_id or 0` 按持仓分组，
    而 `realized_pnl_by_position` / `net_invested_by_position` 只按 `family_id` 过滤、
    **不按 ledger 过滤**。本函数曾多此一举按 `Transaction.ledger_id` 过滤，导致：
    持仓在账户 13、流水记在账户 2 时，账户 13 视图「持仓进来、份额没进来」，
    破坏「家庭级 = Σ 账户级」恒等式（真实库实测差 529.90）。

    `ledger_id` 参数**仅用于缩小查询范围做性能优化时也必须保持口径一致**，
    因此这里刻意不使用它过滤——保持与既有 service 完全一致。

    ## 终点锚：份额唯一事实源是 `positions.quantity`（2026-11-04）

    上面两条（流水 + 快照）合起来仍是**正向重算一遍份额**，与账户页读的
    `positions.quantity` 是两套独立事实源。只要有一处对不上，就出现
    「账户页 12,617 / 首页 4,477」这种同标的两个市值：真实库 `SH688223`
    的 `quantity` 3,100 份、流水净额 5,100 份、引擎算出 1,100 份，三者互不相同；
    `015916` 反过来，引擎按流水算出 14,888 份而 `quantity` 只有 1.49 份，
    首页**多算** 21,795.56。回填快照锚点只能救「有锚点」那一半，
    `write_anchor=False` 的导入行（只写 `quantity`）与人工改过量的行依旧分叉。

    故这里改为**倒推**：把正向累加得到的按日增量当作「相对变化」，再用
    `positions.quantity` 校准终点——

        correction = quantity − Σ(全部按日增量)
        shares[pid][1970-01-01] += correction

    校准量注入到**早于任何查询窗口**的固定日期，`_build_per_pos` 会把它折进
    起始份额。于是任一日的份额都满足
    `Q(day) = quantity − Σ_{t > day} Δ(t)`：终点恒等于账户页那个 `quantity`，
    而相邻两日之差仍是当天的流水净额 ⇒ **历史每日收益一个字都不变**。
    未来日流水（预约单）也自然被排除在今天的份额之外。

    这是「一直生效」而不是一次性回填脚本：新导入 / 手动校准的持仓只要
    `quantity` 是权威值，收益引擎就自动对齐，不需要再跑任何修复工具；
    `asset_snapshots` 的历史口径完全不碰。
    """
    # 列投影而非整实体：1261 行流水逐个构造 ORM 实体并塞进 identity map
    # 实测 81ms，投影成 6 列元组只要 14.3ms（5.7×）。引擎只需要这几个标量，
    # `_TxnRow` 的属性名与 `Transaction` 一致 ⇒ 下游取数逻辑逐字不变。
    query = db.query(
        Transaction.position_id,
        Transaction.txn_type,
        Transaction.quantity,
        Transaction.realized_pnl,
        Transaction.confirm_date,
        Transaction.trade_date,
        Transaction.fee,
    ).filter(
        Transaction.family_id == family_id,
        Transaction.position_id.isnot(None),
    )

    # 唯一事实源：账户页、聚合页、summary 读的都是这个派生值
    # （`position_service.compute_anchored_state` 的输出）。
    # 纳入 cleared（真库实测其 quantity 恒为 0）是**终点锚**：历史重演把它们
    # 带回作用域后，若流水不闭环（历史遗留删行等），正向累加会留下残余份额，
    # 清仓之后每天继续产生假盈亏。终点锚 0 让残差归零；而日盈亏是相邻两日
    # 之差，绝对水平平移不改变历史每日收益（见本函数 docstring）。
    # shadow 仍排除：影子行没有 positions 层锚点。
    current_qty: Dict[int, int] = dict(
        db.query(Position.id, Position.quantity)
        .filter(
            Position.family_id == family_id,
            Position.ownership_status != 'shadow',
        )
        .all()
    )

    # 快照锚点 {position_id: (快照份额, 快照日)}。同样**不按 ledger 过滤**：
    # 与上面流水的归集口径一致，否则账户级视图会因「锚点记在别的账户」再漏一次。
    anchors: Dict[int, Tuple[int, dt.date]] = {}
    for pid, snap_qty, snap_date in (
        db.query(Position.id, Position.snapshot_quantity, Position.snapshot_date)
        .filter(
            Position.family_id == family_id,
            Position.snapshot_quantity.isnot(None),
            Position.snapshot_date.isnot(None),
            Position.ownership_status != 'shadow',
        )
        .all()
    ):
        anchors[pid] = (int(snap_qty or 0), snap_date)

    # 按日增量必须取**全量流水**（不按 start 截断）：倒推今天的份额需要知道
    # `start` 之后发生了什么；返回值里的 shares / txns 仍只保留 `<= start`。
    deltas: Dict[int, Dict[dt.date, int]] = defaultdict(dict)
    txns: Dict[int, List[_TxnRow]] = defaultdict(list)

    for row in query.all():
        txn = _TxnRow(
            position_id=row.position_id,
            txn_type=row.txn_type,
            quantity=row.quantity,
            realized_pnl=row.realized_pnl,
            confirm_date=row.confirm_date,
            trade_date=row.trade_date,
            fee=row.fee,
        )
        eff = _effective_date(txn)
        if eff is None:
            continue
        pid = txn.position_id
        anchor = anchors.get(pid)
        if anchor is not None and eff <= anchor[1]:
            # 份额已含在快照里，但已实现盈亏是累计量，仍要留着（见 docstring）
            if eff <= start:
                txns[pid].append(txn)
            continue
        if txn.txn_type in _INVEST_TXN_TYPES:
            deltas[pid][eff] = deltas[pid].get(eff, 0) + (txn.quantity or 0)
        elif txn.txn_type in _DIVEST_TXN_TYPES:
            deltas[pid][eff] = deltas[pid].get(eff, 0) - (txn.quantity or 0)
        # 分红 / 手续费等不改变份额，但 `realized_pnl` 是「累计已实现」的一部分
        # （分红收入 / 兑付差额），必须进 `txns`——按类型挑会把它漏掉（账本 26 少 ¥573.00）。
        if eff <= start:
            txns[pid].append(txn)

    # 快照份额按「锚点日的增量」注入：`_build_per_pos` 会把 `d < scan_start` 的
    # 增量折进起始份额，故锚点落在窗口之前也能被正确继承。
    for pid, (snap_qty, snap_date) in anchors.items():
        if snap_qty:
            deltas[pid][snap_date] = deltas[pid].get(snap_date, 0) + snap_qty

    # 终点锚校准：让 Σ(全部增量) 严格等于 `positions.quantity`。
    # 校准量放在早于任何窗口的固定日期，只改变**绝对水平**、不改变任意相邻
    # 两日之差 ⇒ 历史每日收益不受影响，但市值从此与账户页同源。
    epoch = _SHARE_ANCHOR_EPOCH
    shares: Dict[int, Dict[dt.date, int]] = defaultdict(dict)
    for pid, by_day in deltas.items():
        target = current_qty.get(pid)
        if target is not None:
            correction = int(target or 0) - sum(by_day.values())
            if correction:
                by_day[epoch] = by_day.get(epoch, 0) + correction
        for day, qty in by_day.items():
            if day <= start:
                shares[pid][day] = shares[pid].get(day, 0) + qty

    return shares, txns


def _collect_fund_nav(
    db: Session,
    start: dt.date,
    end: dt.date,
    fund_codes: Iterable[str],
) -> Dict[str, Dict[dt.date, int]]:
    """基金单位净值：{fund_code: {date: 0.0001元}}（market 域，按持有代码一次取回本地分组）。

    **必须按 `fund_code` 过滤**（#1925）：`daily_worth` 是全市场表（真实库 7,543,415 行 /
    26,938 只基金），只按日期 `.all()` 等于把全市场当期净值捞进内存再在 Python 里挑，
    现成唯一索引 `idx_daily_worth_code_date_unique (fund_code, date)` 因此完全用不上。
    实测 31 天窗口：**无过滤 13,693 ms → 有过滤 317 ms（43×）**，而家庭持仓只有 114 只 OTC。
    窗口拉到 365 天时差距更致命（无过滤 54.4s，年视图直接不可用）。

    代码集合为空时**直接返回 `{}`，不退化成查全库**——空 targets 的正确语义是「跳过」，
    静默退化是 AGENTS.md 数据策略硬约束 §3 明令禁止的形态（反例 `fund_manager_job.py`）。
    """
    codes = sorted({(c or '').strip() for c in fund_codes if (c or '').strip()})
    if not codes:
        return {}
    # 列投影而非整实体：ORM 把 9.3 万行 DailyWorth 逐个构造 + 塞进 identity map
    # 实测 9,025 ms，投影成元组只要 1,452 ms（6.2×）。热路径上不值得为此建对象。
    rows = (
        db.query(DailyWorth.fund_code, DailyWorth.date, DailyWorth.unit_nav)
        .filter(
            DailyWorth.fund_code.in_(codes),
            DailyWorth.date >= start,
            DailyWorth.date <= end,
        )
        .all()
    )
    nav: Dict[str, Dict[dt.date, int]] = {}
    for code, date, unit_nav in rows:
        nav.setdefault(code, {})[date] = _to_price_units(unit_nav)
    return nav


def _merge_today_estimates(
    db: Session,
    fund_nav: Dict[str, Dict[dt.date, int]],
    fund_codes: Iterable[str],
) -> set:
    """#2141：当日官方净值缺失的基金，回退收盘估值定格（`fund_valuation_daily`）。

    严格 **date == 今天（上海时区）**——预估只服务「净值空窗期」这一件事：
    昨天及更早的日子若官方净值缺失，维持原状（前值回填 / 缺行），
    绝不回退预估。这条限定同时是「预估永不进物化快照」的结构保证：
    新鲜窗（`PRICE_FRESH_DAYS`）内今日行永不落库，而预估只可能出现在今日行，
    于是物化/现算等价域不受影响，`CALIBER_VERSION` 无需 bump。

    官方优先：`fund_nav[code]` 已有今日行的基金直接跳过（不覆盖官方值）。
    就地合并进 `fund_nav`（今日缺失键补上估值），返回**用上估值**的代码集合，
    供调用方给当日行打 `estimated` 标记。

    空代码集 / 非相关日期直接返回空集，不发查询（热路径上每次请求都会路过）。
    """
    codes = sorted({(c or '').strip() for c in fund_codes if (c or '').strip()})
    if not codes:
        return set()
    today = now_shanghai().date()
    rows = (
        db.query(
            FundValuationDaily.fund_code,
            FundValuationDaily.estimated_nav,
            FundValuationDaily.source_time,
        )
        .filter(
            FundValuationDaily.est_date == today,
            FundValuationDaily.fund_code.in_(codes),
        )
        .all()
    )
    estimated_codes: set = set()
    for code, estimated_nav, _source_time in rows:
        day_map = fund_nav.setdefault(code, {})
        if day_map.get(today) is None and estimated_nav is not None:
            day_map[today] = _to_price_units(estimated_nav)
            estimated_codes.add(code)
    return estimated_codes


def _collect_price_history(
    db: Session,
    symbols: Iterable[str],
    start: dt.date,
    end: dt.date,
) -> Dict[str, Dict[dt.date, int]]:
    """场内前复权收盘价：{symbol: {date: 0.0001元}}。

    用 `adj_close` 而非 `close`——除权日`close` 会跳空，用它算的「日收益」是假的
    （除权除息不是收益）。跨域两步法的第二步：先拿键列表，再 `in_` 批量取。
    """
    symbol_list = sorted({s for s in symbols if s})
    if not symbol_list:
        return {}
    # 同 `_collect_fund_nav`：列投影，不为热路径构造 ORM 实体
    rows = (
        db.query(
            PriceHistory.symbol,
            PriceHistory.trade_date,
            PriceHistory.adj_close,
            PriceHistory.close,
        )
        .filter(
            PriceHistory.symbol.in_(symbol_list),
            PriceHistory.trade_date >= start,
            PriceHistory.trade_date <= end,
        )
        .all()
    )
    prices: Dict[str, Dict[dt.date, int]] = {}
    for symbol, trade_date, adj_close, close in rows:
        price = adj_close if adj_close else close
        prices.setdefault(symbol, {})[trade_date] = _to_price_units(price)

    # ── 停牌锚点（#2277）：窗口之前的最后一条报价也并入序列 ──
    # 场内标的停牌可以停几个月（真实库 SH601198 自 2026-09-14 停牌），取价窗口
    # 只前扩 8 天，窗口里可能一条报价都没有——没有锚点，该持仓的市值会从
    # 总资产里整个消失（浮盈随之蒸发，差分吞一次性假跳变）。停牌不改变
    # 「最后成交价就是当前价」这一事实，故把窗口前最后一条报价并进来，
    # 场内取价遂退化为「≤ 当日的最后已知价」（见 `price_of` 的 bisect 分支），
    # 与前值回填窗长无关。锚点只按 (symbol, MAX(trade_date)) 取，每代码一行，
    # 成本 O(代码数)；物化等价性不受影响——现算尾段的锚点是「尾段窗口前最后
    # 一条」，对尾段内的任意一天，bisect 结果与整窗现算逐位相同（两条序列里
    # 「≤ day 的最后一条报价」是同一行）。
    anchor_days = dict(
        db.query(PriceHistory.symbol, func.max(PriceHistory.trade_date))
        .filter(
            PriceHistory.symbol.in_(symbol_list),
            PriceHistory.trade_date < start,
        )
        .group_by(PriceHistory.symbol)
        .all()
    )
    if anchor_days:
        anchor_rows = (
            db.query(
                PriceHistory.symbol,
                PriceHistory.trade_date,
                PriceHistory.adj_close,
                PriceHistory.close,
            )
            .filter(tuple_(PriceHistory.symbol, PriceHistory.trade_date).in_([(s, d) for s, d in anchor_days.items()]))
            .all()
        )
        for symbol, trade_date, adj_close, close in anchor_rows:
            price = adj_close if adj_close else close
            prices.setdefault(symbol, {})[trade_date] = _to_price_units(price)
    return prices


def _price_series_of(
    pos: Position,
    fund_nav: Dict[str, Dict[dt.date, int]],
    exchange_prices: Dict[str, Dict[dt.date, int]],
) -> Optional[Dict[dt.date, int]]:
    """该持仓的价格序列；`None` = **整段无价格序列**（区别于「有序列但当日无价」）。

    **必须按持仓解析一次、日循环里复用**（#1925）：`venue_of_row` 要跑正则 +
    `strip().upper()`（实测 3.23µs），而日循环里每笔持仓每天要问两次
    （值循环问取价、判定循环问新鲜价），5 年窗口就是 55 万次 ≈ 1.8 秒纯浪费。
    持仓集合在整个区间内不变，故解析结果天然是不变量。
    """
    symbol = (pos.symbol or '').strip()
    venue = venue_of_row(symbol, pos.asset_type)
    if venue == OTC:
        return fund_nav.get(symbol) or None
    if venue == EXCHANGE:
        return exchange_prices.get(symbol) or None
    # 场所判不出（NO_VENUE）：投顾组合 / 基金经理等无价序列标的
    return None


def _last_known_price(day: dt.date, dates: List[dt.date], prices: List[int]) -> Optional[int]:
    """「≤ 当日的最后已知价」——价格序列须已按日期升序排好（热路径用预排序数组）。

    场内与场外**同一套取价语义**（#2277 先给场内，2026-10-28 #2733 推广到全部）：
    某标的当天没出价，就用它最近一次已知的价，**没有回看上限**。

    为什么不该设上限：场外基金的「当天没净值」绝大多数是**节假日**（不发布），
    少数才是真停发。设 7 天上限的结果是把国庆 8 天假当成「没数据」→ 市值计 0 →
    净值曲线掉到地板再弹回（实测 2025-10-08）。而真停发这件事，`no_price` 状态
    本来就能单独表达（整窗无价格序列 ⇒ 该持仓永不进 `last_known`），不需要用
    「归零」来冒充「没数据」。
    """
    i = bisect_right(dates, day) - 1
    return prices[i] if i >= 0 else None


def _trading_days_between(start: dt.date, end: dt.date) -> List[dt.date]:
    """`[start, end]` 内所有 A 股开盘日（升序）。判据唯一出口 `is_trading_day`（#1217）。"""
    out: List[dt.date] = []
    day = start
    while day <= end:
        if is_trading_day(day):
            out.append(day)
        day += dt.timedelta(days=1)
    return out


def _is_stale(last_known_day: dt.date, day: dt.date, trading_days: List[dt.date]) -> bool:
    """`last_known_day` 之后到 `day` 为止**走过几个开盘日**，超过阈值即视为陈旧。

    阈值按**交易日**而不是自然日：长假（春节 / 国庆）里一个开盘日都没有，所以假后
    首日照样是「刚更新过」，不该被当成陈旧而归零；反过来，一只真停发净值的基金
    每过一个开盘日就累加一天，5 个开盘日没动静就落回 `no_price`——信号没丢。
    """
    passed = bisect_right(trading_days, day) - bisect_right(trading_days, last_known_day)
    return passed > _STALE_TRADING_DAYS


def _price_for(day: dt.date, series: Optional[Dict[dt.date, int]]) -> Optional[int]:
    """该标的在 day 的 0.0001 元单价；`series` 为 None/空表示整段无价格序列。

    前值回填（#1812 修复）：某只基金当天没发布净值时，若直接跳过它，
    等价于「市值归零」，日差分会出现巨额假跳空——实测 2026-09-30 只有
    13/57 笔有价，ΔW 假跌 20.8 万。回填让日总额在标的集合不变时可比。
    回填**只保证市值不跳空**，不代表「价格没变」这个事实：周末 / 全市场没同步时
    所有标的都回填不出，差分虽恰为 0，也不出数（状态由 `is_trading_day` 分派成
    `closed` 休市 / `no_data` 没同步，见下方状态判定），不会被填成「0 收益」。

    **回看无上限**（#2733）：见 `_last_known_price`。本函数是字典入参的便捷入口，
    每次都要排一次序，故日循环热路径不走它（那里用 `last_known` 里的预排序数组）；
    用例与冷路径用它，保证两边的取价语义只有一份。
    """
    if not series:
        return None
    ordered = sorted(series)
    return _last_known_price(day, ordered, [series[d] for d in ordered])


def _positions(
    db: Session,
    family_id: int,
    ledger_id: Optional[int],
    start: Optional[dt.date] = None,
    portfolio_id: Optional[int] = None,
) -> List[Position]:
    """目标持仓：family 下 active；ledger_id / portfolio_id 传则限定该作用域，都不传=家庭级全量。

    与 `summary_service._load_user_assets` 的 active 过滤口径一致；组合档的归属语义
    （显式 `positions.portfolio_id` 覆盖账户继承）由 `services/scope` 统一解析。

    ## 历史复盘：`start` 非空时纳入「区间内曾持有」的已清仓持仓

    清仓是账户的正确终态，但收益是长期的——持仓归零不等于历史收益作废。
    只读按 `ownership_status == 'active'` 过滤时，2024 年清仓的账户在
    2020–2024 的日历里恒为空载荷，用户看不到任何历史收益。

    纳入判据是「该持仓存在生效日 ≥ `start` 的份额流水」：末笔流水早于区间
    起点，说明它在区间开始前就已清完，不该参与本区间重演。**不认
    `cleared_at`**——它会被对账 / 导入刷新（真库实测 112 条 cleared 持仓的
    `cleared_at` 最新到当天），不代表真实清仓日。

    近期区间因此不会纳入老持仓：账户 26 末笔 2024-06-20，看 2026-11 时
    一条流水都不满足 ⇒ 与改动前逐位等价，性能与当下视图都不受影响。
    家庭级与账户级传同一个 `start`，判定集口径一致 ⇒ #1916 的
    「家庭级 = Σ 账户级」加性保持。
    """
    query = db.query(Position).filter(Position.family_id == family_id)
    if ledger_id is not None:
        query = query.filter(Position.ledger_id == ledger_id)
    active = query.filter(Position.ownership_status == 'active').all()
    if start is None:
        return active

    eff = func.coalesce(Transaction.confirm_date, Transaction.trade_date)
    share_types = tuple(_INVEST_TXN_TYPES) + tuple(_DIVEST_TXN_TYPES)
    live_ids = {
        row[0]
        for row in db.query(Transaction.position_id)
        .filter(
            Transaction.family_id == family_id,
            Transaction.position_id.isnot(None),
            Transaction.txn_type.in_(share_types),
            eff >= start,
        )
        .distinct()
        .all()
    }
    if not live_ids:
        return filter_positions_by_scope(db, family_id, active, ledger_id=ledger_id, portfolio_id=portfolio_id)
    cleared = query.filter(
        Position.ownership_status == 'cleared',
        Position.id.in_(live_ids),
    ).all()
    return filter_positions_by_scope(db, family_id, active + cleared, ledger_id=ledger_id, portfolio_id=portfolio_id)


def _has_usable_cost(pos) -> bool:
    """成本均价是否可用：建仓日能否按「买入成本 → 当日价」起算的唯一判据。

    建仓日的前值水平值是「未持有」（0），当日 `level = 市值 − 成本`。
    成本可用时它就等于「相对买入价的当日浮动」——正是用户要的「今天买的
    场内标的今天涨跌」。成本缺失（`avg_price` 为 0 / None，常见于买入流水
    尚未回填成本）时，`level` 会变成整笔市值（全部当成盈利）——实测 1/5
    建仓当天冒出过这种假盈亏，故退回旧的「建仓日剔除」。

    值循环与状态判定循环必须共用这一条判据，否则「算出的数」与「状态」
    会对不上（一个按成本起算、一个按剔除判定）。
    """
    try:
        return float(getattr(pos, 'avg_price', 0) or 0) > 0
    except (TypeError, ValueError):
        return False


def _build_per_pos(
    positions: List[Position],
    shares: Dict[int, Dict[dt.date, int]],
    txns: Dict[int, List[_TxnRow]],
    scan_start: dt.date,
) -> Dict[int, dict]:
    """每笔持仓的运行态（份额 / 已实现 / 建仓标记），家庭级与账户级共用同一构造。

    `shares` / `txns` 均为全家庭口径（按 position_id 归组，见 `_as_of_shares`），
    传入哪一组持仓就得到哪一组的运行态——这是「家庭级 = Σ 账户级」可加性的前提。
    """
    per_pos: Dict[int, dict] = {}
    for pos in positions:
        rate = EXCHANGE_RATES.get(pos.currency or 'CNY', 1.0)
        day_deltas = shares.get(pos.id, {})
        # **起点之前的累计份额/已实现必须先注入**（#1812 实测缺陷）：
        # `day_deltas` 是「按日的增量」，而日循环只推进 [scan_start, end]，
        # 若不预置，2026-01 建的仓位在 9 月的循环里永远累加不到任何份额
        # ⇒ shares 恒为 0 ⇒ 整月判成 no_price/closed，日历永远空白。
        # 单测买在窗口第 1 天，测不到这条路径；必须显式回归「窗口前建仓」。
        initial_shares = sum(v for d, v in day_deltas.items() if d < scan_start)
        per_pos[pos.id] = {
            'pos': pos,
            'rate': rate,
            'shares': initial_shares,
            'realized': 0,
            'share_days': day_deltas,
            'txn_days': defaultdict(int),
            # 买入侧手续费累计（分，正数）。**不能并进 `realized`**：`realized` 同时是
            # `net_worth = 市值 + realized` 的组成，而净资产里不该扣手续费——
            # `cash_flow_service` 正是用这个净worth当市值，再叠 `cash_residual`，
            # 那里已经扣过一次费（并入 realized 会让资金流动页double count，实测 490 vs 495）。
            # 所以费用只进「盈亏水平值」：`level = 市值 − 成本 + realized − fee_cum`。
            'fee_cum': 0,
            'fee_days': defaultdict(int),
        }
        for txn in txns.get(pos.id, []):
            eff = _effective_date(txn)
            # 费用按**累计项**处理（`fee_delta_cents` 只对 buy/deposit 返回 −fee，卖出费
            # 已在 `realized_pnl` 里扣过）：一次计入、此后一直留在水平值里，
            # `daily_pnl` 的日差分自然只在买入当天体现。若改成在日循环里按当日扣，
            # 次日差分会把前一天的费用再「赚」回来（实测买入日 −5、次日涨 500 却报 +505）。
            fee = -fee_delta_cents(txn)
            if eff is not None and eff < scan_start:
                per_pos[pos.id]['realized'] += txn.realized_pnl or 0
                per_pos[pos.id]['fee_cum'] += fee
            elif eff is not None:
                per_pos[pos.id]['txn_days'][eff] += txn.realized_pnl or 0
                per_pos[pos.id]['fee_days'][eff] += fee
    return per_pos


def _resolve_range(start_date: Optional[str], end_date: Optional[str]) -> Tuple[dt.date, dt.date]:
    """把 `start_date` / `end_date` 解析成闭区间；end 缺省取上海时区当日，start 缺省为 end−29 天。

    抽出来是因为月/年粒度要在**同一套缺省规则**上把起点再往前挪一天做基线，
    两处各写一份解析就是口径分叉的开始。
    """
    from app.core.time_utils import now_shanghai

    end = dt.datetime.strptime(end_date, '%Y-%m-%d').date() if end_date else now_shanghai().date()
    start = dt.datetime.strptime(start_date, '%Y-%m-%d').date() if start_date else end - dt.timedelta(days=29)
    return start, end


def _clamp_to_today(end: dt.date) -> dt.date:
    """区间右端不得越过今天——**未来日不是历史**（#2793）。

    #### 不截断会发生什么（真实库 2026-11-01 实测）

    未来的日子里净值和收盘价都还没产生，取价只能靠「≤ 当日的最后已知价」前值
    carry；而 carry 有寿命：`_is_stale` 距最后净值超过 `_STALE_TRADING_DAYS`(5)
    个开盘日就返回 None，该持仓退出市值。于是**虚拟日期每往前推一天，就有一批
    持仓「过期」**，被剔持仓的浮亏从累计水平值里消失，差分把它读成当日盈利：

    | 日期 | 净资产 | 当日盈亏 | 实情 |
    |---|---|---|---|
    | 11/06 | 305,280.90 → 303,340.39 | **+197.34** | `025162` 越界，浮亏 197.40 被释放 |
    | 11/09 | 303,340.39 → 212,295.48 | **+8,909.18** | 10/30 那批集体越界（122 笔） |

    用户看到的是「指数没动，账上赚钱」，而 `month_total` 9,106.52 整月都是编的。

    #### 为什么在**入口**截断，而不是在日循环里把 `daily_pnl` 置 None

    区间级字段全部由 `days` 派生：`month_total`（求和）、`range_rate`（求和 ÷ 基线）、
    `periods`（按日聚合）、`has_any_price`。只在循环里置 None 只能挡住格子上的数字，
    `net_worth` 仍会输出被剔完后的残值（11/09 的 212,295.48），未来月仍会占一个
    期间格。截断一次，所有派生自动一致，语义也最直白：**这段区间根本不存在**。

    #### 与 #2277 的关系

    那次给状态判定的**场内分支**加了 `day <= today` 门，只挡住「未来日被标成
    partial」，而值计算 `price_of` 没有任何日期上限——数字照算。所以这次修的是根子，
    那道门随之退化成防御性恒真（保留，见 `_compute_days` 内注释）。
    """
    from app.core.time_utils import now_shanghai

    return min(end, now_shanghai().date())


# ──────────────────── 物化读路径的辅助件（#1926）────────────────────────────
#
# 这一组函数只解决一件事：让「先算 A 段、再算 B 段、拼起来」与「一次算 A+B 段」
# 逐位相等。任何一条做不到，物化就是静默错数字（#1812 那批 bug 的复刻）。


def _date_range(start: dt.date, end: dt.date) -> Iterable[dt.date]:
    """闭区间逐日迭代——物化读路径要逐日比对「这天有没有行」。"""
    day = start
    while day <= end:
        yield day
        day += dt.timedelta(days=1)


def _fresh_window_start() -> dt.date:
    """物化新鲜窗左端（含）：该日起的日期读时恒现算、永不落库。见 `PRICE_FRESH_DAYS`。"""
    from app.core.time_utils import now_shanghai

    return now_shanghai().date() - dt.timedelta(days=PRICE_FRESH_DAYS)


def _price_code_sets(decision_positions: List[Position]) -> Tuple[set, set]:
    """按场所拆出要查的基金代码 / 场内代码（判定集是家庭级全量）。"""
    otc_codes: set = set()
    ex_symbols: set = set()
    for p in decision_positions:
        symbol = (p.symbol or '').strip()
        if not symbol:
            continue
        venue = venue_of_row(symbol, p.asset_type)
        if venue == OTC:
            otc_codes.add(symbol)
        elif venue == EXCHANGE:
            ex_symbols.add(symbol)
    return otc_codes, ex_symbols


def _price_presence(
    db: Session,
    decision_positions: List[Position],
    start: dt.date,
    end: dt.date,
) -> Tuple[set, Optional[dt.date]]:
    """`(整段无价格序列的持仓 id 集合, 区间内最新价格日)`。

    窗口 = `[start - 1, end]`，与现算取价的 `scan_start..end` **逐字一致**——
    `no_price_ids` 的语义是「这段窗口内有无价格序列」，窗口一变答案就变。

    **为什么不复用 `price_series` 推导**（#1926）：物化读只取尾段的价格行，
    前段的 `price_series` 对它是空的；拿它推会让同一个问题在「缓存命中」与
    「缓存未命中」时给出不同答案。等价性是一行恒等式::

        bool(fund_nav.get(code))  ⟺  该代码在窗口内有行  ⟺  MAX(date) 组存在

    只回 `code -> MAX(date)` 一行/代码，走 `(fund_code, date)` / `(symbol, trade_date)`
    唯一索引，成本 O(代码数) 而非 O(代码数 × 天数)——所以缓存全命中时，
    `coverage` / `latest_price_date` 这两个区间级字段仍能廉价算出来，
    不必为了诊断字段把全量价格行再拉一遍。
    """
    decision_start = start - dt.timedelta(days=1)
    otc_codes, ex_symbols = _price_code_sets(decision_positions)

    otc_latest: Dict[str, dt.date] = {}
    if otc_codes:
        otc_latest = dict(
            db.query(DailyWorth.fund_code, func.max(DailyWorth.date))
            .filter(
                DailyWorth.fund_code.in_(otc_codes),
                DailyWorth.date >= decision_start,
                DailyWorth.date <= end,
            )
            .group_by(DailyWorth.fund_code)
            .all()
        )
    ex_latest: Dict[str, dt.date] = {}
    if ex_symbols:
        ex_latest = dict(
            db.query(PriceHistory.symbol, func.max(PriceHistory.trade_date))
            .filter(
                PriceHistory.symbol.in_(ex_symbols),
                PriceHistory.trade_date >= decision_start,
                PriceHistory.trade_date <= end,
            )
            .group_by(PriceHistory.symbol)
            .all()
        )

    no_price_ids: set = set()
    latest: Optional[dt.date] = None
    for p in decision_positions:
        symbol = (p.symbol or '').strip()
        venue = venue_of_row(symbol, p.asset_type)
        if venue == OTC:
            matched = otc_latest.get(symbol)
        elif venue == EXCHANGE:
            matched = ex_latest.get(symbol)
        else:
            matched = None
        if matched is None:
            no_price_ids.add(p.id)
        elif latest is None or matched > latest:
            latest = matched
    return no_price_ids, latest


def _coverage(positions: List[Position], no_price_ids: set) -> dict:
    """按本作用域自己的持仓报覆盖率（`no_price_ids` 是家庭级全集，须按持仓过滤）。"""
    unpriced = sum(1 for p in positions if p.id in no_price_ids)
    return {
        'total_positions': len(positions),
        'priced_positions': len(positions) - unpriced,
        'unpriced_positions': unpriced,
    }


def _row_meta(row) -> dict:
    """物化行 → 与现算结果同构的中间形态（整数分 / 整数基点）。"""
    return {
        'daily_pnl_cents': row.daily_pnl_cents,
        'net_worth_cents': row.net_worth_cents,
        'rate_bp': row.rate_bp,
        'state': row.state,
    }


def _day_to_api(date: dt.date, meta: dict) -> dict:
    """把**存储形态**（整数分 / 整数基点）还原成 API 形态（元 / 百分比）。

    与现算路径逐字对齐——物化读与现算读必须逐位相等，单位换算是唯一可能引入
    差异的地方，故逐项写明依据：

    - 金额：`round(Money.cents_to_yuan(x), 2)`，与现算同一条 `Money` 出口，整数分
      进出无损；
    - 收益率：现算给的是 2 位小数的 float，存时经 `Decimal(str(v)) * 100` 取整基点
      （`str` 给最短往返表示，故十进制上是精确的），读时 `float(Decimal(bp) / 100)`
      还原到**同一个** IEEE-754 double；
    - 负零：`round(-0.0001, 2)` 得 `-0.0`（大额组合的 1 分钱日盈亏就会命中），
      而整数基点 0 会把这个符号吃掉。故按「基点为 0 且当日盈亏为负」补回 `-0.0`，
      否则前端从 `-0.00%` 变成 `0.00%`——数值相等、字面不同，
      「物化读 ≡ 现算读」就不再逐位成立。
    """
    pnl = meta['daily_pnl_cents']
    rate_bp = meta['rate_bp']
    rate = None
    if rate_bp is not None:
        rate = float(Decimal(rate_bp) / 100)
        if rate_bp == 0 and pnl is not None and pnl < 0:
            rate = -0.0
    api = {
        'date': date.isoformat(),
        'daily_pnl': None if pnl is None else round(Money.cents_to_yuan(pnl), 2),
        # NULL 直通：前端据此断线 / 显示「无数据」，绝不折算成 0.00（#2733 C）
        'net_worth': (
            None if meta['net_worth_cents'] is None else round(Money.cents_to_yuan(meta['net_worth_cents']), 2)
        ),
        'rate': rate,
        'state': meta['state'],
    }
    # #2141：现算行可能带 estimated（当日回退估值定格）；物化行永远没有——
    # 预估只出现在新鲜窗内的今日行，而新鲜窗行永不落库（见 PRICE_FRESH_DAYS）。
    if meta.get('estimated'):
        api['estimated'] = True
    return api


def build_daily_pnl_series(
    db: Session,
    family_id: int = 1,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    ledger_id: Optional[int] = None,
    portfolio_id: Optional[int] = None,
) -> dict:
    """逐日盈亏日历序列（家庭级 / 账户级 / 组合级共用同一路径）。

     Args:
         start_date / end_date: YYYY-MM-DD（含）。end 缺省取上海时区当日。
         ledger_id: 传则返回该账户级序列，不传返回家庭级（与 `get_snapshots` 语义一致）。
         portfolio_id: 传则返回该组合级序列（与 `ledger_id` 互斥）。组合档**不读写物化行**：
             `pnl_daily_snapshots` 只有 (family, ledger) 维度，按家庭键读会串味，故整段现算。

     Returns:
         {'ledger_id': int|None, 'scope': 'family'|'ledger', 'start_date': ..., 'end_date': ...,
          'month_total': float, 'range_rate': float|None, 'range_baseline': float|None,
          'has_any_price': bool, 'days': [{'date','daily_pnl','rate','state'}, ...]}

         `range_baseline` = `range_rate` 的分母（区间前一天净资产，元；None 同
         `range_rate` 的 None 条件）。#2134 组合级聚合拿它拼 Σ成员基线——与本
         函数算 rate 用的是**同一个值**，保证组合口径与引擎同源；**前端仍禁止
         拿它二次计算**（组合级聚合只在服务端做）。

         `rate` = 当日盈亏 / 前一日总资产；`range_rate` = 区间盈亏 / **区间前一天**总资产
         （两者同分母口径，单位均为 %）。**前端禁止二次计算**，一切数值出口在此。

     恒等式（#1916）：**家庭级 month_total ≡ Σ 各账户级 month_total**，成立条件有三，
    缺一不可：
     1. 份额/已实现按**持仓**归集、流水不按 ledger 过滤（口径先例 `get_ledger_pnl` #1220）；
     2. 状态判定（丢天/覆盖不全/无持仓）恒用**家庭级全量决策集**——各作用域丢同一批天、
        同步推进差分基准，否则 month_total 的差分链错位、不可加（实测差 3502.91）；
     3. day_total 按持仓可加（每笔持仓恰属一个账户）。

    ── 物化读路径（#1926）──────────────────────────────────────────────────────
    以前每次调用都 as-of 现算整段区间（1 年 ≈1.3s、5 年 ≈3.6s，成本随天数线性）。
    现在按日落库、缺哪天补哪天：

    1. 先取物化行（新鲜窗内的行不算数，见 `PRICE_FRESH_DAYS`）；
    2. 区间全命中 ⇒ 直接拼 payload，`coverage` / `latest_price_date` 走
       `_price_presence` 的廉价聚合查询，不取全量价格行；
    3. 有缺失 ⇒ 从 `first_missing` 起**只重算尾段**（其前一天作差分基准），
       前段用物化行拼，随后 upsert 回去，下次命中；
    4. `daily_pnl`/`rate` 为 NULL 的行照原样输出 `None`——**缺数据绝不画成 0**。

    **物化只省时间、不改口径**：拼接结果与「整窗现算」逐位相等由
    `tests/services/test_pnl_snapshot_store.py` 钉住。三条必要条件缺一不可：
    取价窗口前扩 `_STALE_CARRY_DAYS`（首日答案不再取决于查询起点）、
    `no_price_ids`/`latest_price_date` 用固定窗口的存在性聚合查询、
    基准日的水平值与窗口起点无关——`_build_per_pos` 先注入 `scan_start` 之前的
    累计、循环再补 `[scan_start, A]`，故 day A 的份额/已实现恒为 `Σ_{d≤A}`
    （#1917 起开盘日的基准必推进——断档日照常当基准；#2277 起非开盘日冻结，
    但扫描首日仍播种，见 `_compute_days` 循环末尾）。

    物化窗口比 `start` 多带一天 `start - 1`：`range_rate` 的分母是**区间前一天**
    的净资产，全量命中时若不存它，分母就无处可取。

    **只读调用方可以不物化**：会话上 `pnl_snapshot_store.disable_materialize(db)`
    后本函数照常现算、只是不写回（工具面即如此，理由见 `materialize_enabled`）。
    数值逐位不变，代价是下次还得再算。
    """
    start, end = _resolve_range(start_date, end_date)
    # #2793：未来日不进计算。放在**所有派生之前**——下面的 coverage / 物化取行 /
    # as-of 份额 / 逐日循环全部按这个 end 办事，截断一次即可，不必逐处加日期上限。
    end = _clamp_to_today(end)
    inception = _first_txn_date(db, family_id, ledger_id, portfolio_id)
    if start > end:
        return _empty_payload(ledger_id, start, end, inception, portfolio_id)

    positions = _positions(db, family_id, ledger_id, start, portfolio_id)
    if not positions:
        return _empty_payload(ledger_id, start, end, inception, portfolio_id)

    # ── 状态判定集恒为家庭级全量（#1916）──
    # 丢天判定（覆盖不全 / 全无价 / 无持仓）若按账户各自计算，家庭级与各账户丢的
    # 天数不同 ⇒ 差分基准（prev_total_pnl）错位 ⇒ month_total 不可加：
    # 真实库实测「家庭级 -11561.76 vs Σ账户 -12091.66，差 529.90」，份额口径修正后
    # 缺口放大到 3502.91。判定集统一取家庭级全量后，各作用域丢同一批天、同步推进
    # 基准；而 day_total 按持仓可加（份额/已实现均按持仓归集），故
    # Σ账户级 month_total ≡ 家庭级 month_total。家庭级调用时两者为同一集合。
    # 决策集与值集同区间（#1916）：各作用域按同一个 `start` 决定纳入哪些已清仓
    # 持仓，丢同一批天、同步推进差分基准 ⇒ 「家庭级 = Σ 账户级」加性成立。
    # 试过把决策集固定成「家庭全量 active」以求状态稳定，但全清仓账户的决策集
    # 会变成空集，所有交易日被判 no_data、收益全 NULL；固定成「全量含已清仓」
    # 又会让当下视图被无行情老标的拖成满屏 partial。故保持与值集同源。
    # 已知限制：state 徽标随请求区间略有差异（真库副本实测年视图 243 天全 partial、单月现算 43 天 updown），
    # 但 daily_pnl 数字一致；`has_any_price` 已改判「有可算日」，不受该差异影响。
    family_scope = ledger_id is None and portfolio_id is None
    decision_positions = positions if family_scope else _positions(db, family_id, None, start)
    # 覆盖率诊断按**原始窗口**算（见 `_price_presence`）；`memoized` 只在 `request_memo()` 里生效，其余直算。
    pk = ('presence', family_id, start, end)
    no_price_ids, latest_dt = memoized(db, pk, lambda: _price_presence(db, decision_positions, start, end))
    latest_price_date = latest_dt.isoformat() if latest_dt else None
    # as-of 份额/流水在此取一次：全量命中路径也要用 `first_txn_date`，留在 `_compute_days` 里取会白查一次。
    shares, txns = memoized(db, ('shares', family_id, end), lambda: _as_of_shares(db, family_id, end))

    # ── 取物化行（含 `start - 1`：`range_rate` 的分母要区间前一天的净资产）──
    baseline_day = start - dt.timedelta(days=1)
    cached = {} if portfolio_id else pnl_snapshot_store.load_days(db, family_id, ledger_id, baseline_day, end)
    fresh_start = _fresh_window_start()
    for d in [d for d in cached if d >= fresh_start]:
        cached.pop(d)  # 新鲜窗内的行即使存量里有也当作没有（读时恒现算）

    first_missing: Optional[dt.date] = None
    for d in _date_range(baseline_day, end):
        if d not in cached:
            first_missing = d
            break

    computed_by_date: Dict[dt.date, dict] = {}
    metas: Dict[dt.date, dict] = {}
    loop_start: Optional[dt.date] = None
    if first_missing is None:
        metas = {d: _row_meta(cached[d]) for d in _date_range(baseline_day, end)}
        recomputed = 0
    else:
        # 起点就是第一个缺口，不必再回退找「可用的基准日」：`_build_per_pos` 先注入
        # `scan_start` 之前的累计、循环再补 `[scan_start, A]`，故 `first_missing - 1`
        # 的水平值与从哪天起算无关（开盘日基准必推进、非开盘日冻结但首日播种，
        # 断档日照常当基准，#1917/#2277）。回退逻辑连同 `baseline_ok` 列一并移除，见 docstring。
        loop_start = first_missing
        computed = _compute_days(
            db,
            family_id,
            positions,
            decision_positions,
            start,
            end,
            ledger_id,
            loop_start,
            no_price_ids,
            shares,
            txns,
        )
        if not portfolio_id and pnl_snapshot_store.materialize_enabled(db):
            pnl_snapshot_store.save_days(
                db,
                family_id,
                ledger_id,
                computed,
                max_date=fresh_start - dt.timedelta(days=1),
            )
        computed_by_date = {dt.date.fromisoformat(m['date']): m for m in computed}
        metas = {d: _row_meta(cached[d]) for d in _date_range(baseline_day, loop_start) if d in cached}
        recomputed = len(computed)

    def _meta_of(d: dt.date) -> dict:
        """某日的存储形态：缺口之后现算、之前用物化行，与取数窗口无关。"""
        if loop_start is not None and d >= loop_start:
            return computed_by_date[d]
        return metas[d]

    days = [_day_to_api(d, _meta_of(d)) for d in _date_range(start, end)]

    total_cents = sum(int(Decimal(str(d['daily_pnl'])) * 100) for d in days if d['daily_pnl'] is not None)

    # ── 区间收益率（#1942）：分母 = 区间前一天的净资产 ──
    # 与首个期间的 `rate` 同分母口径（不是把日收益率相加——那会算错复利）。
    # `range_baseline` 与 `total_cents` 同为分，比值与单位无关。
    #
    # 三个「不可算」都要回 None，**不能借 0.0 兜底**（「缺数据绝不画成 0」这条红线
    # 在区间层同样成立）：
    #   · 无基准 / 基准为 0（区间首日就无前值）
    #   · 区间内**没有任何可算日**（整段 no_price / no_data / closed），
    #     此时 total_cents 恒为 0，若报 0.00% 会被读成「这段时间没涨没跌」。
    #   · 基准日那行本身取不到（罕见，如落在未物化的新鲜窗内）——宁可不报也不猜。
    baseline_meta = computed_by_date.get(baseline_day, metas.get(baseline_day))
    range_baseline = None if baseline_meta is None else baseline_meta['net_worth_cents']
    has_computable = _has_computable_days(days)
    range_rate = (
        round(total_cents / abs(range_baseline) * 100, 2)
        if has_computable and range_baseline not in (None, 0)
        else None
    )

    # ── 「投资以来」的起点（#1942 年视图）──
    # 按作用域内**全部持仓**（含 cleared）的最早份额流水取，与空载荷同源，
    # 不随请求区间变化。旧实现从 `shares` 按本次 `positions` 归组取最小值：
    # 历史复盘让 `positions` 随 `start` 裁剪 ⇒ 同一账户当月返回 2021-06-01、
    # 年视图返回 2020-08-28（真库副本实测），前端按当月那个展开年视图会丢掉
    # 2020 年。年视图是「投资以来」，起点必须是作用域级的唯一事实。
    logger.info(
        '收益日历派生完成 scope={} 区间={}~{} 天数={} 合计={} 物化补算={}',
        resolve_scope_label(ledger_id, portfolio_id),
        start,
        end,
        len(days),
        round(Money.cents_to_yuan(total_cents), 2),
        recomputed,
    )

    return {
        'ledger_id': ledger_id,
        'scope': resolve_scope_label(ledger_id, portfolio_id),
        'start_date': start.isoformat(),
        'end_date': end.isoformat(),
        'month_total': round(Money.cents_to_yuan(total_cents), 2),
        'range_rate': range_rate,
        # 分母与 rate 同源（同一 range_baseline），#2134 组合级聚合用；见 docstring。
        'range_baseline': None if range_baseline is None else round(Money.cents_to_yuan(range_baseline), 2),
        # 「有可算日」而不是「状态恰为 updown/zero」：partial 是「部分断档但照常
        # 出数」，把它判成空态会让整卡被占位替换（真库副本实测缓存路径 243 天
        # 全 partial ⇒ has_any_price=False）。缺数据态的 daily_pnl 恒为 None，
        # 仍会走空态，不违背「绝不补 0」。
        'has_any_price': has_computable,
        # ── 覆盖率诊断（前端据此区分「你的标的无估值」与「这个月没数据」）──
        # 这两件事对用户完全不同的处置：前者是持仓属性（本来就不该有日估值），
        # 后者是数据缺口（该有却没有，多半是每日快照任务没跑）。
        # 不区分就会像 #1812 上线首日那样，一律显示「无历史价格序列」——
        # 而真实原因是当月一条价格数据都没有。
        'coverage': _coverage(positions, no_price_ids),
        'latest_price_date': latest_price_date,
        # 「投资以来」起点：最早一笔改变份额的流水生效日；无持仓 / 无流水时 None
        'first_txn_date': inception,
        'days': days,
    }


def _compute_days(
    db: Session,
    family_id: int,
    positions: List[Position],
    decision_positions: List[Position],
    start: dt.date,
    end: dt.date,
    ledger_id: Optional[int],
    loop_start: dt.date,
    no_price_ids: set,
    shares: Dict[int, Dict[dt.date, int]],
    txns: Dict[int, List[_TxnRow]],
    attribution: Optional[dict] = None,
    class_breakdown: Optional[dict] = None,
    bucket_of: Optional[Callable[[Position], Optional[str]]] = None,
    bucket_keys: Optional[Iterable[str]] = None,
) -> List[dict]:
    """现算 `[loop_start, end]` 并返回**存储形态**（整数分 / 整数基点，供 `save_days`）。

    `bucket_of`（D92 当日估值分桶）只与 `class_breakdown` 配套：把同一条水平值链
    按调用方给的桶键聚合，桶可以是资产大类 / 账户 / 组合。默认 None ⇒
    `class_of_position`，与首页原有行为**逐位等价**；日历主路径两者都传 None，
    零额外分配。分桶只改「按什么键累加」，不改任何差分、状态、基准推进逻辑。
    桶函数返回 None 表示「不进任何桶」（其它类资产 / 组合未归属持仓）：其水平值
    仍计入 `daily_pnl`，此时 `Σ 分桶 pnl` 只是**已覆盖部分**的合计，调用方必须以
    分桶和作为 `total_pnl`，不能取 `daily_pnl`（见 `services/today_pnl.py`）。

    `loop_start > start` 时只重算尾段，前段由调用方拿物化行拼（部分重算）。
    `shares` / `txns` 由调用方一次取好传入——`first_txn_date` 在全量命中路径上
    也要用到，留在这里取会变成「命中即白查一次」。
    注意几处**刻意与窗口解耦**的口径：

    - `no_price_ids` 由调用方按**原始窗口** `[start-1, end]` 给入，不在本函数内从
      `price_series` 推导——本函数的取价窗口已前扩，推出来的集合会不一样；
    - 输出条件是 `day >= loop_start` 而非 `>= start`，否则会把 `loop_start - 1`
      也写进结果，与前段的物化行重复。

    `attribution`（#2135 收益归因）非 None 时，同一次遍历顺带收集逐持仓区间
    盈亏并就地写入该 dict（`pnl` / `priced` / `unpriced` / `days` 四键，见
    `compute_range_attribution`）。**日历主路径传 None，零额外分配、零行为变化**；
    归因镜像同一循环、同一条基准推进、同一套状态门控，故
    `Σ attribution['pnl'] ≡ month_total`（同窗全现算下）由构造保证，不是对账出来的。
    """
    # 往前多取一天，**只为给区间首日建立差分基准**。
    # 否则每月 1 号都因「无前一日」而不可算（#1942 起报 no_data，而不是「休市」，
    # 因为成因是基准缺失而非市场关门）。该日不进入输出（见下方 emit 条件）。
    scan_start = loop_start - dt.timedelta(days=1)

    # ── 价格批量取回（跨域两步法：先按键分组，再 in_ 一次取回）──
    # 判定集是家庭级全量，价格按全量取（账户级调用也一样）。
    otc_codes, ex_symbols = _price_code_sets(decision_positions)
    # 价格窗口起点从 `scan_start` 再往前扩 `_STALE_CARRY_DAYS` 天。两条独立理由，
    # 缺一条都会踩到：
    #
    # · #1953（口径）：`scan_start`（区间前一天）当天若无净值行（周末/节假日/基金
    #   当日没出净值），`_price_for` 会向前回溯至多 7 天取前值回填；窗口若从
    #   `scan_start` 起，回溯到的那些日期不在窗口内 ⇒ 取不到价 ⇒ `scan_start`
    #   净资产被低估（甚至按 0 计）⇒ 首个区间日的差分把整笔累计浮盈吞成当日盈亏
    #   （单月合计虚增，违反区间无关性）。
    # · #1926（等价性）：`_price_for` 在某天要回看 `[day-7, day]`，窗口不前扩则
    #   区间首日的回看被窗口起点截断 ⇒ **同一笔持仓换个月份看会算出不同的首日盈亏**
    #   （结果取决于查询区间），物化读与现算读必然分叉。
    #
    # 前扩后回看完整，窗口长度既不再是口径的一部分、也不再是结果的隐含输入。
    # 多取这 7 天只让 SQL 区间加宽 7 天（IN 过滤下增量可忽略）。
    fetch_start = scan_start - dt.timedelta(days=_STALE_CARRY_DAYS)
    fund_nav = _collect_fund_nav(db, fetch_start, end, otc_codes)
    # #2141 当日预估回退：官方净值未落的基金用收盘估值定格补「今天」，严格 date==today
    # （详见 `_merge_today_estimates` docstring）；区间不含今日则整段跳过，历史读路径零额外查询。
    today = now_shanghai().date()
    estimated_codes = _merge_today_estimates(db, fund_nav, otc_codes) if end >= today else set()
    # 判定集恒家庭级全量 ⇒ 场内代码集/窗口只随 (fetch_start, end, 判定集大小) 变；逐成员重取重拉 N 遍（12 次 ≈ 1.5s）。
    ek = ('prices', family_id, fetch_start, end, len(decision_positions))
    exchange_prices = memoized(db, ek, lambda: _collect_price_history(db, ex_symbols, fetch_start, end))

    # ── as-of 份额 / 成本 / 已实现盈亏 ──
    # `shares`/`txns` 已按 `end` 截断后传入（而非按 `scan_start`）：`_as_of_shares`
    # 内部按 `eff > <参数>` 截断，按 `scan_start` 截会把「建仓当天正好落在
    # scan_start 之后」的流水整条丢掉（实测：买在窗口第 1 天 ⇒ 份额恒为 0 ⇒ 整月 closed）。

    # ── 价格序列按持仓解析一次（#1925 性能）──
    # 日循环里每笔持仓每天要问两次「你属于哪个场所 / 你有哪条序列」，每次
    # `venue_of_row` 都要跑正则（实测 3.23µs），5 年窗口 55 万次 ≈ 1.8 秒纯浪费。
    # 持仓集合在整个区间内不变 ⇒ 结果是不变量。判定用家庭级全集
    # （账户级的价值集是它的子集）；coverage 诊断按本作用域报。
    price_series = {p.id: _price_series_of(p, fund_nav, exchange_prices) for p in decision_positions}

    # 交易日索引（#2733 的陈旧判定用）：窗口内所有 A 股开盘日，升序。
    # 为什么按**交易日**数而不是自然日数判陈旧：节假日和「基金停发净值」在自然日历上
    # 长得一样，但在交易日历上完全不同——国庆 8 天假里一个开盘日都没有，而一只
    # 停发净值的基金每过一个开盘日就多加一天。用自然日当阈值，要么误伤长假
    # （7 天窗掉 8 天假 ⇒ 市值归零，这正是本卡要修的 bug），要么放过真停更。
    trading_days = _trading_days_between(fetch_start, end)

    # 取价预解析（#2277 场内 → #2733 全量）：把每笔持仓的价格序列排成升序数组，
    # 取价退化为「≤ 当日的最后已知价」（`bisect`，O(log n)）。
    #
    # 过去只有场内走这条路，场外仍吃 `_price_for` 的 7 天硬回填窗。分叉的代价是
    # 国庆 / 春节这类长假之后，场外那部分市值计 0 ——净值曲线掉到地板再弹回
    # （实测 2025-10-08 −8,458.78、次日 +8,870.50，#2733）。现在两边统一：
    # 「当天没出价」一律沿用最后已知价；是不是「已经不能算数」改由**交易日**
    # 距离判定（见 `_is_stale`），长假不再被误伤。
    #
    # 序列为空的持仓（balance 模式 / 从未有过报价 / 无场所判定）不进 `last_known`，
    # `price_of` 返回 None ⇒ 计入 no_price，与「整段无价格序列」的语义一致。
    last_known: Dict[int, Tuple[List[dt.date], List[int]]] = {}
    exchange_ids = set()
    for p in decision_positions:
        s = price_series.get(p.id)
        if not s:
            continue
        ordered = sorted(s)
        last_known[p.id] = (ordered, [s[d] for d in ordered])
        # 场所判定在这里做一次（原本在日循环里每天每笔重算，55 万次正则）；
        # 它只影响「停牌冻结」与「陈旧判定」这两处，不影响基础取价。
        if venue_of_row((p.symbol or '').strip(), p.asset_type) == EXCHANGE:
            exchange_ids.add(p.id)
    # 整段无价格序列的持仓（balance 模式 / 无场所判定）——整段区间都不可能有日收益。
    # `no_price_ids` 由调用方按**原始窗口**注入（见 `_price_presence`），刻意不在这里
    # 从 `price_series` 推：本函数的取价窗口已前扩 `_STALE_CARRY_DAYS`，推出来的集合
    # 会把前扩进来的行也算成「有序列」，与缓存命中路径的答案分叉。

    # 当日价缓存：只在**同一天内**复用（值循环与判定循环各查一次），故每天清空。
    # 键取 `pos.id` 而非 `(id, iso日期)`：热路径上每次省掉 2.31µs 的字符串构造，
    # 也不会随区间长度累积出百万级条目（5 年窗口 = 55 万次查价）。
    price_cache: Dict[int, Optional[int]] = {}

    def price_of(pos: Position, day: dt.date) -> Optional[int]:
        key = pos.id
        if key not in price_cache:
            levels = last_known.get(key)
            if levels is None:
                # 整段没有价格序列：不是「今天没价」，是「从来没有价」⇒ 不出数
                price_cache[key] = None
            else:
                dates, unit_prices = levels
                i = bisect_right(dates, day) - 1
                if i < 0:
                    price_cache[key] = None
                elif key not in exchange_ids and _is_stale(dates[i], day, trading_days):
                    # 场外且已陈旧（超过 `_STALE_TRADING_DAYS` 个开盘日没出新净值）
                    # ⇒ 不再采信这条旧价，交回状态链报 no_price / partial。
                    # 场内不判陈旧：停牌期间最后成交价**就是**当前价（券商 App 同款），
                    # 冻结是事实而不是缺数据（#2277）。
                    price_cache[key] = None
                else:
                    price_cache[key] = unit_prices[i]
        return price_cache[key]

    # ── 逐日推进：维护每笔持仓的 as-of 份额与累计已实现 ──
    decision_per_pos = _build_per_pos(decision_positions, shares, txns, scan_start)
    # 值集与决策集是否**同一对象**（而非按 `ledger_id` 判）：#2135 组合级归因传入
    # 「成员账户持仓子集 + 家庭级决策集」，`ledger_id` 为 None；#2595 组合档日历同理
    # （`family_scope` 为假）。按参数判会把决策集误当值集。家庭级调用两列表本就是
    # 同一对象，按身份判对既有路径逐位等价。
    value_per_pos = (
        decision_per_pos if positions is decision_positions else _build_per_pos(positions, shares, txns, scan_start)
    )

    days: List[dict] = []
    day = scan_start
    prev_net_worth: Optional[int] = None
    prev_total_pnl: Optional[int] = None

    # ── 归因收集（#2135）：与 scope 差分同构的逐持仓水平值链 ──
    # `attribution` 非 None 时启用；日历主路径（None）不写一个键。三件套与
    # scope 严格同口径：
    #   · `day_level`        当日计入 day_total_pnl 的逐持仓水平值（无价 / 份额≤0
    #                          的持仓不进，与值循环的 continue 同步 ⇒ 缺席 = 0）；
    #   · `day_opening_level` **成本缺失**的建仓持仓水平值（`opening_pnl` 的
    #                          逐笔拆分；成本可用的建仓持仓已计入当日差分，不在此列）；
    #   · `prev_level`        差分基准，与 `prev_total_pnl` **同一推进条件**冻结 /
    #                          前进（循环末尾一处收口，见 `if trading_today ...`）。
    collect = attribution is not None
    prev_level: Dict[int, int] = {}
    day_level: Dict[int, int] = {}
    day_opening_level: Dict[int, int] = {}

    # ── 大类拆分收集（首页「最新收益」卡）：与归因同构，但按 asset_class 聚合 ──
    # 只按大类累加（O(3)/天），不保存逐持仓明细；`class_breakdown is None` 时
    # 整块不执行——日历主路径零额外开销。
    #
    # 每个**有 daily_pnl 的日子**写一条：
    #   pnl      各大类当日盈亏（与 daily_pnl 同一基准推进、同一 opening 扣除）
    #   mv       各大类当日市值（已折 CNY）
    #   prev_mv  各大类前一基准日市值（收益率分母，与 prev_total_pnl 同步冻结）
    #   held / present  该大类持有笔数 / 当日有**真报价**的笔数（判断 confirmed/stale）
    #   estimated 该大类当日价是否含收盘估值定格（#2141）
    split = class_breakdown is not None
    # 分桶键：默认资产大类（首页逐位等价）；调用方可换成账户 / 组合。
    # 注意 `day_split_rows` 的 `class` 字段仍是**真实大类**（前端价格替换依赖它），
    # 只有累加用的 `bucket` 会随 dimension 变化，两者不可混用。
    bucket_key = bucket_of or class_of_position
    # 写出时遍历的键集合：默认三类（首页逐位等价）；分桶时由调用方给出，
    # 保证「没有当日值但有前值」的桶也写出正确的差分（卖出 / 清仓当日）。
    emit_keys = tuple(bucket_keys) if bucket_keys is not None else tuple(CLASS_ORDER)
    prev_class_level: Dict[str, int] = {}
    prev_class_mv: Dict[str, int] = {}
    day_class_level: Dict[str, int] = {}
    day_class_mv: Dict[str, int] = {}
    day_class_opening_level: Dict[str, int] = {}
    day_class_held: Dict[str, int] = {}
    day_class_present: Dict[str, int] = {}
    day_estimated_classes: set = set()

    # 账户级调用时决策集（家庭全集）与值集（本账户）是两套；家庭级调用时同一套。
    per_pos_sets = (value_per_pos,) if value_per_pos is decision_per_pos else (decision_per_pos, value_per_pos)

    while day <= end:
        price_cache.clear()
        # 当日是否 A 股开盘日（唯一权威 `core/trading_calendar`，#1217）。
        # 状态判定（休市前置）与差分基准冻结共用同一次调用——每天一次，
        # µs 级；年视图 5 年 ≈1800 次，相对整窗 DB 取价可忽略。
        trading_today = is_trading_day(day)
        # #2141：本日是否有持仓用上收盘估值（仅 day==today 可能为 True），
        # 有则当日行附 estimated 标记——前端徽标/开关据此展示，不再前端猜。
        day_uses_estimate = False
        # 归因三件套按日重建；`forced_zero` 标记状态链把 daily_pnl **改写成 0**
        # 的全建仓日**且成本缺失**（其逐笔原始差分之和是 −prev_total_pnl，与强制值不等）。
        # 成本可用的建仓日不算 forced_zero——它已按买入成本正常计差。
        day_level = {}
        day_opening_level = {}
        forced_zero = False
        if split:
            day_class_level = {}
            day_class_mv = {}
            day_class_opening_level = {}
            day_class_held = {}
            day_class_present = {}
            day_estimated_classes = set()
            day_split_rows = []
        for per_pos in per_pos_sets:
            for state in per_pos.values():
                # 建仓日标记：份额由 0 变正的那一天。前一日基准是「未持有」，
                # 若当日就计入市值，差额会把整笔成本算成当日盈利（实测 1/5 建仓
                # 当天冒出等于全部市值−成本的假盈亏）。建仓当日不计盈亏。
                prev = state['shares']
                state['shares'] += state['share_days'].get(day, 0)
                state['is_opening'] = prev <= 0 < state['shares']
                state['realized'] += state['txn_days'].get(day, 0)
                # 手续费与 realized 分开累计：前者进盈亏水平值、不进 net_worth
                state['fee_cum'] += state['fee_days'].get(day, 0)

        # ── 值计算（仅本作用域持仓；家庭级调用时与决策集同一套）──
        day_total_pnl = 0
        day_net_worth = 0
        opening_pnl = 0
        # 当天**真被计进市值**的持仓数（有份额 + 取得到价）。它是「净资产这个数
        # 有没有输入」的唯一判据：`day_net_worth` 从 0 起累加，一笔都没加上去时
        # 它仍是 0——那个 0 是**缺省值**，不是「账户归零」（#2733 C）。
        day_valued_count = 0

        # 清仓残值记账器：归因 / 分桶样板在 `pnl_cleared_residual`
        residual_book = ResidualBook(day_level, attribution, day_class_level, bucket_key, split)
        for state in value_per_pos.values():
            pos: Position = state['pos']
            held_shares = state['shares']
            if held_shares <= 0:
                # 份额归零不退场：`市值 − 成本` 归零，残值 `已实现 − 买入费` 留下
                day_total_pnl += residual_book.add(state, pos)
                continue
            price = price_of(pos, day)
            if price is None:
                if collect:
                    # 持有但当日无价：进降级清单（输出时与「曾有价」集合做差，
                    # 只留**整窗无价**的持仓，见 compute_range_attribution）。
                    attribution['unpriced'].add(pos.id)
                continue
            # #2141：该持仓当日价来自估值定格（merge 后 series[today] 即估值行）
            used_estimate = bool(day == today and estimated_codes and (pos.symbol or '').strip() in estimated_codes)
            if used_estimate:
                day_uses_estimate = True
            market_value = Money.multiply_price_quantity(price, held_shares)
            # 成本基数与 pnl_service.cost_basis_cents 同口径：nav 模式用成本均价×份额。
            # as-of 份额变了，故成本也必须按当日份额重算，不能用当下的 avg_price。
            cost = Money.multiply_price_quantity(pos.avg_price or 0, held_shares)
            rate = state['rate']
            if rate != 1.0:
                market_value = int(Decimal(market_value) * Decimal(str(rate)))
                cost = int(Decimal(cost) * Decimal(str(rate)))
            level = market_value - cost + state['realized'] - state['fee_cum']
            day_total_pnl += level
            day_net_worth += market_value + state['realized']
            day_valued_count += 1
            # 建仓日：成本可用时**照常计入当日差分**（用户 2026-11-04 裁定）——
            # 前值水平值是「未持有」的 0，`level = 市值 − 买入成本`，正好是
            # 「今天买的、今天涨跌」那笔收益。只有成本缺失时才退回旧行为剔除，
            # 否则整笔市值会被当成盈利（实测 1/5 建仓日假盈亏）。
            opening_uncosted = state['is_opening'] and not _has_usable_cost(pos)
            if opening_uncosted:
                opening_pnl += level
            if collect:
                day_level[pos.id] = level
                attribution['priced'].add(pos.id)
                if opening_uncosted:
                    day_opening_level[pos.id] = level
            if split:
                cls = class_of_position(pos)
                bucket = bucket_key(pos)
                # bucket=None 表示「不进任何桶」（其它类资产 / 组合未归属持仓）：
                # 它的水平值仍计入 daily_pnl，但分桶合计只覆盖可估值、已归属的部分，
                # 这是用户 2026-11-06 拍板的「只显示已归属部分，不含未归属」口径。
                if bucket is not None:
                    day_class_level[bucket] = day_class_level.get(bucket, 0) + level
                    day_class_mv[bucket] = day_class_mv.get(bucket, 0) + market_value
                    if opening_uncosted:
                        day_class_opening_level[bucket] = day_class_opening_level.get(bucket, 0) + level
                    if used_estimate:
                        day_estimated_classes.add(bucket)
                # 逐持仓当日价：供首页卡在前端用实时行情做**价格替换**（不重算盈亏）。
                # 明细恒按真实大类写出，与分桶维度无关（前端 `_merge_holdings` 依赖）。
                # 单位保持引擎内部尺度（价 0.0001 元 / 份额 0.0001 份），换算在出口一次做完。
                day_split_rows.append(
                    {
                        'position_id': pos.id,
                        'symbol': (pos.symbol or '').strip(),
                        'class': cls,
                        'quantity': held_shares,
                        'price': price,
                        'currency': pos.currency,
                        'fx': state['rate'],
                    }
                )

        daily_pnl = None
        if prev_total_pnl is not None:
            daily_pnl = day_total_pnl - prev_total_pnl - opening_pnl

        # ── 状态判定（家庭级决策集，#1916：各作用域丢同一批天、同步推进基准）──
        day_has_price = False
        # 当日参与判定的可计价持仓（balance 模式 / 无场所判定的一律不算）
        day_priced_count = 0
        day_unpriced_count = 0
        day_opening = False
        # 当天**彻底缺席**（连前值回填都取不到价）的标的 id 集合（#1917）。
        #
        # 判据从「当天有无断档」改为「缺席集合相对前一日是否变化」。原因：
        # 同一批标的连续两天都缺席时，它们对 Σmv 与 Σcost 的影响**相互抵消**，
        # 差分仍然正确；只有集合**变了**（某标的从缺席转为出席或反之），
        # 差分里才混入一次性跳变。
        #
        # 旧判据的实测危害：判为数据不全的日子不写入差分基准，基准因而停留在
        # 更早的日子，次日拿跨多天的差分当单日值 ⇒ 同一日的结果取决于查询
        # 区间（实测 2026-09-19 在整月区间得 4756.40、在小区间得 0.00）。
        #
        # 缺席身份在 `decision_per_pos`（家庭级全量，#1922）上统计，与
        # 「值按各作用域持仓算」正交——谁缺席是全局事实，不该随作用域变化。
        day_missing_ids: set = set()
        # 当天**有**真报价的在场标的数。与 day_missing_ids 合起来区分两种「没出报价」：
        #   present==0 ⇒ 全体标的当天都没出真报价：可能是非开盘日（回填后价格未变，
        #     差分恰为 0），也可能是开盘日但净值/快照没同步。**两者必须分开**——
        #     前者是「休市」，后者是「没数据」（#1942）。区分靠
        #     `core/trading_calendar.is_trading_day()`，不靠「有没有价格」。
        #   present>0 且 missing>0 ⇒ **部分断档**：有真报价、只是不全 ⇒ `partial`
        #     照常出数（#1917 的 C 方案，值不能丢），与「一个价都没有」分开。
        day_present_count = 0
        # 当天**持有中**的标的数（含 balance 模式等无价序列的持仓）。
        # 恒为 0 只有一种解释：当天没有持仓（建仓前 / 清仓后）⇒ 与「休市」「缺数据」
        # 都无关，是一种独立状态（no_position）。不单独判的话，建仓前的一个月
        # 会整月显示「休市」，同样是把「不是交易日」错报成「当天没有仓位」。
        #
        # 注：原 `day_complete`（「本日总额是否完整可用于差分基准」）已随 #1917 的
        # A 方案删除——开盘日推进基准（非开盘日冻结），见循环末尾。
        day_held_count = 0

        for state in decision_per_pos.values():
            pos: Position = state['pos']
            series = price_series.get(pos.id)
            held = state['shares'] > 0
            # 「当日缺席」= 该标的这一天**没有真报价**（即使回填成功也不算数）。
            # 沿用前值只是让市值不跳空，并不代表「价格没变」这个事实。
            #
            # 新鲜度判定改用预解析的价格序列（#1925）：`no_price_ids` 由调用方按
            # **原始窗口**给出（见 `_price_presence`），与 `series` 非空在整窗现算时
            # 等价；`day in series` 与旧 `_has_fresh_price` 末尾的
            # `bool(series) and day in series` 同义，免去每笔每天的 `venue_of_row`
            # 正则解析（5 年窗口 55 万次 ≈1.8s）。
            #
            # `series or {}`：部分重算时取价窗口只到尾段，某标的可能在原始窗口内
            # 有序列、而尾段窗口里一条都没有（`_price_series_of` 回 None）。
            # 整窗现算下 `not in no_price_ids` 已保证 `series` 非空，加 `or {}`
            # 对它是无操作——只补上窗口变窄后会踩的 `None` 下标。
            if held:
                day_held_count += 1
            # `fresh_today`：这一天**真有当天报价**（场内 = 最后一条报价就落在当日；
            # 场外 = 当日有净值行或当日估值定格）。与 `day_present_count` 不同——
            # 后者对场内「有历史价就算在场」（停牌 / 收盘价未同步都算），够用于状态链，
            # 但不足以回答首页卡的「这个大类今天确认了没有」。
            fresh_today = False
            if held and pos.id not in no_price_ids:
                if pos.id in exchange_ids and pos.id in last_known:
                    # 场内（#2277）：有价格水平即「在场」。停牌期间价格冻结在最后
                    # 成交价（`price_of` 的 bisect 分支），市值不缺席、差分贡献为 0，
                    # 不再日复一日地报 partial——停牌是市场事实，不是数据缺口。
                    # 代价：场内同步任务整体停摆会被冻结价掩盖（各持仓日收益恒 0），
                    # 由 sync_logs 与 `latest_price_date` 诊断字段兜底暴露。
                    # `day <= today` 门：未来日既没有真报价也没有「停牌」可言，
                    # 冻结判据不得前伸——否则未来日会因「场内在场 + OTC 缺席」
                    # 变成带值的 partial（实测 2026-10 未来周日报出 +4889 假盈利：
                    # OTC 市值跌出总额被当成了当日收益）。
                    # #2793 起区间已在入口截到 `today`（`_clamp_to_today`），本门
                    # 恒真，降级为防御：任何人绕过入口直接调本函数时仍不会前伸。
                    dates, _unit_prices = last_known[pos.id]
                    if day <= today and bisect_right(dates, day) > 0:
                        day_present_count += 1
                        # 最后一条报价恰落在当日 ⇒ 今日收盘价已入库（不是 carry）
                        fresh_today = dates[bisect_right(dates, day) - 1] == day
                    else:
                        day_missing_ids.add(pos.id)
                elif day in (series or {}):
                    day_present_count += 1
                    fresh_today = True
                else:
                    # 场外当天没出真净值：**值照常 carry**（#2733，市值不再归零），
                    # 但这里仍记「缺席」——`partial` 表达的是「今天的数不是今天的」。
                    # carry 只解决「别把节假日画成归零」，不代表价格是新鲜事实；
                    # 基金真停发净值同样靠这条被标出来，不必再靠 7 天上限去误伤长假。
                    day_missing_ids.add(pos.id)

            # 状态统计在**决策集**（家庭全量）上判定，但分桶只统计本作用域值集：
            # 否则 scope=ledger 时家庭里其它账户的持仓会污染这个账户桶的 status。
            # 家庭级调用 value_per_pos is decision_per_pos，故 `in` 恒真 ⇒ 逐位等价。
            if split and held and pos.id in value_per_pos:
                bucket = bucket_key(pos)
                if bucket is not None:
                    day_class_held[bucket] = day_class_held.get(bucket, 0) + 1
                    if fresh_today:
                        day_class_present[bucket] = day_class_present.get(bucket, 0) + 1

            price = price_of(pos, day)
            if price is None:
                # 按 `no_price_ids` 而非 `not series` 判（#1926）：`series` 是尾段
                # 窗口的，可能因窗口变窄而空，那不等于「这个标的根本没有价格序列」
                # ——整段区间都不可能有日收益的只有后者，判错了会把部分重算的
                # 结果算成 no_price，与缓存命中路径分叉。
                if pos.id in no_price_ids:
                    day_unpriced_count += 1
                continue
            day_has_price = True
            if state['shares'] <= 0:
                continue
            if state['is_opening']:
                # 建仓日：水平值照常进基准（否则次日差分失去锚点）。
                # 当日盈亏是否计入，取决于成本是否可用——与值循环**同一条判据**
                # （`_has_usable_cost`）。成本可用时它已参与当日差分，这里计入
                # `day_priced_count`；缺失时才落到下方的「全建仓强制 0」分支。
                day_opening = True
                if not _has_usable_cost(pos):
                    continue
            day_priced_count += 1

        # 状态判定（顺序即优先级）：
        #  0. **非 A 股开盘日一律 `closed`**（2026-10-17 用户拍板「周六、周日固定休市」，
        #     判定前移到状态链最顶，见下方注释）
        #  1. 全部可计价持仓当天都无价、且存在无价格序列的持仓 → no_price
        #     （balance 模式账户的整月空白，必须与「0 收益」区分）
        #  2. 当天没有持仓（建仓前 / 清仓后）→ no_position
        #  3. 当日全部是建仓日 → zero（建仓那一刻浮盈本就是 0）
        #  4. 一个可用价都没有（含「全体都没出真报价、全靠前值回填」）→ 看
        #     **A 股开盘日历**：开盘日 no_data / 非开盘日 closed
        #  5. 部分标的断档 → partial（#1917 C 方案：照常出数，另标不完整）
        #  6. 区间首日无前一日基准 → 同 4（首日不进输出，仅防御）
        #  7. 其余按盈亏正负分 updown / zero
        #
        # 4 与 5 互斥：4 要求 `present == 0`，5 要求 `present > 0`。故「有值但
        # 不完整」永远不会被日历改判成「休市 / 未同步」——丢值就是丢钱。
        #
        # ── 为什么「休市」必须排在状态链最顶（2026-10-17，#2277）──
        # 原顺序把 no_price / partial 排在交易日判定之前，周末因此可能拿到
        # 非 `closed` 的态，前端「周末出现非 closed ⇒ 切回 7 列」的兜底随之
        # 触发——10 月日历又排出周六周日两列，用户观感「定好的周六周日固定
        # 休市没生效」。实测两种真实形态：
        #   · **未来周末日**：前值回填窗（7 天）耗尽后，全部可计价持仓取不到价，
        #     而 balance 模式持仓恒在 ⇒ 命中 no_price 分支。真实库 2026-10-17
        #     实测 10/24、10/25、10/31 三个周末日均为 `no_price`；
        #   · **周末发布估值的标的**（货基周末也有净值行）：`present > 0` 且
        #     其余标的当日无行 ⇒ 命中 partial 分支。
        # 两者都不是「周末有 A 股交易」，而是判定顺序让数据quirks压过了日历。
        # 交易日判定只有一份权威：`core/trading_calendar.is_trading_day()`
        # （#1217，含「调休补班的周末照常休市」）。成本：正常出数的日子也
        # 每天调一次（µs 级，年视图 5 年 ≈1800 次，相对整窗 DB 取价可忽略）。
        if not trading_today:
            # 休市日不出数：水平值照常推进（货基周末估值等仍进基准），
            # 但当日不显示盈亏——「固定休市」是展示口径，不是把收益抹掉。
            state_code = STATE_CLOSED
            daily_pnl = None
        elif cleared_residual_day(day_held_count, day_opening, daily_pnl):
            # 账户已无份额，但清仓残值这天动了（最后一笔卖出 / 迟到的分红）⇒ 是真收益。
            state_code = STATE_UPDOWN
        elif day_priced_count == 0 and day_unpriced_count > 0:
            state_code = STATE_NO_PRICE
            daily_pnl = None
        elif day_held_count == 0 and not day_opening:
            # 当日无任何持仓（尚未建仓 / 已清仓）⇒ 无从计算盈亏。
            # 这里**不能**报「休市」：那天市场可能正常开盘，只是你没有仓位。
            state_code = STATE_NO_POSITION
            daily_pnl = None
        elif day_priced_count == 0 and day_opening:
            # 当日持仓全部是建仓日、且**成本都不可用**：水平值已计入，
            # 但「按买入成本起算」不成立（level 会是整笔市值），只能强制 0。
            # 成本可用的建仓日已在值循环里正常计差，不会走到这个分支。
            state_code = STATE_ZERO
            daily_pnl = 0
            # 归因跳过该日：逐笔原始差分之和 = −prev_total_pnl，与强制值 0 不等，
            # 照折会破坏 Σ品种 ≡ month_total（见下方折叠门控）。
            forced_zero = True
        elif not day_has_price or (day_present_count == 0 and day_missing_ids):
            # 「当天一个可用价都没有」的两种情形（全部标的都取不到价 / 全体标的
            # 当天都没出真报价，全靠前值回填）在这里合流，一律按 **A 股开盘日历**分派：
            #   开盘日   → no_data（净值未发布 / 快照任务没跑 / 断档超出回填窗）
            #   非开盘日 → closed（周末 / 法定节假日 / 调休补班的周末）
            #
            # #1942 的根因就在这一步之前：休市判据原本是「当天取不到价格」，
            # 于是净值同步滞后与市场关门被压成同一种 `closed`，UI 上一律显示
            # 「休市」。用户的直接观感是「9 月一半都是休市，与实际不符」——
            # 日历没错，是判据把「数据没同步」说成了「市场关门」。
            # 判据必须走 `core/trading_calendar.is_trading_day()`（#1217 唯一出口）：
            # 它含「调休补班的周末照常休市」这条修正，绕过它直接调 chinese_calendar
            # 会把 2026-09-20 这类补班日算成开盘日。
            # 成本：只在「拿不到价」的日子调用，正常出数的日子一次都不调。
            state_code = STATE_NO_DATA if is_trading_day(day) else STATE_CLOSED
            daily_pnl = None
        elif day_missing_ids and day_present_count > 0:
            # **部分断档**（当天有标的有真报价、也有标的没有）⇒ 当日总额缺了缺席
            # 那几笔的当日市值（回填只能沿用前值）。
            #
            # 这里刻意**不要求缺席集合相对前一日发生变化**：断档可能连续持续多日
            # （真实库某基金整周未出净值），集合稳定 ≠ 数据完整。
            # 若按「集合是否变化」判，第二、三天就会照常出数，
            # 而那几笔的市值一直靠前值沿用——与断档日根本不是同一口径。
            #
            # #1917 的 C 方案：**照常给出数值**，另用 `partial` 标明完整性。
            # 此前判 `closed`（不出数）会让真实盈亏凭空消失，并被下一个可算日
            # 一次性错位吸收——实测真实库 09-18 的真实盈利 +5,744.06 就这样丢失，
            # 09-19 反而报出一个跨 4 天的假值 4756.40。
            #
            # **本分支不按开 / 闭盘再拆**（#1942 与 #1917 的接缝）：`partial` 是
            # 「有真报价、只是不全」，值必须给出来——若因为「数据不全」就改成
            # closed 并丢掉这个数，那几笔真发生的净值变动就永远不进任何一天。
            # 按日历分派只发生在**一个可用价都没有**的分支（上面那条）。
            # #2277 起周末整列不占格（非开盘日已前置判 closed），「周末有真报价」
            # 的形态不再产生 partial 行；那两天的估值变动由基准冻结并入下一
            # 开盘日，同样不会丢。
            state_code = STATE_PARTIAL
        elif daily_pnl is None:
            # 只有**扫描首日**会走到这里（`prev_total_pnl` 尚无值）；它不进输出。
            # 开盘日的基准必推进（含断档开盘日，#1917 的 A 方案），故后续任何
            # 一天都有基准，不会因为「前一天数据不全」而整段不可算。
            # #1942 起同样按开 / 闭盘分派，不再一律报「休市」。
            state_code = STATE_NO_DATA if is_trading_day(day) else STATE_CLOSED
            daily_pnl = None
        elif daily_pnl > 0 or daily_pnl < 0:
            state_code = STATE_UPDOWN
        else:
            state_code = STATE_ZERO

        # ── 归因折叠（#2135）：仅在**进入月合计**的日产上累加逐持仓差分 ──
        # 门控与 month_total 的求和口径逐位对齐：
        #   · `daily_pnl is None` 的日（休市 / 无价 / 无持仓 / 无数据 / 扫描首日）
        #     不进月合计 ⇒ 这里同样不折；
        #   · 全建仓强制 0 日（forced_zero）跳过——那天的逐笔原始差分之和是
        #     −prev_total_pnl，与状态链强制的 0 不等，照折 Σ 就对不上；
        #   · 其余日（updown / 自然 0 / partial）`daily_pnl` 即原始差分，
        #     Σ逐笔 diff = day_total − prev_total − opening = daily_pnl，
        #     由「同一批水平值、同一条基准」构造保证，不是对账出来的。
        if collect and day >= loop_start and daily_pnl is not None:
            attribution['days'] += 1
            if not forced_zero:
                pos_pnl = attribution['pnl']
                for pid in day_level.keys() | prev_level.keys():
                    diff = day_level.get(pid, 0) - prev_level.get(pid, 0) - day_opening_level.get(pid, 0)
                    pos_pnl[pid] = pos_pnl.get(pid, 0) + diff

        rate_pct = None
        if daily_pnl is not None and prev_net_worth not in (None, 0):
            rate_pct = round(daily_pnl / abs(prev_net_worth) * 100, 2)

        # 输出条件用 `loop_start` 而非 `start`（#1926 部分重算）：`loop_start > start`
        # 时若仍按 `start` 判，`loop_start - 1` 会被写进结果、与前段的物化行重复。
        # 两者在整窗现算下等价——`scan_start = start - 1` 本就被原条件排除。
        #
        # `range_baseline`（`range_rate` 的分母 = 区间前一天净资产）刻意**不在这里
        # 捕获**：它要的是 `start - 1` 的净资产，而部分重算的循环是从 `loop_start - 1`
        # 才起的，`loop_start > start` 时首轮 `prev_net_worth` 还是 None——捕出来会
        # 变成 None 或锚到错误的某天。改由 `build_daily_pnl_series` 从物化行取
        # `start - 1` 的 `net_worth_cents`，与取数窗口无关。
        # ── 净资产：把「缺输入」与「真归零」分开（#2733 C）──
        # 判据挂在**状态**上而不是「份额 > 0」：
        #   · `no_position` = 当天压根没有持仓（建仓前 / 清仓后）⇒ 0 是事实；
        #   · 其余状态（no_price / no_data / closed / partial …）都是「应该有钱、
        #     但一笔都没计进市值」⇒ 累加器的初值 0 会被读成「账户归零」，记 NULL。
        # 为什么不用份额：balance 模式（银行理财 / 投顾 / 实物）份额恒 0，市值来自
        # 单值 `market_value_override`，本就无历史序列——它们的净资产同样是
        # 「不知道」，不能因为份额是 0 就当成「没有持仓」。
        net_worth_cents = None if day_valued_count == 0 and state_code != STATE_NO_POSITION else day_net_worth

        if day >= loop_start:
            # 这里出的是**存储形态**（整数分 / 整数基点），不是 API 形态：
            # `daily_pnl`/`day_net_worth` 本来就是分，`Money` 换算挪到 `_day_to_api`
            # 一次做完——热路径上少一轮 float 往返，物化行与现算结果也就共用同一个
            # 转换出口，不可能各算各的。
            row = {
                'date': day.isoformat(),
                'daily_pnl_cents': daily_pnl,
                # 有持仓却一笔都没计进市值 ⇒ 这个「0」是累加器的初值，不是账户
                # 真归零，写 NULL（#2733 C）。当天压根没持仓（建仓前 / 清仓后）
                # 照旧写 0：那时的 0 是事实。
                'net_worth_cents': net_worth_cents,
                'rate_bp': None if rate_pct is None else int(Decimal(str(rate_pct)) * 100),
                'state': state_code,
            }
            if day_uses_estimate:
                # #2141：今日行的价含估值定格。该行必在新鲜窗内、永不物化
                # （save_days 的 max_date 截止在窗左端），故此键不会进快照表。
                row['estimated'] = True
            days.append(row)

            # ── 大类拆分（首页「最新收益」卡）──
            # 只在**当日盈亏可算**时记：`daily_pnl is None` 的日子（休市 / 无数据 /
            # 无持仓）没有「分项收益」可言，记下去只会让调用方误当成 0。
            if split and daily_pnl is not None:
                class_breakdown[day.isoformat()] = {
                    'state': state_code,
                    'daily_pnl_cents': daily_pnl,
                    'rate_bp': row['rate_bp'],
                    'estimated': sorted(day_estimated_classes),
                    # 与 daily_pnl 同一条基准推进、同一次 opening 扣除（forced_zero
                    # 的日子整体为 0，逐类也必须是 0——否则 Σ 分项 ≠ 合计）
                    'pnl': {
                        c: 0
                        if forced_zero
                        else day_class_level.get(c, 0) - prev_class_level.get(c, 0) - day_class_opening_level.get(c, 0)
                        for c in emit_keys
                    },
                    'mv': {c: day_class_mv.get(c, 0) for c in emit_keys},
                    'prev_mv': {c: prev_class_mv.get(c, 0) for c in emit_keys},
                    'held': {c: day_class_held.get(c, 0) for c in emit_keys},
                    'present': {c: day_class_present.get(c, 0) for c in emit_keys},
                    'holdings': day_split_rows,
                }

        # ── 差分基准的推进规则（#2277：非开盘日冻结）──
        # 开盘日推进；**非开盘日冻结**（基准停在上一开盘日的水平值）。
        #
        # 为什么不是 #1917 A 方案的「无条件推进」：「周六、周日固定休市」
        # 只规定当日**不出数**，不规定那两天的估值变动消失。货基周末确有净值
        # 行、当日预估也可能落在非交易日（#2141 的 est_date == 今天，今天未必
        # 是开盘日）——基准一旦照旧推进，这些变动就永远不进任何一天，month_total
        # 与「净资产这段时间的变动」对不上。冻结后它们并入**下一开盘日**的差分：
        #   周一盈亏 = level(周一) − level(上一开盘日)
        # 与「周一收盘 vs 周五收盘」的直觉一致；周末 / 节假日水平值本就持平
        # （前值回填）的普通组合，两种规则逐位相等。
        #
        # ⚠️ 冻结只适用于**非开盘日**，绝不能再推广到「断档 / 缺数据」的开盘日：
        # 那正是 #1917 修掉的基准漂移（基准停在更早的开盘日 ⇒ 释放跨多天的
        # 差分 ⇒ 同一日两个答案）。区别在于：非开盘日的水平值是**完整**的
        # （该有的价都有，只是市场关门），断档日的水平值缺东西。
        #
        # 两个必须推进的例外：
        #   · 基准尚未播种（`prev_total_pnl is None`，扫描首日）：必须先锚一个
        #     水平值，否则区间首日永远无基准。月 / 年粒度的 `scan_start` 常落在
        #     周日（区间首日的前一天），不播这一年视图每周一都不可算；
        #   · 建仓日（`day_opening`，哪怕落在周末——场外基金周末可确认）：
        #     水平值必须锚进基准，否则下一开盘日会把建仓浮盈当成当日盈利。
        #     成本可用时建仓日已经正常出数（差分里含它），推进基准是同一动作；
        #     成本缺失时当天不出数，推进基准则保证下一日只算增量
        #     （实测 1/5 建仓当天冒出过等于全部市值−成本的假盈亏）。
        if trading_today or prev_total_pnl is None or day_opening:
            prev_total_pnl = day_total_pnl
            # 净资产基准只在**当天真有净值**时前进（#2733 C）：NULL 是「缺输入」，
            # 拿它当基准等于把「不知道」记成 0，次日的 `rate` 又得靠 `not in (None, 0)`
            # 兜底。冻结在上一有效净值上，与「非开盘日冻结」同一条纪律。
            if net_worth_cents is not None:
                prev_net_worth = net_worth_cents
            if collect:
                # 归因基准与 scope 基准**同一时刻、同一条件**冻结 / 前进——
                # 两套基准一旦分叉，逐笔差分与 daily_pnl 就错位了。
                prev_level = dict(day_level)
            if split:
                # 大类基准同理：与 `prev_level` 同一门控，否则分类收益率的分母
                # 会与 `daily_pnl` 的基准错位（分项之和仍对，比率会跳）。
                prev_class_level = dict(day_class_level)
                if net_worth_cents is not None:
                    prev_class_mv = dict(day_class_mv)
        day += dt.timedelta(days=1)

    return days


def _period_key(date_iso: str, granularity: str) -> str:
    r"""期间键：`week` → `YYYY-Www`（ISO 周序），`month` → `YYYY-MM`，
    `quarter` → `YYYY-Qn`，`year` → `YYYY`。

    键格式约定（前端据此决定柱标签，不必再传一个可能与数据不一致的展示字段）：
    - 月键 `YYYY-MM`（7 字符，`\d{4}-\d{2}`）与季键 `YYYY-Qn`（7 字符，`-Q` 前缀）
      **同长但可正则区分**——前端必须按「是否匹配 `\d{4}-\d{2}`」判月键，不得再靠
      「长度 == 7」（#875 扩粒度后两者长度撞车，`length === 7` 会把季键误读成月键）。
    - 周键用**严格 ISO 周序**（owner 拍板）：`date.isocalendar()` 的 (ISO 年, 周序)，
      跨年周归给「包含更多天数的那一年」，与自然周直觉不同但标准可复现。
    """
    if granularity == GRANULARITY_WEEK:
        iso = dt.date.fromisoformat(date_iso).isocalendar()
        return f'{iso.year}-W{iso.week:02d}'
    if granularity == GRANULARITY_MONTH:
        return date_iso[:7]
    if granularity == GRANULARITY_QUARTER:
        month = int(date_iso[5:7])
        return f'{date_iso[:4]}-Q{(month - 1) // 3 + 1}'
    if granularity == GRANULARITY_YEAR:
        return date_iso[:4]
    return date_iso


def _aggregate_periods(
    days: List[dict],
    granularity: str,
    baseline_net_worth: Optional[float] = None,
) -> List[dict]:
    """把逐日序列聚合成期间序列（周 / 月 / 季 / 年收益视图的唯一数据出口，#1925 → #875）。

    汇总规则：

    - `pnl` = 该期间内**非 null** 日盈亏之和 ⇒ 单月的期间值恒等于日粒度下该月的
      `month_total`，某年的期间值恒等于其 12 个月之和——**同一条日序列的两种切法**，
      两种视图不可能对不上；
    - 期间内一天都算不出来 ⇒ `pnl=None`（**缺数据绝不画成 0**，与日粒度同一红线）；
    - `state` 由期间盈亏派生，措辞与日粒度同一套（六态）：整天不可算时按**信息量**
      取成因——`no_price`（产品本无日估值）> `no_data`（没同步）> `no_position`
      （当时没仓位）> `closed`（整期非开盘日）。周末休日本来就是 `closed`，
      不参与判定，故一个正常的月份不会因为有周末就被判成「数据不全」；
    - `rate` 分母取**上一期间末净资产**，首期间取调用方多取的基线日。

    注意 `pnl` 可能只覆盖该期间的一部分日子——日粒度的 `month_total` 本来就是
    「非 null 日盈亏之和」（数据断档日不进和），这里保持同一口径，不另起算法。
    """
    if granularity == GRANULARITY_DAY:
        # 日粒度没有「期间」概念：逐日明细已在 `days` 里，再聚一份是同义反复
        return []

    grouped: Dict[str, List[dict]] = {}
    for day in days:
        grouped.setdefault(_period_key(day['date'], granularity), []).append(day)

    periods: List[dict] = []
    prev_net_worth = baseline_net_worth
    for key, rows in grouped.items():
        computable = [r for r in rows if r['daily_pnl'] is not None]
        day_states = {r['state'] for r in rows}

        if computable:
            pnl_cents = sum(int(Decimal(str(r['daily_pnl'])) * 100) for r in computable)
            pnl: Optional[float] = round(Money.cents_to_yuan(pnl_cents), 2)
            state = STATE_ZERO if pnl_cents == 0 else STATE_UPDOWN
        else:
            pnl = None
            # 整期一天都算不出来时，按**信息量从大到小**挑成因：先报「产品本无日估值」
            # （用户改不了），再报「没同步」（用户能处置），最后才是「当时没仓位」与
            # 「整期非开盘日」。顺序写死而不用集合去重，是为了让同一份数据永远得到
            # 同一个标签——前端与测试都按这个优先级断言。
            if STATE_NO_PRICE in day_states:
                state = STATE_NO_PRICE
            elif STATE_NO_DATA in day_states:
                state = STATE_NO_DATA
            elif STATE_NO_POSITION in day_states:
                state = STATE_NO_POSITION
            else:
                state = STATE_CLOSED

        # 期间末净资产：取最后一日。周末 / 无持仓日会是 0，向前回溯最近一个非零值，
        # 否则下一个期间的收益率分母会莫名变成 0、rate 恒 null。
        # `net_worth` 为 NULL（当日有仓却无价，#2733 C）与 0 一样不可作分母，
        # 一并跳过；整期都没有正数时如实给最后一日（可能是 0 或 NULL），
        # 不拿更早的旧值冒充「期末」。
        net_worth = next(
            (r['net_worth'] for r in reversed(rows) if (r['net_worth'] or 0) > 0),
            rows[-1]['net_worth'],
        )

        rate = None
        if pnl is not None and prev_net_worth not in (None, 0):
            rate = round(pnl / abs(prev_net_worth) * 100, 2)

        periods.append(
            {
                'period': key,
                'pnl': pnl,
                'net_worth': net_worth,
                'rate': rate,
                'state': state,
            }
        )
        prev_net_worth = net_worth
    return periods


def build_pnl_series(
    db: Session,
    family_id: int = 1,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    ledger_id: Optional[int] = None,
    granularity: str = GRANULARITY_DAY,
    portfolio_id: Optional[int] = None,
) -> dict:
    """按粒度取收益序列 —— 日 / 周 / 月 / 季 / 年五视图的唯一出口（#1925 → #875）。

    Args:
        granularity: `day` 逐日明细回 `days`；`week` / `month` / `quarter` / `year`
            期间聚合回 `periods`。非法值抛 `ValueError`，视图层据此回 400
            （error_code 1001）。

    **为什么周 / 月 / 季 / 年视图也要走 `build_daily_pnl_series`**：口径唯一。另起一条
    「按周期算」的算法就等于两条口径并存，迟早对不上；正确做法是同一条日序列、
    多种切法（见 `_aggregate_periods`）。性能靠 `_collect_fund_nav` 按持有代码过滤
    与**聚合下推**（年视图只回 5 行期间数据，不回 1800+ 条日明细）解决。

    周 / 月 / 季 / 年粒度会把起点**再往前挪一天**，只为给首个期间算出收益率分母；
    该日不计入 `days` / `month_total`，与日粒度 `scan_start` 的处理完全一致。
    """
    if granularity not in GRANULARITIES:
        raise ValueError(f'不支持的粒度: {granularity}')

    if granularity == GRANULARITY_DAY:
        payload = build_daily_pnl_series(db, family_id, start_date, end_date, ledger_id, portfolio_id)
        payload['granularity'] = GRANULARITY_DAY
        payload['periods'] = []
        return payload

    base_start, base_end = _resolve_range(start_date, end_date)
    # #2793：期间视图同样不得越过今天。不截断时未来月会占一个期间格（显示 0.00），
    # 且下面 `payload['end_date'] = base_end` 会把截断后的值**覆盖回未截断**的，
    # 让响应的区间与 `periods` 各自说一套。先截断，两处自然一致。
    base_end = _clamp_to_today(base_end)
    scan_start = base_start - dt.timedelta(days=1)
    payload = build_daily_pnl_series(
        db,
        family_id,
        scan_start.isoformat(),
        base_end.isoformat(),
        ledger_id,
        portfolio_id,
    )

    # 基线日的净资产 = 首个期间的收益率分母（该日不在输出区间内，先取出再过滤）
    baseline = next(
        (d['net_worth'] for d in payload['days'] if d['date'] == scan_start.isoformat()),
        None,
    )
    in_range = [d for d in payload['days'] if d['date'] >= base_start.isoformat()]
    total_cents = sum(int(Decimal(str(d['daily_pnl'])) * 100) for d in in_range if d['daily_pnl'] is not None)

    payload['granularity'] = granularity
    payload['start_date'] = base_start.isoformat()
    payload['end_date'] = base_end.isoformat()
    # `month_total` 是历史字段名，语义一直是**区间合计**（前端类型注释亦如此写）
    payload['month_total'] = round(Money.cents_to_yuan(total_cents), 2)
    # 区间收益率改用**本区间前一天**（scan_start）的净资产做分母。
    # `build_daily_pnl_series` 自己也算了 `range_rate`，但它内部还会再往前挪一天
    # 给首个**日**算差分（= base_start − 2），口径与「期间」不一致，故这里覆盖。
    # 与日粒度同规矩：没有可算日 ⇒ None，不借 0.0 兜底。
    payload['range_rate'] = (
        round(Money.cents_to_yuan(total_cents) / abs(baseline) * 100, 2)
        if baseline not in (None, 0) and any(d['daily_pnl'] is not None for d in in_range)
        else None
    )
    # 分母同步覆盖：`build_daily_pnl_series` 自带的 range_baseline 锚在它内部的
    # start−1（= base_start−2，因为这里把 start 挪到了 scan_start），与刚覆盖的
    # range_rate 对不上；baseline（scan_start 净资产）才是上面这个 rate 的分母。
    payload['range_baseline'] = baseline
    # 与日粒度同判据：partial 照常出数，不该整卡空态。
    payload['has_any_price'] = _has_computable_days(in_range)
    payload['periods'] = _aggregate_periods(in_range, granularity, baseline)
    payload['days'] = []  # 聚合下推：期间视图不再回日明细
    return payload


def _has_computable_days(days: List[dict]) -> bool:
    """「有可算日」判据：只要有一天 daily_pnl 非 None 就不该整卡空态。

    不按 state 判：partial（部分行情断档但照常出数）曾经被排除在
    updown/zero 之外，物化缓存命中时真库副本 243 天全 partial ⇒
    has_any_price=False ⇒ 有数字的日历被空态占位整卡替换。
    缺数据态（no_price / no_data / closed / no_position）的 daily_pnl
    恒为 None，仍走空态，不违背「绝不补 0」。
    """
    return any(d.get('daily_pnl') is not None for d in days)


def _first_txn_date(
    db: Session, family_id: int, ledger_id: Optional[int], portfolio_id: Optional[int] = None
) -> Optional[str]:
    """作用域内最早一笔**改变份额**的流水生效日（按持仓归集，与 #1916 同源）。

    不按 `Transaction.ledger_id` 过滤：历史遗留里存在「持仓在 A 账户、流水记在
    B 账户」的错配，按 ledger 过滤会漏掉真实建仓日。用作用域内全部持仓
    （含 cleared）的 id 归集，才是该账户真正的投资起点。分批 in_ 防 SQLite
    变量上限（家庭级持仓可达数百）。
    """
    pq = db.query(Position.id, Position.portfolio_id, Position.ledger_id).filter(Position.family_id == family_id)
    if ledger_id is not None:
        pq = pq.filter(Position.ledger_id == ledger_id)
    pids = [r[0] for r in filter_positions_by_scope(db, family_id, pq.all(), portfolio_id=portfolio_id)]
    if not pids:
        return None
    types = tuple(_INVEST_TXN_TYPES) + tuple(_DIVEST_TXN_TYPES)
    eff = func.coalesce(Transaction.confirm_date, Transaction.trade_date)
    earliest = None
    for i in range(0, len(pids), 400):
        val = (
            db.query(func.min(eff))
            .filter(
                Transaction.family_id == family_id,
                Transaction.position_id.in_(pids[i : i + 400]),
                Transaction.txn_type.in_(types),
            )
            .scalar()
        )
        if val and (earliest is None or str(val) < str(earliest)):
            earliest = val
    return str(earliest)[:10] if earliest else None


def _empty_payload(
    ledger_id: Optional[int],
    start: dt.date,
    end: dt.date,
    first_txn_date: Optional[str] = None,
    portfolio_id: Optional[int] = None,
) -> dict:
    """空载荷也要带「投资以来」起点。

    已清仓账户在当期区间取不到 active 持仓，但历史流水仍在。若这里回 `None`，
    前端 `firstInvestmentYear(null)` 回落到今年，年视图只请求一年 ⇒ 历史区间
    永远不会被请求，历史重演等于没生效（冷启动尤其明显：日视图先取当月、
    拿不到起点，再切年视图也展开不开）。
    """
    return {
        'ledger_id': ledger_id,
        'scope': resolve_scope_label(ledger_id, portfolio_id),
        'start_date': start.isoformat(),
        'end_date': end.isoformat(),
        'month_total': 0.0,
        # 无持仓 / 区间不合法时没有基准可言 ⇒ None（不是 0%，见 build_daily_pnl_series）
        'range_rate': None,
        'range_baseline': None,
        'has_any_price': False,
        'coverage': {'total_positions': 0, 'priced_positions': 0, 'unpriced_positions': 0},
        'latest_price_date': None,
        'first_txn_date': first_txn_date,
        'days': [],
    }


# ──────────────────── 区间收益归因（#2135）────────────────────────────


def _empty_attribution(
    ledger_id: Optional[int],
    portfolio_id: Optional[int],
    start: dt.date,
    end: dt.date,
    first_txn_date: Optional[str] = None,
) -> dict:
    """无可算区间（无持仓 / 区间不合法）的归因空载荷。

    `total_pnl` 用 None 而不是 0.0：0.0 会被读成「区间没赚没赔」，
    而真相是「算不了」——「数据不足诚实降级」是 #2135 的验收项。
    即便降级也要回带 `first_txn_date`：前端「投资以来」档要靠它标注区间，
    否则已清仓账户的空态连「从哪天开始算的」都说不清。
    """
    return {
        'scope': 'portfolio' if portfolio_id is not None else ('ledger' if ledger_id is not None else 'family'),
        'ledger_id': ledger_id,
        'portfolio_id': portfolio_id,
        'start_date': start.isoformat(),
        'end_date': end.isoformat(),
        'first_txn_date': first_txn_date,
        'total_pnl': None,
        'has_any_computable': False,
        'positions': [],
        'categories': [],
        'unpriced_positions': [],
    }


def _attribution_meta(pos: Position) -> dict:
    """归因明细行的身份字段（品种行与 unpriced 行共用）。"""
    return {
        'position_id': pos.id,
        'symbol': pos.symbol,
        'name': pos.name,
        'asset_type': pos.asset_type,
        'ledger_id': pos.ledger_id,
    }


def compute_range_attribution(
    db: Session,
    family_id: int = 1,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    ledger_id: Optional[int] = None,
    portfolio_id: Optional[int] = None,
) -> dict:
    """区间逐品种 / 大类收益归因（#2135）：`Σ positions[].pnl ≡ 引擎区间合计`。

    口径铁律——**复用 pnl 引擎的唯一盈亏口径，不存在第二套算账**：
    与 `build_daily_pnl_series` 的月合计走**同一次** `_compute_days` 遍历、
    同一条基准推进、同一套状态门控（归因收集是循环内的镜像分支，见该函数
    docstring）。故同窗全现算下 `Σ attribution['pnl'] ≡ month_total` 由
    **构造保证**，不是对账出来的——引擎怎么算合计，归因就怎么拆到品种。

    - **强制全现算**：`loop_start = start`，不读不写物化行。物化只有日级
      `daily_pnl`，没有逐持仓水平值；从日级差分反拆品种不可逆
      （同一天多个品种一涨一跌会互相抵消）。
    - **已实现盈亏含在水平值里**（`level = 市值 − 成本 + 累计已实现`）：
      区间内清仓的品种仍带着它的贡献，不会在退出那天凭空消失。
    - **组合口径**与 `portfolio_service.build_portfolio_holdings` 一致：
      显式 `positions.portfolio_id` 归属 + 成员账本（`Ledger.portfolio_id`）
      的继承归属（持仓未显式指定组合时继承账户默认组合）。
    - **降级**：持有但整窗无价的持仓进 `unpriced_positions`、不进合计；
      整窗无任何可算日时 `total_pnl=None`、`positions=[]`（不造 0 明细）。
    - `ledger_id` 与 `portfolio_id` 互斥；组合不存在 / 非本家庭抛 ValueError
      （与 portfolio_service 同文案，视图转 404）。
    """
    if ledger_id is not None and portfolio_id is not None:
        raise ValueError('ledger_id 与 portfolio_id 互斥')

    # 「投资以来」：起点由后端按作用域解析；与资金流动共用 scope.first_investment_date，
    # 保证两个组件的全周期是同一段（此前归因写死 1m~1y、资金流动写死 365 天）。
    inception_start = first_investment_date(db, family_id, ledger_id=ledger_id, portfolio_id=portfolio_id)
    if start_date == INCEPTION:
        start_date = inception_start
    start, end = _resolve_range(start_date, end_date)
    if start > end:
        return _empty_attribution(ledger_id, portfolio_id, start, end, inception_start)

    # 决策集恒为家庭全量（#1916：流水不按 ledger 过滤，份额 / 已实现按持仓归集，
    # 归因沿用才保「Σ账户 ≡ 家庭」的可加性）。与收益日历一致传 `start`：
    # 否则已清仓账户被 `_positions` 的 active 过滤挡掉，全周期归因直接变空载荷
    # ——清仓不是收益作废（#3017 同源修复）。
    decision_positions = _positions(db, family_id, None, start)
    if ledger_id is not None:
        positions = _positions(db, family_id, ledger_id, start)
    elif portfolio_id is not None:
        # #2595：组合级解析收敛到唯一出口（显式归属 + 成员账本继承，语义不变），
        # 此前的内联实现已抽到 services/scope.py，供穿透等端点共用同一口径。
        positions = filter_positions_by_scope(db, family_id, decision_positions, portfolio_id=portfolio_id)
    else:
        positions = decision_positions

    if not positions:
        return _empty_attribution(ledger_id, portfolio_id, start, end, inception_start)

    no_price_ids, _ = _price_presence(db, decision_positions, start, end)
    shares, txns = _as_of_shares(db, family_id, end)
    attribution: dict = {'pnl': {}, 'priced': set(), 'unpriced': set(), 'days': 0}
    _compute_days(
        db,
        family_id,
        positions,
        decision_positions,
        start,
        end,
        ledger_id,
        start,  # 归因强制全现算：loop_start = start，不读不写物化
        no_price_ids,
        shares,
        txns,
        attribution=attribution,
    )

    if not attribution['days']:
        # 整窗无任何可算日：合计与明细一起降级；unpriced 照报（它是真实信息）。
        payload = _empty_attribution(ledger_id, portfolio_id, start, end, inception_start)
        never = attribution['unpriced'] - attribution['priced']
        payload['unpriced_positions'] = [_attribution_meta(p) for p in positions if p.id in never]
        return payload

    total_cents = sum(attribution['pnl'].values())
    pos_by_id = {p.id: p for p in positions}
    rows: List[dict] = []
    categories_map: Dict[str, dict] = {}
    for pid in attribution['priced']:
        pos = pos_by_id.get(pid)
        if pos is None:
            continue  # 防御：值集 ⊆ 决策集，正常不会缺
        pnl_cents = attribution['pnl'].get(pid, 0)
        rows.append(
            {
                **_attribution_meta(pos),
                'pnl': round(Money.cents_to_yuan(pnl_cents), 2),
                # 分母取 |合计|：符号只由 pnl 承担，合计为负时占比不反号；合计 0 ⇒ None
                'pct': round(pnl_cents / abs(total_cents) * 100, 2) if total_cents else None,
            }
        )
        key = pos.asset_type or '未分类'
        cat = categories_map.setdefault(key, {'asset_type': key, 'pnl_cents': 0, 'positions_count': 0})
        cat['pnl_cents'] += pnl_cents
        cat['positions_count'] += 1
    rows.sort(key=lambda r: abs(r['pnl']), reverse=True)

    categories = [
        {
            'asset_type': c['asset_type'],
            'pnl': round(Money.cents_to_yuan(c['pnl_cents']), 2),
            'positions_count': c['positions_count'],
            'pct': round(c['pnl_cents'] / abs(total_cents) * 100, 2) if total_cents else None,
        }
        for c in sorted(categories_map.values(), key=lambda c: abs(c['pnl_cents']), reverse=True)
    ]
    never = attribution['unpriced'] - attribution['priced']
    unpriced_rows = [_attribution_meta(p) for p in sorted(positions, key=lambda p: p.id) if p.id in never]

    return {
        'scope': 'portfolio' if portfolio_id is not None else ('ledger' if ledger_id is not None else 'family'),
        'ledger_id': ledger_id,
        'portfolio_id': portfolio_id,
        'start_date': start.isoformat(),
        'end_date': end.isoformat(),
        'first_txn_date': inception_start,
        'total_pnl': round(Money.cents_to_yuan(total_cents), 2),
        'has_any_computable': True,
        'positions': rows,
        'categories': categories,
        'unpriced_positions': unpriced_rows,
    }
