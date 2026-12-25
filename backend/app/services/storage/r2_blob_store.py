# -*- coding: utf-8 -*-
"""Cloudflare R2（S3 兼容）blob 适配（#4081）。

只依赖 R2 已实现的 S3 能力：PutObject / GetObject / HeadObject / DeleteObject /
generate_presigned_url；region 固定 ``auto``、Path-Style 寻址。
**不依赖** BucketPolicy / ObjectLock / ACL，也不用第三方文件管理应用——
桶内所有写入都经 :class:`ContentAddressedStore.put_stream` 单一入口。
"""

import os
from typing import BinaryIO, Optional

from app.services.storage.blob_store import (
    DEFAULT_PRESIGN_SECONDS,
    BlobMeta,
    ContentAddressedStore,
    blob_key,
    check_presign_ttl,
)

R2_REGION = 'auto'


def _is_not_found(exc: Exception) -> bool:
    response = getattr(exc, 'response', None) or {}
    code = str((response.get('Error') or {}).get('Code', ''))
    status = (response.get('ResponseMetadata') or {}).get('HTTPStatusCode')
    return code in ('404', 'NoSuchKey', 'NotFound') or status == 404


class R2BlobStore(ContentAddressedStore):
    """薄 S3 适配：``client`` 可注入以便单测断言调用次数与参数，不碰真实网络。"""

    def __init__(self, client, *, bucket: str, account_id: str = ''):
        self.client = client
        self.bucket = bucket
        self.account_id = account_id

    @classmethod
    def from_env(cls, *, client=None):
        """从 ENV 构造生产客户端；缺凭证即显性报错，不静默回落本地盘。"""
        bucket = os.getenv('R2_BUCKET', '')
        account_id = os.getenv('R2_ACCOUNT_ID', '')
        access_key = os.getenv('R2_ACCESS_KEY_ID', '')
        secret_key = os.getenv('R2_SECRET_ACCESS_KEY', '')
        missing = [
            name
            for name, value in (
                ('R2_BUCKET', bucket),
                ('R2_ACCOUNT_ID', account_id),
                ('R2_ACCESS_KEY_ID', access_key),
                ('R2_SECRET_ACCESS_KEY', secret_key),
            )
            if not value
        ]
        if missing:
            raise RuntimeError('R2 存储配置缺失：' + ', '.join(missing))
        if client is None:
            import boto3
            from botocore.config import Config

            client = boto3.client(
                's3',
                endpoint_url=f'https://{account_id}.r2.cloudflarestorage.com',
                region_name=R2_REGION,
                aws_access_key_id=access_key,
                aws_secret_access_key=secret_key,
                config=Config(signature_version='s3v4', s3={'addressing_style': 'path'}),
            )
        return cls(client, bucket=bucket, account_id=account_id)

    def _head_raw(self, key: str) -> Optional[BlobMeta]:
        try:
            resp = self.client.head_object(Bucket=self.bucket, Key=key)
        except Exception as exc:  # noqa: BLE001  botocore ClientError 及测试替身异常
            if _is_not_found(exc):
                return None
            raise
        return BlobMeta(
            size=int(resp.get('ContentLength', 0)),
            content_type=resp.get('ContentType', 'application/octet-stream'),
        )

    def _put_raw(self, key: str, tmp_path: str, *, content_type: str) -> None:
        with open(tmp_path, 'rb') as fh:
            self.client.put_object(Bucket=self.bucket, Key=key, Body=fh, ContentType=content_type)

    def get_stream(self, sha256: str) -> BinaryIO:
        try:
            return self.client.get_object(Bucket=self.bucket, Key=blob_key(sha256))['Body']
        except Exception as exc:  # noqa: BLE001  见 _head_raw
            if _is_not_found(exc):
                raise FileNotFoundError(f'blob 不存在：{sha256}') from exc
            raise

    def delete(self, sha256: str) -> bool:
        key = blob_key(sha256)
        if self._head_raw(key) is None:
            return False
        self.client.delete_object(Bucket=self.bucket, Key=key)
        return True

    def presign_get(self, sha256: str, *, expires_in: int = DEFAULT_PRESIGN_SECONDS) -> str:
        key = blob_key(sha256)
        ttl = check_presign_ttl(expires_in)
        if self._head_raw(key) is None:
            raise FileNotFoundError(f'blob 不存在：{sha256}')
        return self.client.generate_presigned_url(
            'get_object', Params={'Bucket': self.bucket, 'Key': key}, ExpiresIn=ttl
        )


__all__ = ['R2_REGION', 'R2BlobStore']
