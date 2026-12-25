# -*- coding: utf-8 -*-
"""Cloudflare R2（S3 兼容）blob 适配（#4081 / #4083）。

只依赖 R2 已实现的 S3 能力：PutObject / GetObject / HeadObject / DeleteObject /
generate_presigned_url；默认 region ``auto``、Path-Style 寻址。
**不依赖** BucketPolicy / ObjectLock / ACL，也不用第三方文件管理应用——
桶内所有写入都经 :class:`ContentAddressedStore.put_stream` 单一入口。

#4083 起同一个适配类也承载 BYO 单目标写入：:meth:`R2BlobStore.from_credentials`
根据用户自己的 scoped token 构造指向用户 bucket 的实例，不读我方 ENV、不回落我方池。
"""

import os
import re
from typing import BinaryIO, Optional
from urllib.parse import urlsplit

from app.core.exceptions import SBException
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

    def __init__(self, client, *, bucket: str, account_id: str = '', region: str = R2_REGION):
        self.client = client
        self.bucket = bucket
        self.account_id = account_id
        self.region = region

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

    @classmethod
    def from_credentials(
        cls,
        *,
        endpoint_url: str,
        bucket: str,
        access_key_id: str,
        secret_access_key: str,
        region: str = R2_REGION,
        client=None,
    ):
        """由用户 BYO scoped token 构造单目标 store；不读我方 ENV，失败显性抛出。

        ``client`` 仅供单测注入断言调用次数；非空时仍做端点与 bucket 的准入校验，
        但不解析 DNS（测试用域名可离线）。
        """
        from app.services.ai_recognizer.llm_user_config import _assert_public_host

        parsed = urlsplit(endpoint_url or '')
        if (
            parsed.scheme.lower() != 'https'
            or parsed.path not in ('', '/')
            or parsed.query
            or parsed.fragment
            or parsed.username
            or parsed.password
        ):
            raise SBException(code=1001, message='BYO 端点必须是仅含 https 主机名的地址', status_code=400)
        if not bucket or not re.fullmatch(r'[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]', bucket):
            raise SBException(code=1001, message='BYO bucket 名称不合法', status_code=400)
        if not access_key_id or not secret_access_key:
            raise SBException(code=1001, message='BYO scoped token 不完整', status_code=400)
        if client is None:
            _assert_public_host(parsed.hostname or '')
            import boto3
            from botocore.config import Config

            client = boto3.client(
                's3',
                endpoint_url=endpoint_url,
                region_name=region,
                aws_access_key_id=access_key_id,
                aws_secret_access_key=secret_access_key,
                config=Config(signature_version='s3v4', s3={'addressing_style': 'path'}),
            )
        return cls(client, bucket=bucket, region=region)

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
