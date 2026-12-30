# -*- coding: utf-8 -*-
"""对账新鲜度端点（GET /api/reconciliation/freshness/）。

## 为什么单独一个 blueprint

`views.py` 在 `scripts/check_view_thickness.py` 的基线里冻结为 358 行（只减不增）。
本端点只有 HTTP 编排，判定逻辑全在 `services/reconciliation/reconciliation_freshness.py`，
与域 B/C/D/E 的既有端点没有共享状态，故按 `integrity_views.py` 的同一先例
拆成独立 blueprint，而不是把既有视图压榨到基线以下、也不是重取基线。
`VIEWS_GLOB = backend/app/domains/*/views.py` 不匹配本文件是守卫的既有口径，
**不是**绕过「业务规则下沉 services」：本文件不含任何 ORM 查询与业务判定。

## 这个端点要解的病

域 B 差异是「算出来落库」的，`GET /discrepancies/` 只读 stored 行。原先唯一刷新
入口是用户点「运行对账」，于是别处（导入交割单、其他页面编辑流水、快照导入）的
写入永远不会反映到差异卡片上——卡片停在早已不成立的旧数字，用户只能靠手点消除。
前端首屏先查本端点，`stale=true` 才补跑一次域 B，既不漏刷也不无条件刷。
"""

from apiflask import APIBlueprint
from flask import jsonify

from app.core.auth import get_family_id
from app.core.database import user_session
from app.services.reconciliation.reconciliation_freshness import get_freshness

bp = APIBlueprint('reconciliation_freshness', __name__, url_prefix='/api/reconciliation')


@bp.get('/freshness/')
def reconciliation_freshness():
    """域 B 差异是否已过期（数据在上次对账之后改过）。

    返回 ``{data: {stale, last_run_at, data_changed_at}}``。``stale`` 为真表示
    上次域 B run 之后 `transactions` 或 `position_import_meta` 有写入（含从未跑过），
    前端应先 `POST /run/` 再读差异。
    """
    family_id = get_family_id()
    with user_session() as db:
        return jsonify({'data': get_freshness(db, family_id), 'message': 'ok'})
