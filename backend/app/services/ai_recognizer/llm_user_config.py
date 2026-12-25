# -*- coding: utf-8 -*-
"""用户自定义 LLM 配置（BYOK）与每轮模型选择解析。

三条边界：
1. **SSRF**：用户自填 Base URL 只允许 https、无内嵌凭据/查询串，DNS 解析结果
   必须是公网地址（拒绝私网 / 回环 / 链路本地 / 保留段）；请求一律
   ``allow_redirects=False``。DNS 重绑定残余风险在文档中注明（个人应用可接受）。
2. **凭据**：Key 经 ``llm_credentials`` Fernet 加密落库；接口只回末 4 位，
   日志与异常不回显明文。
3. **选择**：偏好键 ``agent-model-selection`` 存于 ``user_preferences``：
   - 无显式偏好 → 有 BYOK 配置则默认选中最新一条，否则系统默认档；
   - ``{"kind":"system"}`` → 系统默认档；
   - ``{"kind":"openrouter_free","model":"..."}`` → OpenRouter 免费模型（需在目录内）；
   - ``{"kind":"custom","config_id":N}`` → 用户自己的配置。
   显式偏好始终优先；任何失效选择都 **fail-loud**，不静默回落系统 Key。
"""

import ipaddress
import json
import os
import re
import socket
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

import requests
from sqlalchemy import func

from app.core.exceptions import ErrorCode, SBException
from app.domains.agent.models import UserLlmConfig
from app.domains.users.models import UserPreference
from app.services.ai_recognizer import llm_credentials, llm_openrouter, llm_providers, llm_selection

SELECTION_PREF_KEY = 'agent-model-selection'
FREE_USAGE_FEATURE = 'agent_free_model'
MAX_NAME_LEN = 40
MAX_KEY_LEN = 512
_MODEL_ID_RE = re.compile(r'^[A-Za-z0-9._:/@+-]{1,128}$')


def _bad_request(message: str) -> SBException:
    return SBException(code=ErrorCode.INVALID_PARAMS.code, message=message, status_code=400)


def _unavailable(message: str) -> SBException:
    return SBException(
        code=ErrorCode.OCR_SERVICE_UNAVAILABLE.code,
        message=message,
        status_code=ErrorCode.OCR_SERVICE_UNAVAILABLE.http_status,
    )


def _max_configs() -> int:
    try:
        return max(1, int(os.getenv('LLM_USER_CONFIG_MAX', '10')))
    except ValueError:
        return 10


# ── URL / 模型 ID 校验（SSRF 边界）──


def _assert_public_host(host: str) -> None:
    if not host:
        raise _bad_request('Base URL 缺少主机名')
    low = host.strip().lower().rstrip('.')
    if low in ('localhost', 'localhost.localdomain') or low.endswith('.local') or low.endswith('.internal'):
        raise _bad_request('Base URL 不允许指向本机或内网地址')
    try:
        infos = socket.getaddrinfo(low, None, proto=socket.IPPROTO_TCP)
    except OSError:
        raise _bad_request('Base URL 域名无法解析') from None
    if not infos:
        raise _bad_request('Base URL 域名无法解析')
    for info in infos:
        raw_ip = info[4][0]
        try:
            ip = ipaddress.ip_address(raw_ip)
        except ValueError:
            raise _bad_request('Base URL 域名解析结果不合法') from None
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise _bad_request('Base URL 不允许指向本机或内网地址')


def normalize_base_url(url: str) -> str:
    """格式校验 + 规范化（不改语义）：仅 https、无 userinfo/query/fragment、去尾斜杠。"""
    raw = (url or '').strip()
    if not raw or len(raw) > 300:
        raise _bad_request('Base URL 不能为空且不超过 300 字符')
    parsed = urlsplit(raw)
    if parsed.scheme.lower() != 'https':
        raise _bad_request('Base URL 必须使用 https')
    if parsed.username or parsed.password:
        raise _bad_request('Base URL 不允许包含用户名或密码')
    if parsed.query or parsed.fragment:
        raise _bad_request('Base URL 不允许携带查询串或片段')
    if not parsed.hostname:
        raise _bad_request('Base URL 缺少主机名')
    port = f':{parsed.port}' if parsed.port else ''
    path = (parsed.path or '').rstrip('/')
    return f'https://{parsed.hostname.lower()}{port}{path}'


def validate_base_url(url: str) -> str:
    """保存前校验（格式 + DNS 公网地址）并返回规范化结果。"""
    normalized = normalize_base_url(url)
    host = urlsplit(normalized).hostname or ''
    _assert_public_host(host)
    return normalized


def chat_endpoint(base_url: str) -> str:
    base = normalize_base_url(base_url)
    return base if base.endswith('/chat/completions') else f'{base}/chat/completions'


def vendor_models_endpoint(base_url: str) -> str:
    base = normalize_base_url(base_url)
    if base.endswith('/chat/completions'):
        base = base[: -len('/chat/completions')]
    return f'{base}/models'


def validate_model_id(model_id: str) -> str:
    value = (model_id or '').strip()
    if not _MODEL_ID_RE.match(value):
        raise _bad_request('模型 ID 只能包含字母、数字和 . _ : / @ + -，且不超过 128 字符')
    return value


# ── 加密 Key 读写 ──


def _encrypt_key(api_key: str) -> tuple:
    try:
        version = llm_credentials.current_key_version()
        return llm_credentials.encrypt_secret(api_key, version), version
    except llm_credentials.LLMCredentialKeyMissing as exc:
        raise _unavailable(str(exc)) from exc


def _decrypt_key(row: UserLlmConfig) -> str:
    try:
        return llm_credentials.decrypt_secret(row.api_key_cipher, row.key_version)
    except llm_credentials.LLMCredentialKeyMissing as exc:
        raise _unavailable(str(exc)) from exc
    except llm_credentials.LLMCredentialCorrupt as exc:
        raise _unavailable('自定义模型凭据无法解密，请重新保存配置') from exc


# ── CRUD ──


def config_to_dict(row: UserLlmConfig, api_key_hint: str = '') -> Dict[str, Any]:
    masked = llm_credentials.mask_key(api_key_hint) if api_key_hint else '********'
    return {
        'id': row.id,
        'name': row.name,
        'base_url': row.base_url,
        'model_id': row.model_id,
        'api_key_masked': masked,
        'supports_response_format': bool(row.supports_response_format),
        'created_at': row.created_at.isoformat() if row.created_at else None,
        'updated_at': row.updated_at.isoformat() if row.updated_at else None,
    }


def _sanitize_name(name: str) -> str:
    value = (name or '').strip()
    if not value or len(value) > MAX_NAME_LEN:
        raise _bad_request(f'配置名称不能为空且不超过 {MAX_NAME_LEN} 字符')
    return value


def list_configs(db, user_id: int) -> List[Dict[str, Any]]:
    rows = db.query(UserLlmConfig).filter(UserLlmConfig.user_id == user_id).order_by(UserLlmConfig.id.desc()).all()
    return [config_to_dict(r) for r in rows]


def get_owned(db, user_id: int, config_id: int) -> UserLlmConfig:
    row = db.query(UserLlmConfig).filter(UserLlmConfig.id == config_id, UserLlmConfig.user_id == user_id).first()
    if row is None:
        raise SBException(code=ErrorCode.RESOURCE_NOT_FOUND.code, message='自定义模型配置不存在', status_code=404)
    return row


def create_config(db, user_id: int, data: Dict[str, Any]) -> UserLlmConfig:
    name = _sanitize_name(data.get('name', ''))
    base_url = validate_base_url(data.get('base_url', ''))
    model_id = validate_model_id(data.get('model_id', ''))
    api_key = (data.get('api_key') or '').strip()
    if not api_key or len(api_key) > MAX_KEY_LEN:
        raise _bad_request('API Key 不能为空且不超过 512 字符')
    count = db.query(func.count(UserLlmConfig.id)).filter(UserLlmConfig.user_id == user_id).scalar() or 0
    if count >= _max_configs():
        raise _bad_request(f'自定义模型配置最多 {_max_configs()} 条，请先删除不用的配置')
    dup = db.query(UserLlmConfig).filter(UserLlmConfig.user_id == user_id, UserLlmConfig.name == name).first()
    if dup is not None:
        raise _bad_request('配置名称已存在，请换一个名称')
    cipher, version = _encrypt_key(api_key)
    row = UserLlmConfig(
        user_id=user_id,
        name=name,
        base_url=base_url,
        model_id=model_id,
        api_key_cipher=cipher,
        key_version=version,
        supports_response_format=bool(data.get('supports_response_format', False)),
    )
    db.add(row)
    db.flush()
    return row


def update_config(db, user_id: int, config_id: int, data: Dict[str, Any]) -> UserLlmConfig:
    row = get_owned(db, user_id, config_id)
    if 'name' in data and data['name'] is not None:
        new_name = _sanitize_name(data['name'])
        dup = (
            db.query(UserLlmConfig)
            .filter(
                UserLlmConfig.user_id == user_id,
                UserLlmConfig.name == new_name,
                UserLlmConfig.id != row.id,
            )
            .first()
        )
        if dup is not None:
            raise _bad_request('配置名称已存在，请换一个名称')
        row.name = new_name
    if 'base_url' in data and data['base_url'] is not None:
        row.base_url = validate_base_url(data['base_url'])
    if 'model_id' in data and data['model_id'] is not None:
        row.model_id = validate_model_id(data['model_id'])
    if 'supports_response_format' in data and data['supports_response_format'] is not None:
        row.supports_response_format = bool(data['supports_response_format'])
    if data.get('api_key'):
        api_key = str(data['api_key']).strip()
        if len(api_key) > MAX_KEY_LEN:
            raise _bad_request('API Key 不超过 512 字符')
        row.api_key_cipher, row.key_version = _encrypt_key(api_key)
    db.flush()
    return row


def delete_config(db, user_id: int, config_id: int) -> None:
    row = get_owned(db, user_id, config_id)
    db.delete(row)
    db.flush()


# ── 每轮选择解析 ──


def _load_selection_value(db, user_id: int) -> Optional[dict]:
    pref = (
        db.query(UserPreference)
        .filter(UserPreference.user_id == user_id, UserPreference.key == SELECTION_PREF_KEY)
        .first()
    )
    if pref is None or not pref.value:
        return None
    try:
        value = json.loads(pref.value)
    except (TypeError, ValueError):
        raise _bad_request('模型选择配置已损坏，请在「AI 模型」设置中重新选择') from None
    if not isinstance(value, dict):
        raise _bad_request('模型选择配置无效，请在「AI 模型」设置中重新选择')
    return value


def _resolve_free_model(value: dict) -> llm_selection.Selection:
    model_id = str(value.get('model') or value.get('model_id') or '').strip()
    if not model_id:
        raise _bad_request('请先选择要使用的免费模型')
    if not llm_openrouter.api_key():
        raise _unavailable('服务端未配置 OPENROUTER_API_KEY，免费模型暂不可用')
    info = llm_openrouter.free_model_info(model_id)
    if info is None:
        raise _bad_request('所选模型不在当前免费模型清单中，请在「AI 模型」设置中重新选择')
    spec = llm_openrouter.openrouter_spec(
        model_id,
        supports_response_format=bool(info.get('supports_response_format')),
        charge='free',
    )
    return llm_selection.Selection(
        kind=llm_selection.OPENROUTER_FREE,
        label=info.get('name') or model_id,
        model_id=model_id,
        spec=spec,
    )


def _resolve_custom(db, user_id: int, value: dict) -> llm_selection.Selection:
    try:
        config_id = int(value.get('config_id'))
    except (TypeError, ValueError):
        raise _bad_request('自定义模型配置参数无效，请重新选择') from None
    row = db.query(UserLlmConfig).filter(UserLlmConfig.id == config_id, UserLlmConfig.user_id == user_id).first()
    if row is None:
        raise SBException(
            code=ErrorCode.RESOURCE_NOT_FOUND.code, message='自定义模型配置不存在，请重新选择', status_code=404
        )
    host = urlsplit(row.base_url).hostname or ''
    _assert_public_host(host)
    key = _decrypt_key(row)
    spec = llm_providers.ProviderSpec(
        name=f'custom:{row.id}',
        endpoint=chat_endpoint(row.base_url),
        api_key=key,
        model=row.model_id,
        strip_thinking=True,
        supports_image=False,
        supports_response_format=bool(row.supports_response_format),
        is_agent=True,
        charge='user',
    )
    return llm_selection.Selection(
        kind=llm_selection.CUSTOM,
        label=row.name,
        model_id=row.model_id,
        config_id=row.id,
        spec=spec,
    )


def resolve_selection_value(db, user_id: int, value: dict) -> llm_selection.Selection:
    """把一个选择偏好值解析为可执行的 Selection；失效即 fail-loud。"""
    kind = str(value.get('kind') or llm_selection.SYSTEM).strip()
    if kind == llm_selection.SYSTEM:
        return llm_selection.Selection()
    if kind == llm_selection.OPENROUTER_FREE:
        return _resolve_free_model(value)
    if kind == llm_selection.CUSTOM:
        return _resolve_custom(db, user_id, value)
    raise _bad_request('未知的模型选择类型，请在「AI 模型」设置中重新选择')


def resolve_selection(db, user_id: int) -> llm_selection.Selection:
    """读取偏好并解析为可执行的 Selection；任何失效都抛错（不静默回落）。

    无显式偏好时：有 BYOK 配置则默认选中最新一条，否则走系统默认档；
    显式偏好（含 system / openrouter_free / custom）始终优先不被覆盖。
    """
    value = _load_selection_value(db, user_id)
    if value is None:
        row = db.query(UserLlmConfig).filter(UserLlmConfig.user_id == user_id).order_by(UserLlmConfig.id.desc()).first()
        if row is None:
            return llm_selection.Selection()
        return _resolve_custom(db, user_id, {'config_id': row.id})
    return resolve_selection_value(db, user_id, value)


def load_selection_raw(db, user_id: int) -> Optional[dict]:
    """读原始选择偏好（不解析、不校验，目录页容错展示用）。"""
    return _load_selection_value(db, user_id)


def selection_to_dict(selection: llm_selection.Selection) -> dict:
    return {
        'kind': selection.kind,
        'label': selection.label,
        'model_id': selection.model_id,
        'config_id': selection.config_id,
    }


def save_selection(db, user_id: int, data: dict) -> llm_selection.Selection:
    """校验并持久化模型选择；校验失败不写库（避免把坏值留给下一轮）。"""
    value: Dict[str, Any] = {'kind': str(data.get('kind') or llm_selection.SYSTEM).strip()}
    if value['kind'] == llm_selection.OPENROUTER_FREE:
        model = str(data.get('model') or data.get('model_id') or '').strip()
        if not model:
            raise _bad_request('请先选择要使用的免费模型')
        value['model'] = model
    elif value['kind'] == llm_selection.CUSTOM:
        if data.get('config_id') is None:
            raise _bad_request('请先选择自定义模型配置')
        value['config_id'] = data.get('config_id')
    selection = resolve_selection_value(db, user_id, value)
    payload = json.dumps(value, ensure_ascii=False)
    pref = (
        db.query(UserPreference)
        .filter(UserPreference.user_id == user_id, UserPreference.key == SELECTION_PREF_KEY)
        .first()
    )
    if pref is None:
        pref = UserPreference(user_id=user_id, key=SELECTION_PREF_KEY, value=payload)
        db.add(pref)
    else:
        pref.value = payload
    db.flush()
    return selection


# ── 探查 / 测试连接（不落库的辅助能力）──


def _vendor_headers(api_key: str, *, json_body: bool = False) -> dict:
    headers = {'Authorization': f'Bearer {api_key}', 'Accept': 'application/json'}
    if json_body:
        headers['Content-Type'] = 'application/json'
    return headers


def probe_vendor_models(base_url: str, api_key: str) -> List[str]:
    """用用户 Key 拉厂商 ``/models`` 清单（探查可填的模型 ID）。"""
    normalized = validate_base_url(base_url)
    key = (api_key or '').strip()
    if not key:
        raise _bad_request('请先填写 API Key')
    url = vendor_models_endpoint(normalized)
    try:
        resp = requests.get(url, headers=_vendor_headers(key), timeout=10, allow_redirects=False)
    except requests.RequestException:
        raise _bad_request('无法连接该厂商接口，请检查 Base URL 是否正确') from None
    if resp.status_code >= 400:
        kind = llm_providers.classify_error(resp.status_code)
        raise _bad_request(llm_providers.USER_MESSAGES.get(kind, '探查模型失败'))
    try:
        payload = resp.json()
    except ValueError:
        raise _bad_request('厂商 /models 响应不是合法 JSON') from None
    rows = payload.get('data') if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise _bad_request('厂商 /models 响应缺少 data 数组')
    ids = sorted({str(r.get('id')).strip() for r in rows if isinstance(r, dict) and r.get('id')})
    return ids[:200]


def test_vendor_connection(base_url: str, model_id: str, api_key: str) -> Dict[str, Any]:
    """最小对话请求验证 Base URL / 模型 ID / Key 三者可用；返回模型自答摘要。"""
    normalized = validate_base_url(base_url)
    model = validate_model_id(model_id)
    key = (api_key or '').strip()
    if not key:
        raise _bad_request('请先填写 API Key')
    body = {
        'model': model,
        'messages': [{'role': 'user', 'content': '只回复 OK'}],
        'max_tokens': 8,
        'temperature': 0,
    }
    try:
        resp = requests.post(
            chat_endpoint(normalized),
            headers=_vendor_headers(key, json_body=True),
            json=body,
            timeout=20,
            allow_redirects=False,
        )
    except requests.RequestException:
        raise _bad_request('连接上游超时或网络失败') from None
    if resp.status_code >= 400:
        kind = llm_providers.classify_error(resp.status_code)
        raise _bad_request(
            f'连接失败（HTTP {resp.status_code}）：{llm_providers.USER_MESSAGES.get(kind, "请稍后重试")}'
        )
    try:
        data = resp.json()
        content = data['choices'][0]['message']['content'] or ''
    except (ValueError, KeyError, IndexError, TypeError):
        raise _bad_request('上游响应格式不符合 OpenAI 兼容协议') from None
    return {'ok': True, 'model': model, 'reply': str(content).strip()[:120]}


def resolve_test_target(
    db,
    user_id: int,
    base_url: Optional[str],
    model_id: Optional[str],
    api_key: Optional[str],
    config_id: Optional[int],
) -> tuple:
    """测试连接 / 探查的入参合并：优先用请求里显式给的，缺项回退已保存配置。"""
    saved = get_owned(db, user_id, config_id) if config_id else None
    final_base = (base_url or (saved.base_url if saved else '') or '').strip()
    final_model = (model_id or (saved.model_id if saved else '') or '').strip()
    final_key = (api_key or '').strip()
    if not final_key and saved is not None:
        final_key = _decrypt_key(saved)
    return final_base, final_model, final_key
