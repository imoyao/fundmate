# -*- coding: utf-8 -*-
"""对账的**理论持仓口径**（域 B/C 共用的唯一一份派生实现）。

`reconciliation_service` 原先自带 6 个小函数（`_txn_type` / `_txn_quantity` /
`_txn_net_quantity` / `_txn_confirm_date` / `_theoretical_qty` / `_find_holding`），
域 B 的「理论持仓 vs 实际持仓」和孤儿判定全靠它们。抽出来的原因只有一个：
新增的补录闸门（`reconciliation_integrity`）要判「这笔补录会不会与已有流水重复」，
必须用**同一口径**把 payload 折成份额——若各写一份折算，闸门与本体的差异会被读成
「闸门误报」而不是「代码有两份口径」。

## 两个口径同时存在，不是历史包袱

- **锚点口径**（`theoretical_qty`，持仓有 `snapshot_quantity`+`snapshot_date` 时）：
  快照是独立绝对值，不是流水的推导结果，故理论持仓 = 快照基线 + 快照日之后的流水净额；
- **全量口径**（`net_quantity`，无锚点份额时）：迁移只回填了 `snapshot_date`，
  `snapshot_quantity` 留空（历史份额已丢失，盲猜会改坏另一半账户），这类持仓退回
  「全量流水净额」，与加锚点之前行为一致，不制造新红。

`_theoretical_qty` 的原 docstring 已在此处保留完整版（含为何不能只用全量净额的推导）。
"""

from app.core.constants import AnchorKind
from app.core.venues import EXCHANGE, OTC, venue_of_row
from app.domains.transactions.dates import txn_day

_ADD_TYPES = ('buy', 'deposit', 'split')
_SELL_TYPES = ('sell', 'withdraw')
_SHARE_TYPES = _ADD_TYPES + _SELL_TYPES

# 平台份额舍入口径 → 对账尾差理论上限（最小单位；1 份 = 10000 最小单位，同 Money.SHARE_FACTOR）。
# 场外平台份额四舍五入到 2 位：单笔最多差 0.005 份 ⇒ 50 最小单位，N 笔最多差 50×N。
OTC_TOL_UNITS_PER_FLOW = 50
# 场内份额截位到整数份：误差在买入端一次性结清（单笔上限 0.5 份 ⇒ 5000 最小单位），不随笔数累积。
EXCHANGE_TOL_UNITS = 5000


def txn_type(t) -> str:
    """兼容 Transaction 对象与 dict 两种流水表示。"""
    return t.txn_type if not isinstance(t, dict) else t['txn_type']


def txn_quantity(t) -> int:
    """兼容 Transaction 对象与 dict 两种流水表示。"""
    return t.quantity if not isinstance(t, dict) else t['quantity']


def txn_date(t):
    """**参与快照日前后归位的日期**：confirm_date 优先、trade_date 兜底。

    为什么必须有兜底（002340 真实库实测，2026-12-05 用户报告）：渠道导入的
    清仓卖出可能 confirm_date=NULL、只有 trade_date。锚点口径若把无 confirm_date
    的流水整笔跳过，快照后的卖出就不参与轧差——理论份额停在快照值 4119.36 份、
    账上 0，报出「差 -4119.36 份」的假差异（#3451 同族：**同页多服务的日期语义
    必须同源**）。

    实现直接复用 ``domains.transactions.dates.txn_day``（那里收过五份副本），本函数
    只保留历史名字给本模块的调用方；**不要在本地另写一份兜底**。
    """
    return txn_day(t)


def txn_confirm_date(t):
    """原始确认日（不做兜底）。锚点口径的日期归位请用 `txn_date`。"""
    return t.confirm_date if not isinstance(t, dict) else t.get('confirm_date')


def net_quantity(txns) -> int:
    """从流水计算净份额（最小单位）：Σ买入/存入/送股 − Σ卖出/取出。"""
    buy_qty = sum(txn_quantity(t) for t in txns if txn_type(t) in _ADD_TYPES)
    sell_qty = sum(txn_quantity(t) for t in txns if txn_type(t) in _SELL_TYPES)
    return buy_qty - sell_qty


def has_anchor(position) -> bool:
    """持仓是否带**份额锚点**（快照绝对值 + 快照日俱全）。

    这个判据必须只有一个来源：`theoretical_qty` 用它选口径，域 B 用它区分
    「数量差异」与「缺基准」（#3125）。两处各写一遍条件的话，一旦一边漏判，
    就会出现「理论值走了锚点分支、差异类型却报缺基准」的口径分裂——那比错报
    更难查，因为两个数各自都算得通。

    注意「有 `snapshot_date`、无 `snapshot_quantity`」是迁移的合法常态
    （历史快照份额已丢失，见 `migrate_positions_snapshot_anchor`），不算锚点。
    """
    return position is not None and position.snapshot_quantity is not None and position.snapshot_date is not None


def cleared_anchor_exempts_flow_check(position) -> bool:
    """清仓行是否豁免「流水反证份额」巡检——**唯一判据，勿在调用方再写第二份**（D182）。

    为什么不能直接用 ``has_anchor``：那个函数只回答「有没有快照基线」，不回答
    「这个基线是不是外部事实」。「批量记为已清仓」自造的 ``manual`` 零锚点
    同样满足 ``has_anchor``，于是红灯被自己的处置动作掐灭（真库 64 条里 5 条
    显著超卖全部静默，见 docs/working-notes/cleared-anchor-red-light-2026-12-20.md）。

    判据决策表（改这里之前先更新 D182 与该工作说明，别就地打补丁）：

    | ownership_status | anchor_kind | snapshot_quantity | 豁免 |
    |---|---|---|---|
    | cleared | external | 任意（有锚点） | **是**：外部快照前的流水本就不计入份额 |
    | cleared | manual | 0 | **否**：处置动作自造的基线，清仓无「锚点前历史」 |
    | cleared | NULL | NULL | 否：无锚点，走全量净额 |

    本函数只服务 cleared 分支；`active` 路径的 ``flow_disproves_position``
    是另一决策（有正份额待反证），本判据不动它。
    """
    if not has_anchor(position):
        return False
    return position.anchor_kind == AnchorKind.EXTERNAL.value


def theoretical_qty(txns, position) -> int:
    """锚点口径的理论持仓（**快照基线 + 快照日之后的流水净额**）。

    ## 为什么不能只用「全量流水净额」

    快照是独立绝对值，不是流水的推导结果。加入锚点后
    `positions.quantity = snapshot_quantity + Σ(confirm_date > snapshot_date)`，
    若这里仍拿全量流水去比，只要「快照值 ≠ 快照前流水净额」（有分红、有漏录、
    有手续费尾差都会发生），就会**恒报数量差异**——修复上线即制造一批假红。
    """
    if has_anchor(position):
        total = int(position.snapshot_quantity)
        for t in txns:
            d = txn_date(t)
            if d is None or d <= position.snapshot_date:
                continue
            if txn_type(t) in _ADD_TYPES:
                total += txn_quantity(t)
            elif txn_type(t) in _SELL_TYPES:
                total -= txn_quantity(t)
        return total
    return net_quantity(txns)


def participating_flows(txns, position=None, anchor_date=None) -> list:
    """参与份额轧差的流水：份额级类型、数量非 0；有锚点时只留快照日之后的。

    「快照日之后」的判据与 `theoretical_qty` 同源（`txn_date` 归位、日期缺失跳过）：
    锚点前流水已被 `snapshot_quantity` 包含，若也计入笔数会把尾差上限按全部历史
    流水放大，等于给真差异开后门。

    `anchor_date` 供调用方显式给基准日（快照一致性报告会回退
    `position_import_meta.snapshot_date`，与 `has_anchor` 的判据不同）；不传时按
    `has_anchor(position)` 取 `position.snapshot_date`。
    """
    if anchor_date is None and position is not None and has_anchor(position):
        anchor_date = position.snapshot_date
    out = []
    for t in txns:
        if txn_type(t) not in _SHARE_TYPES or not txn_quantity(t):
            continue
        if anchor_date is not None:
            d = txn_date(t)
            if d is None or d <= anchor_date:
                continue
        out.append(t)
    return out


def share_rounding_tolerance(n_flows: int, venue: str | None, position=None) -> int | None:
    """平台舍入能解释的尾差上限（最小单位）；venue 判不出返回 None（不猜，保持现状报差异）。

    - OTC：`50 × max(n_flows, 1)`（0.005 份 × 笔数，1 笔起算）；
    - EXCHANGE：`5000`（0.5 份，不随笔数累积）；
    - 其余 / 空 venue：`None`，调用方不得据此放过差异。

    `position` 只为调用点签名同源留位（锚点过滤已在 `participating_flows` 完成），
    不参与数值推导。唯一数值来源，禁止在调用方另写常量或第二份公式。
    """
    normalized = (venue or '').strip().upper()
    if normalized == OTC:
        return OTC_TOL_UNITS_PER_FLOW * max(int(n_flows), 1)
    if normalized == EXCHANGE:
        return EXCHANGE_TOL_UNITS
    return None


def diff_within_rounding_tolerance(diff: int, txns, position, anchor_date=None, symbol: str | None = None) -> bool:
    """差额是否落在平台舍入可解释的尾差上限内。

    venue 判不出（`share_rounding_tolerance` 返回 None）恒为 False —— 保持现状报差异，
    绝不因为判不出场所而静默放过。域 B 对账与快照一致性报告共用本判据。
    """
    if position is None:
        return False
    venue = venue_of_row(symbol or getattr(position, 'symbol', None), getattr(position, 'asset_type', None))
    n_flows = len(participating_flows(txns, position, anchor_date))
    tol = share_rounding_tolerance(n_flows, venue, position)
    return tol is not None and abs(int(diff)) <= tol


def diff_needs_report(diff: int, txns, position, anchor_date=None, symbol: str | None = None) -> bool:
    """差额是否需要进入差异报告：`diff != 0` 且超出平台舍入尾差上限。"""
    if diff == 0:
        return False
    return not diff_within_rounding_tolerance(diff, txns, position, anchor_date=anchor_date, symbol=symbol)


def flow_disproves_position(txns, position) -> bool:
    """流水**反证**了账上份额：净额 ≤ 0，持仓却还挂着正份额（#3127）。

    - 净额 = 0 而份额 > 0：买卖腿齐平、份额本应为 0。真库里这类是
      `dangling_ref_rebuild` 只重建了买入腿留下的幽灵持仓（#3127 有审计日志
      逐条证明），份额是**真错**，不是「券商快照与流水两条独立记录」。
    - 净额 < 0（超卖）：卖出多于买入，多半是买入腿缺失，份额来源存疑，
      #3127 明确「不敢批量清仓、只报数交人工」。

    这两种形态都不能用「以当前持仓为准」把份额固化成基准：那等于把真错
    洗成「不用管」，与 #3127 的修复方向正好相反。检测判据与写锚点动作
    必须共用本函数——卡片是某次 run 生成的，用户点按钮时数据可能已被
    别的链路改过（本次真库就发生了：两次对账之间 #3128 重算了 101 条持仓）。

    有锚点时**不适用**：理论值走「快照 + 期后流水」口径，全量净额 ≤ 0 是
    正常现象（快照前的流水本就不该算进来），拿它当反证会误拒合法校准。
    """
    return (
        position is not None
        and position.quantity is not None
        and position.quantity > 0
        and not has_anchor(position)
        and net_quantity(txns) <= 0
    )


#: 份额量级失衡阈值：账上与理论值相差 ≥ 该倍数即判为量级错（而非普通漏记）。
#: 10000 是 `Money.SHARE_FACTOR`（份 ↔ 最小单位）；取 1000 是为了同时覆盖
#: ① 把「份」写进最小单位列（账上小 10000 倍，015916）；
#: ② 把「最小单位」当成份（账上大 10000 倍，118001）；
#: ③ 同数量级但差 3 个数量级的其它脏数据。普通漏记/尾差远小于此阈值。
SHARE_SCALE_MISMATCH_RATIO = 1000


def share_scale_mismatch(txns, position) -> bool:
    """账上份额与流水理论份额**量级失衡**（典型成因：份 ↔ 最小单位写反）。

    与 `flow_disproves_position` 的边界（两者互补、合起来覆盖全部失衡方向）：

    - `flow_disproves_position` 管「理论值 ≤ 0 而账上仍挂着份额」——卖完了没记卖出；
    - 本函数管「理论值 > 0 且账上 > 0，但两者差 ≥ 1000 倍」——份额单位/量级写错。

    两个方向都必须判：

    - 账上远小于理论（015916：账上 1.4891 份、流水 14888.15 份）——
      「份」被当最小单位入库。此时「以此为准」会**把错误值固化成人工锚点**，
      且锚点一旦落下会挡住后续快照覆盖（见 `reconciliation_anchor`），必须拒绝；
    - 账上远大于理论（118001：账上 2436 份、流水 0.27 份）——
      「最小单位」被当成份，或幽灵份额。同样不该固化。

    有锚点时**不适用**：理论值走「快照 + 期后流水」口径，快照与全量流水本就不
    同量级（快照前流水不计入），拿全量净额比会恒报量级错，制造假红。

    返回值只表达「量级是否失衡」，不替用户决定改哪一侧：`write_anchor_from_position`
    据此拒绝写基准，前端 `hasUnanchoredRecomputeChoice` 据此给「按流水重算」入口。
    """
    if position is None or position.quantity is None or position.quantity <= 0:
        return False
    if has_anchor(position):
        return False
    expected = net_quantity(txns)
    if expected <= 0:
        return False  # 交给 flow_disproves_position，本函数只管两侧均为正的形态
    high, low = max(position.quantity, expected), min(position.quantity, expected)
    return high >= low * SHARE_SCALE_MISMATCH_RATIO


def is_missing_baseline(txns, position) -> bool:
    """「缺基准」判据（域 B 分类 + 写锚点动作共用的唯一来源，#3125 / #3127）。

    三个条件缺一不可：

    - `active`：清仓行（份额 0）写不了锚点，「以此为准」是死路；
    - 无锚点：有锚点时理论值本就该与持仓互校，差异是真的；
    - 流水**没有反证**份额：净额 > 0 但覆盖不全才叫缺基准；净额 ≤ 0 而
      仍有份额属于 #3127 的幽灵持仓 / 超卖，保持 `quantity` 交人工核对。
    """
    return (
        position is not None
        and position.ownership_status == 'active'
        and not has_anchor(position)
        and not flow_disproves_position(txns, position)
    )


def find_holding(txns) -> bool:
    """从流水推断理论持仓是否存在：净份额 > 0 即存在（对齐孤儿检测）。"""
    return net_quantity(txns) > 0


def group_by_business_key(rows) -> dict[tuple, list]:
    """把 `(ledger_id, symbol, txn_type, quantity, confirm_date)` 结果集折成
    `{(ledger_id, symbol): [流水 dict]}`（域 B/C 的检测单位）。

    缺账本或缺标的的流水直接跳过：域 B 的业务键就是这两列，`None` 键会把不同账本
    的无关流水并成一个桶（并在差异表里落一条 NULL 差异）。`confirm_date` 带上是因为
    锚点口径要过滤「快照日之前」的流水。
    """
    grouped: dict[tuple, list] = {}
    for ledger_id, symbol, txn_type, quantity, confirm_date in rows:
        if ledger_id is None or not symbol:
            continue
        grouped.setdefault((ledger_id, symbol), []).append(
            {'txn_type': txn_type, 'quantity': quantity or 0, 'confirm_date': confirm_date}
        )
    return grouped
