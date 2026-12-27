# -*- coding: utf-8 -*-
"""全局内容池的可见性视图与 ACL 鉴权（#4082，设计稿 §9.11.1 / §9.11.6）。

在 #4081 的内容寻址存取层之上补两件事：

1. **可见性视图**：``content_blob.visibility`` 只有 ``public`` / ``private`` 两态，
   物理上始终只有一个全局 blob 池；公有内容被以「私有」再次投喂时直接复用同一
   对象，不新增对象与元数据行；私有内容被以「公有」投喂时零拷贝升级为公有。
2. **ACL 鉴权**：私有内容仅对 ``blob_acl`` 中登记的用户可读；读取一律经
   ``authorize_read`` / ``presign_read``，绝不靠对象键保密。跨用户私有命中只共享
   物理对象并新增一条 ACL，不返回归属、也不返回「已命中他人私有内容」的明文回执；
   未授权读取返回 ``None``（视图层 404，与「对象不存在」不可区分）。

默认路径「私有」的文案固定为「仅自己可见的隔离」，不承诺密码学意义上的不可见。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import BinaryIO, Optional, Protocol

from app.core.exceptions import SBException
from app.models.content_blob import BlobAcl, ContentBlob
from app.services.storage import get_blob_store
from app.services.storage.blob_store import BlobStore, blob_key

VISIBILITY_PUBLIC = 'public'
VISIBILITY_PRIVATE = 'private'
VISIBILITIES = (VISIBILITY_PUBLIC, VISIBILITY_PRIVATE)

VISIBILITY_COPY = {
    VISIBILITY_PUBLIC: '所有人可见',
    VISIBILITY_PRIVATE: '仅自己可见的隔离',
}

_SHA256_RE = re.compile(r'^[0-9a-f]{64}$')


@dataclass(frozen=True)
class BlobAccess:
    """通过鉴权后的内容访问句柄（刻意不含 stored 字段，防私有命中回执）。"""

    sha256: str
    size: int
    mime: str
    visibility: str
    key: str
    visibility_hint: str
    public_hit: bool = False

    def as_response(self, *, download_url: Optional[str] = None) -> dict:
        """视图层直接透传的响应体（可见性判定与文案只在本服务内出现）。"""
        return {
            'sha256': self.sha256,
            'size': self.size,
            'mime': self.mime,
            'visibility': self.visibility,
            'visibility_hint': self.visibility_hint,
            'public_hit': self.public_hit,
            'url': download_url or f'/api/storage/blobs/{self.sha256}/',
        }


class _SessionProtocol(Protocol):
    def query(self, model): ...

    def add(self, instance) -> None: ...

    def flush(self) -> None: ...


def _validate_visibility(visibility: str) -> str:
    if visibility not in VISIBILITIES:
        raise SBException(code=1001, message='可见性仅支持 public / private', status_code=400)
    return visibility


def _is_sha256(value: str) -> bool:
    return bool(isinstance(value, str) and _SHA256_RE.match(value))


def _access(row: ContentBlob, *, public_hit: bool = False) -> BlobAccess:
    return BlobAccess(
        sha256=row.sha256,
        size=row.size,
        mime=row.mime,
        visibility=row.visibility,
        key=blob_key(row.sha256),
        visibility_hint=VISIBILITY_COPY[row.visibility],
        public_hit=public_hit,
    )


def ingest_stream(
    db: _SessionProtocol,
    user_id: int,
    stream: BinaryIO,
    *,
    visibility: str = VISIBILITY_PRIVATE,
    mime: str = 'application/octet-stream',
    store: Optional[BlobStore] = None,
) -> BlobAccess:
    """经唯一写入入口落盘并登记可见性 / ACL；返回通过鉴权的访问句柄。

    ``public_hit`` 仅在「投喂前该内容已是公有」时为 True；命中他人私有内容时
    同样复用物理对象并新增 ACL，但 ``public_hit=False`` 且不含任何归属信息。
    """
    visibility = _validate_visibility(visibility)
    blob_store = store or get_blob_store()
    ref = blob_store.put_stream(stream, content_type=mime)

    row = db.query(ContentBlob).filter_by(sha256=ref.sha256).first()
    public_hit = row is not None and row.visibility == VISIBILITY_PUBLIC
    if row is None:
        row = ContentBlob(sha256=ref.sha256, size=ref.size, mime=mime, visibility=visibility)
        db.add(row)
        db.flush()
    elif row.visibility == VISIBILITY_PRIVATE and visibility == VISIBILITY_PUBLIC:
        # 私有内容被投喂为公有：零拷贝升级，原私有 ACL 持有者仍可读
        row.visibility = VISIBILITY_PUBLIC

    if row.visibility == VISIBILITY_PRIVATE:
        has_acl = db.query(BlobAcl).filter_by(user_id=user_id, blob_sha256=row.sha256).first() is not None
        if not has_acl:
            db.add(BlobAcl(user_id=user_id, blob_sha256=row.sha256))
            db.flush()

    return _access(row, public_hit=public_hit)


def authorize_read(
    db: _SessionProtocol,
    user_id: int,
    sha256: str,
) -> Optional[BlobAccess]:
    """校验读权限；无权或不存在一律返回 None（调用方转 404，不泄露归属）。"""
    if not _is_sha256(sha256):
        return None
    row = db.query(ContentBlob).filter_by(sha256=sha256).first()
    if row is None:
        return None
    if row.visibility == VISIBILITY_PRIVATE:
        acl = db.query(BlobAcl).filter_by(user_id=user_id, blob_sha256=sha256).first()
        if acl is None:
            return None
    return _access(row)


def presign_read(
    db: _SessionProtocol,
    user_id: int,
    sha256: str,
    *,
    expires_in: Optional[int] = None,
    store: Optional[BlobStore] = None,
) -> Optional[str]:
    """鉴权通过后签发短时读取链接；无权或不存在返回 None。"""
    access = authorize_read(db, user_id, sha256)
    if access is None:
        return None
    blob_store = store or get_blob_store()
    if expires_in is None:
        return blob_store.presign_get(access.sha256)
    return blob_store.presign_get(access.sha256, expires_in=expires_in)
