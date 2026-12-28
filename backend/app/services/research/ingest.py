# -*- coding: utf-8 -*-
"""研究档案「一次入口」编排：magic bytes 分流 → 解析 → 单目标入库（#4069 验收 1）。

解析与 AI 摘要分离：本模块只做确定性解析与原件入库，不在请求级事务跨网络调用
LLM；摘要由 ``POST /api/research/materials/<id>/summarize/`` 独立触发（设计稿
§9.10.2「异步 stages 与失败回执」）。

既有 ``research_materials.ingest_material`` 的单目标写入与断链派生契约原样复用。
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import BinaryIO, Optional

from app.core.exceptions import ErrorCode, SBException
from app.models.research_material import ResearchMaterial
from app.services.research import parsers, url_fetch
from app.services.storage import research_materials
from app.services.storage.blob_store import BlobStore

MAX_PARSE_BYTES = 10 * 1024 * 1024


class IngestFailure(Exception):
    """抓取/解析失败回执：含原因与原链接，可由前端转手工粘贴。"""

    def __init__(self, reason: str, url: str = ''):
        super().__init__(reason)
        self.reason = reason
        self.url = url


@dataclass
class IngestOutcome:
    row: ResearchMaterial
    parse_path: str


def _bad(message: str) -> SBException:
    return SBException(code=ErrorCode.INVALID_PARAMS.value[0], message=message, status_code=400)


def _read_bounded(stream: BinaryIO) -> bytes:
    raw = stream.read(MAX_PARSE_BYTES + 1)
    if isinstance(raw, str):
        raw = raw.encode('utf-8')
    if len(raw) > MAX_PARSE_BYTES:
        raise IngestFailure('文件超过 10MB 解析上限，请精简后重试或手工粘贴正文')
    return raw


def _from_url(
    url: str,
    *,
    title: str,
    site: str,
    fetcher,
) -> tuple[BinaryIO, str, str, str, str, str, str, str]:
    """返回 (stream, filename, mime, source_type, content, title, site, parse_path)。"""
    try:
        page = fetcher(url)
    except url_fetch.FetchError as exc:
        raise IngestFailure(exc.reason, exc.url) from exc
    return (
        io.BytesIO(page.raw),
        'page.html',
        page.mime,
        'url',
        page.text,
        title or page.title or url,
        site or page.site,
        'fetch:public_url',
    )


def _from_text(
    content: str,
    declared: str,
    *,
    url: str,
    title: str,
    site: str,
) -> tuple[BinaryIO, str, str, str, str, str, str, str]:
    """表单粘贴正文分流：Markdown / HTML / 纯文本保留标题层级。"""
    kind = parsers.normalize_kind(declared) if declared not in ('auto', '') else 'text'
    if kind == 'url':
        raise _bad('请填写可抓取的公网链接')
    raw = content.encode('utf-8')
    parsed = parsers.parse_content(kind, raw, parse_path='form:text', title=title, site=site)
    mime = 'text/html' if kind == 'html' else ('text/markdown' if kind == 'md' else 'text/plain')
    filename = {'html': 'note.html', 'md': 'note.md'}.get(kind, 'note.txt')
    return io.BytesIO(raw), filename, mime, parsed.kind, parsed.text, title, site, parsed.parse_path


def _from_file(
    stream: BinaryIO,
    filename: str,
    mime: str,
    declared: str,
    *,
    title: str,
    site: str,
) -> tuple[BinaryIO, str, str, str, str, str, str, str]:
    head = parsers.sniff_head(stream)
    raw = _read_bounded(stream)
    kind, parse_path = parsers.detect_kind(head, filename, mime, declared)
    try:
        parsed = parsers.parse_content(kind, raw, parse_path=parse_path, title=title, site=site)
    except parsers.RejectError as exc:
        raise IngestFailure(exc.reason) from exc
    stream.seek(0)
    return (
        stream,
        filename,
        mime,
        parsed.kind,
        parsed.text,
        title or parsed.title,
        site or parsed.site,
        parsed.parse_path,
    )


def ingest_research_material(
    db,
    user_id: int,
    stream: Optional[BinaryIO],
    *,
    filename: str = '',
    mime: str = 'application/octet-stream',
    declared_source_type: str = 'text',
    subject_key: str,
    title: str = '',
    visibility: str = 'private',
    storage_backend: str = 'default',
    url: Optional[str] = None,
    site: Optional[str] = None,
    content: str = '',
    note: str = '',
    default_store: Optional[BlobStore] = None,
    byo_client=None,
    fetcher=None,
) -> IngestOutcome:
    """一次入口完成分流与解析，再按 ``storage_backend`` 单目标落原件。"""
    has_file = stream is not None and bool((filename or '').strip())
    if has_file:
        payload, filename, mime, source_type, text, title, site, parse_path = _from_file(
            stream, filename, mime, declared_source_type, title=title, site=site or None
        )
    elif (url or '').strip():
        payload, filename, mime, source_type, text, title, site, parse_path = _from_url(
            (url or '').strip(), title=title, site=site or None, fetcher=fetcher or url_fetch.fetch_public_url
        )
    elif (content or '').strip():
        payload, filename, mime, source_type, text, title, site, parse_path = _from_text(
            content, declared_source_type, url=url, title=title, site=site or None
        )
    else:
        raise _bad('请上传文件，或粘贴公网链接 / 正文')

    row = research_materials.ingest_material(
        db,
        user_id,
        payload,
        subject_key=subject_key,
        title=title,
        visibility=visibility,
        storage_backend=storage_backend,
        mime=mime,
        source_type=source_type,
        url=url,
        site=site,
        content=text,
        note=note,
        default_store=default_store,
        byo_client=byo_client,
    )
    return IngestOutcome(row=row, parse_path=parse_path)
