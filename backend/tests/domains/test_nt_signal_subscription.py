# -*- coding: utf-8 -*-
"""国家队信号订阅 API 契约：默认配置 / 全量更新 / 家庭隔离。

家庭身份经 `get_family_id()` 注入（测试默认家庭 1）；本文件只测接口编排，
判据与投递逻辑在 `tests/services/nt_signal/` 覆盖。
"""

import pytest

from app.domains.national_team.models import NtSignalSubscription

BASE = '/api/nt-signal'


@pytest.fixture(autouse=True)
def _tables(db):
    NtSignalSubscription.__table__.create(bind=db.get_bind(), checkfirst=True)
    yield
    db.query(NtSignalSubscription).delete()
    db.commit()


def test_get_defaults(client):
    resp = client.get(f'{BASE}/subscription/')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['is_enabled'] is False
    assert data['levels'] == ['P1', 'P2']
    assert data['directions'] == ['buy', 'sell']
    assert data['is_customized'] is False


def test_put_then_get(client):
    resp = client.put(
        f'{BASE}/subscription/',
        json={'is_enabled': True, 'levels': ['P1'], 'directions': ['sell'], 'category_ids': ['csi300']},
    )
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['is_enabled'] is True
    assert data['levels'] == ['P1']
    assert data['category_ids'] == ['csi300']
    assert data['is_customized'] is True
    # 读回一致
    again = client.get(f'{BASE}/subscription/').get_json()['data']
    assert again['levels'] == ['P1']


def test_put_rejects_illegal_level(client):
    """非法档位在 422 阶段被拦（Literal），不进业务层。"""
    resp = client.put(
        f'{BASE}/subscription/', json={'is_enabled': True, 'levels': ['P9'], 'directions': ['buy'], 'category_ids': []}
    )
    assert resp.status_code == 422
