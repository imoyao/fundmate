# -*- coding: utf-8 -*-
"""GET / DELETE /api/agent/memories/ HTTP 层测试（D149 长期记忆管理）。

三条判据：
1. 列表只回本人记忆，且列表键已反序列化（前端不必解析 JSON 文本）；
2. 删除他人记忆一律 404（不泄露存在性），清空是幂等的（空表返回 0 而非 404）；
3. **没有写端点**：POST 必须 405——记忆只能从对话产生，这是 D124 的边界。
"""

import json

from app.domains.agent.models import AgentMemory


def _seed(db, *, user_id=1, key='answer_style', value='concise'):
    row = AgentMemory(user_id=user_id, key=key, value=value, source='explicit')
    db.add(row)
    db.commit()
    return row


def test_list_returns_own_memories_with_deserialized_value(client, db):
    _seed(db, key='answer_style', value='concise')
    _seed(db, key='avoid_topics', value=json.dumps(['推荐基金'], ensure_ascii=False))
    _seed(db, user_id=2, key='focus_dimension', value='drawdown')

    payload = client.get('/api/agent/memories/').get_json()['data']

    assert [item['key'] for item in payload] == ['answer_style', 'avoid_topics']
    assert payload[1]['value'] == ['推荐基金']  # 数组，不是 JSON 文本
    assert payload[0]['label'] == '回答风格'


def test_list_empty_when_no_memory(client):
    assert client.get('/api/agent/memories/').get_json()['data'] == []


def test_delete_other_users_memory_is_404(client, db):
    row = _seed(db, user_id=2)

    resp = client.delete(f'/api/agent/memories/{row.id}/')

    assert resp.status_code == 404
    assert db.query(AgentMemory).filter_by(id=row.id).count() == 1  # 没被误删


def test_delete_own_memory(client, db):
    row = _seed(db)

    resp = client.delete(f'/api/agent/memories/{row.id}/')

    assert resp.status_code == 200
    assert db.query(AgentMemory).count() == 0


def test_clear_returns_count_and_is_idempotent(client, db):
    _seed(db, key='answer_style')
    _seed(db, key='focus_dimension', value='drawdown')

    assert client.delete('/api/agent/memories/').get_json()['data']['deleted'] == 2
    assert client.delete('/api/agent/memories/').get_json()['data']['deleted'] == 0


def test_no_write_endpoint(client):
    """写入口必须不存在：否则前端可绕过 normalize 白名单直接落库（D124）。"""
    assert client.post('/api/agent/memories/', json={'key': 'answer_style', 'value': 'concise'}).status_code == 405
