# -*- coding: utf-8 -*-
"""#4069 验收 1：magic bytes 优先分流与七类正文抽取判据。"""

import io
import zipfile

import pytest

from app.services.research import parsers


def _docx_bytes(paragraphs: list[str]) -> bytes:
    body = ''.join(f'<w:p><w:r><w:t>{p}</w:t></w:r></w:p>' for p in paragraphs)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{body}</w:body></w:document>'
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as zf:
        zf.writestr('word/document.xml', xml)
    return out.getvalue()


def test_magic_bytes_override_extension_and_mime():
    """文件头与扩展名/MIME 冲突时以文件头为准。"""
    kind, path = parsers.detect_kind(parsers.PDF_MAGIC + b'% text', 'note.txt', 'text/plain', 'Markdown')
    assert (kind, path) == ('pdf', 'magic:pdf')

    kind, path = parsers.detect_kind(parsers.PNG_MAGIC + b'...', 'report.pdf', 'application/pdf')
    assert (kind, path) == ('image', 'magic:image')

    kind, path = parsers.detect_kind(parsers.OLE_MAGIC + b'...', 'essay.docx', 'application/vnd...')
    assert (kind, path) == ('doc', 'magic:ole')

    # 无 PDF 文件头但扩展名 .pdf：按文件头回落文本，不误判扫描版 PDF
    kind, path = parsers.detect_kind(b'plain content', 'essay.pdf', 'application/pdf')
    assert (kind, path) == ('text', 'head_fallback:text')


def test_doc_and_scanned_pdf_explicit_rejection(monkeypatch):
    """老版 .doc 与扫描版 PDF 给显式拒绝文案，不产出空白正文。"""
    with pytest.raises(parsers.RejectError, match='\\.doc'):
        parsers.parse_content('doc', parsers.OLE_MAGIC, parse_path='magic:ole')

    class _FakePage:
        def extract_text(self):
            return '   '

    class _FakePdf:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        pages = [_FakePage()]

    monkeypatch.setattr(parsers.pdfplumber, 'open', lambda *a, **k: _FakePdf())
    with pytest.raises(parsers.RejectError, match='扫描版 PDF'):
        parsers.parse_content('pdf', parsers.PDF_MAGIC + b'image only', parse_path='magic:pdf')


def test_pdf_docx_markdown_text_html_and_image_extraction(monkeypatch):
    """七类输入逐类抽取正文，HTML 去脚本、Markdown 保留标题层级。"""

    class _FakePage:
        def extract_text(self):
            return '张坤 2023 年持仓集中于白酒'

    class _FakePdf:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        pages = [_FakePage()]

    monkeypatch.setattr(parsers.pdfplumber, 'open', lambda *a, **k: _FakePdf())
    pdf = parsers.parse_content('pdf', parsers.PDF_MAGIC + b'...', parse_path='magic:pdf')
    assert pdf.kind == 'pdf' and '白酒' in pdf.text

    docx = parsers.parse_content('docx', _docx_bytes(['第一段', '第二段']), parse_path='magic:zip')
    assert docx.text == '第一段\n第二段'

    md = parsers.parse_content('md', '# 标题\n\n正文'.encode('utf-8'), parse_path='ext:md')
    assert md.text.startswith('# 标题')

    text = parsers.parse_content('text', '纯文本正文'.encode('utf-8'), parse_path='ext:text')
    assert text.text == '纯文本正文'

    html = parsers.parse_content(
        'html',
        '<html><head><title>文章标题</title><script>alert(1)</script></head>'
        '<body><p>核心观点</p><style>.a{}</style></body></html>'.encode('utf-8'),
        parse_path='ext:html',
    )
    assert html.title == '文章标题' and html.text == '核心观点'
    assert 'alert' not in html.text

    image = parsers.parse_content('image', parsers.PNG_MAGIC, parse_path='magic:image')
    assert image.needs_image_ocr is True and image.text == ''
    assert 'image_pending' in image.parse_path


def test_normalize_kind_accepts_frontend_labels():
    assert parsers.normalize_kind('URL 链接') == 'url'
    assert parsers.normalize_kind('Word') == 'docx'
    assert parsers.normalize_kind('纯文本') == 'text'
    assert parsers.normalize_kind('截图') == 'image'
