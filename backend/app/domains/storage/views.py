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
from app.services.storage import blob_registry, byo_storage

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
    return jsonify({'data': access.as_response(), 'message': 'ok'})


@storage_bp.get('/blobs/<sha256>/')
def read_blob(sha256: str):
    with get_db() as db:
        user_id = _current_user_id()
        access = blob_registry.authorize_read(db, user_id, sha256)
        if access is None:
            # 无权与不存在同响应，避免私有内容存在性侧信道（§9.11.6）
            abort(404, description='内容不存在')
        url = blob_registry.presign_read(db, user_id, sha256)
    return jsonify({'data': access.as_response(download_url=url), 'message': 'ok'})


@storage_bp.post('/byo/')
def configure_byo_storage():
    """配置/替换用户自己的 R2/S3 bucket 与 scoped token（密文落库，不回显明文）。"""
    payload = request.get_json(silent=True) or {}
    with get_db() as db:
        data = byo_storage.configure_byo(
            db,
            _current_user_id(),
            endpoint_url=payload.get('endpoint_url', ''),
            bucket=payload.get('bucket', ''),
            access_key_id=payload.get('access_key_id', ''),
            secret_access_key=payload.get('secret_access_key', ''),
            provider=payload.get('provider', 'r2'),
            region=payload.get('region', ''),
        )
    return jsonify({'data': data, 'message': 'ok'})


@storage_bp.get('/byo/')
def get_byo_storage():
    with get_db() as db:
        data = byo_storage.byo_status(byo_storage.active_byo_config(db, _current_user_id()))
    return jsonify({'data': data, 'message': 'ok'})


@storage_bp.delete('/byo/')
def revoke_byo_storage():
    """撤销 BYO 授权：只删凭证，research_material 记录与摘要保留（断链预期态）。"""
    with get_db() as db:
        data = byo_storage.revoke_byo(db, _current_user_id())
    return jsonify({'data': data, 'message': 'ok'})
