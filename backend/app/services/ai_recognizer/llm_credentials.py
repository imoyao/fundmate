# -*- coding: utf-8 -*-
"""用户自定义 LLM（BYOK）API Key 的加密存储原语。

与 MCP 凭据（``services/mcp/user_credentials.py``）同口径但**独立密钥**：
``LLM_CREDENTIAL_KEY``（版本 N 读 ``LLM_CREDENTIAL_KEY_V<N>``），版本号在
``LLM_CREDENTIAL_KEY_VERSION``（默认 1）。缺密钥直接抛错，绝不降级明文落库。
"""

import os
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken


class LLMCredentialKeyMissing(RuntimeError):
    """加密密钥未配置——必须配置后重试，绝不降级为明文存储。"""


class LLMCredentialCorrupt(RuntimeError):
    """密文无法解密（密钥轮换后旧密钥已删，或数据被篡改）。"""


def current_key_version() -> int:
    raw = (os.getenv('LLM_CREDENTIAL_KEY_VERSION') or '1').strip()
    try:
        version = int(raw)
    except ValueError:
        raise LLMCredentialKeyMissing('LLM_CREDENTIAL_KEY_VERSION 必须是整数') from None
    if version < 1:
        raise LLMCredentialKeyMissing('LLM_CREDENTIAL_KEY_VERSION 必须 >= 1')
    return version


def _fernet_for(version: int) -> Fernet:
    env_name = 'LLM_CREDENTIAL_KEY' if version == 1 else f'LLM_CREDENTIAL_KEY_V{version}'
    raw = (os.getenv(env_name) or '').strip()
    if not raw:
        raise LLMCredentialKeyMissing(f'未配置 {env_name}，自定义模型暂不可用')
    try:
        return Fernet(raw.encode('ascii'))
    except (ValueError, TypeError) as exc:
        raise LLMCredentialKeyMissing(f'{env_name} 不是合法的 Fernet 密钥') from exc


def encrypt_secret(secret: str, version: int) -> str:
    return _fernet_for(version).encrypt(secret.encode('utf-8')).decode('ascii')


def decrypt_secret(cipher_text: str, version: int) -> str:
    try:
        return _fernet_for(version).decrypt(cipher_text.encode('ascii')).decode('utf-8')
    except (InvalidToken, ValueError, TypeError, UnicodeDecodeError) as exc:
        raise LLMCredentialCorrupt(f'自定义模型凭据无法解密（key_version={version}）') from exc


def mask_key(secret: Optional[str]) -> str:
    """只露末 4 位；任何接口 / 日志不得返回完整 Key。"""
    if not secret:
        return ''
    tail = secret[-4:] if len(secret) >= 4 else ''
    return f'****{tail}' if tail else '****'
