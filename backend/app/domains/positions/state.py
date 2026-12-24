# -*- coding: utf-8 -*-
"""持仓状态机与不变量的纯函数层（#2875 切片 B）。

## 为什么单独立一层

持仓的「状态迁移」此前散在 2000+ 行的 ``position_service.py`` 里，只有服务层能调用。
但它们是**业务不变量**，不是某个服务的内务：

- :func:`is_covered_by_anchor` —— 锚点覆盖判定（流水是否已被快照包含，决定要不要驱动份额）；
- :func:`mark_position_cleared` —— 清仓（零份额 + ``cleared_at`` 周期下界 + 保留锚点）；
- :func:`reactivate_cleared_position` —— 清仓后再买入，复用同一行并把锚点重置为新一轮起点；
- :func:`derive_state_from_txns` —— 无锚点时按全量流水派生份额/成本。

导入、重建、数据修复脚本都该走同一套，而不是各自复刻一遍（这正是 #2875 说的
「每条新写路径重写一套状态机」）。抽成**纯函数**（只吃 Position / 流水 / 日期，
不碰 Session）之后，才能被单测直接钉住——在此之前它们只能通过 403 行的
``process_buy_or_deposit`` 间接覆盖。

## 与库级约束的分工

本模块管「怎么写」，``positions`` 上的两条 CHECK（``ck_positions_cleared_zero_qty`` /
``ck_positions_anchor_qty_needs_date``）管「写坏了库会报错」。
后者是**方向式**的：有份额就必须有日期，反向不要求（「有日期、无份额」是
``migrate_positions_snapshot_anchor`` 的正常产物）。
两边是同一组不变量的两处表达：改这里的写入语义时，同步看模型与
``migrations._POSITION_STATE_CHECKS``。
"""

from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from app.core.constants import AnchorKind, OwnershipStatus
from app.core.money import Money
from app.domains.positions.models import Position


def _coerce_day(value) -> date | None:
    """把 str / date / datetime 归一成 `date`；无法解析返回 None。

    卖出/导入路径可能直接透传 ISO 字符串（未经 `_resolve_confirm_date` 归一），
    故这里必须自己解析——两条判定（锚点覆盖 / 历史回填）共用同一份日期口径，
    避免各自写一份 strptime。
    """
    if value is None:
        return None
    if isinstance(value, str):
        try:
            return datetime.strptime(value[:10], '%Y-%m-%d').date()
        except (ValueError, TypeError):
            return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return None


def is_covered_by_anchor(position: Position, effective_date, trade_date=None) -> bool:
    """这笔流水是否已包含在持仓快照锚点里（包含则**不得**再驱动 quantity）。

    判定：`归属日 <= 快照日` → 已包含。归属日 = 确认日优先、缺失降级交易日——由本函数
    统一取值，调用方把 ``confirm_date`` 与 ``trade_date`` **原样**传进来即可（可能是 ISO
    字符串 / ``None``，解析走 :func:`_coerce_day`）。取值顺序与派生侧
    ``compute_anchored_state`` → ``txn_day`` 一致，这是这条判据唯一的正确形态。

    **为什么必须同源**（2026-12-24，002096 实测）：只认 ``confirm_date`` 时，无确认日的
    历史卖出会被当成**今天的卖出**——既误扣份额（锚点已经含了它），又撞「持仓数量
    不足」把补录整条堵死；而派生侧按 ``trade_date`` 兜底把同一笔排除。同一笔流水两个
    答案，用户看到的就是「按流水重算份额对不上」，且份额会被重算加回去。

    边界：日期无法解析 → 视为「未包含」（保持旧行为，宁可多算也不静默丢流水），
    由对账工作台暴露差异。
    """
    if position is None or position.snapshot_quantity is None or position.snapshot_date is None:
        return False
    if position.ownership_status != 'active':
        return False
    day = _coerce_day(effective_date) or _coerce_day(trade_date)
    if day is None:
        return False
    return day <= position.snapshot_date


def is_backfill_of_past(position: Position, effective_date, trade_date=None) -> bool:
    """这笔**卖出**是否只是「历史回填」，即只该落流水、不该驱动份额。

    两条并列来源，任一命中即「已包含在持仓状态里」：

    1. 快照锚点覆盖（`is_covered_by_anchor`，既有口径）；
    2. **已清仓**持仓，且流水日 <= `cleared_at` —— 清仓这件事本身（`quantity = 0`）
       已经包含了它。

    为什么需要第 2 条（SH600027 实测，2026-11-12）：对账中心把 `active` 之外的持仓
    视为「没有持仓」，于是「流水净额 > 0 且无 active 行」判为 orphan，界面提示用户
    「补一笔流水」；而补这笔卖出时 `prepare_sell` 只认第 1 条，而锚点判定对非 active
    持仓恒返 False、清仓行通常也没有锚点 ⇒ 必然落到「当前持有 0 < 拟操作 N」。
    两条口径互相死锁：**系统自己建议的修复路径永远走不通**。

    边界：清仓日**之后**的卖出不受豁免（那才是真正的超卖）；清仓后再买入会把状态
    改回 active 并重置锚点，不会误命中本分支。
    """
    if is_covered_by_anchor(position, effective_date, trade_date):
        return True
    if position is None or position.ownership_status != OwnershipStatus.CLEARED.value:
        return False
    if position.cleared_at is None:
        return False
    day = _coerce_day(effective_date) or _coerce_day(trade_date)
    if day is None:
        return False
    cleared_at = position.cleared_at
    cleared_day = cleared_at.date() if isinstance(cleared_at, datetime) else cleared_at
    return day <= cleared_day


def mark_position_cleared(position: Position, when=None) -> None:
    """把持仓标记为**已清仓**（行保留，issue #2343 第二步）。

    取代过去的 `db.delete(position)`。行保留后三样东西不会随清仓消失：
    - 快照锚点四列（`snapshot_quantity / snapshot_avg_price / snapshot_date / anchor_kind`）
      ——删除卖出流水触发重建时仍走锚点口径，不会退回「全量流水」二次累加；
    - `avg_price`（上一轮的成本基线，「历史曾持有」可追溯）；
    - 名下流水（本来就不级联，但持仓行在，`position_id` 归属不断链）。

    `cleared_at` 记录**何时**清仓，取**清仓流水的确认日**（业务事实，可测试、可回放），
    不是墙钟时间——「系统何时处理的」没有业务意义，且会让「清仓日 < 再买入日」的
    常规时间线在补录场景下倒挂。`when` 接受 str/date/datetime，解析失败退墙钟。

    重新激活时**保留不清**本列——它是「清仓后再买入」新一轮周期的下界，
    「当前是否已清仓」一律看 `ownership_status`。
    """
    position.quantity = 0
    position.ownership_status = OwnershipStatus.CLEARED.value
    if when is None:
        position.cleared_at = datetime.now()
    elif isinstance(when, datetime):
        position.cleared_at = when
    elif isinstance(when, date):
        position.cleared_at = datetime(when.year, when.month, when.day)
    else:
        try:
            position.cleared_at = datetime.strptime(str(when)[:10], '%Y-%m-%d')
        except ValueError:
            position.cleared_at = datetime.now()


def reactivate_cleared_position(position: Position, first_flow_date) -> None:
    """把已清仓持仓重新激活为**新一轮周期**（#2343）。

    同账户同标的受 `uq_positions_ledger_symbol(_norm)` 双唯一约束，清仓行保留后
    再次买入**必然**复用同一行——「新建一行」在数据库层面不可行（2026-10-18 实测
    INSERT 直接撞约束）。

    复用的关键动作是**重置锚点**，而不是只把状态改回 active：

        锚点 = (0 份, 0 成本额, 清仓日, manual)

    不重置的后果（同日实测）：旧锚点的成本额按卖出比例核销后仍有残留，新一轮
    3000 份 @1.60 会被派生成 **1.4375**（虚低 10.2% ⇒ 浮盈虚高）——上一轮的利润
    悄悄漏进这一轮的成本里。重置后 quantity = 0 + Σ(归属日 > 清仓日)，只认本轮流水。

    锚点日直接取**清仓日**（`cleared_at.date()`）：
    - 常规（买入在清仓之后）：清仓卖出 `== 锚点日` 被 `> anchor` 规则排除，本笔买入计入 ✓；
    - `cleared_at` 为 NULL（历史清仓行无清仓时间）：退「本笔归属日前一天」，
      保证本笔自身不被锚点吞掉；
    - **清仓当天又买入**（confirm_date == 清仓日）：买入同样被 `>` 排除 → 0 份。
      已知边界，日粒度数据无法区分同日先卖后买；刻意**不**退到前一日——那会把
      清仓卖出也计入，净额变负（比 0 份更糟）。0 份由对账工作台暴露，宁可不算不算错。

    `cleared_at` 保留不清空（周期下界），`confirm_date` 同样不动——持有天数
    口径是「首次建仓确认日」（#862 历史口径），改口径需要产品决策，本次不做。
    """
    if position.cleared_at is not None:
        anchor_date = position.cleared_at.date() if isinstance(position.cleared_at, datetime) else position.cleared_at
    elif first_flow_date is None:
        anchor_date = date.today()
    else:
        if isinstance(first_flow_date, datetime):
            day = first_flow_date.date()
        elif isinstance(first_flow_date, date):
            day = first_flow_date
        else:
            day = datetime.strptime(str(first_flow_date)[:10], '%Y-%m-%d').date()
        anchor_date = day - timedelta(days=1)

    position.ownership_status = OwnershipStatus.ACTIVE.value
    position.snapshot_quantity = 0
    position.snapshot_avg_price = 0
    position.snapshot_date = anchor_date
    position.anchor_kind = AnchorKind.MANUAL.value


def reactivate_cleared_position_for_backfill(position: Position, first_flow_date) -> None:
    """清仓目标回填历史流水（如补记历史转托管转入）：重开后锚点早于本笔一天。

    与常规 ``reactivate_cleared_position`` 的差别：常规把锚点定在清仓日
    （新一轮周期下界），历史回填的流水日 <= 清仓日会被锚点排除，转入等于没记；
    这里把锚点放到本笔前一日，使补录的历史流水（以及其后的清仓卖出）都进入派生，
    再由重算决定目标应保持清仓还是恢复持有。
    """
    day = _coerce_day(first_flow_date)
    anchor_date = (
        (day - timedelta(days=1))
        if day
        else (position.cleared_at.date() if isinstance(position.cleared_at, datetime) else date.today())
    )
    position.ownership_status = OwnershipStatus.ACTIVE.value
    position.snapshot_quantity = 0
    position.snapshot_avg_price = 0
    position.snapshot_date = anchor_date
    position.anchor_kind = AnchorKind.MANUAL.value


def derive_state_from_txns(txns, base_qty: int, base_cost_cents: int) -> tuple[int, int]:
    """纯函数：给定基线份额/成本额，按**移动加权**叠加流水推导 (净份额, 成本均价)。

    抽成纯函数是为了让「持仓行已被删除、需要从流水重建」的分支复用同一套加减口径，
    避免重算引擎出现第二份实现（两份实现必然分叉，正是本 bug 的成因之一）。

    ## 成本口径（D81：持仓成本 = 移动加权 / 标准成本法）

    ============ ==========================================================
    买入 / 存入   成本 += 价 × 量，份额 += 量
    送股 / 拆分   份额 += 量，成本**不变**（均价被稀释）
    卖出 / 取出   成本 -= 结转额 = 当前成本额 × 卖出量 / 当前份额，份额 -= 量
    ============ ==========================================================

    卖出按**当时均价**结转，故卖出不改变剩余持仓的均价——这正是移动加权与
    「总买入平均」的分水岭。旧实现是 ``(base_cost + buy_cost) / (base_qty + buy_qty)``
    （分母不扣卖出份额），算出的是「历史所有买入的平均价」，与当前持仓无关：
    SH688223 实测旧口径 5.6708、移动加权 5.2680，差额全部来自已卖那部分的成本仍留在分子里。

    ``compute_anchored_state`` 的 docstring 一直写着「卖出/取出不改成本额（移动加权，
    与 process_buy_or_deposit 一致）」，实现却与 ``process_buy_or_deposit``（
    ``position_buy_command.py`` 的 ``total_cost / total_qty``）对不上——注释是对的，
    是本函数错了。改这里即让三条写路径收口到同一口径。

    ## 顺序是硬约束

    移动加权**顺序敏感**：卖出时的结转比例取决于「当时」的份额与成本额。``txns``
    必须按有效日升序传入（``order_by_effective_day(..., descending=False)``，现有调用点
    全部如此）。乱序不会报错，只会静默算出另一个价——所以这是调用契约，不是建议。

    返回 (净份额 min_unit, 成本均价 price_unit)。净份额可为 0 或负（由调用方决定删行）。
    """
    qty = int(base_qty or 0)
    cost = int(base_cost_cents or 0)
    for t in txns:
        moved = int(t.quantity or 0)
        if moved <= 0:
            continue
        if t.txn_type in ('buy', 'deposit'):
            cost += Money.multiply_price_quantity(t.price, moved)
            qty += moved
        elif t.txn_type == 'split':
            # 送股/拆分：份额增加、成本不变（仅稀释均价）
            qty += moved
        elif t.txn_type in ('sell', 'withdraw'):
            if qty > 0:
                transferred = int(
                    (Decimal(cost) * Decimal(moved) / Decimal(qty)).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
                )
                cost -= transferred
            qty -= moved
            if qty <= 0:
                # 卖超 / 清仓：成本额不再有意义，必须**立刻**清零。留到循环外就晚了——
                # 下一笔买入会与负成本相抵，把新持仓的均价拉低（实测 40 元被算成 30 元）。
                cost = 0

    if qty <= 0:
        # 兜底：无流水时基线本身就非正（如 reactivate 后只重置了锚点），或结算到 0 份。
        cost = 0

    avg_price = 0
    if qty > 0:
        avg_price = Money.yuan_to_price_units(round(Money.cents_to_yuan(cost) / Money.min_unit_to_shares(qty), 4))
    return qty, avg_price
