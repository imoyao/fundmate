# -*- coding: utf-8 -*-
"""工具异常分级（2026-12-03）：用户可见文案不得出现内部实现细节。

## 为什么有这个文件

真机一轮（会话 `3174963d`，21:45）前端收到的正文是：

    分析失败：第 1 步 get_portfolio_vs_benchmark 失败：(sqlite3.OperationalError)
    database is locked
    [SQL: INSERT INTO pnl_daily_snapshots (family_id, ledger_id, date, ...) VALUES ...]

即「SQL 语句 + 表名 + 列名」直接展示给用户，而且被 ``persist()`` 写进
``agent_session.messages``，刷新后仍挂在对话里。

这里的断言就是「这条链路不许再回退」的回归位：拦的不是「有没有报错」，
而是「报错里有什么」。
"""

from app.domains.agent.models import AgentSession
from app.services.ai_recognizer import agent_loop, plan_executor, tool_errors
from app.services.ai_recognizer import llm as llm_mod
from app.services.ai_recognizer.tools import ToolExecutor

# 线上真实异常文本（2026-12-03 日志摘录）。判据就是下面这些词不能出现在用户侧。
LOCKED = (
    '(sqlite3.OperationalError) database is locked\n'
    '[SQL: INSERT INTO pnl_daily_snapshots (family_id, ledger_id, date, daily_pnl_cents) VALUES (?, ?, ?, ?)]'
)
_FORBIDDEN = ('sqlite', 'sql', 'insert', 'pnl_daily_snapshots', 'family_id', 'operationalerror')


def _assert_clean(text: str) -> None:
    low = text.lower()
    leaked = [w for w in _FORBIDDEN if w in low]
    assert not leaked, f'用户可见文案泄漏内部细节 {leaked}：{text}'


# ── 分级 ──
def test_classify_lock_is_busy():
    """争锁是瞬时故障：重试有意义、改参数没意义——必须与参数错区分开。"""
    assert tool_errors.classify(RuntimeError(LOCKED)) == tool_errors.BUSY
    assert tool_errors.classify(RuntimeError('database table is locked')) == tool_errors.BUSY
    assert tool_errors.classify(RuntimeError('SQLITE_BUSY: timeout')) == tool_errors.BUSY


def test_classify_param_error_is_invalid():
    """`_validate_params` 抛 ValueError，模型据此修正有意义。"""
    assert tool_errors.classify(ValueError('缺少必填参数: period')) == tool_errors.INVALID
    assert tool_errors.classify(KeyError('code')) == tool_errors.INVALID


def test_classify_upstream_business_rejection_is_invalid():
    """上游明确拒绝（跨源 ID 错 → 400/PARAM_INVALID）是参数类，不是 internal。

    2026-12-18 事故：天天基金经理 ID 30189744 填进华泰 personalCodes，
    华泰返回 HTTP 400 PARAM_INVALID，被兜底成 internal（「已记到日志」），
    误导用户以为系统故障、模型用同一错参重试 2 次耗尽。归 INVALID 后文案贴切。
    """
    assert tool_errors.classify(RuntimeError('华泰柏瑞ETF调用失败（HTTP 400 PARAM_INVALID）')) == tool_errors.INVALID
    assert tool_errors.classify(RuntimeError('上游调用失败：参数校验失败')) == tool_errors.INVALID
    # internal 文案不得出现在这次用户可见的提示里
    assert '日志' not in tool_errors.user_text(tool_errors.INVALID)


def test_classify_other_is_internal():
    assert tool_errors.classify(RuntimeError('unexpected NoneType')) == tool_errors.INTERNAL


# ── 用户文案 ──
def test_user_text_never_leaks_internal_details():
    """三档文案都不得含 SQL / 表名 / 异常类名。"""
    for kind in (tool_errors.BUSY, tool_errors.INVALID, tool_errors.INTERNAL):
        _assert_clean(tool_errors.user_text(kind))
    # 未知分级按 INTERNAL 兜底，而不是回落到 str(e)
    _assert_clean(tool_errors.user_text('never-seen'))


def test_busy_text_says_retryable_and_data_safe():
    """用户需要知道两件事：等会儿重试就行、数据没坏。缺任何一句都等于没说。"""
    text = tool_errors.user_text(tool_errors.BUSY)
    assert '重试' in text or '再问' in text
    assert '数据' in text


# ── 失败出口 ──
def test_failure_preserves_raw_message_and_kind():
    """原始 msg 保留（只给模型与日志），err_kind 一并带出。"""
    out = tool_errors.failure('get_assets_overview', {}, 0.0, RuntimeError(LOCKED))
    assert out['status'] == 'error'
    assert out['err_kind'] == tool_errors.BUSY
    assert 'database is locked' in out['msg']  # 模型/日志侧仍要能看到原文


def test_retry_hint_hides_sql_for_busy():
    """争锁时给模型的提示不得含 SQL：它看到 SQL 会去改参数，而问题不在参数。"""
    hint = tool_errors.retry_hint({'status': 'error', 'msg': LOCKED, 'err_kind': tool_errors.BUSY})
    _assert_clean(hint)
    assert '相同' in hint  # 明确「原样重试」

    # 参数错反过来：必须带详情，模型要靠它修正
    hint = tool_errors.retry_hint({'msg': '缺少必填参数: period', 'err_kind': tool_errors.INVALID})
    assert '缺少必填参数' in hint


# ── 多候选：不是失败，是「还差一个选择」──
def test_needs_choice_failure_carries_candidates():
    """``NeedsChoice`` 必须带候选：不带的话模型只能再猜一次（等于没修）。"""
    from app.services.ai_recognizer.param_slots import NeedsChoice

    exc = NeedsChoice('fund_code', '易方达蓝筹精选', [{'code': '110011', 'name': '易方达蓝筹精选混合A'}])
    out = tool_errors.failure('get_fund_profile', {}, 0.0, exc)

    assert out['status'] == 'needs_choice'
    assert out['err_kind'] == tool_errors.NEEDS_CHOICE
    assert out['param'] == 'fund_code'
    assert out['candidates'][0]['code'] == '110011'


def test_retry_hint_for_needs_choice_forbids_asking_for_codes():
    hint = tool_errors.retry_hint({'status': 'needs_choice', 'err_kind': tool_errors.NEEDS_CHOICE})
    assert 'resolve_target' in hint
    assert '索要编码' in hint


def test_final_text_lists_candidates_and_never_leaks_internals():
    text = tool_errors.final_text(
        {
            'err_kind': tool_errors.NEEDS_CHOICE,
            'query': '易方达蓝筹精选',
            'candidates': [
                {'code': '110011', 'name': '易方达蓝筹精选混合A'},
                {'code': '005827', 'name': '易方达蓝筹精选混合C'},
            ],
        }
    )
    assert '110011' in text and '005827' in text
    assert '易方达蓝筹精选' in text
    _assert_clean(text)
    # 没有候选时也不能沉默（否则用户看到的就是「这次分析没跑完」）
    assert tool_errors.final_text({'err_kind': tool_errors.NEEDS_CHOICE, 'query': '某个名字'})
    # 其他分级维持原样：不是多候选就不该改文案
    assert tool_errors.final_text({'err_kind': tool_errors.BUSY}) == tool_errors.user_text(tool_errors.BUSY)


# ── plan 包装不丢分级 ──
def test_plan_executor_preserves_err_kind():
    """多步包装若丢掉 err_kind，BUSY 会退化成 INTERNAL，分级在这一层断链。"""
    action = {'plan': [{'tool': 'get_assets_overview', 'tool_params': {}}]}

    def boom(*args, **kwargs):
        return {'status': 'error', 'msg': LOCKED, 'err_kind': tool_errors.BUSY}

    out = plan_executor.execute(action, {}, {}, boom)
    assert out['status'] == 'error'
    assert out['err_kind'] == tool_errors.BUSY
    _assert_clean(tool_errors.user_text(out['err_kind']))


# ── 端到端：前端拿到的正文 + 落库的历史 ──
def test_agent_loop_error_content_has_no_internal_details(db, monkeypatch):
    """两次都失败时，返回给前端的 content 与 persist 进历史的正文都必须干净。

    这是本文件的主判据：单测 ``user_text`` 干净不代表链路干净——中间任何一层
    重新拼上 ``result['msg']`` 就会漏（原实现正是 ``f'分析失败：{msg}'``）。
    """

    def fake_tool(*args, **kwargs):
        return {'status': 'error', 'msg': LOCKED, 'err_kind': tool_errors.BUSY}

    def fake_llm(content, system_prompt, **kwargs):
        return '{"action":"execute_tool","tool_name":"get_assets_overview","tool_params":{}}'

    monkeypatch.setattr(ToolExecutor, 'run', fake_tool)
    monkeypatch.setattr(llm_mod, 'call_llm', fake_llm)
    sess = AgentSession(session_id='err_leak', user_id=1)
    db.add(sess)
    db.flush()

    out = agent_loop.run_agent('分析我的收益', sess)
    assert out['type'] == 'error'

    _assert_clean(out['content'])
    # persist() 写的是同一句：历史里也不能有 SQL（刷新后仍会显示）
    stored = (sess.messages or [{}])[-1].get('assistant') or ''
    _assert_clean(stored)
    assert stored == out['content']


# ── 工具名被拒（2026-12-20，GitHub #3824）─────────────────────────────────────
def test_unknown_tool_name_is_invalid_not_internal():
    """模型编的工具名（本次实测 wind_index_valuation）不是内部故障。

    两条拒绝出口原先把 err_kind 落在取不到的位置 ⇒ agent_loop 缺键回落 INTERNAL
    ⇒ 用户看到「已记到日志」，把「换个工具」读成「服务坏了」。
    """
    out = ToolExecutor.run('wind_index_valuation', {})
    assert out['status'] == 'error'
    assert out['err_kind'] == tool_errors.INVALID
    assert '日志' not in tool_errors.user_text(out['err_kind'])


def test_internal_tool_rejection_is_invalid_not_internal():
    """internal 工具（模型不可调用）被拒同样是「换个工具」，不是内部故障。"""
    out = ToolExecutor.run('fsfund_list_apis', {})
    assert out['status'] == 'error' and '不可调用' in out['msg']
    assert out['err_kind'] == tool_errors.INVALID


def test_plan_rejections_are_invalid_not_internal():
    """plan 在跑任何工具之前的拒绝（白名单 / 参数注入）也不该说成内部故障。"""
    out = plan_executor.execute({'plan': [{'tool': 'wind_index_valuation', 'tool_params': {}}]}, {}, {})
    assert out['status'] == 'error'
    assert out['err_kind'] == tool_errors.INVALID

    def boom(name, params, server_ctx=None):
        return {'status': 'success', 'data': {'items': [{'symbol': 'A'}]}}

    plan = [
        {'tool': 'get_assets_overview'},
        {'tool': 'get_fund_nav', 'tool_params': {'symbol': '{{$from_step:0,path:rows.0.symbol}}'}},
    ]
    out = plan_executor.execute({'action': 'execute_tool', 'plan': plan}, {}, None, boom)
    assert out['status'] == 'error' and '参数注入失败' in out['msg']
    assert out['err_kind'] == tool_errors.INVALID
    assert '日志' not in tool_errors.user_text(out['err_kind'])


def test_agent_loop_unknown_tool_user_text_not_internal(db, monkeypatch):
    """端到端：未知工具名走完整条链路，用户拿到的不是「已记到日志」。"""

    def fake_llm(content, system_prompt, **kwargs):
        return '{"action":"execute_tool","tool_name":"wind_index_valuation","tool_params":{}}'

    monkeypatch.setattr(llm_mod, 'call_llm', fake_llm)
    sess = AgentSession(session_id='unknown_tool', user_id=1)
    db.add(sess)
    db.flush()

    out = agent_loop.run_agent('分析一下这个指数的估值', sess)
    assert out['type'] == 'error'
    assert '日志' not in out['content']
