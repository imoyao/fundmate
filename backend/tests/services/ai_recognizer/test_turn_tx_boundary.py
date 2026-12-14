# -*- coding: utf-8 -*-
"""单轮事务边界（2026-12-09）：写锁不得跨模型调用。

为什么要有这组用例
------------------
本机 SQLite 的写事务是 ``BEGIN IMMEDIATE``（``core/db_factory.py``）——**一开始
就拿写锁**。而 ``run_agent`` 一轮要跑 1~N 次模型调用（真机实测 34s/次）。只要
「本轮开始」的写攒到轮末才提交，这 30s+ 里整库只有一个写者能活：工具自己的会话、
token 记账、浏览器里任何写操作都会排队到 ``busy_timeout=30s`` 后报
``database is locked``。

2026-12-09 真机就是这个形态：``get_portfolio_vs_benchmark`` 两次各等 33s 前后
失败（``elapsed=34.41s`` / ``33.08s``，而 ``connect_args.timeout`` 正是 30），
且重试**必然**失败——持锁者就是发起这轮对话的请求自己。

三条判据（缺一不可）
--------------------
1. 模型调用的那一刻，另一条连接必须能立刻写成功；
2. 不传 checkpoint 时锁仍被握到轮末——把「问题真实存在」也钉住，免得有人删掉
   checkpoint 之后看着「用例全绿」以为没问题；
3. 中途提交过的「本轮开始」状态，取消后必须写回轮值（取消语义靠写回，不靠回滚）。
"""

from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.database import Base
from app.domains.agent.models import AgentMemory, AgentSession, AgentTrace
from app.services.ai_recognizer import agent_loop, cancellation, guards
from app.services.ai_recognizer import llm as llm_mod

CLARIFY = '{"action":"ask_clarification","missing_params":[],"content":"想看多久？"}'

# 探针连接等锁的上限：真实生产是 30s，这里压到 0.5s（失败也要快，别把 CI 拖成分钟级）。
# 它不是「余量」而是判据的一部分——解锁后写一行是毫秒级，0.5s 已经宽了两个数量级。
_PROBE_TIMEOUT = 0.5


def _engine(tmp_path):
    """文件库（跨连接共享）+ 复刻生产的 BEGIN IMMEDIATE / WAL。

    只建需要的三张表：agent_session / agent_trace / agent_memory。``agent_memory``
    的 FK 指向 ``users`` 而这里不建（SQLite 的 DDL 允许引用不存在的表，且本引擎
    不开 ``PRAGMA foreign_keys``），避开了为一条探针拉整张用户表。
    """
    engine = create_engine(
        f'sqlite:///{tmp_path / "tx.db"}',
        connect_args={'timeout': _PROBE_TIMEOUT, 'check_same_thread': False},
    )

    @event.listens_for(engine, 'connect')
    def _pragmas(dbapi_connection, _record):
        dbapi_connection.isolation_level = 'IMMEDIATE'  # 与 core/db_factory.py 同款
        cursor = dbapi_connection.cursor()
        cursor.execute('PRAGMA journal_mode=WAL;')
        cursor.close()

    Base.metadata.create_all(
        engine,
        tables=[AgentSession.__table__, AgentTrace.__table__, AgentMemory.__table__],
    )
    with engine.begin() as conn:
        conn.exec_driver_sql('CREATE TABLE probe_writes (id INTEGER PRIMARY KEY, note TEXT)')
    return engine


def _probe_write(engine) -> None:
    """另开一条连接写一行；写锁仍被占着时按 timeout 抛 ``database is locked``。"""
    other = Session(bind=engine)
    try:
        other.execute(text("INSERT INTO probe_writes (note) VALUES ('probe')"))
        other.commit()
    finally:
        other.close()


def _llm_that_probes(engine, probes: dict):
    """模型调用替身：在「上游正在算」的那一刻探一次写锁（真实故障就是在这里发生的）。"""

    def fake(content, system_prompt, **kwargs):
        if not probes.get('done'):
            probes['done'] = True
            try:
                _probe_write(engine)
                probes['ok'] = True
            except OperationalError as e:  # 记下来断言，不 raise——别改变被测算的控制流
                probes['ok'] = False
                probes['error'] = str(e)
        return CLARIFY

    return fake


def test_checkpoint_releases_write_lock_before_llm(tmp_path, monkeypatch):
    """checkpoint 之后（模型调用期间）另一条连接必须能写。

    反向验证：删掉 agent_loop 里那个「记忆写之后、压缩之前」的 ``checkpoint()`` 调用，
    本用例转红（probe 等满 0.5s 后 locked）——2026-12-09 的现场正是这个红。
    """
    engine = _engine(tmp_path)
    db = Session(bind=engine)
    monkeypatch.setattr(guards, 'AGENT_MAX_TURNS', 10)
    probes: dict = {}
    monkeypatch.setattr(llm_mod, 'call_llm', _llm_that_probes(engine, probes))

    session = AgentSession(session_id='tx-lock', user_id=1)
    db.add(session)
    db.flush()  # 模拟 load_or_create：INSERT 已发出、**尚未提交**（写锁此刻就在手里）

    out = agent_loop.run_agent('以后回答简洁点，帮我看下账户', session, checkpoint=db.commit)
    db.commit()  # 模拟边界：本轮其余写（trace / 原文回填）在轮末一次短提交

    assert out['type'] == 'clarify'
    assert probes.get('ok') is True, f'模型调用期间仍抢不到写锁：{probes.get("error")}'
    # 顺带钉住「提交的是本轮开始的写」：模型调用时库里已经是 turn_count=1
    fresh = Session(bind=engine)
    row = fresh.query(AgentSession).filter_by(session_id='tx-lock').one()
    assert row.turn_count == 1
    fresh.close()


def test_without_checkpoint_write_lock_is_held_to_turn_end(tmp_path, monkeypatch):
    """不传 checkpoint 时锁握到轮末——旧行为，也是上面那条用例的存在理由。

    它是**对照**，不是在为旧行为背书：只要有人把 checkpoint 从调用方摘掉，
    ``test_checkpoint_releases_write_lock_before_llm`` 会先红，这条告诉你红的原因。
    """
    engine = _engine(tmp_path)
    db = Session(bind=engine)
    monkeypatch.setattr(guards, 'AGENT_MAX_TURNS', 10)
    probes: dict = {}
    monkeypatch.setattr(llm_mod, 'call_llm', _llm_that_probes(engine, probes))

    session = AgentSession(session_id='tx-nolock', user_id=1)
    db.add(session)
    db.flush()

    agent_loop.run_agent('以后回答简洁点，帮我看下账户', session)  # 不给 checkpoint
    db.commit()

    assert probes.get('ok') is False
    assert 'locked' in probes.get('error', '')


def test_cancel_after_midturn_commit_writes_back_snapshot(tmp_path, monkeypatch):
    """中途已提交过「本轮开始」的状态，取消后必须写回原值（该轮从未发生）。

    checkpoint 之后本轮开始写已经落库（turn_count 4 + 一条占位消息）。取消时
    ``restore_session`` 把内存还原成快照，边界再提交一次即把库里的值 UPDATE 回
    原值——这正是 ``restore_session`` docstring 说的第二条路径。
    """
    engine = _engine(tmp_path)
    db = Session(bind=engine)
    monkeypatch.setattr(guards, 'AGENT_MAX_TURNS', 10)
    monkeypatch.setattr(llm_mod, 'call_llm', lambda *a, **k: CLARIFY)

    session = AgentSession(
        session_id='tx-cancel',
        user_id=1,
        turn_count=3,
        messages=[{'user': '旧问', 'assistant': '旧答'}],
    )
    db.add(session)
    db.commit()

    # 决策轮之前就置位取消：检查点①落在 checkpoint 之后，覆盖「先提交、后取消」
    monkeypatch.setattr(cancellation, 'is_cancelled_since', lambda session_id, since=None: True)
    out = agent_loop.run_agent('分析一下账户', session, checkpoint=db.commit)
    db.commit()

    assert out['type'] == 'cancelled'
    fresh = Session(bind=engine)
    row = fresh.query(AgentSession).filter_by(session_id='tx-cancel').one()
    assert row.turn_count == 3, '取消后轮次必须回到轮前（中途提交不能变成既成事实）'
    assert row.messages == [{'user': '旧问', 'assistant': '旧答'}], '取消轮不能留下占位消息'
    fresh.close()
