# -*- coding: utf-8 -*-
"""POST /api/agent/feedback/ HTTP 层测试（#3758 P1 消息二元赞踩）。

三条判据：
1. **幂等**：同一用户对同一消息重复提交不产生第二行（issue 验收第 5 条）；
   换赞踩是改同一行，不是新增；
2. **归属校验**：他人 / 不存在的 session_id 一律 404（与 chat 同口径，不泄露存在性）；
3. **契约**：rating 只认 like / dislike（非法值 422），响应带 {session_id, message_id, rating}。
"""

from app.domains.agent.models import AgentFeedback, AgentSession


def _seed_session(db, *, session_id='sess-fb-1', user_id=1):
    if db.query(AgentSession).filter_by(session_id=session_id).first() is None:
        db.add(AgentSession(session_id=session_id, user_id=user_id))
        db.commit()


def _post(client, **body):
    payload = {'session_id': 'sess-fb-1', 'message_id': 'm-1', 'rating': 'like'}
    payload.update(body)
    return client.post('/api/agent/feedback/', json=payload)


def test_creates_feedback_and_returns_it(client, db):
    _seed_session(db)

    resp = _post(client)

    assert resp.status_code == 200
    assert resp.get_json()['data'] == {'session_id': 'sess-fb-1', 'message_id': 'm-1', 'rating': 'like'}
    row = db.query(AgentFeedback).one()
    assert (row.user_id, row.session_id, row.message_id, row.rating) == (1, 'sess-fb-1', 'm-1', 'like')


def test_repeat_submit_does_not_create_second_row(client, db):
    """重复提交不产生第二行：同一用户对同一消息只一行（幂等 upsert）。"""
    _seed_session(db)

    _post(client)
    _post(client)

    assert db.query(AgentFeedback).count() == 1


def test_switching_rating_updates_same_row(client, db):
    """换赞踩是改同一行（前端互斥切换，用户反悔不该变成两条记录）。"""
    _seed_session(db)

    _post(client, rating='dislike')
    resp = _post(client, rating='like')

    assert resp.get_json()['data']['rating'] == 'like'
    rows = db.query(AgentFeedback).all()
    assert len(rows) == 1 and rows[0].rating == 'like'


def test_different_messages_are_independent(client, db):
    _seed_session(db)

    _post(client, message_id='m-1')
    _post(client, message_id='m-2')

    assert db.query(AgentFeedback).count() == 2


def test_different_users_are_independent(client, db):
    """唯一键含 user_id：同一 message_id 跨用户互不覆盖（消息 id 是客户端随机值）。"""
    _seed_session(db, session_id='sess-fb-1', user_id=1)
    _seed_session(db, session_id='sess-fb-2', user_id=2)
    db.add(AgentFeedback(user_id=2, session_id='sess-fb-2', message_id='m-1', rating='dislike'))
    db.commit()

    _post(client, message_id='m-1', rating='like')

    by_user = {r.user_id: r.rating for r in db.query(AgentFeedback).all()}
    assert by_user == {1: 'like', 2: 'dislike'}


def test_unknown_session_is_404(client):
    resp = _post(client, session_id='never-existed')

    assert resp.status_code == 404
    assert resp.get_json()['error_code'] == 1002


def test_foreign_session_is_404_and_leaves_no_row(client, db):
    """他人会话一律 404（不泄露存在性），且不得落库。"""
    _seed_session(db, session_id='sess-others', user_id=999)

    resp = _post(client, session_id='sess-others')

    assert resp.status_code == 404
    assert db.query(AgentFeedback).count() == 0


def test_invalid_rating_is_422(client, db):
    _seed_session(db)

    resp = _post(client, rating='meh')

    assert resp.status_code == 422
    assert db.query(AgentFeedback).count() == 0


def test_missing_fields_are_422(client):
    assert client.post('/api/agent/feedback/', json={'session_id': 'sess-fb-1', 'rating': 'like'}).status_code == 422
    assert client.post('/api/agent/feedback/', json={'message_id': 'm-1', 'rating': 'like'}).status_code == 422


def test_no_delete_endpoint(client, db):
    """不提供删除入口（issue 范围明写「如需撤销可后续补」）。"""
    _seed_session(db)
    _post(client)

    assert client.delete('/api/agent/feedback/').status_code in (404, 405)
