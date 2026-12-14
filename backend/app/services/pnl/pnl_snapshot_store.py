# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/10/7
# File : pnl_snapshot_store.py
"""收益日历物化快照的**存 / 取 / 删**（#1926）。

本模块只搬数据，一个数字都不算
------------------------------
算口径的唯一出口仍是 ``pnl_calendar.build_daily_pnl_series``。物化读与现算读
**逐位相等**由 ``tests/services/test_pnl_snapshot_store.py`` 的等价性用例钉住：
一旦分叉，就退化回 #1812 那种「静默错数字」——那正是 `asset_snapshots` 被否的原因。

为什么要物化（#1925 的边界）
----------------------------
#1925 只做**读路径**优化（按 fund_code 过滤 + 聚合下推 + 日/月/年三视图），
`build_pnl_series` 仍是每次请求 as-of 现算：整月亚秒，但 1 年 ≈1.3s、5 年 ≈3.6s
（151 持仓实测），成本随天数线性增长。物化后读路径退化成一条索引扫描。

三道失效（与 `asset_snapshots` 的根本区别）
------------------------------------------
`asset_snapshots` 的 `snapshot_date` 只是**标签**：取数链无日期过滤、全仓无
失效/重算钩子，回填等于把今天的值贴到历史日期（#1812 docstring 详述）。本表：

1. **口径版本** ``CALIBER_VERSION`` —— 读时发现区间内有旧版本行即整表清一次，
   之后再无旧版本行（自愈，无需迁移脚本）。
2. **用户编辑** —— ``_before_flush`` 事件（见下）。
3. **价格数据** —— ``purge_all`` 由 sync 编排器在 ``full_sync`` 回填后调用。
   日常增量同步**不需要钩子**：见 `pnl_calendar.PRICE_FRESH_DAYS`。

为什么用 ``before_flush`` 事件而不是逐个写入口打补丁
----------------------------------------------------
本仓写流水/持仓的入口有十余处（`trading.TransactionService.create` /
`ledger_write_service.update_ledger_transaction` / 各导入提交 / 级联删除…），
漏掉任何一处就是静默错数字——`asset_snapshots` 正是这么烂掉的。事件挂在
``Session`` 上，**写入路径无论怎么绕都会经过**，与 `positions/models.py:173`
先例同源（那段 docstring 讲的就是同一个理由）。

只有 ``Query.update() / .delete()`` 这类 bulk 语句**不进 session 状态**
（mapper 事件同样抓不到），必须显式补调。当前落点：

- ``ledger_migration_service.migrate_orphan_data``（bulk update Position.ledger_id）
- ``ledger_migration_service.delete_orphan_data``（bulk delete Transaction/Position）

而 ``delete_position`` / ``delete_ledger_position`` 之后都跟了 ``db.delete(position)``
（ORM 删除 → 事件抓得到），``delete_ledger`` 则靠「Ledger 被删 ⇒ 整族失效」覆盖。
"""

from datetime import date as _date
from typing import Dict, Iterable, List, Optional, Tuple

from loguru import logger
from sqlalchemy import delete as _sa_delete
from sqlalchemy import event
from sqlalchemy import inspect as _sa_inspect
from sqlalchemy import text as _sa_text
from sqlalchemy.dialects.postgresql import insert as _pg_insert
from sqlalchemy.dialects.sqlite import insert as _sqlite_insert
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import get_history

from app.domains.ledgers.models import Ledger
from app.domains.positions.models import Position
from app.domains.summary.models import PnlDailySnapshot
from app.domains.transactions.models import Transaction

# ── 口径版本号 ────────────────────────────────────────────────────────────────
# `pnl_calendar.py` 的**任何**输出改动（状态判定、差分口径、四态、精度）都必须
# 把它 +1：旧版本行一旦与新口径混在同一条序列里，就再也说不清哪个数字是对的。
# 读路径按版本过滤，不符即整表清，新值随下次读取回填——不需要迁移脚本。
#
# 版本记录：
#   v1（#1926 起）：按日落库、缺哪天补哪天的初始口径。
#   v2（#2277，2026-10-17）：收益日历「周六、周日固定休市」——① 非开盘日的
#     状态恒为 `closed`（判定前移到状态链最顶，未来周末日不再误报 no_price、
#     货基周末估值日不再误报 partial）；② 差分基准在非开盘日**冻结**，其间
#     估值变动并入下一开盘日（旧口径的周末 / 节假日水平值照常推进，那两天的
#     变动被基准吃掉、不进任何一天）。开盘日的日盈亏在普通组合下与 v1 逐位
#     相等（周末水平值持平），有周末估值行 / 当日预估落在非交易日时才变。
#   v4（#2733 A，2026-10-28）：场外走「≤ 当日的最后已知净值」，**去掉 7 天回看上限**
#      （与场内 #2277 同套语义）。旧口径下长假（春节 / 国庆 ≥8 天）之后的场外持仓
#      取不到前值 ⇒ 市值计 0 ⇒ 净值曲线掉到地板再弹回（实测 2025-10-08）。
#      `daily_pnl` 不受影响（基准非开盘日冻结），被污染的只有 `net_worth`。
#   v5（#2733 C，2026-10-29）：`net_worth` 的「缺输入」不再写成 0——当天**有持仓
#     但一笔都取不到价**记 NULL（`no_price` / `no_data` 那类日子），只有「当天没有
#     持仓」才记 0。旧行把两者压成同一个 0，净值曲线因此出现「掉到地板再弹回」的
#     假跳变，而且没法从数据上判断是真清零还是缺数据。`daily_pnl` 不受影响。
#      与 v4 同属 #2733，但**必须再提一档**：v4 已经按「0」写过一批快照，若沿用
#      同一版本号，读路径不会作废旧行，那些日期上的假归零就永远修不掉。
#   v6（2026-11-04，「建仓日按买入成本起算」）：建仓日的 `daily_pnl` 从「剔除 /
#      强制 0」改为「市值 − 买入成本」（成本缺失仍剔除，见
#      `pnl_calendar._has_usable_cost`）。历史建仓日的物化行是旧口径的 0，
#      不换版就会被读路径当成新口径直接返回——用户看到「今天买的涨了，当日仍是 0」。
#      `net_worth` 不受影响，但 `daily_pnl` 变了，必须整表作废重算。
#   v7（2026-11-04，「快照锚点份额计入日历」）：`_as_of_shares` 以前只累计流水，
#      通过「导入当前持仓」建立的仓位（`snapshot_quantity` + `snapshot_date`，无买入
#      流水）份额恒为 0 ⇒ 日历/首页整笔漏计市值（真实库：账户页基金 30 万+、首页
#      十几万）。修复后这些持仓从锚点日起按快照份额计入，历史每日市值与收益全变，
#      旧物化行必须整表作废。
#  8  收益日历历史复盘（2026-11-09）：历史区间纳入「区间内曾持有」的已清仓
#      持仓。旧口径物化行在 2020–2024 记的是 no_position / 空值，若不整表
#      作废，历史区间命中旧缓存会让改动完全看不到效果。
#  9  清仓残值计入水平值（2026-11-10）：份额归零后「已实现 − 买入费」不再随
#      `市值 − 成本` 一起退出水平值。旧口径把清仓当日水平值的整段落差记成当日
#      亏损 ⇒ 每笔清仓都是一次「反向记一次累计已实现」，全部清仓后各年合计精确
#      抵消为 0（真库账本 26：累计盈亏 +20,846.55，日历合计 ¥0.00）。历史每一天
#      的 `daily_pnl` 几乎全变，必须整表作废。
CALIBER_VERSION = 9

# 日历关心的模型全集。`Asset` 不在其内：`pnl_calendar` 的 `net_worth` 只累加
# 持仓市值（见其值循环），静态资产增减**不影响**日历的任何一个数字。
_WATCHED = (Position, Transaction, Ledger)

# 影响日历口径的持仓字段。`current_price` / `market_value` / `name` 刻意不在内——
# `position_price` 每天 22:15 都在回写现价，纳入即等于「每天全族作废」，
# 物化就白做了（日历读的是历史价格序列，不是 `positions.current_price`）。
_POSITION_CALIBER_ATTRS = frozenset(
    {
        'symbol',  # 场所判定 + 价格序列键
        'asset_type',  # 同上
        'ownership_status',  # `_positions` 只取 active
        'ledger_id',  # 账户级作用域的归属
        'avg_price',  # 成本基数
        'currency',  # 汇率换算
        'family_id',  # 隔离键
    }
)


# ────────────────────────────── 存 / 取 ──────────────────────────────


def _scope(query, family_id: int, ledger_id: Optional[int]):
    """按作用域收窄：`ledger_id is None` = 家庭级（行上该列为 NULL）。"""
    query = query.filter(PnlDailySnapshot.family_id == family_id)
    if ledger_id is None:
        return query.filter(PnlDailySnapshot.ledger_id.is_(None))
    return query.filter(PnlDailySnapshot.ledger_id == ledger_id)


def load_days(
    db: Session,
    family_id: int,
    ledger_id: Optional[int],
    start: _date,
    end: _date,
) -> Dict[_date, PnlDailySnapshot]:
    """取 `[start, end]` 的物化行；只回**当前口径版本**的行。

    发现区间内有旧版本行 ⇒ 先 `purge_all` 再回 `{}`（口径换版自愈）。
    这一步刻意**不做**「按版本过滤就完事」：不清理的话，从未被重新读到的日期
    会永远留着旧版本行占盘，且下次换版又要重新判一次。

    **只读会话（`materialize_enabled` 为 False）不清表**：清表同样是写、同样抢锁，
    换来的「自愈」也得靠后续提交才成立。这类会话直接当作没有缓存，等下一次
    可提交流程（HTTP / job）读到旧版本行时照常整表作废并回填。
    """
    rows = (
        _scope(db.query(PnlDailySnapshot), family_id, ledger_id)
        .filter(
            PnlDailySnapshot.date >= start,
            PnlDailySnapshot.date <= end,
        )
        .all()
    )
    stale = [r for r in rows if r.caliber_version != CALIBER_VERSION]
    if stale and not materialize_enabled(db):  # 前向引用：开关段在本函数下方
        return {}
    if stale:
        purged = purge_all(db)
        logger.info(
            '收益日历快照口径换版（现存 {} 行为旧版 {}），已作废全表 {} 行，将在下次读取时按新口径回填',
            len(stale),
            sorted({r.caliber_version for r in stale}),
            purged,
        )
        return {}
    return {r.date: r for r in rows}


# ── 物化开关（只读调用方专用）──────────────────────────────────────────────
#: 会话级开关键：置 True 后 `build_daily_pnl_series` 只现算、不 upsert 快照行。
#: 用 `Session.info` 而不是函数参数：物化的持久化本来就归**会话**（谁提交谁负责），
#: 而开关要覆盖 `build_scope_excess` / `twr` / `insight` 等所有间接调用点——逐个
#: 透传参数漏一处就是静默常错（本仓 #1926 的教训），挂会话上是构造性覆盖。
_MATERIALIZE_OFF = 'pnl_materialize_off'


def disable_materialize(db: Session) -> None:
    """在该会话上关掉逐日快照物化（只读调用方用，见 `materialize_enabled`）。"""
    db.info[_MATERIALIZE_OFF] = True


def materialize_enabled(db: Session) -> bool:
    """本会话是否该把现算出的缺口行 upsert 回 `pnl_daily_snapshots`。

    WHY 需要这个开关（2026-12-09 真机）
    ----------------------------------
    物化的**持久化归调用方**：`save_days` 只 flush，落库靠请求 teardown 的 commit。
    Agent 工具面（`ai_recognizer.tools`）用的是 `database.get_session()`，退出即
    `close()`，未提交的写被回滚。于是工具路径上的物化**从来没真正生效过**，却付了
    两笔账：① flush 先触发 `BEGIN IMMEDIATE`，工具执行期间抢着写锁；② 算出的行随
    会话丢弃，下次仍全量现算（基准对比每次都重跑就是这个原因）。

    只读调用方显式关掉它，既不抢锁、也不再假装有缓存。**默认开启** —— HTTP 路径
    （teardown 提交）行为逐位不变；数值口径也不受开关影响，只影响「下次是否复用」。
    """
    return not db.info.get(_MATERIALIZE_OFF, False)


def save_days(
    db: Session,
    family_id: int,
    ledger_id: Optional[int],
    entries: Iterable[dict],
    max_date: Optional[_date] = None,
) -> int:
    """按 `(family_id, ledger_id, date)` upsert 逐日行，返回落库条数。

    `entries` 每项须含 `date / daily_pnl_cents / net_worth_cents / rate_bp /
    state`（缺 `daily_pnl_cents` 时按 NULL 落，语义是「算不出来」）。

    `max_date`：**永不落库晚于该日**的行——物化新鲜窗（`pnl_calendar.PRICE_FRESH_DAYS`）。
    传了它，日常价格同步就完全不需要失效钩子：新鲜窗内的日期读时恒现算，
    永远不会有一行「带着过期价格的快照」被读出去。

    为什么是**一条原子 upsert 语句**，而不是「先 SELECT 再 INSERT」（2026-10-30）
    --------------------------------------------------------------------------
    旧实现先查 `existing` 再 `db.add()`，是典型的 TOCTOU：两个并发请求（页面一加载
    就有收益日历 / 资金流动 / 基准超额 / TWR / insight 多路同时打 `build_daily_pnl_series`）
    都会算出同一段缺口，而**事务边界在请求 teardown**（`core/database.py` #1632），
    先跑完的那个请求此时**尚未提交**——后来者的 SELECT 根本看不见它，于是也 INSERT，
    到写锁释放、提交生效时撞唯一索引 `uq_pnl_daily_snapshots_scope`（`IntegrityError`）。

    实测（2026-10-29，D69 把 `CALIBER_VERSION` 提到 5 之后）：一次页面加载里
    另一个请求在 13:51:35.717 写下 `(family=1, ledger=12, 2026-07-31)`，同一请求
    还在按作用域顺序写 16 / 20 / 21；第二个请求 13:51:38.077 重算同一天后 INSERT
    ⇒ `UNIQUE constraint failed`，且该请求整笔事务被 teardown 回滚。

    **retry 在这里不成立**：`save_days` 只 flush，事务归调用方，回滚重试会把同一请求
    里别的写一起丢掉；而对端那行在重试瞬间仍可能未可见（SQLite 的读快照在事务开始时
    就定下）。故改用数据库原生冲突解决——一次语句既判重又写入，不存在「查与写之间
    被人插队」的窗口。语义仍是后写覆盖（与 `asset_snapshots` 的 upsert 一致）。
    """
    # `entries` 的 `date` 是 ISO 字符串（`_compute_days` 的输出形态）；统一成 `date`
    # 再比较——字符串与 `date` 直接比会 TypeError，而一旦有人顺手改成字符串比较，
    # 字典序与日期序的差异会让**极少数日期**静默落错位，比报错更难查。
    normalized: List[Tuple[_date, dict]] = []
    for e in entries:
        d = e['date']
        normalized.append((_date.fromisoformat(d) if isinstance(d, str) else d, e))

    rows = [(d, e) for d, e in normalized if max_date is None or d <= max_date]
    if not rows:
        return 0

    payload = [
        {
            'family_id': family_id,
            'ledger_id': ledger_id,
            'date': d,
            'daily_pnl_cents': e.get('daily_pnl_cents'),
            'net_worth_cents': e['net_worth_cents'],
            'rate_bp': e.get('rate_bp'),
            'state': e['state'],
            'caliber_version': CALIBER_VERSION,
        }
        for d, e in rows
    ]
    _upsert_days(db, payload)
    return len(payload)


# 冲突目标与模型上的唯一索引 `uq_pnl_daily_snapshots_scope` 逐字对应：
# `(family_id, COALESCE(ledger_id, -1), date)`。`ledger_id` 为 NULL 时索引里是哨兵
# -1，故必须用**同一个表达式**做冲突目标，写 `'ledger_id'` 推不出该索引。
# 两方言共用：SQLite 3.24+ 的 `ON CONFLICT` 同样接受表达式目标（本机实测进程内
# 建表 + upsert 可命中表达式唯一索引）。
_CONFLICT_TARGET = ('family_id', _sa_text('COALESCE(ledger_id, -1)'), 'date')

# 冲突时**不改写**的列：主键、唯一键三列、创建时间——upsert 是「更新这一天」，
# 不是「删掉重建」，故 id 与 created_at 必须原样保留（两方言行为一致）。
_UPSERT_KEEP = frozenset({'id', 'family_id', 'ledger_id', 'date', 'created_at'})


def _upsert_days(db: Session, payload: List[dict]) -> None:
    """一批逐日行的原生 upsert（不 commit：事务边界仍归调用方）。

    **方言必须按「这张表」的 bind 解析，不能用无参 `db.get_bind()`**：
    `_RoutingSession.get_bind(None)` 判不出域会回落**应用域**引擎（见
    `core/database.py::_domain_for_statement`），而 `pnl_daily_snapshots` 属
    user 域。生产双库下应用域是 Turso（dialect 仍报 `sqlite`）、user 域是
    Supabase PG ⇒ 无参会把 SQLite 分支的语句发给 PG。本机单库两个域同一条
    SQLite 连接，**看不出这个错**（与 #1662「只在本机绿」同款陷阱）。
    """
    table = PnlDailySnapshot.__table__
    dialect = getattr(db.get_bind(PnlDailySnapshot), 'dialect', None)
    insert_fn = _pg_insert if getattr(dialect, 'name', 'sqlite') == 'postgresql' else _sqlite_insert

    stmt = insert_fn(table).values(payload)
    stmt = stmt.on_conflict_do_update(
        index_elements=list(_CONFLICT_TARGET),
        set_={c.name: getattr(stmt.excluded, c.name) for c in table.columns if c.name not in _UPSERT_KEEP},
    )
    db.execute(stmt)


# ────────────────────────────── 删 ──────────────────────────────


def purge_family(db: Session, family_id: int) -> int:
    """作废某家庭的**全部**快照（持仓结构变化 / 账户级联删除用）。"""
    result = db.execute(_sa_delete(PnlDailySnapshot).where(PnlDailySnapshot.family_id == family_id))
    return result.rowcount or 0


def purge_from(db: Session, family_id: int, from_date: _date) -> int:
    """作废某家庭 `[from_date, ∞)` 的快照——流水编辑的精确失效。

    为什么精确到日期而不是整族：编辑今天的交易后读「近 30 天」，精确失效只
    重算 1 天，整族失效要重算 30 天；编辑越靠近区间末端，收益越大。
    """
    result = db.execute(
        _sa_delete(PnlDailySnapshot).where(
            PnlDailySnapshot.family_id == family_id,
            PnlDailySnapshot.date >= from_date,
        )
    )
    return result.rowcount or 0


def purge_all(db: Session) -> int:
    """作废**全表**快照（口径换版 / 价格历史回填用）。

    价格数据不属于任何家庭，`full_sync` 回填改的是历史区间里的行，
    每个家庭的每个作用域都会受影响 ⇒ 没有比全表更精确且更简单的单位。
    """
    result = db.execute(_sa_delete(PnlDailySnapshot))
    return result.rowcount or 0


# ────────────────────────── 失效钩子（before_flush） ──────────────────────────


def _old_attr(obj, name: str):
    """某属性**改动前**的值。dirty 集合里的对象属性已被覆写，只能问 history。

    用 `orm.attributes.get_history` 而非 `Session.get_history`——后者在
    SQLAlchemy 2.0 已不存在，2.0 的取历史入口只在 attributes 模块。
    """
    history = get_history(obj, name)
    if history.deleted:
        return history.deleted[0]
    if history.unchanged:
        return history.unchanged[0]
    return getattr(obj, name)


def _old_effective_date(txn: Transaction) -> Optional[_date]:
    """编辑前的流水生效日（`confirm_date` 优先，缺失回退 `trade_date`）。

    与 `pnl_calendar._effective_date` 同一套规则——口径不许有第二份。
    """
    confirm = _old_attr(txn, 'confirm_date')
    if confirm:
        return confirm
    trade = _old_attr(txn, 'trade_date')
    if trade:
        return trade.date() if hasattr(trade, 'date') else trade
    return None


def _txn_invalid_from(txn: Transaction, kind: str) -> Optional[_date]:
    """该流水变更影响的**起始日期**；回 `None` 表示定不了位（调用方须整族失效）。

    - 新增 / 删除：影响自其生效日起；
    - 编辑：新旧生效日都可能被影响过（改日期 = 老日期要撤、新日期要补）
      ⇒ 取两者较小者，保证 `[D, ∞)` 覆盖并集。
    """
    # 惰性导入：`pnl_calendar` 模块级 import 了本模块，此处再顶层导入即成环。
    from app.services.pnl.pnl_calendar import _effective_date

    dates: List[Optional[_date]] = [_effective_date(txn)]
    if kind == 'dirty':
        dates.append(_old_effective_date(txn))
    known = [d for d in dates if d is not None]
    if not known:
        # 生效日缺失 ⇒ `_as_of_shares` 本就取不到它，但不敢替它下结论，
        # 宁可整族作废（代价是一次现算，不是错数字）。
        return None
    return min(known)


def _position_caliber_changed(pos: Position) -> bool:
    """该持仓是否改到了**影响日历口径**的字段。"""
    return any(get_history(pos, attr).has_changes() for attr in _POSITION_CALIBER_ATTRS)


def _touched(session: Session):
    """本次 flush 中真正被改动、且日历关心的对象。"""
    for obj in session.new:
        if isinstance(obj, _WATCHED):
            yield 'new', obj
    for obj in session.deleted:
        if isinstance(obj, _WATCHED):
            yield 'deleted', obj
    # `session.dirty` 会把「加载过但没改」的对象也放进来（SQLAlchemy 明文行为），
    # 必须 `is_modified` 过滤，否则每次 flush 只要碰过持仓就整族作废。
    for obj in session.dirty:
        if isinstance(obj, (Position, Transaction)) and session.is_modified(obj, include_collections=False):
            yield 'dirty', obj


def _snapshot_table_missing(session: Session) -> bool:
    """该会话绑定的库里**没有**物化快照表 ⇒ 本就没有快照可作废，作废是 no-op。

    事件装在 `Session` 基类上，进程里**每一个** session 都会路过它——包括脚本
    自建的 `sessionmaker(bind=engine)` 与夹具里「只 `__table__.create` 两张表」
    的临时库（见 `tests/scripts/test_fix_orphan_money_fund_reattach.py`）。
    那些库与物化无关，硬删会以 `no such table` 把**别人**的 flush 打断，
    而失败的执行会让整笔事务作废——比不删糟糕得多。

    查「表在不在」只有查一次才知道，故**先查后删**：拿会话自己那条连接查，
    不另开连接，免得与正在进行的写事务争锁。
    """
    return not _sa_inspect(session.connection()).has_table(PnlDailySnapshot.__tablename__)


def _before_flush(session: Session, flush_context, instances) -> None:
    """把「本次 flush 改了什么」翻译成「哪些快照行该作废」。

    **在 flush 内执行删除**：与本次改动同处一个事务，任一失败一起回滚，
    不会出现「改动回滚了、快照却被清了」或反之的中间态。
    """
    if not (session.new or session.dirty or session.deleted):
        return

    purge_all_families = set()
    from_dates: Dict[int, _date] = {}

    for kind, obj in _touched(session):
        if isinstance(obj, Position):
            if kind == 'dirty' and not _position_caliber_changed(obj):
                continue
            # #1916：状态判定恒用**家庭级全量决策集**——任何一笔持仓的增减都会
            # 改变各作用域的丢天集合，账户级快照同样会变，故整族失效。
            purge_all_families.add(obj.family_id)
        elif isinstance(obj, Transaction):
            d = _txn_invalid_from(obj, kind)
            if d is None:
                purge_all_families.add(obj.family_id)
            else:
                cur = from_dates.get(obj.family_id)
                if cur is None or d < cur:
                    from_dates[obj.family_id] = d
        elif kind == 'deleted' and isinstance(obj, Ledger):
            # 删账户走 `Query.delete()` 级联（进不了 session 状态），靠这条兜底。
            purge_all_families.add(obj.family_id)

    if not purge_all_families and not from_dates:
        return
    if _snapshot_table_missing(session):
        return  # 绑定的库里没有物化表 ⇒ 没有快照可作废（见该函数 docstring）

    for fid in purge_all_families:
        from_dates.pop(fid, None)  # 整族优先，免得同一族删两遍

    for fid in sorted(purge_all_families):
        n = purge_family(session, fid)
        if n:
            logger.info('收益日历快照失效：家庭 {} 持仓/账户结构变更，作废 {} 行', fid, n)
    for fid in sorted(from_dates):
        n = purge_from(session, fid, from_dates[fid])
        if n:
            logger.info(
                '收益日历快照失效：家庭 {} 自 {} 起作废 {} 行（流水变更）',
                fid,
                from_dates[fid],
                n,
            )


_installed = False


def install_invalidation() -> None:
    """注册 `before_flush` 失效事件。幂等，挂 `app/__init__.py` 全入口生效。"""
    global _installed
    if _installed:
        return
    event.listen(Session, 'before_flush', _before_flush)
    _installed = True
