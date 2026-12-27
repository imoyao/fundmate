# -*- coding: utf-8 -*-
"""开发态本地 blob 存储：与 R2 适配共用 ContentAddressedStore 的去重模板。

对象落 ``backend/storage/blobs/<sha256>``；content_type 记在相邻 ``.meta`` 文件。
``presign_get`` 返回 ``local://`` 受限句柄（带过期时间、不含磁盘绝对路径），
仅用于本地开发与单测，生产走 :class:`R2BlobStore`。
"""

import json
import os
import shutil
import time
from pathlib import Path
from typing import BinaryIO, Optional

from app.services.storage.blob_store import (
    DEFAULT_PRESIGN_SECONDS,
    BlobMeta,
    ContentAddressedStore,
    blob_key,
    check_presign_ttl,
)

DEFAULT_LOCAL_ROOT = Path(__file__).resolve().parents[3] / 'storage'


class LocalBlobStore(ContentAddressedStore):
    def __init__(self, root: Path | str = DEFAULT_LOCAL_ROOT):
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        return self.root / key

    def _head_raw(self, key: str) -> Optional[BlobMeta]:
        target = self._path(key)
        if not target.is_file():
            return None
        meta_path = target.with_suffix('.meta')
        content_type = 'application/octet-stream'
        if meta_path.is_file():
            try:
                content_type = json.loads(meta_path.read_text(encoding='utf-8')).get('content_type', content_type)
            except (OSError, ValueError):
                pass
        return BlobMeta(size=target.stat().st_size, content_type=content_type)

    def _put_raw(self, key: str, tmp_path: str, *, content_type: str) -> None:
        target = self._path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        # 先同目录落临时文件再原子替换，避免跨设备 os.replace 失败或半截文件可见
        staged = target.with_suffix('.part')
        shutil.copyfile(tmp_path, staged)
        os.replace(staged, target)
        target.with_suffix('.meta').write_text(
            json.dumps({'content_type': content_type}, ensure_ascii=False), encoding='utf-8'
        )

    def get_stream(self, sha256: str) -> BinaryIO:
        target = self._path(blob_key(sha256))
        if not target.is_file():
            raise FileNotFoundError(f'blob 不存在：{sha256}')
        return target.open('rb')

    def delete(self, sha256: str) -> bool:
        target = self._path(blob_key(sha256))
        if not target.is_file():
            return False
        target.unlink()
        target.with_suffix('.meta').unlink(missing_ok=True)
        return True

    def presign_get(self, sha256: str, *, expires_in: int = DEFAULT_PRESIGN_SECONDS) -> str:
        key = blob_key(sha256)
        ttl = check_presign_ttl(expires_in)
        if self.head(sha256) is None:
            raise FileNotFoundError(f'blob 不存在：{sha256}')
        return f'local://{key}?expires={int(time.time()) + ttl}'


__all__ = ['DEFAULT_LOCAL_ROOT', 'LocalBlobStore']
