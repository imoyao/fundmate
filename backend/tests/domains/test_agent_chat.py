# -*- coding: utf-8 -*-
"""POST /api/agent/chat/ HTTP 层测试（#1121 S1-A；S2 契约演化回归）。

覆盖：三态响应（clarify / result / error）+ 决策轮 prompt 携带工具清单 +
P1 服务端 family_id 覆盖 + 轮次闸软化（超限续聊，200 信封）+ S2 会话（服务端生成 id /
跨轮续接 / 越权 404）。LLM 全部 monkeypatch（不触网），guards 模块级内存态逐例清理
（轮次计数 S2 起落库，由内存库随用例隔离，不再有进程内计数器）。
"""

import pytest

from app.core.exceptions import ErrorCode
from app.domains.agent.models import AgentSession, AgentTrace
from app.services.ai_recognizer import guards as ai_guards
from app.services.ai_recognizer import llm as llm_module
from app.services.ai_recognizer import thinking as thinking_module
from app.services.ai_recognizer import tools as tools_mod


@pytest.fixture(autouse=True)
def _reset_agent_guards(monkeypatch):
    """重置限流/熔断/token 等模块级内存状态，避免用例间相互干扰。"""
    monkeypatch.setattr(ai_guards, 'OCR_RATE_LIMIT_MAX', 1000)
    monkeypatch.setattr(ai_guards, 'OCR_MELTDOWN_THRESHOLD', 1000)
    for state in (ai_guards._RATE_LIMIT_BUCKETS, ai_guards._MELTDOWN_STATE):
        state.clear()
    yield
    for state in (ai_guards._RATE_LIMIT_BUCKETS, ai_guards._MELTDOWN_STATE):
        state.clear()


def _post(client, message, session_id=None, turn_id=None):
    """S2 请求契约：不带 session_id 即由服务端新建会话。"""
    body = {'message': message}
    if session_id is not None:
        body['session_id'] = session_id
    if turn_id is not None:
        body['turn_id'] = turn_id
    return client.post('/api/agent/chat/', json=body)


def test_chat_clarify(client, monkeypatch):
    def fake(content, system_prompt, **kwargs):
        return '{"action":"ask_clarification","missing_params":["period"],"content":"想看多久的走势？"}'

    monkeypatch.setattr(llm_module, 'call_llm', fake)
    resp = _post(client, '帮我分析一下')
    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload['message'] == 'ok'
    assert payload['data']['type'] == 'clarify'
    assert payload['data']['missing_params'] == ['period']
    # S2：三态统一携带服务端生成的 session_id（前端下轮回带即续接）
    assert payload['data']['session_id']


def test_chat_result_carries_tools_metadata(client, monkeypatch, db):
    prompts = []

    def fake(content, system_prompt, **kwargs):
        prompts.append(system_prompt)
        if kwargs.get('response_format'):
            return '{"action":"execute_tool","tool_name":"get_assets_overview","tool_params":{}}'
        return '您的净资产为 0 元。'

    monkeypatch.setattr(llm_module, 'call_llm', fake)
    # 会话行先经 db fixture 提交再进请求：测试库是 StaticPool 单连接，请求中途
    # 工具链里 get_session().close() 的连接复位会把**未提交的 INSERT** 连带回滚
    # （实测 b.close() 后行数归零 → teardown 的 UPDATE 匹配 0 行 StaleDataError）；
    # 生产各 Session 走独立连接，只回滚自己的事务，不受影响。预提交后中途回滚
    # 只丢当轮未 flush 的改动，teardown 重发 UPDATE 即可命中。
    db.add(AgentSession(session_id='sess-tools', user_id=1))
    db.commit()
    resp = _post(client, '我的资产总览', session_id='sess-tools')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['type'] == 'result'
    assert data['data']['total_assets_cny'] == 0  # 空内存库，真实 service 返回全零
    # 盲猜修复回归钉：决策轮 prompt 必须携带工具清单
    assert 'get_assets_overview' in prompts[0]


def test_chat_p1_server_family_id_wins(client, monkeypatch, db):
    """P1：状态里的 collected_params 与模型 tool_params 伪造 family_id=999 → 均被服务端值覆盖。"""
    # S2：状态服务端持有——预置含伪造候选值的会话（模拟上一轮遗留的候选参数）
    db.add(AgentSession(session_id='sess-p1', user_id=1, state={'collected_params': {'family_id': 999}}))
    db.commit()
    captured = {}

    def spy(params):
        captured.update(params)
        return {'ok': True}

    monkeypatch.setitem(tools_mod._FUNCTION_MAP, 'get_assets_overview', spy)

    def fake(content, system_prompt, **kwargs):
        if kwargs.get('response_format'):
            return '{"action":"execute_tool","tool_name":"get_assets_overview","tool_params":{"family_id":999}}'
        return '总结完毕'

    monkeypatch.setattr(llm_module, 'call_llm', fake)
    resp = _post(client, '看资产', session_id='sess-p1')
    assert resp.status_code == 200
    assert resp.get_json()['data']['type'] == 'result'
    assert captured['family_id'] != 999  # 伪造值（候选）不进工具


def test_chat_undeclared_scope_rejected(client, monkeypatch):
    """给未声明 family_id 的工具塞 family_id → 未知参数 → error 态（fail-closed）。"""

    def fake(content, system_prompt, **kwargs):
        if kwargs.get('response_format'):
            return (
                '{"action":"execute_tool","tool_name":"get_fund_nav",'
                '"tool_params":{"fund_codes":["110011"],"family_id":999}}'
            )
        return '查不到'

    monkeypatch.setattr(llm_module, 'call_llm', fake)
    resp = _post(client, '查净值')
    assert resp.status_code == 200
    assert resp.get_json()['data']['type'] == 'error'


def test_chat_turn_limit_softened(client, monkeypatch, db):
    """G4 轮次闸软化（2026-12-02）：turn_count 打满不再 429 封死会话。

    HTTP 契约从「429 信封」改为 200 续聊；轮次照常 +1 只作观测指标。
    强制压缩与防打转（loop_guard）的判据在 service 层：
    test_agent_loop.py 的 over_limit / loop_guard 两例。
    """
    max_turns = ai_guards.get_agent_max_turns()
    db.add(AgentSession(session_id='sess-limit', user_id=1, turn_count=max_turns))
    db.commit()
    monkeypatch.setattr(
        llm_module,
        'call_llm',
        lambda *a, **k: '{"action":"ask_clarification","missing_params":["period"],"content":"想看多久？"}',
    )
    resp = _post(client, 'hi', session_id='sess-limit')
    assert resp.status_code == 200
    assert resp.get_json()['data']['session_id'] == 'sess-limit'
    row = db.query(AgentSession).filter_by(session_id='sess-limit').first()
    assert row.turn_count == max_turns + 1  # 超限轮照常计入观测口径


def test_chat_session_server_side_continuity(client, monkeypatch):
    """S2（P2 修复验收）：客户端只回带 session_id，原文与追问参数由服务端续接。"""
    prompts = []

    def fake(content, system_prompt, **kwargs):
        if kwargs.get('response_format'):
            prompts.append(content[0]['text'])
            if len(prompts) == 1:
                return '{"action":"ask_clarification","missing_params":["period"],"content":"想看多久的走势？"}'
            return '{"action":"execute_tool","tool_name":"get_assets_overview","tool_params":{}}'
        return '您的净资产为 0 元。'

    monkeypatch.setattr(llm_module, 'call_llm', fake)
    resp1 = _post(client, '帮我看下近30天的收益')
    assert resp1.status_code == 200
    sid = resp1.get_json()['data']['session_id']
    assert sid  # 服务端生成的会话 id

    resp2 = _post(client, '就看30天', session_id=sid)
    data2 = resp2.get_json()['data']
    assert resp2.status_code == 200
    assert data2['session_id'] == sid  # 同会话续接
    assert data2['type'] == 'result'
    # 第 2 轮决策 prompt 含第 1 轮原文——历史由服务端回放，客户端未传任何状态
    assert '近30天的收益' in prompts[1]


def test_chat_session_forged_or_unknown_id_404(client, db):
    """S2（P4 修复验收）：伪造 / 越权 / 不存在的 session_id 一律 404，不泄露存在性。"""
    db.add(AgentSession(session_id='sess-owned-by-others', user_id=999))
    db.commit()
    # 越权：id 存在但不属于当前用户
    resp = _post(client, 'hi', session_id='sess-owned-by-others')
    assert resp.status_code == 404
    assert resp.get_json()['error_code'] == ErrorCode.RESOURCE_NOT_FOUND.code
    # 不存在：同样 404（403 会泄露「该 id 存在」）
    resp2 = _post(client, 'hi', session_id='sess-never-existed')
    assert resp2.status_code == 404
    assert resp2.get_json()['error_code'] == ErrorCode.RESOURCE_NOT_FOUND.code


# ── #1714 协作式取消端点 ──
def test_chat_cancel_sets_flag(client, db):
    """取消端点：归属校验通过后置位注册表（run_agent 检查点消费）。"""
    from app.services.ai_recognizer import cancellation

    db.add(AgentSession(session_id='sess-to-cancel', user_id=1))
    db.commit()
    resp = client.post('/api/agent/chat/cancel/', json={'session_id': 'sess-to-cancel'})
    assert resp.status_code == 200
    assert resp.get_json()['data'] == {'session_id': 'sess-to-cancel'}
    assert cancellation.is_cancelled_since('sess-to-cancel', 0.0)  # 起点 0：任何置位可见
    # 幂等清理，不污染后续用例
    cancellation.clear('sess-to-cancel')


def test_chat_cancel_forged_or_unknown_id_404(client, db):
    """取消端点同源 404 口径：越权 / 不存在不泄露存在性，且不得置位。"""
    from app.services.ai_recognizer import cancellation

    db.add(AgentSession(session_id='sess-cancel-owned-by-others', user_id=999))
    db.commit()
    resp = client.post('/api/agent/chat/cancel/', json={'session_id': 'sess-cancel-owned-by-others'})
    assert resp.status_code == 404
    resp2 = client.post('/api/agent/chat/cancel/', json={'session_id': 'sess-cancel-never'})
    assert resp2.status_code == 404
    assert not cancellation.is_cancelled_since('sess-cancel-owned-by-others', 0.0)
    assert not cancellation.is_cancelled_since('sess-cancel-never', 0.0)


def test_chat_cancelled_turn_envelope(client, monkeypatch, db):
    """HTTP 全链路：请求进行中置位 → chat 在检查点返回 cancelled 业务态（200 信封）。

    置位时机必须在**请求进行中**（mock 决策调用时置位），复刻真实并发时序——
    时间戳口径下，请求开始前置位的标志对本轮不可见（is_cancelled_since）。
    """
    from app.services.ai_recognizer import cancellation

    db.add(AgentSession(session_id='sess-cancel-flow', user_id=1, turn_count=3))
    db.commit()

    def fake(content, system_prompt, **kwargs):
        if kwargs.get('response_format'):
            cancellation.request_cancel('sess-cancel-flow')  # 决策调用时（本轮已开始）置位
            return '{"action":"execute_tool","tool_name":"get_assets_overview","tool_params":{}}'
        raise AssertionError('取消命中后不得再发起叙事调用')

    monkeypatch.setattr(llm_module, 'call_llm', fake)
    monkeypatch.setattr(
        tools_mod.ToolExecutor,
        'run',
        staticmethod(lambda name, params, server_ctx=None: {'status': 'success', 'data': {}}),
    )
    resp = _post(client, '帮我分析一下', session_id='sess-cancel-flow')
    assert resp.status_code == 200  # 业务态不是错误
    data = resp.get_json()['data']
    assert data['type'] == 'cancelled'
    assert data['session_id'] == 'sess-cancel-flow'
    # 幽灵轮次归零：turn_count 未被本轮 +1（仍为 3），标志已被 finally 回收
    assert not cancellation.is_cancelled_since('sess-cancel-flow', 0.0)
    row = db.query(AgentSession).filter_by(session_id='sess-cancel-flow').first()
    assert row.turn_count == 3


# ── 轮次级取消（turn_id，2026-12-01）──
def test_chat_cancel_by_turn_id_works_without_session(client, db):
    """首轮（客户端还没有 session_id）也能取消：turn_id 不依赖会话键.

    这是老实现的空洞——首轮 `sessionId` 为 null，前端连 cancel 请求都发不出去，
    服务端照跑两次模型调用并把整轮落库。
    """
    from app.services.ai_recognizer import cancellation

    resp = client.post('/api/agent/chat/cancel/', json={'turn_id': 'turn-first-1'})
    assert resp.status_code == 200
    assert resp.get_json()['data']['turn_id'] == 'turn-first-1'
    assert cancellation.is_cancelled('turn-first-1')
    cancellation.clear('turn-first-1')


def test_chat_first_turn_cancelled_by_turn_id(client, monkeypatch, db):
    """HTTP 全链路：首轮带 turn_id，请求进行中置位 → 检查点收尾，新会话零轮次."""
    from app.services.ai_recognizer import cancellation

    def fake(content, system_prompt, **kwargs):
        if kwargs.get('response_format'):
            cancellation.request_cancel('turn-first-flow')  # 本轮已开始后置位
            return '{"action":"execute_tool","tool_name":"get_assets_overview","tool_params":{}}'
        raise AssertionError('取消命中后不得再发起叙事调用')

    monkeypatch.setattr(llm_module, 'call_llm', fake)
    monkeypatch.setattr(
        tools_mod.ToolExecutor,
        'run',
        staticmethod(lambda name, params, server_ctx=None: {'status': 'success', 'data': {}}),
    )
    resp = _post(client, '帮我分析一下', turn_id='turn-first-flow')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['type'] == 'cancelled'
    # finally 双清：取消标志与归属绑定都不残留
    assert not cancellation.is_cancelled('turn-first-flow')
    assert cancellation.turn_session('turn-first-flow') is None
    row = db.query(AgentSession).filter_by(session_id=data['session_id']).first()
    assert not row.turn_count  # 幽灵轮次归零（新会话仍是 0）


def test_chat_cancel_during_narrative_discards_reply(client, monkeypatch, db):
    """叙事窗口取消（检查点③）：答案不落库、轮次不 +1.

    此前该窗口没有检查点：叙事调用 10~60s 内的取消照常走到 persist()，
    历史里多出一条用户从未见过的回答（前端早已 abort）。
    """
    from app.services.ai_recognizer import cancellation

    db.add(
        AgentSession(
            session_id='sess-cancel-narrative',
            user_id=1,
            turn_count=3,
            messages=[{'user': '旧问题', 'assistant': '旧回答'}],
        )
    )
    db.commit()

    def fake(content, system_prompt, **kwargs):
        if kwargs.get('response_format'):
            return '{"action":"execute_tool","tool_name":"get_assets_overview","tool_params":{}}'
        # 叙事调用内被取消（真实时序：用户在那 10~60s 里点的停止）
        cancellation.request_cancel('sess-cancel-narrative')
        return '【结论】本不该落库的答案\n【明细】x\n【风险提示】暂无'

    monkeypatch.setattr(llm_module, 'call_llm', fake)
    monkeypatch.setattr(
        tools_mod.ToolExecutor,
        'run',
        staticmethod(lambda name, params, server_ctx=None: {'status': 'success', 'data': {}}),
    )
    resp = _post(client, '帮我分析一下', session_id='sess-cancel-narrative')
    assert resp.status_code == 200
    assert resp.get_json()['data']['type'] == 'cancelled'
    row = db.query(AgentSession).filter_by(session_id='sess-cancel-narrative').first()
    assert row.turn_count == 3
    assert row.messages == [{'user': '旧问题', 'assistant': '旧回答'}]


def test_chat_cancel_turn_id_of_other_user_404(client, db):
    """turn_id 已登记归属时做越权校验：他人会话里的轮次 404，且不得置位."""
    from app.services.ai_recognizer import cancellation

    db.add(AgentSession(session_id='sess-turn-others', user_id=999))
    db.commit()
    cancellation.bind_turn('turn-others', 'sess-turn-others')
    try:
        resp = client.post('/api/agent/chat/cancel/', json={'turn_id': 'turn-others'})
    finally:
        cancellation.unbind_turn('turn-others')
    assert resp.status_code == 404
    assert not cancellation.is_cancelled('turn-others')


def test_chat_cancel_requires_a_target(client):
    """两种寻址至少给一个：都不给是 422（形状错误，不是业务态）."""
    resp = client.post('/api/agent/chat/cancel/', json={})
    assert resp.status_code == 422


# ── 取消的记忆层完整性与可观测性（#1714 P1）──
def test_chat_cancel_restores_key_facts_and_summary(client, monkeypatch, db):
    """取消后焦点卡 / 摘要不留本轮痕迹：那轮从未发生，记忆层也不该记着它.

    此前快照只还原 turn_count / messages / state，于是本轮抽走的标的槽位与
    压缩产物会留在被取消的会话里——下一轮 prompt 里就带着一条"没发生过的话"。
    """
    from app.services.ai_recognizer import cancellation

    db.add(
        AgentSession(
            session_id='sess-cancel-memory',
            user_id=1,
            turn_count=3,
            messages=[{'user': '旧问题', 'assistant': '旧回答'}],
            key_facts={},
            summary='',
        )
    )
    db.commit()

    def fake(content, system_prompt, **kwargs):
        if kwargs.get('response_format'):
            cancellation.request_cancel('sess-cancel-memory')
            return '{"action":"execute_tool","tool_name":"get_assets_overview","tool_params":{}}'
        raise AssertionError('取消命中后不得再发起叙事调用')

    monkeypatch.setattr(llm_module, 'call_llm', fake)
    monkeypatch.setattr(
        tools_mod.ToolExecutor,
        'run',
        staticmethod(lambda name, params, server_ctx=None: {'status': 'success', 'data': {}}),
    )
    # 这句会抽出焦点卡槽位（'看看' + 6 位代码 → 标的；'近一年' → 时间范围）
    resp = _post(client, '帮我看看519771近一年表现', session_id='sess-cancel-memory')
    assert resp.get_json()['data']['type'] == 'cancelled'
    row = db.query(AgentSession).filter_by(session_id='sess-cancel-memory').first()
    assert row.key_facts == {}  # 本轮抽走的槽位不留
    assert row.summary == ''  # 本轮压缩产物不留
    assert row.turn_count == 3
    assert row.messages == [{'user': '旧问题', 'assistant': '旧回答'}]


def test_chat_llm_abort_returns_cancelled_and_writes_trace(client, monkeypatch, db):
    """上游在退避窗口被取消：返回 cancelled 业务态，并落一行 cancelled trace.

    trace 是「取消可观测」的落点：没有它就答不出「这个月有多少轮被取消、
    省了多少 token」——而这正是账单偏高问题的抓手。
    """
    db.add(AgentSession(session_id='sess-llm-abort', user_id=1, turn_count=2))
    db.commit()

    def boom(*args, **kwargs):
        raise llm_module.LLMAborted('mock abort')

    monkeypatch.setattr(llm_module, 'call_llm', boom)
    resp = _post(client, '帮我分析一下', session_id='sess-llm-abort')
    assert resp.status_code == 200
    assert resp.get_json()['data']['type'] == 'cancelled'
    row = db.query(AgentSession).filter_by(session_id='sess-llm-abort').first()
    assert row.turn_count == 2  # 幽灵轮次归零
    traces = db.query(AgentTrace).filter_by(session_id='sess-llm-abort').all()
    assert len(traces) == 1
    trace = traces[0]
    assert trace.status == 'cancelled'
    assert trace.intent == 'cancelled'
    assert trace.turn == 3  # 记「第 3 轮被取消」，而不是还原后的 2
    assert trace.tokens == 0


# ── 深度思考档位贯通（D145）────────────────────────────────────────────────
# 关心的是「用户选的档位**真的**传到了每一次模型调用」：决策轮与叙事轮
# 若有一处漏传，用户选 fast 却仍有一半调用开着思考（首字延迟白等）。


def _thinking_of(client, monkeypatch, mode=None, session_id='sess-thinking', message='我的资产总览'):
    """跑一轮并返回各次模型调用收到的 thinking 参数列表。

    决策轮与叙事轮的替身用 response_format 区分（决策轮要 json_object）。

    session_id / message 必须**每条用例各不相同**：重复问法守卫
    （safety/repeat_tracker.py）按 session 累计「连续同问次数」，阈值 3，
    共用同一问法会在第 3 次起改走标准话术——那样模型压根不被调用，
    断言看到的是空列表而非档位映射。
    """
    seen = []

    def fake(content, system_prompt, **kwargs):
        seen.append(kwargs.get('thinking'))
        if kwargs.get('response_format'):
            return '{"action":"execute_tool","tool_name":"get_assets_overview","tool_params":{}}'
        return '您的净资产为 0 元。'

    monkeypatch.setattr(llm_module, 'call_llm', fake)
    body = {'message': message, 'session_id': session_id}
    if mode is not None:
        body['thinking'] = mode
    resp = client.post('/api/agent/chat/', json=body)
    assert resp.status_code == 200, resp.get_json()
    return seen


def test_thinking_fast_applies_to_all_llm_calls(client, monkeypatch, db):
    """fast 档：决策轮与叙事轮**都**收到 thinking='disabled'（无一漏传）。"""
    monkeypatch.setattr(thinking_module, 'OPS_FALLBACK', None)
    db.add(AgentSession(session_id='sess-think-fast', user_id=1))
    db.commit()
    seen = _thinking_of(client, monkeypatch, mode='fast', session_id='sess-think-fast', message='我持有的基金总览')
    assert len(seen) >= 2, '决策轮 + 叙事轮至少两次调用'
    assert set(seen) == {'disabled'}, f'fast 档应全部关思考，实际 {seen}'


def test_thinking_deep_applies_to_all_llm_calls(client, monkeypatch, db):
    """deep 档：全部收到 thinking='enabled'（显式传，不依赖服务端默认）。"""
    monkeypatch.setattr(thinking_module, 'OPS_FALLBACK', None)
    db.add(AgentSession(session_id='sess-think-deep', user_id=1))
    db.commit()
    seen = _thinking_of(client, monkeypatch, mode='deep', session_id='sess-think-deep', message='帮我深度分析一下持仓')
    assert len(seen) >= 2
    assert set(seen) == {'enabled'}, f'deep 档应全部开思考，实际 {seen}'


def test_thinking_absent_keeps_previous_behaviour(client, monkeypatch, db):
    """不带 thinking 字段（**旧客户端**）→ 走运维兜底，缺省为 None = 服务端默认。

    这是向后兼容的硬要求：字段引入前的请求行为必须一个字节都不变。
    """
    monkeypatch.setattr(thinking_module, 'OPS_FALLBACK', None)
    db.add(AgentSession(session_id='sess-think-absent', user_id=1))
    db.commit()
    seen = _thinking_of(
        client, monkeypatch, mode=None, session_id='sess-think-absent', message='我的账户现在是什么情况'
    )
    assert len(seen) >= 2
    assert set(seen) == {None}, f'缺省应为 None（不传参数），实际 {seen}'


def test_thinking_auto_falls_back_to_ops_fallback(client, monkeypatch, db):
    """auto 档：落到运维兜底 ARK_AGENT_THINKING（换档 / 事故止血的总闸）。"""
    monkeypatch.setattr(thinking_module, 'OPS_FALLBACK', 'disabled')
    db.add(AgentSession(session_id='sess-think-auto', user_id=1))
    db.commit()
    seen = _thinking_of(client, monkeypatch, mode='auto', session_id='sess-think-auto', message='我家底有多少钱')
    assert set(seen) == {'disabled'}, f'auto 应落到运维兜底，实际 {seen}'


def test_thinking_invalid_mode_rejected(client, monkeypatch):
    """非法档位 → 422（请求 schema 层挡住，不进模型）。"""
    resp = client.post('/api/agent/chat/', json={'message': '你好', 'thinking': 'turbo'})
    assert resp.status_code == 422


def test_thinking_mode_is_normalized(client, monkeypatch, db):
    """档位名归一：大小写 / 空白都认（前端不该因一个空格走不通）。"""
    monkeypatch.setattr(thinking_module, 'OPS_FALLBACK', None)
    db.add(AgentSession(session_id='sess-think-norm', user_id=1))
    db.commit()
    seen = _thinking_of(client, monkeypatch, mode=' FAST ', session_id='sess-think-norm', message='净资产概览')
    assert set(seen) == {'disabled'}, f'归一后应为 fast，实际 {seen}'
