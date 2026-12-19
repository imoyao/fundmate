# -*- coding: utf-8 -*-
"""OpenRouter 上游：免费模型目录（过滤 / 缓存）与 ProviderSpec 构造。

免费模型判据（不只认名字后缀，按 OpenRouter ``/api/v1/models`` 的元数据过滤）：
1. ``pricing.prompt`` 与 ``pricing.completion`` 都为 0（数字或字符串皆可）；
2. 输出模态含 ``text``（``architecture.output_modalities`` 缺省视为文本）；
3. ``context_length >= OPENROUTER_FREE_MIN_CONTEXT``（默认 4096，挡掉不可用的小玩具）；
4. 环境变量 ``OPENROUTER_FREE_ALLOW`` / ``OPENROUTER_FREE_DENY``（逗号分隔，
   支持 ``fnmatch`` 通配）再做一层运维白/黑名单收口。

缓存：进程内 TTL（``OPENROUTER_FREE_TTL`` 默认 1800s）；刷新失败时保留过期缓存
（``stale=True``），无缓存则返回空清单，不抛错——目录是展示能力，不能把页面拖挂。
API key 只从环境读取，日志与异常不回显。
"""

import fnmatch
import os
import threading
import time
from typing import Any, Dict, List, Optional

import requests
from loguru import logger

from app.services.ai_recognizer import llm_providers

DEFAULT_ENDPOINT = 'https://openrouter.ai/api/v1/chat/completions'
DEFAULT_MODELS_ENDPOINT = 'https://openrouter.ai/api/v1/models'

_CACHE: Dict[str, Any] = {'ts': 0.0, 'models': [], 'updated_at': None}
_LOCK = threading.Lock()


def endpoint() -> str:
    return os.getenv('OPENROUTER_ENDPOINT', DEFAULT_ENDPOINT).strip() or DEFAULT_ENDPOINT


def models_endpoint() -> str:
    return os.getenv('OPENROUTER_MODELS_ENDPOINT', DEFAULT_MODELS_ENDPOINT).strip() or DEFAULT_MODELS_ENDPOINT


def api_key() -> str:
    return os.getenv('OPENROUTER_API_KEY', '').strip()


def default_free_model() -> str:
    return os.getenv('OPENROUTER_MODEL', '').strip()


def backup_enabled() -> bool:
    flag = os.getenv('LLM_BACKUP_ENABLED', '0').strip().lower()
    return flag in ('1', 'true', 'yes', 'on') and bool(api_key() and default_free_model())


def _ttl() -> int:
    try:
        return max(30, int(os.getenv('OPENROUTER_FREE_TTL', '1800')))
    except ValueError:
        return 1800


def _min_context() -> int:
    try:
        return max(0, int(os.getenv('OPENROUTER_FREE_MIN_CONTEXT', '4096')))
    except ValueError:
        return 4096


def _env_patterns(name: str) -> List[str]:
    raw = os.getenv(name, '')
    return [p.strip().lower() for p in raw.split(',') if p.strip()]


def _price_zero(value: Any) -> bool:
    try:
        return float(value) == 0.0
    except (TypeError, ValueError):
        return False


def _allowed(model_id: str) -> bool:
    low = model_id.lower()
    deny = _env_patterns('OPENROUTER_FREE_DENY')
    allow = _env_patterns('OPENROUTER_FREE_ALLOW')
    if any(fnmatch.fnmatch(low, p) for p in deny):
        return False
    if allow and not any(fnmatch.fnmatch(low, p) for p in allow):
        return False
    return True


def is_free_model(item: Dict[str, Any]) -> bool:
    """单条元数据 → 是否纳入免费可用清单（纯函数，便于单测）。"""
    model_id = str(item.get('id') or '').strip()
    if not model_id or not _allowed(model_id):
        return False
    pricing = item.get('pricing') or {}
    if not isinstance(pricing, dict):
        return False
    if not (_price_zero(pricing.get('prompt')) and _price_zero(pricing.get('completion'))):
        return False
    arch = item.get('architecture') or {}
    outputs = arch.get('output_modalities') if isinstance(arch, dict) else None
    if outputs is not None and 'text' not in outputs:
        return False
    try:
        context = int(item.get('context_length') or 0)
    except (TypeError, ValueError):
        context = 0
    if context < _min_context():
        return False
    return True


def _to_public(item: Dict[str, Any]) -> Dict[str, Any]:
    params = item.get('supported_parameters') or []
    model_id = str(item.get('id')).strip()
    provider = model_id.split('/', 1)[0] if '/' in model_id else ''
    return {
        'id': model_id,
        'name': str(item.get('name') or model_id).strip(),
        'provider': provider,
        'context_length': int(item.get('context_length') or 0),
        'supports_response_format': 'response_format' in params,
    }


def _headers() -> dict:
    out = {'Accept': 'application/json'}
    key = api_key()
    if key:
        out['Authorization'] = f'Bearer {key}'
    out['HTTP-Referer'] = 'https://github.com/imoyao/fundmate'
    out['X-Title'] = 'fundmate'
    return out


def _fetch_remote() -> List[Dict[str, Any]]:
    resp = requests.get(models_endpoint(), headers=_headers(), timeout=10)
    resp.raise_for_status()
    data = resp.json()
    rows = data.get('data') if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ValueError('OpenRouter /models 响应缺少 data 数组')
    filtered = [_to_public(x) for x in rows if isinstance(x, dict) and is_free_model(x)]
    filtered.sort(key=lambda m: m['id'])
    return filtered


def free_models(*, force: bool = False) -> Dict[str, Any]:
    """返回 ``{models, updated_at, stale, available}``；失败不抛，保留旧缓存。"""
    now = time.time()
    with _LOCK:
        fresh = bool(_CACHE['models']) and now - _CACHE['ts'] < _ttl()
        if fresh and not force:
            return {
                'models': list(_CACHE['models']),
                'updated_at': _CACHE['updated_at'],
                'stale': False,
                'available': True,
            }
    error = None
    try:
        models = _fetch_remote()
        with _LOCK:
            _CACHE.update(
                {'ts': time.time(), 'models': models, 'updated_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
            )
            return {'models': list(models), 'updated_at': _CACHE['updated_at'], 'stale': False, 'available': True}
    except Exception as exc:  # noqa: BLE001 目录失败降级为旧缓存/空表
        error = exc
    with _LOCK:
        cached = list(_CACHE['models'])
        updated = _CACHE['updated_at']
    if cached:
        logger.warning('[openrouter.catalog] refresh failed, serving stale cache: {}', type(error).__name__)
        return {'models': cached, 'updated_at': updated, 'stale': True, 'available': True}
    logger.warning('[openrouter.catalog] fetch failed: {}', type(error).__name__)
    return {'models': [], 'updated_at': None, 'stale': False, 'available': False}


def free_model_info(model_id: str) -> Optional[Dict[str, Any]]:
    """按 id 查免费模型元数据（未命中返回 None；会触发/复用目录缓存）。"""
    for item in free_models()['models']:
        if item['id'] == model_id:
            return item
    return None


def openrouter_spec(
    model_id: Optional[str] = None,
    *,
    supports_response_format: bool = False,
    charge: str = 'free',
) -> llm_providers.ProviderSpec:
    model = (model_id or default_free_model() or 'openrouter-default').strip()
    return llm_providers.ProviderSpec(
        name='openrouter',
        endpoint=endpoint(),
        api_key=api_key(),
        model=model,
        strip_thinking=True,
        supports_image=False,
        extra_headers=(('HTTP-Referer', 'https://github.com/imoyao/fundmate'), ('X-Title', 'fundmate')),
        supports_response_format=supports_response_format,
        is_agent=True,
        charge=charge,
    )
