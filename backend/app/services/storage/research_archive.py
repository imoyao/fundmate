# -*- coding: utf-8 -*-
"""特别关注研究档案的时间线聚合与 append-only 判断快照（#4084，设计稿 §9.11.3）。

**记录是主体，原件只是附件**：撤销 BYO 授权或删库时，素材记录、AI 摘要、
我的备注与判断快照全部保留，不级联删除、不回填任何存储状态列。
时间线里的「原件不可见，重新授权后可恢复」只在素材行由
``research_materials.material_availability`` 实时派生；快照行只含判断字段。
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Optional, Protocol

from app.core.exceptions import ErrorCode, SBException
from app.models.research_material import ResearchMaterial
from app.models.research_snapshot import ResearchSnapshot
from app.services.storage import research_materials

DIRECTIONS = ('bull', 'watch', 'avoid', 'open')
KINDS = ('judgment', 'compare')
SNAPSHOT_STORAGE_FIELDS = frozenset(
    ('original_status', 'original_hint', 'download_url', 'storage_backend', 'object_key', 'is_available')
)


class _SessionProtocol(Protocol):
    def query(self, model): ...

    def add(self, instance) -> None: ...

    def flush(self) -> None: ...


def _bad(message: str) -> SBException:
    return SBException(code=ErrorCode.INVALID_PARAMS.value[0], message=message, status_code=400)


def snapshot_response(row: ResearchSnapshot) -> dict:
    """快照响应白名单：绝不含任何存储可达性字段。"""
    data = {
        'id': row.id,
        'user_id': row.user_id,
        'subject_key': row.subject_key,
        'occurred_at': row.occurred_at.isoformat() if isinstance(row.occurred_at, datetime) else None,
        'kind': row.kind,
        'direction': row.direction,
        'title': row.title,
        'body': row.body,
        'linked_material_ids': json.loads(row.linked_material_ids or '[]'),
        'is_current': bool(row.is_current),
        'created_at': row.created_at.isoformat() if isinstance(row.created_at, datetime) else None,
    }
    assert not (SNAPSHOT_STORAGE_FIELDS & data.keys())  # 结构守卫：快照永不带存储态
    return data


def create_snapshot(
    db: _SessionProtocol,
    user_id: int,
    *,
    subject_key: str,
    title: str,
    body: str,
    occurred_at: Optional[str] = None,
    direction: str = 'open',
    kind: str = 'judgment',
    linked_material_ids: Optional[list[int]] = None,
    is_current: bool = False,
) -> dict:
    """显式「记一条判断」：仅用户写 title/body，append-only，不修改历史快照。"""
    subject = (subject_key or '').strip()
    if not subject:
        raise _bad('标的键不能为空')
    if not (title or '').strip() or not (body or '').strip():
        raise _bad('一句话结论与当时依据不能为空')
    if direction not in DIRECTIONS or kind not in KINDS:
        raise _bad('方向或条目类型不合法')
    parsed_at: Optional[datetime] = None
    if occurred_at:
        try:
            parsed_at = datetime.fromisoformat(occurred_at)
        except ValueError as exc:
            raise _bad('判断日期格式不合法') from exc

    ids = linked_material_ids or []
    if ids:
        owned = {
            row[0]
            for row in db.query(ResearchMaterial.id)
            .filter(ResearchMaterial.user_id == user_id, ResearchMaterial.id.in_(ids))
            .all()
        }
        if len(owned) != len(set(ids)):
            raise _bad('引用的素材不存在或不属于当前用户')

    row = ResearchSnapshot(
        user_id=user_id,
        subject_key=subject,
        occurred_at=parsed_at or datetime.now(),
        kind=kind,
        direction=direction,
        title=title.strip(),
        body=body.strip(),
        linked_material_ids=json.dumps(sorted(set(ids))),
        is_current=1 if is_current else 0,
    )
    db.add(row)
    db.flush()
    return snapshot_response(row)


def archive_timeline(
    db: _SessionProtocol,
    user_id: int,
    *,
    subject_key: Optional[str] = None,
) -> dict:
    """档案聚合：素材可达性实时派生，快照零存储字段，撤销授权前后条数不变。"""
    materials = research_materials.list_materials(db, user_id, subject_key=subject_key)
    query = db.query(ResearchSnapshot).filter_by(user_id=user_id)
    if subject_key:
        query = query.filter_by(subject_key=subject_key)
    snapshots = [
        snapshot_response(row)
        for row in query.order_by(ResearchSnapshot.occurred_at.desc(), ResearchSnapshot.id.desc()).all()
    ]
    return {
        'materials': materials,
        'snapshots': snapshots,
        'counts': {
            'materials': len(materials),
            'snapshots': len(snapshots),
            'ai_summaries': sum(1 for m in materials if m['ai_summary']),
            'notes': sum(1 for m in materials if m['note']),
            'unavailable_originals': sum(1 for m in materials if m['original_status'] == 'unavailable'),
        },
    }
