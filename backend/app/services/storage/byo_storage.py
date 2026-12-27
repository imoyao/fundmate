# -*- coding: utf-8 -*-
"""用户自带 R2/S3 存储授权（#4083，设计稿 §9.11.2 / §9.11.6）。

- 凭证复用 ``llm_credentials`` 的 Fernet 加密与版本轮换，只存
  ``UserStorageConfig.access_key_cipher``；接口响应只回末 4 位，绝不回显明文；
- 每人至多一条激活配置（``user_id`` 唯一）⇒ BYO 写入是**单目标**，
  不会「顺手在我方池里也存一份」；
- 撤销授权 = 删配置行，绝不级联删 ``research_material``；重新授权后按原
  ``object_key`` 自动恢复（§9.11.3 断链预期态）。
"""

from __future__ import annotations

import json
from typing import Optional, Protocol
from urllib.parse import urlsplit

from app.core.exceptions import ErrorCode, SBException
from app.models.user_storage_config import UserStorageConfig
from app.services.ai_recognizer import llm_credentials
from app.services.ai_recognizer.llm_user_config import _assert_public_host
from app.services.storage.r2_blob_store import R2BlobStore

BYO_PROVIDERS = ('r2', 's3')
BYO_FAILURE_MESSAGE = 'BYO 存储写入失败，请检查授权与 bucket 权限（未写入我方存储）'


class _SessionProtocol(Protocol):
    def query(self, model): ...

    def add(self, instance) -> None: ...

    def delete(self, instance) -> None: ...

    def flush(self) -> None: ...


def _bad(message: str) -> SBException:
    return SBException(code=ErrorCode.INVALID_PARAMS.value[0], message=message, status_code=400)


def active_byo_config(db: _SessionProtocol, user_id: int) -> Optional[UserStorageConfig]:
    """当前授权态；无配置或已撤销返回 None（断链预期态的判定源）。"""
    return db.query(UserStorageConfig).filter_by(user_id=user_id).first()


def byo_status(row: Optional[UserStorageConfig]) -> dict:
    """脱敏的授权状态；明文 access key 永不进入响应。"""
    if row is None:
        return {'configured': False, 'provider': None, 'endpoint_url': '', 'bucket': '', 'region': ''}
    try:
        creds = decrypt_credentials(row)
        masked = llm_credentials.mask_key(creds['secret_access_key'])
    except llm_credentials.LLMCredentialCorrupt:
        masked = '****'
    return {
        'configured': True,
        'provider': row.provider,
        'endpoint_url': row.endpoint_url,
        'bucket': row.bucket,
        'region': row.region,
        'access_key_masked': masked,
        'key_version': row.key_version,
    }


def decrypt_credentials(row: UserStorageConfig) -> dict:
    """解密 BYO scoped token；密钥轮换后旧密文不可解则显性报错，不回落。"""
    payload = llm_credentials.decrypt_secret(row.access_key_cipher, row.key_version)
    creds = json.loads(payload)
    if not isinstance(creds, dict) or not creds.get('access_key_id') or not creds.get('secret_access_key'):
        raise llm_credentials.LLMCredentialCorrupt('BYO 凭据内容不完整')
    return creds


def configure_byo(
    db: _SessionProtocol,
    user_id: int,
    *,
    endpoint_url: str,
    bucket: str,
    access_key_id: str,
    secret_access_key: str,
    provider: str = 'r2',
    region: str = '',
) -> dict:
    """写入或替换用户的单目标 BYO 授权；scoped token 只以 Fernet 密文落库。"""
    if provider not in BYO_PROVIDERS:
        raise _bad('BYO provider 仅支持 r2 / s3')
    url = (endpoint_url or '').strip()
    if not url.startswith('https://') or len(url) > 300:
        raise _bad('BYO 端点必须是 https 地址且不超过 300 字符')
    parsed = urlsplit(url)
    _assert_public_host(parsed.hostname or '')
    if not (access_key_id or '').strip() or not (secret_access_key or '').strip():
        raise _bad('BYO scoped token 不能为空')
    effective_region = (region or '').strip() or 'auto'
    version = llm_credentials.current_key_version()
    cipher = llm_credentials.encrypt_secret(
        json.dumps(
            {'access_key_id': access_key_id.strip(), 'secret_access_key': secret_access_key.strip()},
            separators=(',', ':'),
        ),
        version,
    )

    row = active_byo_config(db, user_id)
    if row is None:
        row = UserStorageConfig(user_id=user_id)
        db.add(row)
    row.provider = provider
    row.endpoint_url = url
    row.bucket = (bucket or '').strip()
    row.region = effective_region
    row.access_key_cipher = cipher
    row.key_version = version
    db.flush()
    return byo_status(row)


def revoke_byo(db: _SessionProtocol, user_id: int) -> dict:
    """撤销授权：只删配置行，研究档案记录与原件 object_key 全部保留。"""
    row = active_byo_config(db, user_id)
    if row is not None:
        db.delete(row)
        db.flush()
    return byo_status(None)


def byo_store_for(row: UserStorageConfig, *, client=None) -> R2BlobStore:
    """按当前授权态构造只指向用户 bucket 的薄 S3 适配；失败显性抛出。"""
    creds = decrypt_credentials(row)
    return R2BlobStore.from_credentials(
        endpoint_url=row.endpoint_url,
        bucket=row.bucket,
        access_key_id=creds['access_key_id'],
        secret_access_key=creds['secret_access_key'],
        region=row.region,
        client=client,
    )
