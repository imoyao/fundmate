# -*- coding: utf-8 -*-
"""内容寻址 blob 存储的唯一写入入口（#4081）。

设计约束（设计稿 §9.11.1 / §9.11.5）：
- 后端只留 `put / get / head / delete / presign` 五个动作，不自建文件管理系统；
- 对象键固定 `blobs/<sha256>`，所有写入都过 :class:`ContentAddressedStore.put_stream`
  这一处模板方法：先流式算 SHA-256，命中已有对象即跳过上传，因此 Local 与 R2
  不可能出现两套去重口径；
- `presign_get` 只签短时链接（默认 5 分钟、上限 10 分钟），且**必须经后端鉴权后
  才下发**，不得把签名 URL 当长期公开链接写进前端素材表；
- 读取侧一律经业务 ACL 鉴权（#4082），不靠对象键不可猜做安全边界。
"""

import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from typing import BinaryIO, Optional, Protocol

BLOB_PREFIX = 'blobs/'
CHUNK_SIZE = 1024 * 1024  # 1 MiB，分块读流，不把大文件整体载入内存
DEFAULT_PRESIGN_SECONDS = 300
MAX_PRESIGN_SECONDS = 600
_SHA256_RE = re.compile(r'^[0-9a-f]{64}$')


@dataclass(frozen=True)
class BlobRef:
    """一次投喂的落库结果；``stored=False`` 表示复用已有对象、未产生写入。"""

    sha256: str
    size: int
    key: str
    stored: bool


@dataclass(frozen=True)
class BlobMeta:
    size: int
    content_type: str = 'application/octet-stream'


class BlobStore(Protocol):
    def put_stream(self, stream: BinaryIO, *, content_type: str = 'application/octet-stream') -> BlobRef: ...
    def get_stream(self, sha256: str) -> BinaryIO: ...
    def head(self, sha256: str) -> Optional[BlobMeta]: ...
    def delete(self, sha256: str) -> bool: ...
    def presign_get(self, sha256: str, *, expires_in: int = DEFAULT_PRESIGN_SECONDS) -> str: ...


def blob_key(sha256: str) -> str:
    if not _SHA256_RE.fullmatch(sha256 or ''):
        raise ValueError('blob sha256 必须是 64 位小写十六进制')
    return f'{BLOB_PREFIX}{sha256}'


def stream_sha256(
    stream: BinaryIO, *, chunk_size: int = CHUNK_SIZE, sink: Optional[BinaryIO] = None
) -> tuple[str, int]:
    """流式算 SHA-256 与字节数；只读一遍流，内存占用不超过一个 chunk。

    传 ``sink`` 时同步把分块落盘，供 :meth:`ContentAddressedStore.put_stream` 复用同一套
    分块口径，避免「算哈希」与「写临时文件」两处漂移。
    """
    digest = hashlib.sha256()
    size = 0
    while True:
        chunk = stream.read(chunk_size)
        if not chunk:
            break
        digest.update(chunk)
        if sink is not None:
            sink.write(chunk)
        size += len(chunk)
    return digest.hexdigest(), size


def check_presign_ttl(expires_in: int) -> int:
    if not 1 <= expires_in <= MAX_PRESIGN_SECONDS:
        raise ValueError(f'短时签名链接有效期需在 1~{MAX_PRESIGN_SECONDS} 秒之间')
    return expires_in


class ContentAddressedStore:
    """两套后端共用的去重模板：子类只实现底层字节存取，不各自重写哈希与命中判定。"""

    def put_stream(self, stream: BinaryIO, *, content_type: str = 'application/octet-stream') -> BlobRef:
        fd, tmp_path = tempfile.mkstemp(prefix='blob-', suffix='.tmp')
        try:
            with os.fdopen(fd, 'wb') as tmp:
                sha256, size = self._spool(stream, tmp)
            key = blob_key(sha256)
            if self._head_raw(key) is not None:
                return BlobRef(sha256=sha256, size=size, key=key, stored=False)
            self._put_raw(key, tmp_path, content_type=content_type)
            return BlobRef(sha256=sha256, size=size, key=key, stored=True)
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)

    @staticmethod
    def _spool(stream: BinaryIO, tmp: BinaryIO) -> tuple[str, int]:
        return stream_sha256(stream, sink=tmp)

    def head(self, sha256: str) -> Optional[BlobMeta]:
        return self._head_raw(blob_key(sha256))

    def _head_raw(self, key: str) -> Optional[BlobMeta]: ...
    def _put_raw(self, key: str, tmp_path: str, *, content_type: str) -> None: ...
    def get_stream(self, sha256: str) -> BinaryIO: ...
    def delete(self, sha256: str) -> bool: ...
    def presign_get(self, sha256: str, *, expires_in: int = DEFAULT_PRESIGN_SECONDS) -> str: ...


__all__ = [
    'BLOB_PREFIX',
    'CHUNK_SIZE',
    'DEFAULT_PRESIGN_SECONDS',
    'MAX_PRESIGN_SECONDS',
    'BlobMeta',
    'BlobRef',
    'BlobStore',
    'ContentAddressedStore',
    'blob_key',
    'check_presign_ttl',
    'stream_sha256',
]
