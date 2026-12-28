# -*- coding: utf-8 -*-
"""按需把经理深度报告快照归档到用户自己的 IMA 目标知识库（#4168 / P3）。

边界完全沿用 #4133 / #4144 / 设计稿 §9.12：

- **纯 opt-in**：``sync_opt_in=False`` 直接拒绝，不发任何 HTTP 请求；
- **目标库**：只走 ``user_ima_target_kb`` 用户自选绑定 + ENV 可选上限，未选 fail-closed；
- **域名**：Base URL 钉死 ``https://ima.qq.com``，COS 上传目标钉官方 ``*.myqcloud.com``；
- **内容**：只上传报告快照自身的 Markdown 正文（``create_media`` → COS PUT →
  ``add_knowledge``，media_type=7），不上传 ``ai_summary`` / ``note`` /
  ``research_snapshot``；报告生成或导出完成绝不自动推送。
"""

from __future__ import annotations

import hashlib
import hmac
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import requests

from app.services.manager import manager_report_snapshot
from app.services.manager.manager_report_snapshot_diff import extract_summary, rule_state
from app.services.research import ima_client

CONTENT_TYPE = 'text/markdown'
MEDIA_TYPE_MARKDOWN = 7
UPLOAD_TIMEOUT = 15


def _md_cell(value: Any) -> str:
    if value is None:
        return '—'
    if isinstance(value, float):
        return f'{value:.2f}'
    return str(value).replace('|', '\\|').replace('\n', ' ')


def _md_table(headers: Tuple[str, ...], rows: Any) -> str:
    lines = ['| ' + ' | '.join(headers) + ' |', '| ' + ' | '.join('---' for _ in headers) + ' |']
    for row in rows or []:
        lines.append('| ' + ' | '.join(_md_cell(row.get(key)) for key in headers) + ' |')
    return '\n'.join(lines)


_KEY_LABELS = (
    ('tier', '跟踪强度档位'),
    ('satisfied', '满足判据数'),
    ('alpha_annual', '年化 α（%）'),
    ('alpha_t', '年化 α t 值'),
    ('max_drawdown', '最大回撤（%）'),
    ('rolling_excess_1y', '近一年滚动超额（%）'),
    ('top10_ratio', '前十大集中度（%）'),
    ('scale_latest', '最新规模（亿元）'),
)


def _md_rule_rows(fact: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = []
    for rule in (fact.get('conclusion') or {}).get('rules') or []:
        status = rule_state(rule)
        rows.append(
            {
                '判据': rule.get('label') or rule.get('id'),
                '状态': status,
                '实测': rule.get('observed') or rule.get('reason'),
            }
        )
    return rows


def _md_block(title: str, block: Any) -> List[str]:
    text = (block or {}).get('text') if isinstance(block, dict) else None
    return [f'### {title}', '', str(text), ''] if isinstance(text, str) and text.strip() else []


def _md_v1_narrative_lines(narrative: Dict[str, Any]) -> List[str]:
    lines: List[str] = []
    for section in narrative.get('sections') or []:
        if section.get('text'):
            lines.extend([f'### {section.get("id")}', '', str(section['text']), ''])
    return lines


def _md_v2_judgement_lines(judgements: Any) -> List[str]:
    lines: List[str] = []
    if not judgements:
        return lines
    lines.extend(['### 分项判断四要素', ''])
    for item in judgements:
        if not isinstance(item, dict):
            continue
        scale = item.get('scale') or '—'
        lines.extend([f'#### {item.get("label") or item.get("key") or "—"}（{scale}）', ''])
        for label, field in (
            ('为什么配', 'why_include'),
            ('为什么不多配', 'why_limit'),
            ('何时调整', 'when_adjust'),
        ):
            text = (item.get(field) or {}).get('text')
            if isinstance(text, str) and text.strip():
                lines.append(f'- {label}：{text}')
        lines.append('')
    return lines


def _md_v2_key_number_lines(numbers: Any) -> List[str]:
    lines: List[str] = []
    if not numbers:
        return lines
    lines.extend(['### 关键数字一览', ''])
    for item in numbers:
        if isinstance(item, dict) and item.get('label') and item.get('value'):
            lines.append(f'- {item["label"]}：{item["value"]}')
    lines.append('')
    return lines


def _md_v2_narrative_lines(narrative: Dict[str, Any]) -> List[str]:
    """lm-v3 七段结论骨架（#4166）：按契约字段逐段展开，不新增数字。"""
    verdict = narrative.get('verdict') or {}
    approach = narrative.get('approach') or {}
    expectation = narrative.get('expectation') or {}
    lines: List[str] = []
    lines.extend(_md_block('我的思路', narrative.get('thesis')))
    lines.extend(_md_block('总判断 · 经理能力层', verdict.get('manager_ability')))
    lines.extend(_md_block('总判断 · 当下买点层', verdict.get('entry_timing')))
    lines.extend(_md_block('总判断 · 一句结论', verdict.get('overall')))
    lines.extend(_md_block('怎么做 · 首选方向', approach.get('primary_direction')))
    lines.extend(_md_block('怎么做 · 节奏', approach.get('rhythm')))
    lines.extend(_md_block('期待 · 收益区间', expectation.get('return_range')))
    lines.extend(_md_block('期待 · 风险区间', expectation.get('risk_range')))
    lines.extend(_md_v2_judgement_lines(narrative.get('dimension_judgements')))
    lines.extend(_md_v2_key_number_lines(narrative.get('key_numbers')))
    return lines


def _md_narrative_lines(narrative: Optional[Dict[str, Any]]) -> List[str]:
    if not isinstance(narrative, dict):
        return []
    lines = ['', '## 判断层说明', '']
    verdict = narrative.get('verdict')
    if isinstance(verdict, dict) and isinstance(verdict.get('overall'), dict):
        lines.extend(_md_v2_narrative_lines(narrative))
    else:
        lines.extend(_md_v1_narrative_lines(narrative))
    for item in narrative.get('falsifiable_conditions') or []:
        if item.get('condition'):
            lines.append(f'- 改判条件：{item["condition"]}（{item.get("invalidates") or "—"}）')
    caveats = narrative.get('caveats') or []
    if caveats:
        lines.extend(['', '### 局限说明', ''])
        lines.extend(f'- {item}' for item in caveats if isinstance(item, str) and item.strip())
    return lines


def render_report_markdown(row: Any) -> str:
    """把快照载荷渲染成 IMA 可解析的 Markdown 报告正文。"""
    payload = row.payload_json or {}
    fact = payload.get('fact') or {}
    series = payload.get('series') or {}
    narrative = payload.get('narrative')
    window = fact.get('window') or {}
    created = row.created_at.strftime('%Y-%m-%d %H:%M') if row.created_at else '—'
    numbers = row.key_numbers_json or {}
    parts = [
        f'# {fact.get("name") or "—"} · 基金经理深度报告',
        '',
        f'- 经理编码：{row.mgr_code}；档位：{row.legs}；口径：{row.audience}',
        f'- 窗口：{window.get("start") or "—"} → {window.get("end") or "—"}；快照时间：{created}',
        f'- 事实指纹：{row.fact_fingerprint or "—"}；判断层版本：{row.prompt_version or "无"}',
        '',
        '## 总判断',
        '',
        extract_summary(fact, narrative) or '—',
        '',
        '## 关键数字',
        '',
        _md_table(('指标', '数值'), [{'指标': label, '数值': numbers.get(key)} for key, label in _KEY_LABELS]),
        '',
        '## 判据核对',
        '',
        _md_table(('判据', '状态', '实测'), _md_rule_rows(fact)),
    ]
    parts.extend(_md_narrative_lines(narrative))
    bench = _md_cell((series.get('benchmark') or {}).get('label'))
    parts.extend(
        [
            '',
            '## 口径与局限',
            '',
            f'比较基准：{bench}；数据截至：{_md_cell(fact.get("as_of"))}；',
            '本报告基于本地库历史样本，样本偏少时统计意义有限，不构成投资建议。',
        ]
    )
    return '\n'.join(parts) + '\n'


def _hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode('utf-8'), hashlib.sha256).digest()


def cos_sigv4_headers(
    url: str,
    credential: Dict[str, Any],
    body: bytes,
    *,
    content_type: str = CONTENT_TYPE,
    now_ts: Optional[float] = None,
) -> Dict[str, str]:
    """腾讯云 COS SigV4 PUT 签名（临时凭证 + ``x-cos-security-token``）。"""
    parsed = urlparse(url)
    host = parsed.netloc
    secret_key = str(credential.get('secret_key') or '')
    secret_id = str(credential.get('secret_id') or '')
    token = str(credential.get('token') or '')
    region = str(credential.get('region') or 'ap-guangzhou')
    if not secret_key or not secret_id or not token:
        raise ima_client.ImaApiError('IMA 上传凭证不完整')
    payload_hash = hashlib.sha256(body).hexdigest()
    dt = datetime.fromtimestamp(time.time() if now_ts is None else now_ts, tz=timezone.utc)
    amz_date = dt.strftime('%Y%m%dT%H%M%SZ')
    date_stamp = dt.strftime('%Y%m%d')
    canonical_headers = f'host:{host}\nx-cos-content-sha256:{payload_hash}\nx-cos-security-token:{token}\n'
    signed_headers = 'host;x-cos-content-sha256;x-cos-security-token'
    canonical_request = '\n'.join(['PUT', parsed.path or '/', '', canonical_headers, signed_headers, payload_hash])
    scope = f'{date_stamp}/{region}/cos/aws4_request'
    string_to_sign = '\n'.join(
        ['AWS4-HMAC-SHA256', amz_date, scope, hashlib.sha256(canonical_request.encode('utf-8')).hexdigest()]
    )
    signing_key = _hmac(
        _hmac(_hmac(_hmac(('AWS4' + secret_key).encode('utf-8'), date_stamp), region), 'cos'), 'aws4_request'
    )
    signature = hmac.new(signing_key, string_to_sign.encode('utf-8'), hashlib.sha256).hexdigest()
    return {
        'Host': host,
        'Content-Type': content_type,
        'x-cos-content-sha256': payload_hash,
        'x-cos-security-token': token,
        'Authorization': (
            f'AWS4-HMAC-SHA256 Credential={secret_id}/{scope}, SignedHeaders={signed_headers}, Signature={signature}'
        ),
    }


def _default_put(url: str, headers: Dict[str, str], body: bytes, timeout: int) -> None:
    """直传官方 COS；禁重定向，避免签名头被带到第三方。"""
    response = requests.put(url, data=body, headers=headers, timeout=timeout, allow_redirects=False)
    if response.status_code not in (200, 201, 204):
        raise ima_client.ImaApiError(f'IMA 上传文件失败（HTTP {response.status_code}）')


def _archive_params(row: Any, kb_id: str) -> Tuple[str, str, str]:
    stamp = row.created_at.strftime('%Y%m%d-%H%M') if row.created_at else 'snapshot'
    suffix = f'-{row.prompt_version}' if row.prompt_version else ''
    filename = f'{manager_report_snapshot.safe_filename(row.mgr_code, suffix)}-{stamp}.md'
    title = f'基金经理深度报告 · {row.mgr_code} · {stamp}'
    return filename, title, kb_id


def archive_snapshot_to_ima(
    user_db: Any,
    user_id: int,
    snapshot_id: int,
    *,
    sync_opt_in: bool,
    post_fn: Optional[Callable] = None,
    put_fn: Optional[Callable] = None,
    now_ts: Optional[float] = None,
) -> Dict[str, Any]:
    """用户主动点击后才把报告快照 Markdown 归档到自选 IMA 目标库。"""
    if not sync_opt_in:
        raise ima_client.ImaSyncNotOptedIn('请勾选「同步到我的 IMA」后再归档')
    row = manager_report_snapshot.get_snapshot(user_db, user_id, snapshot_id)
    if row is None:
        raise ima_client.ImaError('报告快照不存在或无权访问', status_code=404)
    kb_id = ima_client.default_kb_id(user_id)
    if not kb_id:
        raise ima_client.ImaWhitelistError('尚未选择 IMA 目标知识库，请先在连接详情中选库')
    if row.archived_media_id and row.archived_kb_id == kb_id:
        return {'archived': True, 'reused': True, 'knowledge_base_id': kb_id, 'media_id': row.archived_media_id}
    creds = ima_client.load_credentials(user_id)
    filename, title, kb_id = _archive_params(row, kb_id)
    body = render_report_markdown(row).encode('utf-8')
    if len(body) > ima_client.MAX_UPLOAD_BYTES:
        raise ima_client.ImaApiError('报告快照超过 IMA 10MB 上限')
    media = ima_client.post_openapi(
        'openapi/wiki/v1/create_media',
        {
            'file_name': filename,
            'file_size': len(body),
            'content_type': CONTENT_TYPE,
            'knowledge_base_id': kb_id,
            'file_ext': 'md',
        },
        creds=creds,
        post_fn=post_fn,
    )
    credential = media.get('cos_credential') or {}
    upload_url = ima_client.cos_upload_url(credential)
    headers = cos_sigv4_headers(upload_url, credential, body, now_ts=now_ts)
    try:
        (put_fn or _default_put)(upload_url, headers, body, UPLOAD_TIMEOUT)
    except ima_client.ImaApiError:
        raise
    except Exception as exc:  # noqa: BLE001 — 统一包成不含凭证的文案
        raise ima_client.ImaApiError(f'IMA 上传文件失败：{type(exc).__name__}') from exc
    cos_key = str(credential.get('cos_key') or '')
    ima_client.post_openapi(
        'openapi/wiki/v1/add_knowledge',
        {
            'media_type': MEDIA_TYPE_MARKDOWN,
            'media_id': media.get('media_id'),
            'title': title,
            'knowledge_base_id': kb_id,
            'folder_id': kb_id,
            'file_info': {
                'cos_key': cos_key,
                'file_size': len(body),
                'last_modify_time': int(time.time() if now_ts is None else now_ts),
                'file_name': filename,
            },
        },
        creds=creds,
        post_fn=post_fn,
    )
    media_id = str(media.get('media_id') or '')
    row.archived_media_id = media_id
    row.archived_kb_id = kb_id
    user_db.commit()
    return {
        'archived': True,
        'reused': False,
        'knowledge_base_id': kb_id,
        'media_id': media_id,
        'file_name': filename,
    }


__all__ = [
    'archive_snapshot_to_ima',
    'cos_sigv4_headers',
    'render_report_markdown',
]
