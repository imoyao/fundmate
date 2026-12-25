# -*- coding: utf-8 -*-
"""研究档案素材 API（#4083，设计稿 §9.10.2 / §9.11.3）。

- ``POST /api/research/materials/``：投喂原件，按 ``storage_backend`` 单目标写入
  我方全局池或用户 BYO bucket，并登记一条 ``research_material``；
- ``GET /api/research/materials/``：按 user_id 隔离列出素材；
- ``GET /api/research/materials/<id>/``：单条详情，原件可达性实时派生，
  断链返回「原件不可见，重新授权后可恢复」而非 404；
- ``GET /api/research/archive/``：档案时间线聚合（#4084），素材可达性实时派生、
  判断快照零存储状态字段，撤销授权前后条数不变；
- ``POST /api/research/snapshots/``：显式「记一条判断」，append-only，仅用户写。
"""

from apiflask import APIBlueprint
from flask import abort, g, jsonify, request

from app.core.database import get_db
from app.core.exceptions import SBException
from app.services.storage import research_archive, research_materials

research_bp = APIBlueprint('research', __name__, url_prefix='/api/research')


def _current_user_id() -> int:
    user = getattr(g, 'current_user', None)
    if user is None:
        raise SBException(code=1005, message='未授权，请先登录', status_code=401)
    return user.id


@research_bp.post('/materials/')
def create_material():
    upload = request.files.get('file')
    if upload is None or not upload.filename:
        raise SBException(code=1001, message='缺少上传文件', status_code=400)
    form = request.form
    mime = form.get('mime') or upload.mimetype or 'application/octet-stream'
    with get_db() as db:
        row = research_materials.ingest_material(
            db,
            _current_user_id(),
            upload.stream,
            subject_key=form.get('subject_key', ''),
            title=form.get('title', ''),
            visibility=form.get('visibility', 'private'),
            storage_backend=form.get('storage_backend', 'default'),
            mime=mime,
            source_type=form.get('source_type', 'text'),
            url=form.get('url') or None,
            site=form.get('site') or None,
            content=form.get('content', ''),
            note=form.get('note', ''),
        )
        data = research_materials.material_response(db, row)
    return jsonify({'data': data, 'message': 'ok'})


@research_bp.get('/materials/')
def list_materials():
    with get_db() as db:
        data = research_materials.list_materials(
            db, _current_user_id(), subject_key=request.args.get('subject_key') or None
        )
    return jsonify({'data': data, 'message': 'ok'})


@research_bp.get('/materials/<int:material_id>/')
def get_material(material_id: int):
    with get_db() as db:
        data = research_materials.get_material(db, _current_user_id(), material_id)
    if data is None:
        abort(404, description='素材不存在')
    return jsonify({'data': data, 'message': 'ok'})


@research_bp.get('/archive/')
def get_archive():
    with get_db() as db:
        data = research_archive.archive_timeline(
            db, _current_user_id(), subject_key=request.args.get('subject_key') or None
        )
    return jsonify({'data': data, 'message': 'ok'})


@research_bp.post('/snapshots/')
def create_snapshot():
    payload = request.get_json(silent=True) or {}
    with get_db() as db:
        data = research_archive.create_snapshot(
            db,
            _current_user_id(),
            subject_key=payload.get('subject_key', ''),
            title=payload.get('title', ''),
            body=payload.get('body', ''),
            occurred_at=payload.get('occurred_at'),
            direction=payload.get('direction', 'open'),
            kind=payload.get('kind', 'judgment'),
            linked_material_ids=payload.get('linked_material_ids') or [],
            is_current=bool(payload.get('is_current')),
        )
    return jsonify({'data': data, 'message': 'ok'})
