# -*- coding: utf-8 -*-
"""研究档案素材入库与原件可达性派生（#4083，设计稿 §9.10.2 / §9.11.3）。

**记录是主体，原件只是附件**：

- ``default`` 路径走 ``blob_registry.ingest_stream``（单一全局池 + ACL 鉴权）；
- ``byo`` 路径只构造指向用户 bucket 的 ``R2BlobStore`` 并调用一次 ``put_stream``，
  绝不调用我方 ``get_blob_store()``，也绝不写 ``content_blob`` / ``blob_acl``；
  任何上游失败都 fail-loud，不静默改写到我方存储；
- 可达性不落库：读取时按 ``storage_backend + 当前授权态`` 实时派生，
  撤销授权后返回 ``original_status='unavailable'`` 与「原件不可见，重新授权后可恢复」，
  记录 / ``ai_summary`` / ``note`` 全部保留，重新授权按原 ``object_key`` 自动恢复。
"""

from __future__ import annotations

from datetime import datetime
from typing import BinaryIO, Optional, Protocol

from app.core.exceptions import ErrorCode, SBException
from app.models.research_material import ResearchMaterial
from app.services.storage import blob_registry, byo_storage
from app.services.storage.blob_store import BlobStore, blob_key

BACKEND_DEFAULT = 'default'
BACKEND_BYO = 'byo'
BACKENDS = (BACKEND_DEFAULT, BACKEND_BYO)

ORIGINAL_AVAILABLE = 'available'
ORIGINAL_UNAVAILABLE = 'unavailable'
ORIGINAL_UNAVAILABLE_HINT = '原件不可见，重新授权后可恢复'
BYO_VISIBILITY_HINT = '仅自己可见（原件在用户自有 bucket）'


class _SessionProtocol(Protocol):
    def query(self, model): ...

    def add(self, instance) -> None: ...

    def flush(self) -> None: ...


def _bad(message: str) -> SBException:
    return SBException(code=ErrorCode.INVALID_PARAMS.value[0], message=message, status_code=400)


def _validate_scope(visibility: str, storage_backend: str) -> None:
    if visibility not in blob_registry.VISIBILITIES:
        raise _bad('可见性仅支持 public / private')
    if storage_backend not in BACKENDS:
        raise _bad('存储后端仅支持 default / byo')
    if storage_backend == BACKEND_BYO and visibility != blob_registry.VISIBILITY_PRIVATE:
        raise _bad('BYO 原件只写用户自有 bucket，不进我方公有库，请选择私有可见性')


def ingest_material(
    db: _SessionProtocol,
    user_id: int,
    stream: BinaryIO,
    *,
    subject_key: str,
    title: str = '',
    visibility: str = blob_registry.VISIBILITY_PRIVATE,
    storage_backend: str = BACKEND_DEFAULT,
    mime: str = 'application/octet-stream',
    source_type: str = 'text',
    url: Optional[str] = None,
    site: Optional[str] = None,
    content: str = '',
    note: str = '',
    default_store: Optional[BlobStore] = None,
    byo_client=None,
) -> ResearchMaterial:
    """投喂原件并登记一条权威 ``research_material``；BYO 与默认池严格单目标。"""
    _validate_scope(visibility, storage_backend)
    subject = (subject_key or '').strip()
    if not subject:
        raise _bad('标的键不能为空')

    if storage_backend == BACKEND_BYO:
        config = byo_storage.active_byo_config(db, user_id)
        if config is None:
            raise _bad('未配置 BYO 存储授权，请先连接自己的 bucket')
        store = byo_storage.byo_store_for(config, client=byo_client)
        try:
            ref = store.put_stream(stream, content_type=mime)
            key, sha256, size = ref.key, ref.sha256, ref.size
        except Exception as exc:  # noqa: BLE001  botocore ClientError / 网络故障一律显性报错
            raise SBException(
                code=ErrorCode.OPERATION_FAILED.value[0],
                message=byo_storage.BYO_FAILURE_MESSAGE,
                status_code=502,
            ) from exc
    else:
        access = blob_registry.ingest_stream(db, user_id, stream, visibility=visibility, mime=mime, store=default_store)
        key, sha256, size = blob_key(access.sha256), access.sha256, access.size

    row = ResearchMaterial(
        user_id=user_id,
        subject_key=subject,
        source_type=source_type,
        url=url,
        site=site,
        title=title,
        content=content,
        ai_summary='',  # AI 摘要只由 AI 服务写，投喂入口不落判断
        note=note,
        fetch_status='ok',
        visibility=visibility,
        storage_backend=storage_backend,
        blob_sha256=sha256,
        object_key=key,
        mime=mime,
        size=size,
    )
    db.add(row)
    db.flush()
    return row


def _default_availability(
    db: _SessionProtocol,
    row: ResearchMaterial,
    *,
    default_store: Optional[BlobStore],
) -> dict:
    if not row.blob_sha256:
        return {'status': ORIGINAL_UNAVAILABLE, 'hint': '原件不存在', 'download_url': None}
    access = blob_registry.authorize_read(db, row.user_id, row.blob_sha256)
    if access is None:
        return {'status': ORIGINAL_UNAVAILABLE, 'hint': '原件不存在', 'download_url': None}
    url = blob_registry.presign_read(db, row.user_id, row.blob_sha256, store=default_store)
    return {
        'status': ORIGINAL_AVAILABLE,
        'hint': access.visibility_hint,
        'download_url': url,
    }


def _byo_availability(
    db: _SessionProtocol,
    row: ResearchMaterial,
    *,
    check_remote: bool,
    byo_client,
) -> dict:
    config = byo_storage.active_byo_config(db, row.user_id)
    if config is None:
        return {
            'status': ORIGINAL_UNAVAILABLE,
            'hint': ORIGINAL_UNAVAILABLE_HINT,
            'download_url': None,
        }
    if not check_remote or not row.blob_sha256:
        return {
            'status': ORIGINAL_AVAILABLE,
            'hint': BYO_VISIBILITY_HINT,
            'download_url': None,
        }
    store = byo_storage.byo_store_for(config, client=byo_client)
    try:
        if store.head(row.blob_sha256) is None:
            return {
                'status': ORIGINAL_UNAVAILABLE,
                'hint': ORIGINAL_UNAVAILABLE_HINT,
                'download_url': None,
            }
        url = store.presign_get(row.blob_sha256)
    except Exception:  # noqa: BLE001  撤销授权 / 删桶 / 换 token 都是预期断链，不回落我方池
        return {
            'status': ORIGINAL_UNAVAILABLE,
            'hint': ORIGINAL_UNAVAILABLE_HINT,
            'download_url': None,
        }
    return {'status': ORIGINAL_AVAILABLE, 'hint': BYO_VISIBILITY_HINT, 'download_url': url}


def material_availability(
    db: _SessionProtocol,
    row: ResearchMaterial,
    *,
    check_remote: bool = True,
    default_store: Optional[BlobStore] = None,
    byo_client=None,
) -> dict:
    """实时派生原件可达性，不写死进记录行（§9.11.3）。"""
    if row.storage_backend == BACKEND_BYO:
        return _byo_availability(db, row, check_remote=check_remote, byo_client=byo_client)
    return _default_availability(db, row, default_store=default_store)


def material_response(
    db: _SessionProtocol,
    row: ResearchMaterial,
    *,
    check_remote: bool = True,
    default_store: Optional[BlobStore] = None,
    byo_client=None,
) -> dict:
    """视图层直接透传的响应体（可见性与可达性判定全在本服务内）。"""
    availability = material_availability(
        db, row, check_remote=check_remote, default_store=default_store, byo_client=byo_client
    )
    return {
        'id': row.id,
        'user_id': row.user_id,
        'subject_key': row.subject_key,
        'source_type': row.source_type,
        'url': row.url,
        'site': row.site,
        'title': row.title,
        'published_at': row.published_at.isoformat() if isinstance(row.published_at, datetime) else None,
        'content': row.content,
        'ai_summary': row.ai_summary,
        'note': row.note,
        'fetch_status': row.fetch_status,
        'visibility': row.visibility,
        'visibility_hint': availability['hint'],
        'storage_backend': row.storage_backend,
        'blob_sha256': row.blob_sha256,
        'object_key': row.object_key,
        'mime': row.mime,
        'size': row.size,
        'original_status': availability['status'],
        'original_hint': availability['hint'] if availability['status'] == ORIGINAL_UNAVAILABLE else '',
        'download_url': availability['download_url'],
        'created_at': row.created_at.isoformat() if isinstance(row.created_at, datetime) else None,
    }


def list_materials(db: _SessionProtocol, user_id: int, *, subject_key: Optional[str] = None) -> list[dict]:
    """按 user_id 隔离列出素材；列表态只读授权态，不逐行发远端 head。"""
    query = db.query(ResearchMaterial).filter_by(user_id=user_id)
    if subject_key:
        query = query.filter_by(subject_key=subject_key)
    rows = query.order_by(ResearchMaterial.id.desc()).all()
    return [material_response(db, row, check_remote=False) for row in rows]


def get_material(
    db: _SessionProtocol,
    user_id: int,
    material_id: int,
    *,
    default_store: Optional[BlobStore] = None,
    byo_client=None,
) -> Optional[dict]:
    """单条详情：跨用户一律返回 None（视图转 404），BYO 实时校验原件是否可达。"""
    row = db.query(ResearchMaterial).filter_by(id=material_id, user_id=user_id).first()
    if row is None:
        return None
    return material_response(db, row, default_store=default_store, byo_client=byo_client)
