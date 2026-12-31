# -*- coding: utf-8 -*-
"""GET /api/agent/sessions/{id}/traces/ HTTP 层测试（D176 历史回放最小闭环）。

判据：只回本人会话；按时间正序；字段是脱敏后的 trace 投影（不含返回值）；
越权 / 不存在一律 404，不泄露会话是否存在。
"""

from app.domains.agent.models import AgentSession, AgentTrace


def _seed(db, session_id, user_id=1, turns=(1, 2)):
    db.add(
        AgentSession(
            session_id=session_id,
            user_id=user_id,
            goal='',
            title='',
            messages=[],
            turn_count=len(turns),
            state={},
            summary='',
            key_facts={},
        )
    )
    for i, turn in enumerate(turns):
        db.add(
            AgentTrace(
                session_id=session_id,
                turn=turn,
                intent='execute_tool',
                tool_name='get_fund_profile' if i == 0 else 'get_fund_performance',
                tool_params={'code': '005827', 'token': '***'},
                latency_ms=120 + i,
                tokens=800 + i,
                status='result',
                blocked=False,
                guard_hits=[],
            )
        )
    db.commit()


def test_traces_returns_own_timeline_in_order(client, db):
    _seed(db, 'mine-trace')
    _seed(db, 'others-trace', user_id=999)

    resp = client.get('/api/agent/sessions/mine-trace/traces/')
    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload['message'] == 'ok'
    rows = payload['data']
    assert [r['turn'] for r in rows] == [1, 2]
    assert [r['tool_name'] for r in rows] == ['get_fund_profile', 'get_fund_performance']
    assert set(rows[0]) == {
        'id',
        'turn',
        'intent',
        'tool_name',
        'tool_params',
        'latency_ms',
        'tokens',
        'status',
        'blocked',
        'guard_hits',
        'created_at',
    }
    assert rows[0]['tool_params']['token'] == '***'
    assert 'data' not in rows[0], 'trace 不回传工具返回值原文'


def test_traces_404_for_other_user_and_missing_session(client, db):
    _seed(db, 'others-trace-2', user_id=999)
    assert client.get('/api/agent/sessions/others-trace-2/traces/').status_code == 404
    assert client.get('/api/agent/sessions/not-exist/traces/').status_code == 404


def test_traces_empty_for_session_before_trace_era(client, db):
    _seed(db, 'no-trace', turns=())
    resp = client.get('/api/agent/sessions/no-trace/traces/')
    assert resp.status_code == 200
    assert resp.get_json()['data'] == []
