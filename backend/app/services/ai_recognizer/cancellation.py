# -*- coding: utf-8 -*-
"""账本精灵协作式取消注册表（#1714 L2；轮次级寻址见 turn_id 一节）.

为什么是进程内注册表而非 DB 列（决策留言见 issue #1714，2026-09-27）：
- 当前部署为后端 Flask **单实例单进程**（本机常驻 + 单实例部署；vercel/wrangler
  只是前端托管），标志的写入方（cancel 端点）与读取方（run_agent 检查点）同进程，
  注册表检查点**零 IO**；
- DB 列方案在单实例下反而更贵：正在跑的请求持有独立 ORM 会话，跨请求写库后
  本请求不可见（隔离级别），检查点须用独立 DB 会话重查——每次检查点一次连接
  +查询，为单实例引入不值；
- **失效边界**：多 worker / 多实例部署下本注册表失效。升级路径：检查点接口
  （request_cancel / is_cancelled_since / clear）不变，把实现换成 agent_session
  行的 cancel 列或 Redis。

时序语义（时间戳方案，2026-09-27 定稿）：
- 标志带置位时刻（time.perf_counter），检查点只认「本轮开始之后」的置位——
  用户点停止后立即发下一轮时，旧轮残留标志对新轮不可见（不误取消新轮）；
- 不做入口 clear：入口清标志会误清「请求刚发出、用户极快点停止」的合法置位
  （竞态窗口），时间戳比较天然替代它；
- finally clear 负责回收；从未再对话的会话残留项由 request_cancel 的容量
  自愈兜底（取消是低频操作，阈值触发全清无害）。

轮次级寻址（turn_id，2026-12-01）：会话键有个结构性空洞——**首轮请求还没有
session_id**（服务端在请求内生成），前端此时点停止只能 abort 本地，服务端两次
模型调用照跑、整轮照落库。故允许按「本轮」寻址：
- 键 = 客户端生成的 turn_id（随机 UUID），随 chat 请求带入；前端点停止时用同一
  个 turn_id 调 cancel，首轮因而可取消；
- **turn_id 键不受时间戳规则约束**：该键只属于一轮，不存在「残留标志误伤下一轮」
  的问题，故置位早于 run_agent 入口（请求还在网络 / 排队）也算数——这正是要补
  的那个竞态窗口；会话键仍走时间戳比较，两条语义并存；
- ``_TURNS`` 只服务取消端点的归属校验（turn_id → session_id），与取消标志分开：
  标志可以没有归属（竞态窗口内尚未登记），校验有归属才做 404。
"""

import threading
import time
from typing import Optional

_LOCK = threading.Lock()
_CANCELLED: dict = {}  # key（turn_id 或 session_id）-> 置位时刻（time.perf_counter()）
_TURNS: dict = {}  # turn_id -> session_id（仅用于取消端点的归属校验）
_MAX_ENTRIES = 1000  # 容量自愈阈值：僵尸标志（无 run_agent 消费）堆积时清理
_STALE_SECONDS = 600.0  # 超过这个年龄的标志先清（避免整体清空误伤在跑轮次）
_SWEEP_FROM = 128  # 条目数达到此值才做年龄清扫（常态下零成本）


def _sweep_stale_locked(now: float) -> None:
    """清掉过期标志（持锁调用）。先按年龄清，仍超阈值才整体清空。"""
    for key, at in list(_CANCELLED.items()):
        if now - at > _STALE_SECONDS:
            _CANCELLED.pop(key, None)


def request_cancel(key: str) -> None:
    """标记取消（cancel 端点调用；幂等，后置位覆盖早置位）.

    key 是 turn_id 或 session_id，与 run_agent 侧使用的键必须一致。
    """
    now = time.perf_counter()
    with _LOCK:
        if len(_CANCELLED) >= _SWEEP_FROM:
            _sweep_stale_locked(now)
        if len(_CANCELLED) >= _MAX_ENTRIES and key not in _CANCELLED:
            _CANCELLED.clear()  # 容量自愈：僵尸标志（正常由 run_agent finally 回收）
        _CANCELLED[key] = now


def is_cancelled(key: str) -> bool:
    """检查点查询（轮次级）：turn_id 键不看置位时刻——它只属于一轮，先置位也有效."""
    with _LOCK:
        return key in _CANCELLED


def is_cancelled_since(session_id: str, started_at: Optional[float]) -> bool:
    """检查点查询（会话级）：只认本轮开始之后的置位.

    started_at 是本轮 run_agent 记录的 time.perf_counter() 起点；置位时刻早于
    它的标志属于上一轮（用户点停止后立即发新轮的场景），不得误取消本轮。
    时钟必须用 perf_counter（Windows QPC 纳秒级）而非 monotonic（实测
    GetTickCount64 粒度 ~15.6ms，同粒度内两次取值相同会把「本轮前的置位」
    误判为不早于起点——2026-09-27 测试实锤）。

    started_at 传 None 表示「不看时刻」（会话键与轮次级键共用同一入口时的语义开关）。
    """
    with _LOCK:
        requested_at = _CANCELLED.get(session_id)
        if requested_at is None:
            return False
        return True if started_at is None else requested_at >= started_at


def clear(key: str) -> None:
    """清除标志（run_agent finally 调用，负责回收本轮消费的标志）."""
    with _LOCK:
        _CANCELLED.pop(key, None)


# ── 快照 / 还原（取消的原语；编排层只留「在哪儿打点」）──────────────────────
def _copy_json(value):
    """快照用的浅拷贝：dict / list 各复制一层，其余原样。

    为什么是副本而不是引用：记忆层每轮**整体替换** session.key_facts /
    session.summary（不是原地改），但 JSON 列的赋值语义下「存同一引用」在别处
    仍可能被就地改写污染——副本让快照只跟内容绑定。浅拷贝足够：轮次内对
    messages / state 的改写都是「换整个对象 / 换整个子字典」，没有原地 mutate。
    """
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, list):
        return list(value)
    return value


def snapshot_session(session) -> tuple:
    """取本轮开始前的会话快照（取消时还原用）。

    覆盖五处：turn_count / messages / state / key_facts / summary。记忆层也是
    本轮写的——只还原消息与工作内存，等于「没发生过的话，焦点卡与摘要里却留着」。
    """
    return (
        session.turn_count,
        _copy_json(session.messages),
        _copy_json(session.state),
        _copy_json(session.key_facts),
        session.summary,
    )


def restore_session(session, snap: tuple) -> None:
    """把会话还原到快照状态（取消收尾用）。

    「该轮从未发生」靠**写回原值**实现，不靠回滚（trace / 记忆 / 预算记账是旁路，
    回滚不了）。未中途提交过 → 还原后无净变化、收尾 commit 落空；已提交过
    （`run_agent` 的 checkpoint，2026-12-09 起 HTTP 路径）→ 还原即产生净变化，
    由收尾 commit UPDATE 回原值。旁路数据（记忆 / trace）照常落库。
    """
    snap_turns, snap_msgs, snap_state, snap_facts, snap_summary = snap
    session.turn_count = snap_turns
    session.messages = snap_msgs
    session.state = snap_state
    session.key_facts = snap_facts
    session.summary = snap_summary


# ── turn_id 绑定（仅服务取消端点的归属校验）───────────────────────────────────
def bind_turn(turn_id: str, session_id: str) -> None:
    """登记本轮 turn_id 属于哪个会话（run_agent 入口，与 finally 的 unbind 成对）.

    容量兜底与会话标志同源：绑定只在请求生命周期内存在，清空最多让取消端点退回
    「未登记 ⇒ 直接接受」的分支（不泄露存在性，见模块注释），不影响正确性。
    """
    with _LOCK:
        if len(_TURNS) >= _MAX_ENTRIES and turn_id not in _TURNS:
            _TURNS.clear()
        _TURNS[turn_id] = session_id


def turn_session(turn_id: str) -> Optional[str]:
    """查 turn_id 归属的会话（未登记返回 None，由调用方决定是否跳过归属校验）."""
    with _LOCK:
        return _TURNS.get(turn_id)


def unbind_turn(turn_id: str) -> None:
    """注销 turn_id 绑定（run_agent finally）."""
    with _LOCK:
        _TURNS.pop(turn_id, None)
