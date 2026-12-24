# -*- coding: utf-8 -*-
"""Pro 端点权益拦截的**响应契约**测试（#2324 收口）。

为什么单独一篇：这条 403 的「形状」比「状态码」重要得多。

旧实现用 ``abort(403, description={...})``，经 ``main.py`` 的 HTTPException 处理器后，
``message`` 变成了**一个 dict**（信封里嵌套信封）。前端据此无法判断「该升级」，
只能统一显示「暂时取不到」——用户因此把权限问题误判成服务故障（2026-10-20 实测）。

本文件钉住三件事：

1. ``error_code == 1007``（``PRO_NOT_ENTITLED``，与通用 403/1006 分开）；
2. ``message`` 是**字符串**，不是 dict——这是旧 bug 的回归探针；
3. ``data`` 携带 ``feature`` / ``reason``，前端可据此渲染权益态而不必解析文案。
"""

import pytest

URLS = [
    ('/api/products/pro-insight/?symbol=012708&asset_type=fund', 'pro-insight'),
    ('/api/products/pro-risk/?symbol=012708&asset_type=fund', 'pro-risk'),
    ('/api/products/pro-allocation/?symbol=012708&asset_type=fund', 'pro-allocation'),
    ('/api/products/pro-diagnosis/?symbol=012708', 'pro-diagnosis'),
]


@pytest.mark.parametrize(('url', 'feature'), URLS)
def test_pro_endpoint_denies_with_dedicated_code(client, db, url, feature):
    """未开通权益 → 403 + 1007 + 字符串 message + data.feature。"""
    from app.domains.entitlements.models import Entitlement

    assert db.query(Entitlement).count() == 0  # 前置：本用例依赖「一条都没开通」

    resp = client.get(url)
    assert resp.status_code == 403

    body = resp.get_json()
    assert body['error_code'] == 1007
    assert body['message'] == 'Pro 功能未开通'
    assert isinstance(body['message'], str), 'message 必须是字符串（旧实现把整个 dict 塞了进来）'
    assert body['data']['feature'] == feature
    assert body['data']['reason'] == 'not_granted'


def test_expired_entitlement_reports_reason(client, db):
    """过期权益同样 403，但 ``reason`` 要能区分 ``expired``——前端据此 wording 不同。"""
    from datetime import datetime, timedelta

    from app.domains.entitlements.models import Entitlement

    db.add(
        Entitlement(
            family_id=1,
            feature='pro-risk',
            granted=True,
            granted_at=datetime.utcnow(),
            expires_at=datetime.utcnow() - timedelta(days=1),
            source='test',
        )
    )
    db.commit()

    resp = client.get('/api/products/pro-risk/?symbol=012708&asset_type=fund')
    assert resp.status_code == 403
    assert resp.get_json()['data']['reason'] == 'expired'


def test_granted_entitlement_passes_gate(client, db):
    """开通后不再被权益拦截（是否 200 取决于数据，但绝不能是 403/1007）。"""
    from datetime import datetime

    from app.domains.entitlements.models import Entitlement

    db.add(
        Entitlement(
            family_id=1,
            feature='pro-risk',
            granted=True,
            granted_at=datetime.utcnow(),
            source='test',
        )
    )
    db.commit()

    resp = client.get('/api/products/pro-risk/?symbol=012708&asset_type=fund')
    assert resp.status_code != 403


# ── Pro 单档继承（D196，源 CNB #1941） ──────────────────────────────────────
#
# 背景：D194 把基金体检迁进付费框时新增权益位 `pro-diagnosis`，而存量 Pro 家庭
# 表里只有旧 4 位 ⇒ 体检端点被 403 + 1007 拦下，同屏其它 Pro 模块照常可见。
# 裁决：Pro 是**单档**（pricing-tier.md 只有 free / Pro）⇒ 任一有效权益即放行
# 全部 Pro 模块；请求的 feature 有行时以行为准（撤销 / 过期照旧拦）。


def _grant(db, feature: str, *, granted: bool = True, expires_at=None):
    from datetime import datetime

    from app.domains.entitlements.models import Entitlement

    db.add(
        Entitlement(
            family_id=1,
            feature=feature,
            granted=granted,
            granted_at=datetime.utcnow(),
            expires_at=expires_at,
            source='test',
        )
    )
    db.commit()


def test_existing_pro_family_inherits_new_feature(client, db):
    """只有旧权益位（pro-insight）的家庭，新增的 pro-diagnosis 不该多一道墙。

    「付费墙只在后端」是 #2324 的结论；本案要钉的是**别每加一个模块就给存量
    Pro 家庭加一道墙**。
    """
    _grant(db, 'pro-insight')

    resp = client.get('/api/products/pro-diagnosis/?symbol=012708')
    assert resp.status_code != 403, resp.get_json()
    assert resp.get_json().get('error_code') != 1007


def test_explicit_revoke_wins_over_inheritance(client, db):
    """给了 pro-diagnosis 的行且 granted=False ⇒ 以行为准（显式撤销不被继承绕过）。"""
    _grant(db, 'pro-insight')
    _grant(db, 'pro-diagnosis', granted=False)

    resp = client.get('/api/products/pro-diagnosis/?symbol=012708')
    assert resp.status_code == 403
    body = resp.get_json()
    assert body['error_code'] == 1007
    assert body['data']['reason'] == 'not_granted'


def test_expired_own_row_wins_over_other_active_feature(client, db):
    """自己那行过期 ⇒ 报 expired（不因为别的 feature 有效就悄悄放行）。"""
    from datetime import datetime, timedelta

    _grant(db, 'pro-insight')
    _grant(db, 'pro-diagnosis', expires_at=datetime.utcnow() - timedelta(days=1))

    resp = client.get('/api/products/pro-diagnosis/?symbol=012708')
    assert resp.status_code == 403
    assert resp.get_json()['data']['reason'] == 'expired'


def test_status_bits_follow_same_inheritance(client, db):
    """状态位与门禁同一判据：只开一位 ⇒ 其余位也 granted=True（否则自相矛盾）。"""
    _grant(db, 'pro-insight')

    data = client.get('/api/products/pro/', query_string={'symbol': '004369'}, headers={'X-User-Id': '1'}).get_json()[
        'data'
    ]
    assert data['paywall_required'] is False
    assert all(item['granted'] is True for item in data['entitlements'].values())


def test_all_expired_grants_nothing(client, db):
    """唯一一行已过期 ⇒ 一切不放行（继承不能把过期行当有效）。"""
    from datetime import datetime, timedelta

    _grant(db, 'pro-insight', expires_at=datetime.utcnow() - timedelta(days=1))

    data = client.get('/api/products/pro/', query_string={'symbol': '004369'}, headers={'X-User-Id': '1'}).get_json()[
        'data'
    ]
    assert data['paywall_required'] is True
    assert all(item['granted'] is False for item in data['entitlements'].values())
    assert client.get('/api/products/pro-diagnosis/?symbol=012708').status_code == 403
