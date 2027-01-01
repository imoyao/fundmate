# -*- coding: utf-8 -*-
"""经理深度分析派生缓存的热集保留 + LRU 上限（#4039）。

## 为什么必须给这张表设上限（不是「以防万一」，是已经量出来的）

`ManagerAnalysisCache` 的唯一键是 `(mgr_code, fingerprint)`，而指纹里含**窗口起点**和
**各数据源最新日期**——两者都随「今天」变。于是同一个经理**每天**都会算出一份新指纹、
写一行新缓存。真库实测（2026-12-24，19 小时内）：10 位经理 → 13 行，其中黄飙一个人 4 行。

按当前热集规模外推：持仓 ∪ 自选覆盖 387 只基金 → 377 位在任经理 + 14 位自选经理，
若这些经理每个交易日各被打开一次，就是 **380 行/天 ≈ 14 万行/年**；单行 payload 实测
9.2 KB ⇒ **≈1.4 GB/年**，是 `daily_worth`（90 MB）的 15 倍，且**每天都在涨、不会自己回落**。
`cold_set_guard` 管的是净值热集，看不见这张表——这正是卡面说的「另一条无声膨胀路径」。

## 为什么不能只按 TTL 一刀切（也量过）

冷经理重算不是免费的：真库实测无档位经理 0.18~0.48s，**有档位经理 22.9s**——因为
`manager_scale.pool_assets_for_tier` 要对「近 400 天有规模数据的全部基金」逐只判档才能建池。
把仍被关注的经理清掉，用户下次回看就是一次几十秒的等待。所以保留集必须**按人**判，
不能按时间判。

## 保留口径（用户 2026-12-23 定调）

    保留 = 自选里的经理 ∪ 持仓/自选基金对应的在任经理 ∪ 最近打开过的 LRU(200 位)

- 前两者**永不淘汰**（它们是用户自己的持仓结构，重算最贵、回看最频繁）；
- 其余按「该经理最新一次计算时间」排 LRU；容量见 `LRU_MANAGER_CAP` 的取值理由；
- 同一经理最多留 `HOT_ROWS_PER_MANAGER` 份指纹：指纹随日更必然变化，旧指纹**永远不会再命中**
  （除非数据源回退一天，那时重算一次即可），留多份只是白占体积。留 3 份是为了覆盖
  「无家庭认定 + 两个家庭各自认定」这类同一天的多份结果。

## 三处入口，各自职责不混

| 入口 | 时机 | 写不写业务表 |
|---|---|---|
| `after_write`（挂在 `build_manager_deep_analysis` 落库之后） | 每次产生新缓存行 | **写**（删多余行）——膨胀就发生在写入路径上，在源头堵最省事 |
| `scripts/prune_manager_analysis_cache.py` | 人工 `--apply` | 写 |
| `run_check_and_record`（`local_checks` 周频） | 周一 04:40 | **不写**（只落 `sync_logs` 审计）——本地巡检通道的契约是「只读业务表」 |

巡检只测量 + `flagged`，不替人删：一来守住通道契约，二来「删」这个动作出问题时，
只读巡检还能指出「谁超了」，而自删的巡检会把证据一起删掉。

## 热集读的是 user 域（同 `hot_codes` 的教训）

自选与持仓都在 user 域。用 `_RoutingSession` 裸 `text()` 查会按「语句里登记的模型」回落
到 market 域——开发态单库看不出问题，生产双库上直接「表不存在」。#3091 已经在这上面
连红过 6 天，故这里显式开 user 域会话读键，再在 market 会话上拼装（跨域只能两步走）。
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from loguru import logger
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.services.manager.manager_code import bare_manager_code

# ── 容量与阈值（取值理由见模块 docstring 与各处注释）──

#: LRU 保留的**非热集经理**数。真库实测：热集 377+14≈380 位已覆盖「用户自己的持仓结构」，
#: LRU 只服务「临时去看别人」的场景。200 × 单行 9.2KB ≈ 1.8 MB，成本可忽略；而卡面原始的
#: 50 在「从基金页一路点进经理页」的浏览方式下偏紧（一次对比十几位经理就会开始互相挤掉，
#: 冷经理重算 0.2~23s 不是零成本）。上限仍是有限值——它拦的正是「脚本遍历 4441 位经理」。
LRU_MANAGER_CAP = 200
#: 保留集里同一经理最多留几份指纹：1 份无家庭认定 + 2 份家庭认定，够覆盖「夫妻/家人各看过」。
HOT_ROWS_PER_MANAGER = 3
#: 非保留集每经理只留最新 1 份：更早的指纹随窗口前移已不可能命中。
COLD_ROWS_PER_MANAGER = 1
#: 写入路径的**触发线**：超过就顺手做一次完整 prune。稳态估算 380×3 + 200 ≈ 1340 行，
#: 留 ~50% 余量给「冷经理慢慢累到 3 份」的过程，避免每次写入都做全表判定。
PRUNE_TRIGGER_ROWS = 2000
#: 巡检告警线：稳态 1340 行，超过 2400 说明 prune 没在按预期工作（或热集本身暴涨）。
FLAG_ROWS = 2400
#: 巡检写进 `sync_logs.job_name` 的名字
JOB_NAME = 'manager_analysis_cache_guard'
STATUS_OK = 'ok'
STATUS_FLAGGED = 'flagged'
#: 单次删除的分批大小（SQLite 有 SQL 变量上限，且分批便于出错时看清停在哪一批）
DELETE_CHUNK = 200
#: 写入路径两次完整 prune 之间的最小间隔（秒）：热集本身逼近触发线时，避免每次请求都扫全表
MIN_PRUNE_INTERVAL_SECONDS = 3600

_TRUTHY_OFF = {'0', 'false', 'no', 'off'}
#: 「6 位纯数字」= 场外基金代码；场内 `SH600519` / `00700.HK` 不算（同 `hot_codes` 口径）
_SIX_DIGITS = re.compile(r'^[0-9]{6}$')
#: 热集来源表：**只要自选与持仓**。刻意不含 `transactions`——流水是历史行为，
#: 把「三年前买过一次的基金」的经理永久保留，等于让保留集只增不减。
HOT_SOURCE_TABLES = ('positions', 'watchlist')

_last_prune_at: Optional[float] = None


class HotSetUnavailable(RuntimeError):
    """热集口径不可用（来源表缺失 / 连不上 user 库）。

    调用方必须显式决定收敛方向：写入路径 fail-open（跳过 prune，宁可多留不可误删），
    CLI 直接报错退出（结论不可信就不该动手）。**静默按空热集删除**是这里最贵的失效方式。
    """


def enabled() -> bool:
    """写入路径的自动 prune 开关：默认开，显式 `0/false/no/off` 关停。"""
    return os.getenv('MANAGER_ANALYSIS_PRUNE_ENABLED', '1').strip().lower() not in _TRUTHY_OFF


def reset_state() -> None:
    """清进程内节流状态（测试与「立刻再判一次」场景用）。"""
    global _last_prune_at
    _last_prune_at = None


# ── 热集：user 域取键 ──


def _has_table(db: Session, table: str) -> bool:
    """表是否存在——用反射而非 `sqlite_master`（后者只有 SQLite 有）。"""
    from sqlalchemy import inspect  # noqa: PLC0415 - 仅在函数内用，保持顶层轻量

    return inspect(db.get_bind()).has_table(table)


def read_watchlist_manager_codes(user_db: Session) -> Set[str]:
    """自选里的经理（`watchlist.asset_type = 'manager'`）→ 裸小写 `mgr_code`。

    **判据是 `asset_type`，不是 symbol 前缀**（原实现 `symbol LIKE 'MGR%'` + 手写剥前缀）。
    理由：前缀只是 symbol 的**写法**，不是身份判据——一旦自选里的经理 symbol 迁成裸码，
    按前缀筛会**读空热集** ⇒ 自动 prune 把仍在用的经理深度分析缓存当冷集删掉（最贵的那
    批：有位档位经理重算 22.9s，见模块 docstring 的真库实测）。
    本地真库实测（2027-01-01）：`watchlist` 的经理行 **18/18** `asset_type='manager'`。

    剥前缀 / 转小写走同包 `bare_manager_code`（经理码唯一归一入口，兼容带前缀 / 裸码 /
    大小写混存），本函数不再出现 `MGR_` 字面量。

    取舍（**不**兜底「`asset_type` 为空、symbol 却带前缀」的历史行）：`asset_type` 自
    #1286 起由写入侧统一规范化落库（`core/asset_types`），空值只可能是手造数据；为它补
    一条 `OR symbol LIKE` 等于把前缀判据原样搬回来——那正是本次要消灭的东西。表 / 列缺失
    等结构异常一律抛 `HotSetUnavailable`：调用方据此 fail-open（不删），而不是按空热集误删。
    """
    if not _has_table(user_db, 'watchlist'):
        raise HotSetUnavailable('热集来源表缺失: watchlist')
    try:
        rows = user_db.execute(text("SELECT symbol FROM watchlist WHERE lower(asset_type) = 'manager'")).fetchall()
    except Exception as e:  # noqa: BLE001 - 列缺失等结构异常同样按「拿不到热集」处理
        raise HotSetUnavailable(f'watchlist 经理行不可读: {e}') from e
    codes: Set[str] = set()
    for (symbol,) in rows:
        code = bare_manager_code(symbol)
        if code:
            codes.add(code)
    return codes


def read_hot_fund_codes(user_db: Session) -> Set[str]:
    """自选 ∪ 持仓里的场外基金（6 位码）。

    `positions` 读 `symbol_norm`（`OTC:004369` / `EXCHANGE:SZ159915` 形态），取最后一节
    再按 6 位数字过滤；`watchlist` 读 `symbol`。缺表抛 `HotSetUnavailable`——缺表时
    「热集为空」会让保留集被整体误删。
    """
    missing = [t for t in HOT_SOURCE_TABLES if not _has_table(user_db, t)]
    if missing:
        raise HotSetUnavailable('热集来源表缺失: ' + ', '.join(missing))

    codes: Set[str] = set()
    for (symbol,) in user_db.execute(text('SELECT symbol FROM watchlist')).fetchall():
        value = (symbol or '').strip()
        if _SIX_DIGITS.match(value):
            codes.add(value)
    for (symbol,) in user_db.execute(text('SELECT DISTINCT symbol_norm FROM positions')).fetchall():
        value = (symbol or '').strip().split(':')[-1].strip()
        if _SIX_DIGITS.match(value):
            codes.add(value)
    return codes


def managers_for_funds(db: Session, fund_codes: Iterable[str]) -> Set[str]:
    """基金代码 → **当前在任**经理裸码。

    为什么只要 `current=1`：用户从持仓基金点进详情页，看到的是在任经理；已卸任的经理
    仍可从「任职基金」里二次点进去，那种访问会落进 LRU，不需要永久保留。
    """
    from app.domains.funds.models import Fund, Manager, ManagerTenure  # noqa: PLC0415

    codes = [c for c in fund_codes if c]
    if not codes:
        return set()
    rows = (
        db.query(Manager.mgr_code)
        .join(ManagerTenure, ManagerTenure.mgr_id == Manager.id)
        .join(Fund, Fund.id == ManagerTenure.fund_id)
        .filter(ManagerTenure.current.is_(True), Fund.fund_code.in_(codes))
        .distinct()
        .all()
    )
    return {code for (code,) in rows if code}


def hot_manager_codes(db: Session, user_db: Optional[Session] = None) -> Set[str]:
    """保留集经理码：自选经理 ∪ 持仓/自选基金的在任经理。

    `db` 是 **market** 会话（拼装基金→经理）；`user_db` 不传则自建（CLI / 巡检 / 写入路径）。
    """
    from app.core.db_factory import user_session_factory  # noqa: PLC0415

    own = user_db is None
    session = user_session_factory()() if own else user_db
    try:
        watch = read_watchlist_manager_codes(session)
        funds = read_hot_fund_codes(session)
    finally:
        if own:
            session.close()
    return {c.lower() for c in watch} | managers_for_funds(db, funds)


# ── 判定（纯函数，单测主要打这里）──


@dataclass(frozen=True)
class CacheRow:
    """参与判定的最小行投影（不加载 payload：9 KB/行，纯排序用不上）。"""

    id: int
    mgr_code: str
    computed_at: Optional[datetime]


@dataclass
class PrunePlan:
    """一次 prune 的判定结果：留哪些、删哪些、为什么。"""

    keep_ids: List[int] = field(default_factory=list)
    drop_ids: List[int] = field(default_factory=list)
    stats: Dict[str, Any] = field(default_factory=dict)


def _sort_key(row: CacheRow) -> Tuple[datetime, int]:
    """「最近一次计算」排序键；`computed_at` 缺失视为最旧。id 只用于稳定次序。"""
    return (row.computed_at or datetime.min, row.id)


def plan_prune(
    rows: Sequence[CacheRow],
    hot_managers: Iterable[str],
    *,
    lru_cap: int = LRU_MANAGER_CAP,
    hot_per_manager: int = HOT_ROWS_PER_MANAGER,
    cold_per_manager: int = COLD_ROWS_PER_MANAGER,
) -> PrunePlan:
    """算出保留 / 删除集合。**纯函数**：不碰库、不读 env，便于把口径钉进单测。

    两组上限，缺一不可：
    - **每位经理的上限**（`hot_per_manager` / `cold_per_manager`）挡住「日更一个窗口 = 一行」
      的按日增长——只做 LRU 不做这个，50 位经理就能把容量占满；
    - **冷经理个数上限**（`lru_cap`）挡住「遍历全库经理」的横向膨胀。
    """
    hot = {str(c).lower() for c in hot_managers}
    by_mgr: Dict[str, List[CacheRow]] = {}
    for row in rows:
        by_mgr.setdefault(row.mgr_code, []).append(row)
    for items in by_mgr.values():
        items.sort(key=_sort_key, reverse=True)

    hot_kept = 0
    cold_kept = 0
    keep: List[int] = []
    dropped_hot_rows = 0

    hot_codes = [code for code in by_mgr if code.lower() in hot]
    for code in hot_codes:
        items = by_mgr[code]
        keep.extend(r.id for r in items[: max(0, hot_per_manager)])
        dropped_hot_rows += max(0, len(items) - max(0, hot_per_manager))
        hot_kept += 1

    cold_codes = sorted(
        (code for code in by_mgr if code.lower() not in hot),
        key=lambda code: _sort_key(by_mgr[code][0]),
        reverse=True,
    )
    survivors = cold_codes[: max(0, lru_cap)]
    for code in survivors:
        items = by_mgr[code]
        keep.extend(r.id for r in items[: max(0, cold_per_manager)])
        cold_kept += 1

    keep_set = set(keep)
    drop = [r.id for r in rows if r.id not in keep_set]
    stats = {
        'rows': len(rows),
        'managers': len(by_mgr),
        # 这里只数「缓存里实际有行的保留集经理」。保留集**总规模**由 `prune` / `measure`
        # 补 `hot_set_size`——两者混成一个数会让「380 位热经理」看起来只有 9 位。
        'cached_hot_managers': hot_kept,
        'kept_cold_managers': cold_kept,
        'dropped_rows': len(drop),
        # 两个来源分开报：一个说明「同一经理留太多份」，一个说明「冷经理太多」，
        # 补救动作不同（调 hot_per_manager / 调 lru_cap），混成一个数就没法定位。
        'dropped_by_manager_cap': dropped_hot_rows,
        'dropped_by_lru': len(drop) - dropped_hot_rows,
        'lru_cap': lru_cap,
        'hot_per_manager': hot_per_manager,
        'cold_per_manager': cold_per_manager,
    }
    return PrunePlan(keep_ids=sorted(keep_set), drop_ids=drop, stats=stats)


# ── 执行 ──


def _load_rows(db: Session) -> List[CacheRow]:
    from app.domains.funds.models import ManagerAnalysisCache  # noqa: PLC0415

    rows = db.query(ManagerAnalysisCache.id, ManagerAnalysisCache.mgr_code, ManagerAnalysisCache.computed_at).all()
    return [CacheRow(id=i, mgr_code=code, computed_at=at) for i, code, at in rows]


def _delete_ids(db: Session, ids: Sequence[int]) -> int:
    from app.domains.funds.models import ManagerAnalysisCache  # noqa: PLC0415

    deleted = 0
    for start in range(0, len(ids), DELETE_CHUNK):
        chunk = ids[start : start + DELETE_CHUNK]
        deleted += (
            db.query(ManagerAnalysisCache).filter(ManagerAnalysisCache.id.in_(chunk)).delete(synchronize_session=False)
        )
    return deleted


def prune(db: Session, hot_managers: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """按口径删除多余缓存行并提交。`hot_managers` 不传则现算（需要 user 域）。

    抛 `HotSetUnavailable` 时**一行都不删**：拿不到保留集就动手，等于把用户最贵的那些
    缓存一起删掉。
    """
    hot = set(hot_managers) if hot_managers is not None else hot_manager_codes(db)
    plan = plan_prune(_load_rows(db), hot)
    deleted = 0
    if plan.drop_ids:
        deleted = _delete_ids(db, plan.drop_ids)
        db.commit()
    stats = dict(plan.stats)
    stats['hot_set_size'] = len(hot)
    stats['deleted'] = deleted
    return stats


def trim_manager(db: Session, mgr_code: str, keep: int = HOT_ROWS_PER_MANAGER) -> int:
    """把某位经理的指纹历史压到最新 `keep` 份（写入路径用，只动这一位）。

    为什么在写入时做：按日增长就发生在这一步——新指纹一落库，旧的那份就再也命中不了。
    放到全局 prune 里做也能收敛，但需要等表涨到触发线，期间每天都在白写。
    """
    from app.domains.funds.models import ManagerAnalysisCache  # noqa: PLC0415

    rows = (
        db.query(ManagerAnalysisCache.id, ManagerAnalysisCache.computed_at)
        .filter(ManagerAnalysisCache.mgr_code == mgr_code)
        .all()
    )
    if len(rows) <= keep:
        return 0
    ordered = sorted(
        (CacheRow(id=i, mgr_code=mgr_code, computed_at=at) for i, at in rows),
        key=_sort_key,
        reverse=True,
    )
    drop = [r.id for r in ordered[keep:]]
    deleted = _delete_ids(db, drop)
    db.commit()
    return deleted


def after_write(db: Session, mgr_code: str) -> None:
    """写入路径钩子：先压本经理的指纹历史，超触发线再顺手做一次全局 prune。

    **全部失败都吞掉**：缓存清理是维护动作，不能因为它把「看深度分析」这个主操作弄失败。
    """
    if not enabled():
        return
    try:
        trim_manager(db, mgr_code)
        maybe_prune(db)
    except Exception as e:  # noqa: BLE001 - 维护动作不阻断主流程
        logger.warning(f'经理分析缓存清理失败 {mgr_code}: {e}')


def maybe_prune(db: Session, *, force: bool = False) -> Optional[Dict[str, Any]]:
    """超触发线才做全局 prune；带进程内节流，避免热集逼近阈值时每次都扫全表。"""
    global _last_prune_at
    from app.domains.funds.models import ManagerAnalysisCache  # noqa: PLC0415

    total = db.query(func.count(ManagerAnalysisCache.id)).scalar() or 0
    if not force and total <= PRUNE_TRIGGER_ROWS:
        return None
    now = time.monotonic()
    if not force and _last_prune_at is not None and now - _last_prune_at < MIN_PRUNE_INTERVAL_SECONDS:
        return None
    _last_prune_at = now
    stats = prune(db)
    logger.info(
        f'经理分析缓存 prune：{stats["rows"]} → {stats["rows"] - stats["deleted"]} 行（{stats["deleted"]} 删除）'
    )
    return stats


# ── 巡检（只读 + 落 sync_logs）──


def measure(db: Session) -> Dict[str, Any]:
    """只读测量：行数 / 经理数 / 保留集规模 / 超线与否（**不删任何行**）。"""
    rows = _load_rows(db)
    try:
        hot = hot_manager_codes(db)
        hot_error = None
    except HotSetUnavailable as e:
        hot = set()
        hot_error = str(e)

    by_mgr: Dict[str, List[CacheRow]] = {}
    for row in rows:
        by_mgr.setdefault(row.mgr_code, []).append(row)
    per_mgr_max = max((len(v) for v in by_mgr.values()), default=0)
    estimated_steady = len(hot) * HOT_ROWS_PER_MANAGER + LRU_MANAGER_CAP
    stats: Dict[str, Any] = {
        'rows': len(rows),
        'managers': len(by_mgr),
        'hot_managers': len(hot),
        'hot_error': hot_error,
        'rows_per_manager_max': per_mgr_max,
        'estimated_steady_rows': estimated_steady,
        'trigger_rows': PRUNE_TRIGGER_ROWS,
        'flag_rows': FLAG_ROWS,
        'lru_cap': LRU_MANAGER_CAP,
    }
    # 判定两条：行数超告警线，或保留集取不到（无法证明「该留的都留着」）。
    stats['flagged'] = bool(hot_error) or len(rows) > FLAG_ROWS
    return stats


def run_check_and_record(db: Session, *, commit: bool = True) -> Dict[str, Any]:
    """巡检入口：测量 + 只往 `sync_logs` 写审计行（本地巡检通道的唯一写）。"""
    from app.models.sync_log import insert_audit_row  # noqa: PLC0415 - 同 `index_daily_outlier_check`

    stats = measure(db)
    status = STATUS_FLAGGED if stats['flagged'] else STATUS_OK
    insert_audit_row(db, job_name=JOB_NAME, status=status, stats=stats)
    if commit:
        db.commit()
    return {'status': status, 'stats': stats}


__all__ = [
    'COLD_ROWS_PER_MANAGER',
    'FLAG_ROWS',
    'HOT_ROWS_PER_MANAGER',
    'JOB_NAME',
    'LRU_MANAGER_CAP',
    'PRUNE_TRIGGER_ROWS',
    'HotSetUnavailable',
    'CacheRow',
    'PrunePlan',
    'after_write',
    'enabled',
    'hot_manager_codes',
    'managers_for_funds',
    'maybe_prune',
    'measure',
    'plan_prune',
    'prune',
    'read_hot_fund_codes',
    'read_watchlist_manager_codes',
    'reset_state',
    'run_check_and_record',
    'trim_manager',
]
