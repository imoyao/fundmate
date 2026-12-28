# -*- coding: utf-8 -*-
"""经理深度报告交付快照（#4168 / P3，设计稿 §4 / §9.12）。

用户导出 / 打印单文件 HTML 时幂等留档：只存轻量 ``{fact, series, narrative}``
与内容哈希，不存 1.2MB 内联 ECharts 的 HTML 全文；回看时由同一渲染器确定性
重渲染。按 ``user_id + family_id`` 严格隔离，公开态与私人决策卡分档。

- :func:`save_snapshot`：同内容哈希命中既有行，不重复插入；
- :func:`list_snapshots` / :func:`get_snapshot`：历史回看与多版本对照；
- :func:`render_snapshot_html`：按需确定性重渲染，公开态再次裁剪代表作；
- :func:`compare_with_previous`：上期对比（总判断 / 判据 / 关键数字）；
- :func:`compare_snapshots`：同一经理不同 ``prompt_version`` / 模型来源并列对照。
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, List, Optional

from app.models.manager_report_snapshot import ManagerReportSnapshot
from app.services.manager import manager_narrative
from app.services.manager.manager_report_html import render_manager_report_html
from app.services.manager.manager_report_snapshot_diff import (
    diff_snapshots,
    extract_key_numbers,
    extract_summary,
)

RENDER_VERSION = 'html-p3-2026-12-27'


def _canon(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=str)


def content_hash_for(
    fact: Dict[str, Any],
    series: Dict[str, Any],
    narrative: Optional[Dict[str, Any]],
    *,
    audience: str,
    render_version: str = RENDER_VERSION,
) -> str:
    """内容哈希覆盖事实 / 叙事 / 序列 / 渲染档位与口径版本。"""
    base = _canon(
        {
            'fact': fact,
            'series': series,
            'narrative': narrative,
            'audience': audience,
            'render_version': render_version,
        }
    )
    return hashlib.sha256(base.encode('utf-8')).hexdigest()


def _row_dict(row: ManagerReportSnapshot, *, include_payload: bool = False) -> Dict[str, Any]:
    data: Dict[str, Any] = {
        'id': row.id,
        'user_id': row.user_id,
        'family_id': row.family_id,
        'mgr_code': row.mgr_code,
        'legs': row.legs,
        'audience': row.audience,
        'fact_fingerprint': row.fact_fingerprint,
        'prompt_version': row.prompt_version,
        'contract_version': row.contract_version,
        'model_source': row.model_source,
        'render_version': row.render_version,
        'content_hash': row.content_hash,
        'summary': row.summary,
        'key_numbers': row.key_numbers_json or {},
        'html_bytes': row.html_bytes,
        'created_at': row.created_at.isoformat() if row.created_at else None,
        'archived_media_id': row.archived_media_id,
        'archived_kb_id': row.archived_kb_id,
    }
    if include_payload:
        data['payload'] = row.payload_json or {}
    return data


def snapshot_dict(row: ManagerReportSnapshot, *, include_payload: bool = False) -> Dict[str, Any]:
    """把 ORM 行转为可 JSON 序列化的摘要；默认不含大载荷。"""
    return _row_dict(row, include_payload=include_payload)


def _unique_index_violated(exc: Exception) -> bool:
    text = str(exc).lower()
    return 'unique' in text or 'uq_manager_report_snapshot_content' in text


def save_snapshot(
    user_db: Any,
    *,
    user_id: int,
    family_id: int,
    mgr_code: str,
    legs: str,
    audience: str,
    fact: Dict[str, Any],
    series: Dict[str, Any],
    narrative: Optional[Dict[str, Any]],
    html_bytes: int = 0,
    model_source: str = '',
) -> Dict[str, Any]:
    """幂等保存一份报告快照；返回可回看的摘要（同内容哈希复用既有行）。"""
    payload = {'fact': fact, 'series': series, 'narrative': narrative}
    content_hash = content_hash_for(fact, series, narrative, audience=audience)
    row = (
        user_db.query(ManagerReportSnapshot)
        .filter(
            ManagerReportSnapshot.user_id == user_id,
            ManagerReportSnapshot.family_id == family_id,
            ManagerReportSnapshot.mgr_code == mgr_code,
            ManagerReportSnapshot.legs == legs,
            ManagerReportSnapshot.audience == audience,
            ManagerReportSnapshot.fact_fingerprint == (fact.get('fact_fingerprint') or ''),
            ManagerReportSnapshot.prompt_version == (narrative or {}).get('prompt_version', ''),
            ManagerReportSnapshot.content_hash == content_hash,
        )
        .first()
    )
    if row is not None:
        if html_bytes and row.html_bytes != html_bytes:
            row.html_bytes = html_bytes
            user_db.commit()
        return _row_dict(row)

    row = ManagerReportSnapshot(
        user_id=user_id,
        family_id=family_id,
        mgr_code=mgr_code,
        legs=legs,
        audience=audience,
        fact_fingerprint=fact.get('fact_fingerprint') or '',
        prompt_version=(narrative or {}).get('prompt_version', ''),
        contract_version=(narrative or {}).get('contract_version', ''),
        model_source=(model_source or '')[:64],
        render_version=RENDER_VERSION,
        content_hash=content_hash,
        payload_json=payload,
        summary=extract_summary(fact, narrative),
        key_numbers_json=extract_key_numbers(fact, series, narrative),
        html_bytes=html_bytes,
    )
    user_db.add(row)
    try:
        user_db.commit()
    except Exception as exc:  # noqa: BLE001 — 并发下唯一索引冲突视为幂等命中
        if not _unique_index_violated(exc):
            raise
        user_db.rollback()
        row = (
            user_db.query(ManagerReportSnapshot)
            .filter(
                ManagerReportSnapshot.user_id == user_id,
                ManagerReportSnapshot.content_hash == content_hash,
            )
            .first()
        )
        if row is None:
            raise
    return _row_dict(row)


def get_snapshot(user_db: Any, user_id: int, snapshot_id: int) -> Optional[ManagerReportSnapshot]:
    """按 user_id 严格隔离取快照；越权一律返回 None。"""
    return (
        user_db.query(ManagerReportSnapshot)
        .filter(ManagerReportSnapshot.id == snapshot_id, ManagerReportSnapshot.user_id == user_id)
        .first()
    )


def list_snapshots(
    user_db: Any,
    user_id: int,
    family_id: int,
    *,
    mgr_code: Optional[str] = None,
    legs: Optional[str] = None,
    audience: Optional[str] = None,
    prompt_version: Optional[str] = None,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    """历史版本列表（新→旧）；不返回 payload，避免列表接口传输大 JSON。"""
    query = user_db.query(ManagerReportSnapshot).filter(
        ManagerReportSnapshot.user_id == user_id,
        ManagerReportSnapshot.family_id == family_id,
    )
    if mgr_code:
        query = query.filter(ManagerReportSnapshot.mgr_code == mgr_code)
    if legs:
        query = query.filter(ManagerReportSnapshot.legs == legs)
    if audience:
        query = query.filter(ManagerReportSnapshot.audience == audience)
    if prompt_version:
        query = query.filter(ManagerReportSnapshot.prompt_version == prompt_version)
    rows = query.order_by(ManagerReportSnapshot.created_at.desc(), ManagerReportSnapshot.id.desc()).limit(limit).all()
    return [_row_dict(row) for row in rows]


def render_snapshot_html(row: ManagerReportSnapshot) -> str:
    """按快照载荷确定性重渲染单文件 HTML；公开态再次裁剪代表作。"""
    payload = row.payload_json or {}
    fact = dict(payload.get('fact') or {})
    series = payload.get('series') or {}
    narrative = payload.get('narrative')
    if row.audience == manager_narrative.AUDIENCE_PUBLIC:
        narrative = manager_narrative.strip_for_audience(narrative, row.audience)
    return render_manager_report_html(fact, series, narrative, audience=row.audience)


def compare_with_previous(user_db: Any, user_id: int, row: ManagerReportSnapshot) -> Dict[str, Any]:
    """与同一经理 / 腿 / 档位的上一条快照对比，无上期显式说明「首次生成」。"""
    previous = (
        user_db.query(ManagerReportSnapshot)
        .filter(
            ManagerReportSnapshot.user_id == user_id,
            ManagerReportSnapshot.family_id == row.family_id,
            ManagerReportSnapshot.mgr_code == row.mgr_code,
            ManagerReportSnapshot.legs == row.legs,
            ManagerReportSnapshot.audience == row.audience,
            ManagerReportSnapshot.id < row.id,
        )
        .order_by(ManagerReportSnapshot.id.desc())
        .first()
    )
    return diff_snapshots(
        _row_dict(previous, include_payload=True) if previous else None, _row_dict(row, include_payload=True)
    )


def compare_snapshots(user_db: Any, user_id: int, left_id: int, right_id: int) -> Dict[str, Any]:
    """多模型 / 多版本并列对照；两份均须属当前用户。"""
    left = get_snapshot(user_db, user_id, left_id)
    right = get_snapshot(user_db, user_id, right_id)
    if left is None or right is None:
        return {}
    return {
        'left': _row_dict(left),
        'right': _row_dict(right),
        'same_mgr': left.mgr_code == right.mgr_code,
        'same_prompt_version': left.prompt_version == right.prompt_version,
        'diff': diff_snapshots(_row_dict(left, include_payload=True), _row_dict(right, include_payload=True)),
    }


def safe_filename(mgr_code: str, suffix: str = '') -> str:
    """报告中英文名清洗，防止 Content-Disposition 注入。"""
    base = re.sub(r'[^A-Za-z0-9_-]', '', mgr_code) or 'report'
    return f'manager-report-{base}{suffix}'
