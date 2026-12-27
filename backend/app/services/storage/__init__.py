# -*- coding: utf-8 -*-
"""研究档案素材的对象存储层（#4081）。

``get_blob_store()`` 全站唯一入口：开发态 LocalBlobStore，生产态 R2BlobStore；
后续 BYO 用户 bucket（#4083）也只返回一个符合 BlobStore 协议的适配实例，
不新增第二套写入逻辑。
"""

import os

from app.services.storage.blob_store import (
    BLOB_PREFIX,
    CHUNK_SIZE,
    DEFAULT_PRESIGN_SECONDS,
    MAX_PRESIGN_SECONDS,
    BlobMeta,
    BlobRef,
    BlobStore,
    ContentAddressedStore,
    blob_key,
    stream_sha256,
)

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
    'get_blob_store',
    'stream_sha256',
]


def get_blob_store() -> BlobStore:
    """按 ``BLOB_STORE_BACKEND`` 选择后端；R2 配置缺失时显性报错，不回落本地盘。"""
    backend = os.getenv('BLOB_STORE_BACKEND', 'local').lower()
    if backend == 'local':
        from app.services.storage.local_blob_store import LocalBlobStore

        local_dir = os.getenv('BLOB_LOCAL_DIR')
        return LocalBlobStore(local_dir) if local_dir else LocalBlobStore()
    if backend == 'r2':
        from app.services.storage.r2_blob_store import R2BlobStore

        return R2BlobStore.from_env()
    raise RuntimeError(f'不支持的 BLOB_STORE_BACKEND：{backend}')
