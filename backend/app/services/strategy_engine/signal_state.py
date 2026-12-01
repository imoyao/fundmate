# -*- coding: utf-8 -*-
"""策略状态快照仓储 + 跃迁判定纯函数（#2225 P1：状态跃迁预警）。

WHY 单独成模块
    诊断本体（`diagnosis.py`）刻意**无状态**：只读、实时重算、不落库。而「只在状态
    改变的那一天提醒」必须知道「上次是什么状态」——这份记忆的唯一落点就是本模块
    操作的 `strategy_signal_states`。把「记状态」与「算诊断」分家的好处是：诊断侧
    永远不会因为多了一张表而变成写库路径，状态侧也能被纯函数单测覆盖。

三条口径（改之前先读设计文档 §3 / §4）
    1. **`watch` 永不入表**：`LAST_ACTIONS` 不含 `watch`。样本不足是「不知道」，
       不该覆盖「上次知道的事」——否则一只标的样本一断一续，历史基准就被抹掉。
    2. **`last_as_of` 用 `>=` 比较，不是 `==`**：净值回填理论上不会让序列回退，
       但一个等号抵不住「数据源回退一格」时重复判定同一次跃迁。
    3. **`as_of` 与 `run_day` 不同源是刻意的**：`as_of` 是「用的哪一天的净值」
       （写快照与正文），`run_day` 是「今天跑的」（写去重键）。前者决定状态语义，
       后者决定节流粒度（一天至多一条）。不要在实现里把两者统一。

事务
    本模块**只 flush、绝不 commit**（`core/database.py` 明文：服务层禁止 commit）。
    请求路径由 teardown 提交，调度路径由 job 逐家庭提交。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Mapping, Sequence

from sqlalchemy import tuple_
from sqlalchemy.orm import Session

from app.domains.strategy.models import StrategySignalState

#: 允许落表的动作。**刻意不含 `watch`**——见模块头第 1 条。
LAST_ACTIONS: tuple[str, ...] = ('buy', 'hold', 'reduce', 'sell')

#: 需要提醒的动作区间（减仓 / 离场）。`buy`/`hold` 永不提醒。
ALERT_ACTIONS: frozenset[str] = frozenset({'reduce', 'sell'})

#: 单条 `IN` 查询携带的键数上限。一个键占 2 个绑定变量，SQLite 部分构建的上限是
#: 999 个变量（见 `job_base.IN_CHUNK_SIZE` 的同族教训），取 200 留足余量。
_KEY_CHUNK = 200

#: `skip_reason` 的取值（同时也是排障线索，日志里能直接看出「为什么没判」）。
SKIP_WATCH = 'watch'
SKIP_FIRST_SEEN = 'first_seen'
SKIP_SAME_AS_OF = 'same_as_of'
SKIP_UNCHANGED = 'unchanged'
SKIP_NOT_ALERT_ACTION = 'not_alert_action'


@dataclass(frozen=True)
class SignalStateRow:
    """快照的只读视图（脱离 ORM 会话，供纯函数与跨模块消费）。"""

    symbol: str
    strategy_code: str
    last_action: str
    changed_on: date
    last_as_of: date


@dataclass(frozen=True)
class TransitionDecision:
    """一次判定的结论。

    三个字段各自独立，别合并成一个枚举：
    - `should_notify` —— 要不要写消息（只由「跨进 reduce/sell」决定）；
    - `write_state` —— 要不要推进快照（`buy`/`hold` 的变化**不通知但必须写**，
      否则「sell → hold → 又 reduce」的第三次会被当成「一直没变」而漏报）；
    - `resolved_action` / `changed_on` —— 真正应该落表的值（`watch` 时不落表，
      这两个字段只是回显，便于调用方打日志）。
    """

    should_notify: bool
    write_state: bool
    resolved_action: str
    changed_on: date
    skip_reason: str | None


def _to_row(raw: StrategySignalState) -> SignalStateRow:
    """ORM → 只读视图。"""
    return SignalStateRow(
        symbol=raw.symbol,
        strategy_code=raw.strategy_code,
        last_action=raw.last_action,
        changed_on=raw.changed_on,
        last_as_of=raw.last_as_of,
    )


def load_state_rows(
    db: Session,
    family_id: int,
    keys: Sequence[tuple[str, str]],
) -> dict[tuple[str, str], StrategySignalState]:
    """按 `(symbol, strategy_code)` 批量读快照的 **ORM 行**（供写入方原地修改）。

    一次扫描只用 `ceil(n / _KEY_CHUNK)` 条 SQL。返回 ORM 行而不是 dataclass，
    是给 `apply_state_writes` 用：命中就改字段、未命中就 `db.add()`，双方言一致，
    且不会因并发撞唯一约束把整批回滚（设计 §2.3 第 2 条）。
    """
    wanted = list(dict.fromkeys(keys))  # 去重且保持顺序，避免同一键重复进 IN
    if not wanted:
        return {}
    out: dict[tuple[str, str], StrategySignalState] = {}
    for i in range(0, len(wanted), _KEY_CHUNK):
        chunk = wanted[i : i + _KEY_CHUNK]
        rows = (
            db.query(StrategySignalState)
            .filter(
                StrategySignalState.family_id == family_id,
                tuple_(StrategySignalState.symbol, StrategySignalState.strategy_code).in_(chunk),
            )
            .all()
        )
        for row in rows:
            out[(row.symbol, row.strategy_code)] = row
    return out


def load_states(
    db: Session,
    family_id: int,
    keys: Sequence[tuple[str, str]],
) -> dict[tuple[str, str], SignalStateRow]:
    """跃迁判定的主读路径：一次批量读，产出纯数据视图。

    这是本表存在的唯一理由（设计 §3.2 读路径 1）：不逐标的查，否则每轮扫描的
    查询数 = 持仓数 × 策略数。
    """
    return {key: _to_row(row) for key, row in load_state_rows(db, family_id, keys).items()}


def decide_transition(
    *,
    prev: SignalStateRow | None,
    action: str,
    as_of: date,
    run_day: date,
) -> TransitionDecision:
    """判定一次跃迁。**纯函数**：不碰 DB、不碰 flask，因此 8 条不通知场景可逐条单测。

    判定顺序即优先级（设计 §4 的表，序号与 PRD 5.3 对应）：

    | 序 | 条件 | should_notify | write_state |
    |---|---|---|---|
    | 1 | `action` 不是可判定动作（`watch` / 未知值） | False | False |
    | 2 | `prev is None`（首次出现） | False | True（落基线） |
    | 3 | `prev.last_as_of >= as_of`（同一份净值） | False | False |
    | 4 | `action == prev.last_action`（状态没变） | False | True（只推进 `last_as_of`） |
    | 5 | `action in ALERT_ACTIONS` | **True** | True |
    | 6 | 其余（`buy`/`hold` 且与旧值不同） | False | True |

    第 6 条是关键：**不通知但必须更新快照**。若这里偷懒不写，「sell → hold → 又
    reduce」的第三次就会被读成「一直没变」，一次真实跃迁被静默吞掉。

    `run_day` 当前只用于日志/排障语义（去重键由调用方用 `run_day` 构造），
    参与签名是为了让「判定日」与「运行日」的区分在调用处显式可见。
    """
    del run_day  # 判定本身不依赖运行日；调用方用它构造去重键（见模块头第 3 条）
    if action not in LAST_ACTIONS:
        return TransitionDecision(
            should_notify=False,
            write_state=False,
            resolved_action=action,
            changed_on=as_of,
            skip_reason=SKIP_WATCH,
        )
    if prev is None:
        # 没有「上次」，不存在跃迁。只落基线，让下一轮有得比。
        return TransitionDecision(
            should_notify=False,
            write_state=True,
            resolved_action=action,
            changed_on=as_of,
            skip_reason=SKIP_FIRST_SEEN,
        )
    if prev.last_as_of >= as_of:
        # 同一份净值不重复判定：省掉算，也挡住「数据源回退一格」引发的重复提醒。
        return TransitionDecision(
            should_notify=False,
            write_state=False,
            resolved_action=prev.last_action,
            changed_on=prev.changed_on,
            skip_reason=SKIP_SAME_AS_OF,
        )
    if action == prev.last_action:
        # 状态没变：只把 last_as_of 推进一步，changed_on 不动（起始日不能被刷新）。
        return TransitionDecision(
            should_notify=False,
            write_state=True,
            resolved_action=action,
            changed_on=prev.changed_on,
            skip_reason=SKIP_UNCHANGED,
        )
    if action in ALERT_ACTIONS:
        return TransitionDecision(
            should_notify=True,
            write_state=True,
            resolved_action=action,
            changed_on=as_of,
            skip_reason=None,
        )
    return TransitionDecision(
        should_notify=False,
        write_state=True,
        resolved_action=action,
        changed_on=as_of,
        skip_reason=SKIP_NOT_ALERT_ACTION,
    )


def _apply_one(
    db: Session,
    family_id: int,
    *,
    symbol: str,
    strategy_code: str,
    action: str,
    changed_on: date,
    as_of: date,
    row: StrategySignalState | None,
    known_absent: bool,
) -> str:
    """单条 upsert 的落地点（内部）：命中改字段、未命中 `db.add()`，只 flush。"""
    if row is not None:
        if row.last_action == action and row.changed_on == changed_on and row.last_as_of == as_of:
            return 'unchanged'
        row.last_action = action
        row.changed_on = changed_on
        row.last_as_of = as_of
        db.flush()
        return 'updated'
    if not known_absent:
        # 调用方没预加载这一行：按键查一次（走唯一索引，单行查询）。
        row = (
            db.query(StrategySignalState)
            .filter(
                StrategySignalState.family_id == family_id,
                StrategySignalState.symbol == symbol,
                StrategySignalState.strategy_code == strategy_code,
            )
            .first()
        )
        if row is not None:
            return _apply_one(
                db,
                family_id,
                symbol=symbol,
                strategy_code=strategy_code,
                action=action,
                changed_on=changed_on,
                as_of=as_of,
                row=row,
                known_absent=True,
            )
    db.add(
        StrategySignalState(
            family_id=family_id,
            symbol=symbol,
            strategy_code=strategy_code,
            last_action=action,
            changed_on=changed_on,
            last_as_of=as_of,
        )
    )
    db.flush()
    return 'inserted'


def upsert_state(
    db: Session,
    family_id: int,
    *,
    symbol: str,
    strategy_code: str,
    action: str,
    changed_on: date,
    as_of: date,
) -> str:
    """写入一份快照，返回 `'inserted'` / `'updated'` / `'unchanged'`。

    **只 flush，不 commit**：调用方（请求收尾 / job 逐家庭）负责提交，且必须与
    通知写入在同一事务里——否则「快照已前进、消息没写」会让这次跃迁永久消失。

    `action` 必须是 `LAST_ACTIONS` 之一。传入 `watch` 属于调用方违约（判定阶段
    就该短路），这里直接抛错而不是静默落库——静默会让「watch 不覆盖快照」的
    铁律在某次重构后悄悄失效。
    """
    if action not in LAST_ACTIONS:
        raise ValueError(f'watch/未知动作不得写入状态快照: action={action!r}')
    return _apply_one(
        db,
        family_id,
        symbol=symbol,
        strategy_code=strategy_code,
        action=action,
        changed_on=changed_on,
        as_of=as_of,
        row=None,
        known_absent=False,
    )


def apply_state_writes(
    db: Session,
    family_id: int,
    writes: Sequence[Mapping[str, Any]],
    *,
    rows: Mapping[tuple[str, str], StrategySignalState] | None = None,
) -> int:
    """批量落盘（供一次扫描使用）：`load_state_rows` 已读到行就原地改，不再查。

    `writes` 每项需含：`symbol` / `strategy_code` / `action` / `changed_on` / `as_of`。
    返回**真正发生变化**的行数（`'unchanged'` 不计）——它对应
    `stats['states_written']`，与 `signal_created` 对照即可分辨「写了通知没推快照」
    与「推了快照没写通知」。
    """
    loaded = rows if rows is not None else {}
    written = 0
    for item in writes:
        key = (str(item['symbol']), str(item['strategy_code']))
        action = str(item['action'])
        if action not in LAST_ACTIONS:  # 与 upsert_state 同一条铁律，批量路径也要守住
            raise ValueError(f'watch/未知动作不得写入状态快照: action={action!r}')
        outcome = _apply_one(
            db,
            family_id,
            symbol=key[0],
            strategy_code=key[1],
            action=action,
            changed_on=item['changed_on'],
            as_of=item['as_of'],
            row=loaded.get(key),
            known_absent=rows is not None,
        )
        if outcome != 'unchanged':
            written += 1
    return written


def attach_state_since(db: Session, family_id: int, data: dict) -> dict:
    """把快照的 `changed_on` 注入诊断响应（P1-2「该状态自 X 日起」）。**只读，不写库**。

    形状与跃迁判定复用同一条读路径（`load_states`）：一次批量读，然后逐个 signal
    补 `state_since`。没有快照记录（首次运行前、或该标的长期 `watch`）时写 `None`
    ——前端约定 `null` 时**不渲染**该句，不猜、不编一个起始日。
    """
    items = data.get('items') or []
    keys: list[tuple[str, str]] = []
    for item in items:
        symbol = str(item.get('symbol') or '')
        if not symbol:
            continue
        for signal in item.get('signals') or []:
            code = str(signal.get('strategy_code') or '')
            if code:
                keys.append((symbol, code))
    states = load_states(db, family_id, keys)
    for item in items:
        symbol = str(item.get('symbol') or '')
        for signal in item.get('signals') or []:
            state = states.get((symbol, str(signal.get('strategy_code') or '')))
            signal['state_since'] = state.changed_on.isoformat() if state is not None else None
    return data
