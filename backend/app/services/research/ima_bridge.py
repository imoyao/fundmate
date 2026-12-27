# -*- coding: utf-8 -*-
"""IMA ↔ 研究档案的受控桥接（#4133，设计稿 §9.12）。

- **读**：只从用户自选并持久化在服务端的目标知识库列举 / 取原文，经 #4069
  ``ingest_research_material`` 落库为 ``research_material``；AI 摘要与判断快照仍由我方库内生成。
- **写（镜像）**：仅用户显式勾选同步时，把素材**原始 URL** 单向镜像到用户自己的
  目标平铺库（``import_urls``）；绝不上传 ``ai_summary`` / ``note`` /
  ``research_snapshot``，不按基金建目录。
- **断链**：断开 IMA 只删连接凭据，不级联删除档案记录与快照。
"""

import io
import json
from typing import Any, Callable, Dict, List, Optional

from app.core import db_factory
from app.models.research_material import ResearchMaterial
from app.models.user_ima_target_kb import UserImaTargetKb
from app.services.mcp import user_credentials
from app.services.research import ima_client
from app.services.research import ingest as research_ingest
from app.services.storage import research_materials

_MAX_LIST_PAGES = 5
_EXT_BY_MEDIA_TYPE = {1: '.pdf', 3: '.docx', 4: '.pptx', 5: '.xlsx', 7: '.png', 9: '.md', 20: '.txt'}


def connection_status(user_id: int) -> Dict[str, Any]:
    """连接态、用户自选目标库与授权明示文案（绝不含凭证明文）。"""
    row = user_credentials.load_credential(user_id, ima_client.IMA_PROVIDER)
    target = ima_client.user_target_kb(user_id)
    try:
        allowed = list(ima_client.resolve_allowed_kb_ids(user_id))
    except ima_client.ImaWhitelistError:
        allowed = []
    return {
        'connected': row is not None and row.auth_type == 'static_token',
        'target_knowledge_base_id': target['knowledge_base_id'] if target else '',
        'target_knowledge_base_name': target['knowledge_base_name'] if target else '',
        'allowed_knowledge_base_ids': allowed,
        'default_knowledge_base_id': ima_client.default_kb_id(user_id),
        'scope_notice': ima_client.SCOPE_NOTICE,
        'authority_notice': ima_client.AUTHORITY_NOTICE,
    }


def list_account_knowledge_bases(user_id: int, *, post_fn: Optional[Callable] = None) -> List[Dict[str, Any]]:
    """列出当前用户账号下可选的目标知识库（仅元数据，不读正文）。"""
    creds = ima_client.load_credentials(user_id)
    selected = ima_client.user_target_kb(user_id)
    selected_id = selected['knowledge_base_id'] if selected else ''
    return [
        {**item, 'selected': item['knowledge_base_id'] == selected_id}
        for item in ima_client.list_account_knowledge_bases(creds, post_fn=post_fn)
    ]


def select_target_kb(user_id: int, knowledge_base_id: str, *, post_fn: Optional[Callable] = None) -> Dict[str, Any]:
    """用户显式选定 / 更换目标知识库（#4144，与同步账号绑定同范式）。

    候选必须来自当前用户 IMA 账号的真实列举，不接受任意伪造 id；
    若配了运维级 ENV 上限，还必须落在上限交集内。
    """
    kb_id = (knowledge_base_id or '').strip()
    creds = ima_client.load_credentials(user_id)
    candidates = ima_client.list_account_knowledge_bases(creds, post_fn=post_fn)
    match = next((item for item in candidates if item['knowledge_base_id'] == kb_id), None)
    if match is None:
        raise ima_client.ImaWhitelistError('目标知识库不在你的 IMA 账号下，已拒绝选择')
    ceiling = ima_client.allowed_kb_ids()
    if ceiling and kb_id not in ceiling:
        raise ima_client.ImaWhitelistError('目标知识库不在允许范围内，已拒绝选择')
    db = db_factory.user_session_factory()()
    try:
        row = db.query(UserImaTargetKb).filter(UserImaTargetKb.user_id == user_id).first()
        if row is None:
            row = UserImaTargetKb(user_id=user_id)
            db.add(row)
        row.knowledge_base_id = kb_id
        row.knowledge_base_name = match['name']
        db.commit()
    finally:
        db.close()
    return connection_status(user_id)


def clear_target_kb(user_id: int) -> Dict[str, Any]:
    """移除目标库绑定：之后内容读写一律 fail-closed，已存研究资料不受影响。"""
    db = db_factory.user_session_factory()()
    try:
        db.query(UserImaTargetKb).filter(UserImaTargetKb.user_id == user_id).delete()
        db.commit()
    finally:
        db.close()
    return connection_status(user_id)


def static_token_payload(client_id: str, api_key: str) -> str:
    """通用静态连接入口与研究档案连接入口共用的凭据序列化（绝不入日志）。"""
    cid = (client_id or '').strip()
    key = (api_key or '').strip()
    if not cid or not key:
        raise ima_client.ImaError('请填写 Client ID 与 API Key')
    return json.dumps({'client_id': cid, 'api_key': key}, ensure_ascii=False)


def save_connection(user_id: int, client_id: str, api_key: str) -> Dict[str, Any]:
    """保存用户自己的 IMA 账号级静态凭证（Fernet 加密，按 user_id 隔离）。"""
    payload = static_token_payload(client_id, api_key)
    user_credentials.save_static_token(user_id, ima_client.IMA_PROVIDER, payload)
    return connection_status(user_id)


def verify_connection(user_id: int, *, post_fn: Optional[Callable] = None) -> Dict[str, Any]:
    """连接页校验：验证凭证并列出账号下可选知识库，不触发 MCP tools/list 握手。

    选库前不读任何知识库正文，也不会因未配 ENV 白名单而失败（#4144）。
    """
    candidates = list_account_knowledge_bases(user_id, post_fn=post_fn)
    tools = [{'name': item['knowledge_base_id'], 'description': item['name']} for item in candidates[:50]]
    status = connection_status(user_id)
    return {
        'kind': 'ima_knowledge',
        'tools': tools,
        'tool_count': len(candidates),
        'target_knowledge_base_id': status['target_knowledge_base_id'],
    }


def disconnect(user_id: int) -> Dict[str, Any]:
    """断开 IMA：只删凭据，档案记录 / AI 摘要 / 判断快照全保留。"""
    user_credentials.delete_credential(user_id, ima_client.IMA_PROVIDER)
    return connection_status(user_id)


def _list_one_kb(kb_id: str, creds: Dict[str, str], post_fn: Optional[Callable]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    cursor = ''
    for _ in range(_MAX_LIST_PAGES):
        data = ima_client.post_openapi(
            'openapi/wiki/v1/get_knowledge_list',
            {'knowledge_base_id': kb_id, 'cursor': cursor, 'limit': 50},
            creds=creds,
            post_fn=post_fn,
        )
        for item in data.get('knowledge_list') or []:
            if not isinstance(item, dict) or not item.get('media_id'):
                continue
            items.append(
                {
                    'knowledge_base_id': kb_id,
                    'media_id': str(item['media_id']),
                    'title': str(item.get('title') or ''),
                    'media_type': item.get('media_type'),
                }
            )
        if data.get('is_end') or not data.get('next_cursor'):
            break
        cursor = str(data['next_cursor'])
    return items


def list_knowledge(
    user_id: int,
    knowledge_base_id: str = '',
    *,
    post_fn: Optional[Callable] = None,
) -> List[Dict[str, Any]]:
    """列举用户目标库内容；未指定库时用已选目标库，指定别的库一律拒绝。"""
    creds = ima_client.load_credentials(user_id)
    targets = (
        ima_client.assert_allowed_kb(knowledge_base_id or ima_client.default_kb_id(user_id) or '', user_id=user_id),
    )
    items: List[Dict[str, Any]] = []
    for kb_id in targets:
        items.extend(_list_one_kb(kb_id, creds, post_fn))
    return items


def _assert_media_in_kb(media_id: str, kb_id: str, creds: Dict[str, str], post_fn: Optional[Callable]) -> None:
    """核验媒体确属用户目标库，防止拿目标库外的 media_id 绕过读取边界。"""
    for item in _list_one_kb(kb_id, creds, post_fn):
        if item['media_id'] == media_id:
            return
    raise ima_client.ImaWhitelistError('该资料不在目标知识库内，已拒绝读取')


def _filename_for(title: str, media_type: Any) -> str:
    base = (title or 'ima-material').strip().replace('\\', '_').replace('/', '_')
    suffix = _EXT_BY_MEDIA_TYPE.get(media_type, '.md')
    return base if base.lower().endswith(suffix) else f'{base}{suffix}'


def _note_content(info: Dict[str, Any], creds: Dict[str, str], post_fn: Optional[Callable]) -> str:
    ext = info.get('notebook_ext_info') or {}
    note_id = ext.get('notebook_id') or ext.get('note_id')
    if not note_id:
        raise ima_client.ImaApiError('IMA 笔记缺少 note_id，请使用 IMA 客户端查看原文')
    data = ima_client.post_openapi(
        'openapi/note/v1/get_doc_content',
        {'note_id': note_id, 'target_content_format': 0},
        creds=creds,
        post_fn=post_fn,
    )
    return str(data.get('content') or '')


def import_media(
    db,
    user_id: int,
    *,
    media_id: str,
    knowledge_base_id: str,
    subject_key: str,
    title: str = '',
    visibility: str = 'private',
    storage_backend: str = 'default',
    post_fn: Optional[Callable] = None,
    get_fn: Optional[Callable] = None,
) -> Dict[str, Any]:
    """从用户目标库取原文并落 ``research_material``（权威副本在我方库内）。"""
    kb_id = ima_client.assert_allowed_kb(knowledge_base_id or ima_client.default_kb_id(user_id) or '', user_id=user_id)
    creds = ima_client.load_credentials(user_id)
    _assert_media_in_kb(media_id, kb_id, creds, post_fn)
    info = ima_client.post_openapi(
        'openapi/wiki/v1/get_media_info', {'media_id': media_id}, creds=creds, post_fn=post_fn
    )
    if info.get('media_type') == 11:
        return _import_note(
            db,
            user_id,
            info,
            subject_key=subject_key,
            title=title,
            visibility=visibility,
            storage_backend=storage_backend,
            creds=creds,
            post_fn=post_fn,
        )
    return _import_blob(
        db,
        user_id,
        info,
        subject_key=subject_key,
        title=title,
        visibility=visibility,
        storage_backend=storage_backend,
        get_fn=get_fn,
    )


def _import_note(
    db,
    user_id: int,
    info: Dict[str, Any],
    *,
    subject_key: str,
    title: str,
    visibility: str,
    storage_backend: str,
    creds: Dict[str, str],
    post_fn: Optional[Callable],
) -> Dict[str, Any]:
    text = _note_content(info, creds, post_fn)
    if not text.strip():
        raise ima_client.ImaApiError('IMA 笔记正文为空，请使用 IMA 客户端查看原文')
    name = _filename_for(title or info.get('title') or 'ima-note', 9)
    stream = io.BytesIO(text.encode('utf-8'))
    outcome = research_ingest.ingest_research_material(
        db,
        user_id,
        stream,
        filename=name,
        mime='text/markdown',
        declared_source_type='md',
        subject_key=subject_key,
        title=title or str(info.get('title') or ''),
        visibility=visibility,
        storage_backend=storage_backend,
        site='IMA',
    )
    return research_materials.material_response(db, outcome.row)


def _import_blob(
    db,
    user_id: int,
    info: Dict[str, Any],
    *,
    subject_key: str,
    title: str,
    visibility: str,
    storage_backend: str,
    get_fn: Optional[Callable],
) -> Dict[str, Any]:
    url_info = info.get('url_info') or {}
    url = str(url_info.get('url') or '')
    if not url:
        raise ima_client.ImaApiError('IMA 原文不可直接下载，请使用 IMA 客户端查看原文')
    content, mime = ima_client.download_blob(url, url_info.get('headers'), get_fn=get_fn)
    name = _filename_for(title or info.get('title') or 'ima-material', info.get('media_type'))
    outcome = research_ingest.ingest_research_material(
        db,
        user_id,
        io.BytesIO(content),
        filename=name,
        mime=mime,
        declared_source_type='text',
        subject_key=subject_key,
        title=title or str(info.get('title') or ''),
        visibility=visibility,
        storage_backend=storage_backend,
        url=url,
        site='IMA',
    )
    return research_materials.material_response(db, outcome.row)


def mirror_material(
    db,
    user_id: int,
    *,
    material_id: int,
    knowledge_base_id: str,
    sync_opt_in: bool,
    post_fn: Optional[Callable] = None,
) -> Dict[str, Any]:
    """显式 opt-in 后，仅把原始 URL 单向镜像到用户目标平铺库。"""
    if not sync_opt_in:
        raise ima_client.ImaSyncNotOptedIn('请勾选同步到我的 IMA 后再镜像')
    kb_id = ima_client.assert_allowed_kb(knowledge_base_id or ima_client.default_kb_id(user_id) or '', user_id=user_id)
    creds = ima_client.load_credentials(user_id)
    row = (
        db.query(ResearchMaterial)
        .filter(ResearchMaterial.id == material_id, ResearchMaterial.user_id == user_id)
        .first()
    )
    if row is None:
        raise ima_client.ImaError('素材不存在', status_code=404)
    url = (row.url or '').strip()
    if not url.startswith(('https://', 'http://')):
        raise ima_client.ImaError('该素材没有可镜像的原始链接，请手动在 IMA 中导入')
    body = {'knowledge_base_id': kb_id, 'folder_id': kb_id, 'urls': [url]}
    data = ima_client.post_openapi('openapi/wiki/v1/import_urls', body, creds=creds, post_fn=post_fn)
    result = (data.get('results') or {}).get(url) or {}
    if result.get('ret_code', 0) != 0:
        raise ima_client.ImaApiError('IMA 导入链接失败，请检查该链接是否可访问')
    return {'mirrored': True, 'knowledge_base_id': kb_id, 'result': result}
