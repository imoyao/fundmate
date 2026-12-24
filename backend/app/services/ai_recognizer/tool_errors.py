"""工具异常的对外分级：内部异常只进日志，绝不进 assistant 消息。

## 为什么单独一个模块

2026-12-03 真机：`get_portfolio_vs_benchmark` 撞上 SQLite 写锁，用户在前端看到的是

    分析失败：第 1 步 get_portfolio_vs_benchmark 失败：(sqlite3.OperationalError)
    database is locked
    [SQL: INSERT INTO pnl_daily_snapshots (family_id, ledger_id, date, ...) VALUES ...]

三层同时坏掉：

1. **用户看不懂**：他要的是「这次没跑成功，等下再问」，不是一条 SQL；
2. **信息泄漏**：表名、列名、写入形态（含 `family_id`）全暴露在界面上；
3. **污染历史**：`agent_loop` 的 ``persist(err)`` 把它写进 ``agent_session.messages``，
   这条 SQL 从此永久留在这轮对话里，刷新还在。

## 分工

- ``msg``：原始异常文本，**只给模型看**（参数错时它据此修正）与日志；
- ``err_kind``：机器可读分级，决定「要不要让模型改参数」与「给用户哪句话」；
- ``user_text(kind)``：用户可见文案，由本模块独占维护——调用方不得自行拼 ``str(e)``。

## 分级为什么要有 BUSY 这一档

``database is locked`` 是**瞬时争锁**，改参数、换工具都没用（实测重试那次模型
主动加了 ``benchmark`` 参数，照样失败）。把它混进「参数错」会让模型做无用修改，
浪费一次完整决策轮（含一份全量 system prompt）。
"""

import time

from loguru import logger

BUSY = 'busy'
INVALID = 'invalid'
INTERNAL = 'internal'
#: 参数命中多个候选项：既不是「参数写错」，也不是内部故障——要用户/模型选一个。
NEEDS_CHOICE = 'needs_choice'

# 瞬时争锁 / 上游超时：重试有意义，改参数没意义
_BUSY_MARKERS = (
    'database is locked',
    'database table is locked',
    'sqlite_busy',
    'deadlock found',
    'lock wait timeout',
)

# 上游业务拒绝（参数/编码错误）：这类错误重试同一个参数没有意义，只是多烧一轮额度。
# 用文本标记而非 import etf_connectors（分层：ai_recognizer 不反向依赖连接器层）。
# 上游错误文本稳定含这些英文标记（HTTP 400 / PARAM_INVALID / code 字段）。
_UPSTREAM_INVALID_MARKERS = (
    'param_invalid',
    'http 400',
    '参数校验失败',
)


# 用户可见文案。原则：说清「发生了什么 / 要不要重试 / 数据有没有事」，不解释内部实现。
_USER_TEXT = {
    BUSY: '刚才有别的事务在写账本，这次分析没跑成。稍等几秒再问一次就行，账本数据没有受影响。',
    INVALID: '这次查询的参数没对上，换个说法再问一次试试（比如直接给出基金代码或时间范围）。账本数据没有受影响。',
    INTERNAL: '这次分析没跑成，已经记到日志里了。账本数据没有受影响；可以稍等一会儿再问一次，或换个问法重新提问。',
}
# 重试时给模型的提示：BUSY 明确「不是你的参数问题」，避免它做无用修改
_RETRY_HINT = {
    BUSY: '服务端存储正被其他写操作占用（与你的参数无关），请用**相同**的参数原样重试一次。',
    INVALID: '请修正工具选择或参数后重试，或改为 ask_clarification 向用户追问缺失信息。',
    INTERNAL: '请修正工具选择或参数后重试，或改为 ask_clarification 向用户追问缺失信息。',
    # 多候选不是错误：要么自己调 resolve_target 缩小范围，要么把候选摆给用户选。
    # 这句刻意不写「请追问缺失信息」——那正是导致模型索要 6 位编码的老路。
    NEEDS_CHOICE: (
        '参数命中了多个候选（见 candidates）。**不要**向用户索要编码：'
        '先用更完整的名称调用 resolve_target(kind, query) 收敛，'
        '或把候选（名称+代码）列给用户，让他选一个后你再用该代码重试。'
    ),
}


def classify(exc: BaseException) -> str:
    """异常 → 分级。只看消息文本，不依赖驱动类型（SQLite / libsql / Postgres 各有各的异常类）。"""
    text = str(exc).lower()
    if any(marker in text for marker in _BUSY_MARKERS):
        return BUSY
    if isinstance(exc, (ValueError, KeyError, TypeError)):
        # `_validate_params` 的参数校验即 ValueError；模型据此修正有意义
        return INVALID
    # 上游业务拒绝（如跨源 ID 填错触发的 400/PARAM_INVALID）：归参数类，
    # 用户看到「参数没对上」而非「已记到日志」，模型据此换参数/追问而非裸重试。
    if any(marker in text for marker in _UPSTREAM_INVALID_MARKERS):
        return INVALID
    return INTERNAL


def user_text(kind: str) -> str:
    """用户可见文案。未知分级按 INTERNAL 兜底——宁可笼统，也不回落到 ``str(e)``。"""
    return _USER_TEXT.get(kind, _USER_TEXT[INTERNAL])


def final_text(result: dict) -> str:
    """本轮最终给用户看的那句话（重试用尽后的出口，也是 ``needs_choice`` 的出口）。

    为什么单独一个函数而不是在 ``agent_loop`` 里分支：loop 的行数被体量基线冻结，
    而「候选要念给用户」这件事属于错误文案的职责（本模块独占用户可见措辞）。
    """
    kind = result.get('err_kind')
    if kind == NEEDS_CHOICE:
        query = str(result.get('query') or '').strip()
        rows = [c for c in (result.get('candidates') or []) if isinstance(c, dict) and c.get('code')]
        listing = '、'.join(f'{c.get("name") or c["code"]}（{c["code"]}）' for c in rows[:5])
        head = f'「{query}」' if query else '这个名称'
        if not listing:
            return f'{head}在本地名录里对应多个结果，请说得更具体一点。'
        return f'{head}对应多只标的，请说明是哪一个：{listing}。'
    return user_text(kind or INTERNAL)


def retry_hint(result: dict) -> str:
    """重试轮拼给模型的那句话。``result`` 是 ``ToolExecutor.run`` 的返回值。"""
    kind = result.get('err_kind', INTERNAL)
    head = _RETRY_HINT.get(kind, _RETRY_HINT[INTERNAL])
    # BUSY 不附带原始异常：SQL 文本对模型是噪声，且会诱导它去改参数
    detail = '' if kind == BUSY else f'上一次工具调用失败：{result.get("msg")}。'
    return f'{detail}{head}'


def failure(name: str, params, started: float, exc: BaseException) -> dict:
    """工具失败的统一出口：记日志 + 返回结构化结果（替代裸 ``str(e)``）。

    多候选（``param_slots.NeedsChoice``）走独立出口：它不是「失败」，而是
    「这一轮还差一个选择」。必须原样带上 ``candidates``，否则模型只能再猜一次。
    """
    from app.services.ai_recognizer.param_slots import NeedsChoice

    if isinstance(exc, NeedsChoice):
        logger.info(
            '[agent.tool] needs_choice name={} param={} query={} candidates={}',
            name,
            exc.param,
            exc.query,
            len(exc.candidates),
        )
        return {
            'status': 'needs_choice',
            'err_kind': NEEDS_CHOICE,
            'param': exc.param,
            'query': exc.query,
            'candidates': exc.candidates,
            'msg': str(exc),
        }
    kind = classify(exc)
    logger.warning(
        '[agent.tool] fail name={} params={} elapsed={:.2f}s kind={} err={}',
        name,
        params,
        time.monotonic() - started,
        kind,
        exc,
    )
    return {'status': 'error', 'msg': str(exc), 'err_kind': kind}
