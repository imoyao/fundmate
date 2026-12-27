# -*- coding: utf-8 -*-
"""研究档案七类输入的 magic bytes 分流与正文抽取（#4069 验收 1）。

判据：**magic bytes 判定与扩展名不符时以文件头为准**。无已知文件头签名时
才回落到扩展名 / MIME；扩展名声称 PDF 但文件头并非 ``%PDF-`` 时按文件头
回落纯文本解析（回执标明 ``head_fallback:text``），既避免把假 PDF 当扫描版
PDF 误拒，也不违背「以文件头为准」的优先级。

扫描版 PDF 与老版 ``.doc`` 均给显式拒绝文案，不静默产出空白正文。
正文抽取上限 2MB，不把整份大文件无限制塞进 LLM 上下文。
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Optional
from xml.etree import ElementTree as ET

import pdfplumber

PDF_MAGIC = b'%PDF-'
ZIP_MAGIC = b'PK\x03\x04'
OLE_MAGIC = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'
PNG_MAGIC = b'\x89PNG\r\n\x1a\n'
JPEG_MAGIC = b'\xff\xd8\xff'
GIF_MAGICS = (b'GIF87a', b'GIF89a')
WEBP_MAGIC = b'RIFF'
HEAD_SNIFF_BYTES = 512
MAX_EXTRACT_CHARS = 200_000

DOC_REJECT_HINT = '暂不支持老版 .doc 文件，请另存为 .docx 或手工粘贴正文'
SCAN_PDF_REJECT_HINT = '扫描版 PDF 没有可提取文字，请手工粘贴正文'
DOCX_EMPTY_HINT = 'Word 文档没有可提取文字，请手工粘贴正文'
DECODE_REJECT_HINT = '文件不是 UTF-8 文本，请另存为 .docx / .pdf 或手工粘贴正文'

KIND_ALIASES = {
    'pdf': 'pdf',
    'PDF': 'pdf',
    'docx': 'docx',
    'Word': 'docx',
    'doc': 'doc',
    'md': 'md',
    'markdown': 'md',
    'Markdown': 'md',
    'text': 'text',
    'txt': 'text',
    '纯文本': 'text',
    'html': 'html',
    'image': 'image',
    '截图': 'image',
    'url': 'url',
    'URL 链接': 'url',
}

IMAGE_EXTENSIONS = ('.png', '.jpg', '.jpeg', '.webp', '.gif')
IMAGE_MIME_PREFIX = 'image/'


class RejectError(Exception):
    """显式拒绝：给前端可直接展示的中文原因，不落空白素材。"""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class ParsedContent:
    kind: str
    text: str
    parse_path: str
    title: str = ''
    site: str = ''
    needs_image_ocr: bool = False


class _HTMLTextExtractor(HTMLParser):
    """零依赖正文抽取：去 script/style，保留标题与可见文本。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._skip = 0
        self._in_title = False
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        low = tag.lower()
        if low in ('script', 'style', 'noscript'):
            self._skip += 1
        elif low == 'title':
            self._in_title = True
        elif low in ('p', 'div', 'br', 'li', 'h1', 'h2', 'h3', 'h4', 'section', 'article'):
            self.text_parts.append('\n')

    def handle_endtag(self, tag):
        low = tag.lower()
        if low in ('script', 'style', 'noscript') and self._skip > 0:
            self._skip -= 1
        elif low == 'title':
            self._in_title = False

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_title:
            self.title_parts.append(data)
            return
        self.text_parts.append(data)

    def result(self) -> tuple[str, str]:
        title = ' '.join(''.join(self.title_parts).split())
        text = '\n'.join(line.strip() for line in ''.join(self.text_parts).splitlines())
        lines = [line for line in text.splitlines() if line]
        return title, '\n'.join(lines)


def normalize_kind(declared: str) -> str:
    """把前端中文标签 / 旧英文枚举归一到模型口径。"""
    return KIND_ALIASES.get((declared or '').strip(), 'text')


def _magic_kind(head: bytes) -> Optional[tuple[str, str]]:
    if head.startswith(PDF_MAGIC):
        return 'pdf', 'magic:pdf'
    if head.startswith(ZIP_MAGIC):
        return 'docx', 'magic:zip'
    if head.startswith(OLE_MAGIC):
        return 'doc', 'magic:ole'
    if (
        head.startswith(PNG_MAGIC)
        or head.startswith(JPEG_MAGIC)
        or head.startswith(GIF_MAGICS)
        or head.startswith(WEBP_MAGIC)
    ):
        return 'image', 'magic:image'
    return None


def _ext_kind(filename: str, mime: str, declared: str) -> tuple[str, str]:
    low_name = (filename or '').lower()
    low_mime = (mime or '').lower()
    if low_name.endswith('.doc'):
        return 'doc', 'ext:doc'
    if low_name.endswith('.docx') or 'wordprocessingml' in low_mime:
        return 'docx', 'ext:docx'
    if low_name.endswith('.pdf'):
        # 文件头不是 %PDF-：按文件头回落文本，不把假 PDF 当扫描版 PDF 误拒
        return 'text', 'head_fallback:text'
    if low_name.endswith(('.md', '.markdown')):
        return 'md', 'ext:md'
    if low_name.endswith(('.html', '.htm')) or 'html' in low_mime:
        return 'html', 'ext:html'
    if low_name.endswith(IMAGE_EXTENSIONS) or low_mime.startswith(IMAGE_MIME_PREFIX):
        return 'image', 'ext:image'
    if low_name.endswith('.txt') or low_mime.startswith('text/') or normalize_kind(declared) == 'text':
        return 'text', 'ext:text'
    return 'text', 'head_fallback:text'


def detect_kind(head: bytes, filename: str, mime: str, declared: str = '') -> tuple[str, str]:
    """按 magic bytes 优先探测类型，返回 ``(kind, parse_path)``。"""
    return _magic_kind(head) or _ext_kind(filename, mime, declared)


def _decode_utf8(raw: bytes) -> str:
    try:
        return raw.decode('utf-8-sig')
    except UnicodeDecodeError as exc:
        raise RejectError(DECODE_REJECT_HINT) from exc


def _extract_pdf(raw: bytes) -> str:
    try:
        with pdfplumber.open(io.BytesIO(raw)) as pdf:
            parts = [(page.extract_text() or '').strip() for page in pdf.pages]
    except Exception as exc:  # noqa: BLE001  损坏 PDF 给显式文案，不静默空白
        raise RejectError('PDF 无法解析，请确认文件完整或手工粘贴正文') from exc
    text = '\n'.join(p for p in parts if p).strip()
    if not text:
        raise RejectError(SCAN_PDF_REJECT_HINT)
    return text[:MAX_EXTRACT_CHARS]


def _extract_docx(raw: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            xml_bytes = archive.read('word/document.xml')
    except (zipfile.BadZipFile, KeyError, OSError) as exc:
        raise RejectError('Word 文档无法解析，请确认是 .docx 格式或手工粘贴正文') from exc
    root = ET.fromstring(xml_bytes)
    ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
    paragraphs = []
    for para in root.findall('.//w:p', ns):
        line = ''.join(node.text or '' for node in para.findall('.//w:t', ns)).strip()
        if line:
            paragraphs.append(line)
    text = '\n'.join(paragraphs).strip()
    if not text:
        raise RejectError(DOCX_EMPTY_HINT)
    return text[:MAX_EXTRACT_CHARS]


def _extract_html(raw: bytes) -> tuple[str, str]:
    text = _decode_utf8(raw)
    extractor = _HTMLTextExtractor()
    extractor.feed(text)
    title, body = extractor.result()
    return title, body[:MAX_EXTRACT_CHARS]


def parse_content(
    kind: str,
    raw: bytes,
    *,
    parse_path: str,
    title: str = '',
    site: str = '',
) -> ParsedContent:
    """按已探测类型抽取正文；``image`` 留待摘要阶段走视觉档识别。"""
    if kind == 'doc':
        raise RejectError(DOC_REJECT_HINT)
    if kind == 'pdf':
        return ParsedContent(kind='pdf', text=_extract_pdf(raw), parse_path=parse_path, title=title, site=site)
    if kind == 'docx':
        return ParsedContent(kind='docx', text=_extract_docx(raw), parse_path=parse_path, title=title, site=site)
    if kind == 'html':
        html_title, body = _extract_html(raw)
        return ParsedContent(kind='html', text=body, parse_path=parse_path, title=title or html_title, site=site)
    if kind == 'image':
        return ParsedContent(
            kind='image',
            text='',
            parse_path=f'{parse_path}->image_pending',
            title=title,
            site=site,
            needs_image_ocr=True,
        )
    text = _decode_utf8(raw).strip()
    return ParsedContent(kind=kind, text=text[:MAX_EXTRACT_CHARS], parse_path=parse_path, title=title, site=site)


def sniff_head(stream) -> bytes:
    """读取文件头但不消耗流，供后续流式 SHA-256 入库复用。"""
    head = stream.read(HEAD_SNIFF_BYTES)
    if isinstance(head, str):
        head = head.encode('utf-8')
    try:
        stream.seek(0)
    except (AttributeError, OSError):
        # 不可回退的流：调用方需先读取剩余字节并拼接
        pass
    return head


def parse_html_text(raw: str) -> tuple[str, str]:
    """供 URL 抓取复用：从 HTML 字符串抽 ``(title, body)``。"""
    return _extract_html(raw.encode('utf-8'))
