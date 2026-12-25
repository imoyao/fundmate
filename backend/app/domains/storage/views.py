# -*- coding: utf-8 -*-
"""全局内容池 API：投喂入库与鉴权读（#4082，设计稿 §9.11.1 / §9.11.6）。

- ``POST /api/storage/blobs/``：multipart 上传，``visibility`` 仅 ``public`` /
  ``private`` 两态；经唯一写入入口按 SHA-256 去重，返回可见性文案与短时读路径。
- ``GET /api/storage/blobs/<sha256>/``：先查 ``content_blob`` 与 ``blob_acl``，
  鉴权通过后签发短时读取链接；无权与不存在一律 404 且响应完全一致，不泄露归属。
"""

from apiflask import APIBlueprint
from flask import abort, g, jsonify, request

from app.core.database import get_db
from app.core.exceptions import SBException
from app.services.storage import blob_registry

storage_bp = APIBlueprint('storage', __name__, url_prefix='/api/storage')


def _current_user_id() -> int:
    user = getattr(g, 'current_user', None)
    if user is None:
        raise SBException(code=1005, message='未授权，请先登录', status_code=401)
    return user.id


@storage_bp.post('/blobs/')
def upload_blob():
    upload = request.files.get('file')
    if upload is None or not upload.filename:
        raise SBException(message='缺少上传文件', status_code=400)
    visibility = request.form.get('visibility', blob_registry.VISIBILITY_PRIVATE)
    mime = request.form.get('mime') or upload.mimetype or 'application/octet-stream'
    with get_db() as db:
        access = blob_registry.ingest_stream(
            db,
            _current_user_id(),
            upload.stream,
            visibility=visibility,
            mime=mime,
        )
    return jsonify(
        {
            'data': {
                'sha256': access.sha256,
                'size': access.size,
                'mime': access.mime,
                'visibility': access.visibility,
                'visibility_hint': access.visibility_hint,
                'public_hit': access.public_hit,
                'url': f'/api/storage/blobs/{access.sha256}/',
            },
            'message': 'ok',
        }
    )


@storage_bp.get('/blobs/<sha256>/')
def read_blob(sha256: str):
    with get_db() as db:
        user_id = _current_user_id()
        access = blob_registry.authorize_read(db, user_id, sha256)
        if access is None:
            # 无权与不存在同响应，避免私有内容存在性侧信道（§9.11.6）
            abort(404, description='内容不存在')
        url = blob_registry.presign_read(db, user_id, sha256)
    return jsonify(
        {
            'data': {
                'sha256': access.sha256,
                'size': access.size,
                'mime': access.mime,
                'visibility': access.visibility,
                'visibility_hint': access.visibility_hint,
                'url': url,
            },
            'message': 'ok',
        }
    )
