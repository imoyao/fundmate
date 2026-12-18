# -*- coding: utf-8 -*-
"""跨会话长期记忆（D149）的回归网。

与 ``test_agent_memory.py`` 的分工：那个文件测**会话内**三层（摘要/原文/关键卡），
本文件测**跨会话**偏好层（agent_memory）。两者名字相近但对象完全不同。

覆盖四类判据，每条都能在实现退化时转红：

1. 抽取「宁缺勿错」：评价句 / 提问句不得被当成偏好；
2. 合规分路：禁令可写（不过 filter_output），断言式自述被拒（过 filter_output）；
3. 作用域：A 的记忆不进 B 的 prompt；离线无 DB 不抛异常；
4. 接线顺序：写 → 读 → 注入，同一轮生效；记忆不进工具参数。
"""

import json

from app.domains.agent.models import AgentMemory, AgentSession
from app.services.ai_recognizer import agent_loop, agent_memory, guards
from app.services.ai_recognizer import llm as llm_mod

CLARIFY = '{"action":"ask_clarification","missing_params":["period"],"content":"想看多久？"}'


def _install_spy(monkeypatch, prompts):
    """决策 prompt 全量入列；不触网。"""

    def fake(content, system_prompt, **kwargs):
        prompts.append(content[0]['text'])
        return CLARIFY

    monkeypatch.setattr(llm_mod, 'call_llm', fake)


# ── 1. 抽取规则：宁缺勿错 ─────────────────────────────────────────────────────


def test_extract_style_requires_imperative_cue():
    assert agent_memory.extract_explicit('以后回答简洁点') == [('answer_style', 'concise')]
    assert agent_memory.extract_explicit('详细点') == [('answer_style', 'detailed')]
    # 评价句不是指令：它说的是「这段文字怎么样」，不是「以后怎么答」
    assert agent_memory.extract_explicit('这个报告很简洁') == []


def test_extract_focus_requires_cue():
    assert agent_memory.extract_explicit('我更关心回撤') == [('focus_dimension', 'drawdown')]
    # 无 cue 的陈述不落库（「回撤好大」是感慨，不是偏好）
    assert agent_memory.extract_explicit('回撤好大') == []


def test_extract_ignore_remember_not():
    """「我不记得了」是提问，不是要我们记东西——字面是「记得」也不行。"""
    assert agent_memory.extract_explicit('我不记得了') == []


def test_extract_avoid_topic_from_negation():
    assert agent_memory.extract_explicit('以后不要给我推荐基金') == [('avoid_topics', '推荐基金')]
    assert agent_memory.extract_explicit('别预测涨跌') == [('avoid_topics', '预测涨跌')]


def test_extract_avoid_topic_skips_self_profile():
    """带「记住」的禁令仍是禁令：不能同时落 avoid_topics 与 self_profile。"""
    assert agent_memory.extract_explicit('记住：以后不要推荐基金') == [('avoid_topics', '推荐基金')]


def test_extract_self_profile_skips_preference_sentence():
    """「记住我关心回撤」是偏好，不是自我介绍——已被偏好规则吃掉就不再当自述。"""
    assert agent_memory.extract_explicit('记住我关心回撤') == [('focus_dimension', 'drawdown')]
    assert agent_memory.extract_explicit('记住：我做外贸') == [('self_profile', '我做外贸')]


# ── 2. 白名单 / 合规分路 ────────────────────────────────────────────────────


def test_normalize_whitelist_and_enum():
    assert agent_memory.normalize('answer_style', 'concise') == 'concise'
    assert agent_memory.normalize('answer_style', 'verbose') is None  # 枚举外
    assert agent_memory.normalize('account_id', '3') is None  # 白名单外（D124：标识符不入记忆）
    assert agent_memory.normalize('self_profile', '   ') is None


def test_normalize_list_key_dedup_and_cap():
    raw = json.dumps(['推荐基金', '推荐基金', 'x' * 100], ensure_ascii=False)
    out = json.loads(agent_memory.normalize('avoid_topics', raw))
    assert out == ['推荐基金', 'x' * agent_memory.AVOID_TOPIC_CAP]


def test_avoid_topic_negation_is_writable(db):
    """回归本设计最容易踩的坑：禁令与违规主张字面相同、语义相反。

    若 ``avoid_topics`` 也过 ``filter_output``，用户最该被记住的那条约束反而写不进去。
    """
    written = agent_memory.apply_explicit(db, 1, '以后不要给我推荐基金')
    assert written == ['avoid_topics']
    row = db.query(AgentMemory).filter_by(user_id=1, key='avoid_topics').one()
    assert json.loads(row.value) == ['推荐基金']


def test_self_profile_rejects_prediction(db):
    """自由文本是唯一能携带断言的入口，必须过 filter_output。"""
    written = agent_memory.apply_explicit(db, 1, '记住：XX基金明年必涨')
    assert written == []
    assert db.query(AgentMemory).filter_by(user_id=1, key='self_profile').count() == 0


def test_self_profile_accepts_benign_text(db):
    written = agent_memory.apply_explicit(db, 1, '记住：我做外贸，收入不稳定')
    assert written == ['self_profile']


# ── 3. 渲染与作用域 ─────────────────────────────────────────────────────────


def test_render_empty_when_no_rows():
    assert agent_memory.render([]) == ''


def test_render_cap_drops_whole_item():
    """超上限时整条丢弃，不留半条——半条「避免话题=推荐基」比没有更坏。

    用脏数据（绕过 normalize 的 400 字）构造超限，因为正常写入路径本身有 120 字上限。
    """
    rows = [
        AgentMemory(user_id=1, key='answer_style', value='concise'),
        AgentMemory(user_id=1, key='self_profile', value='长' * 600),
        AgentMemory(user_id=1, key='avoid_topics', value=json.dumps(['推荐基金'], ensure_ascii=False)),
    ]
    out = agent_memory.render(rows)

    assert len(out) <= agent_memory.MEMORY_CAP
    assert '回答风格=简洁' in out
    assert '避免话题=推荐基金' in out  # 排在超限条目之前，正常保留
    assert '长' not in out  # 超限条目整条丢弃（不留半条）
    assert out.count('；') == 1  # 顺序稳定：断在 self_profile，不再往后拼


def test_load_scoped_by_user(db):
    agent_memory.apply_explicit(db, 1, '以后回答简洁点')
    agent_memory.apply_explicit(db, 2, '我更关心回撤')
    assert [r.key for r in agent_memory.load_active(db, 1)] == ['answer_style']
    assert [r.key for r in agent_memory.load_active(db, 2)] == ['focus_dimension']


def test_list_for_user_deserializes_list_value(db):
    agent_memory.apply_explicit(db, 1, '以后不要给我推荐基金')
    item = agent_memory.list_for_user(db, 1)[0]
    assert item['key'] == 'avoid_topics'
    assert item['value'] == ['推荐基金']  # 前端拿到的是数组，不是 JSON 文本
    assert item['label'] == '避免话题'


def test_delete_owned_scoped(db):
    agent_memory.apply_explicit(db, 1, '以后回答简洁点')
    memory_id = db.query(AgentMemory).filter_by(user_id=1).one().id
    agent_memory.delete_owned(db, memory_id=memory_id, user_id=1)
    assert db.query(AgentMemory).count() == 0


def test_clear_returns_count(db):
    agent_memory.apply_explicit(db, 1, '以后回答简洁点')
    agent_memory.apply_explicit(db, 1, '我更关心回撤')
    assert agent_memory.clear(db, user_id=1) == 2


# ── 4. 接线：写 → 读 → 注入 ──────────────────────────────────────────────────


def test_explicit_write_effective_same_turn(db, monkeypatch):
    """「记住…，帮我看下」必须本轮就生效——先写后读，顺序不能反。"""
    monkeypatch.setattr(guards, 'AGENT_MAX_TURNS', 10)
    prompts = []
    _install_spy(monkeypatch, prompts)
    session = AgentSession(session_id='ltm-same-turn', user_id=1)
    db.add(session)
    db.flush()

    agent_loop.run_agent('以后回答简洁点，帮我看下账户', session)

    assert '用户长期偏好' in prompts[-1]
    assert '回答风格=简洁' in prompts[-1]


def test_prompt_order_key_facts_before_memory(db, monkeypatch):
    """顺序：焦点卡 → 长期记忆 → 摘要；当前提问永远压过记忆。"""
    prompts = []
    _install_spy(monkeypatch, prompts)
    session = AgentSession(session_id='ltm-order', user_id=1, summary='早前轮次摘要X')
    db.add(session)
    db.flush()

    agent_loop.run_agent('以后回答简洁点，帮我看看 110011 近一年表现', session)

    prompt = prompts[-1]
    assert '关键信息卡' in prompt
    assert '会话滚动摘要' in prompt
    assert prompt.index('关键信息卡') < prompt.index('用户长期偏好')
    assert prompt.index('用户长期偏好') < prompt.index('会话滚动摘要')
    assert '以本轮为准' in prompt  # 冲突裁决写进文案，不只写在注释里


def test_memory_never_in_collected_params(db, monkeypatch):
    prompts = []
    _install_spy(monkeypatch, prompts)
    session = AgentSession(session_id='ltm-params', user_id=1)
    db.add(session)
    db.flush()

    agent_loop.run_agent('以后回答简洁点，帮我看下账户', session)

    collected = json.dumps(session.state.get('collected_params', {}), ensure_ascii=False)
    assert '简洁' not in collected
    assert '用户长期偏好' not in collected


def test_offline_session_without_db_is_noop(monkeypatch):
    """离线直调（object_session 为 None）必须静默跳过，与 _write_trace 同口径。"""
    prompts = []
    _install_spy(monkeypatch, prompts)
    session = AgentSession(session_id='ltm-offline', user_id=1)

    out = agent_loop.run_agent('以后回答简洁点', session)

    assert out['type'] == 'clarify'
    assert '用户长期偏好' not in prompts[-1]


def test_delete_removes_from_next_prompt(db, monkeypatch):
    prompts = []
    _install_spy(monkeypatch, prompts)
    session = AgentSession(session_id='ltm-delete', user_id=1)
    db.add(session)
    db.flush()

    agent_loop.run_agent('以后回答简洁点', session)
    assert '回答风格=简洁' in prompts[-1]

    agent_memory.clear(db, user_id=1)
    agent_loop.run_agent('再帮我看看账户', session)
    assert '用户长期偏好' not in prompts[-1]


def test_prompt_length_bounded_with_memory(db, monkeypatch):
    """注入层有自己的硬上限：塞满记忆后 prompt 仍不随条目数增长而失控。"""
    bound = (
        agent_loop.HARD_RAW_CAP * 2 * agent_loop.TURN_SIDE_CAP
        + agent_loop.SUMMARY_CAP
        + agent_loop.KEY_FACTS_CAP
        + agent_memory.MEMORY_CAP
        + 1500
    )
    prompts = []
    _install_spy(monkeypatch, prompts)
    # #3749：这些"别推荐/别预测"问法现在放行到模型（不再硬拦），假模型每次都返回
    # 同一 CLARIFY 会触发 loop_guard 空转保护——本测只验 prompt 上限，抬高指纹阈值。
    from app.services.ai_recognizer import loop_guard as lg

    monkeypatch.setattr(lg, 'FP_STREAK_LIMIT', 99)
    monkeypatch.setattr(lg, 'CLAR_STREAK_LIMIT', 99)
    session = AgentSession(session_id='ltm-bound', user_id=1)
    db.add(session)
    db.flush()

    for text in ('以后不要给我推荐基金', '以后不要给我推荐股票', '别预测涨跌') * 2:
        agent_loop.run_agent(text, session)

    assert all(len(p) <= bound for p in prompts)
    assert all('避免话题=' in p for p in prompts)
