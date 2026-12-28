# -*- coding: utf-8 -*-
"""#4069 验收 1–3 的 API 级判据：同一入口自动分流、SSRF 回执与结构化摘要。"""

import io
import json
import zipfile

import pytest

from app.models.research_material import ResearchMaterial
from app.models.research_snapshot import ResearchSnapshot
from app.services.ai_recognizer import guards, llm_selection
from app.services.research import ai_summary, parsers, url_fetch


@pytest.fixture(autouse=True)
def _rate_limit(monkeypatch):
    monkeypatch.setattr(guards, 'OCR_RATE_LIMIT_MAX', 100000)
    monkeypatch.setattr(guards, 'check_token_budget', lambda: None)
    guards._RATE_LIMIT_BUCKETS.clear()
    yield
    guards._RATE_LIMIT_BUCKETS.clear()


def _feed(client, *, data, headers=None):
    return client.post(
        '/api/research/materials/',
        data=data,
        content_type='multipart/form-data',
        headers=headers or {'X-User-Id': '1'},
    )


def _base(data):
    payload = {'subject_key': 'manager:110011', 'visibility': 'private', 'storage_backend': 'default'}
    payload.update(data)
    return payload


def test_unified_entry_detects_magic_bytes_and_parses_all_text_kinds(client, db):
    """七类输入共用同一入口；文件头优先于扩展名，回执标明解析路径。"""
    # PNG 头 + .pdf 扩展名 ⇒ 判为截图
    resp = _feed(
        client,
        data=_base(
            {
                'file': (io.BytesIO(parsers.PNG_MAGIC + b'img'), 'essay.pdf'),
                'mime': 'application/pdf',
                'source_type': 'PDF',
            }
        ),
    )
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['source_type'] == 'image'
    assert data['parse_path'] == 'magic:image->image_pending'

    # Markdown 粘贴正文保留标题层级
    md = _feed(client, data=_base({'content': '# 标题\n\n正文', 'source_type': 'Markdown'}))
    assert md.status_code == 200
    assert md.get_json()['data']['source_type'] == 'md'
    assert '# 标题' in md.get_json()['data']['content']

    # HTML 粘贴正文去脚本
    html = _feed(
        client,
        data=_base(
            {
                'content': '<p>核心观点</p><script>bad()</script>',
                'source_type': 'html',
            }
        ),
    )
    assert html.status_code == 200
    assert html.get_json()['data']['content'] == '核心观点'

    # .docx 用标准库解析
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as zf:
        zf.writestr(
            'word/document.xml',
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:body><w:p><w:r><w:t>Word 正文段落</w:t></w:r></w:p></w:body></w:document>',
        )
    docx = _feed(
        client,
        data=_base(
            {
                'file': (io.BytesIO(out.getvalue()), 'notes.docx'),
                'mime': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            }
        ),
    )
    assert docx.status_code == 200
    assert docx.get_json()['data']['content'] == 'Word 正文段落'
    assert docx.get_json()['data']['parse_path'] == 'magic:zip'

    # 纯文本
    plain = _feed(client, data=_base({'content': '纯文本线索', 'source_type': '纯文本'}))
    assert plain.status_code == 200
    assert plain.get_json()['data']['content'] == '纯文本线索'


def test_doc_and_scanned_pdf_explicit_rejection(client, monkeypatch):
    """老版 .doc 与扫描版 PDF 显式拒绝，给出可执行的中文文案。"""
    doc = _feed(
        client,
        data=_base(
            {
                'file': (io.BytesIO(parsers.OLE_MAGIC + b'ole'), 'old.doc'),
                'mime': 'application/msword',
            }
        ),
    )
    assert doc.status_code == 400
    assert '.doc' in doc.get_json()['message']

    class _BlankPage:
        def extract_text(self):
            return ''

    class _BlankPdf:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        pages = [_BlankPage()]

    monkeypatch.setattr(parsers.pdfplumber, 'open', lambda *a, **k: _BlankPdf())
    scan = _feed(
        client,
        data=_base(
            {
                'file': (io.BytesIO(parsers.PDF_MAGIC + b'image-only'), 'scan.pdf'),
                'mime': 'application/pdf',
            }
        ),
    )
    assert scan.status_code == 400
    assert '扫描版 PDF' in scan.get_json()['message']


def test_url_ssrf_rejected_with_reason_and_original_link(client, db, monkeypatch):
    """内网 / 302 跳内网被拒，回执含原因、原链接与手工粘贴出口。"""
    monkeypatch.setattr(
        url_fetch._assert_public_host.__globals__['socket'],
        'getaddrinfo',
        lambda host, *a, **k: [(2, 1, 6, '', ('127.0.0.1', 0))],
    )
    bad = _feed(client, data=_base({'url': 'http://127.0.0.1/admin', 'source_type': 'URL 链接'}))
    assert bad.status_code == 400
    body = bad.get_json()
    assert '内网' in body['message']
    assert 'http://127.0.0.1/admin' in body['message']
    assert '手工粘贴' in body['message']
    assert db.query(ResearchMaterial).count() == 0


def test_url_public_page_ingested_and_summarized_without_snapshot(client, db, monkeypatch):
    """公网 URL 抓取正文并结构化摘要；只写 ai_summary，快照恒为 0。"""
    monkeypatch.setattr(
        url_fetch._assert_public_host.__globals__['socket'],
        'getaddrinfo',
        lambda host, *a, **k: [(2, 1, 6, '', ('93.184.216.34', 0))],
    )
    html = '<html><head><title>张坤访谈</title></head><body><p>前十大持仓占比 62%</p></body></html>'.encode('utf-8')
    monkeypatch.setattr(
        url_fetch,
        'fetch_public_url',
        lambda url, **k: url_fetch.FetchedPage(
            url=url,
            site='example.com',
            title='张坤访谈',
            text='前十大持仓占比 62%',
            raw=html,
            mime='text/html',
        ),
    )
    resp = _feed(client, data=_base({'url': 'https://example.com/interview', 'source_type': 'URL 链接'}))
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['source_type'] == 'url' and data['site'] == 'example.com'
    assert data['title'] == '张坤访谈' and data['parse_path'] == 'fetch:public_url'
    assert data['url'] == 'https://example.com/interview'

    def _fake_llm(content, system, **kwargs):
        return json.dumps(
            {
                'gist': '前十大持仓占比 62%',
                'key_data': ['62%'],
                'caliber_stated': False,
                'anchors': ['前十大持仓占比 62%'],
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(ai_summary.llm, 'call_llm', _fake_llm)
    summarized = client.post(
        f'/api/research/materials/{data["id"]}/summarize/',
        json={},
        headers={'X-User-Id': '1'},
    )
    assert summarized.status_code == 200
    result = summarized.get_json()['data']
    assert result['ai_summary_label'] == 'AI 生成 · 待核对'
    assert '口径是否写明：未写明' in result['ai_summary']
    row = db.query(ResearchMaterial).filter_by(id=data['id']).one()
    assert row.ai_summary == result['ai_summary']
    assert db.query(ResearchSnapshot).count() == 0


def test_url_without_page_title_falls_back_to_link_as_title(client, db, monkeypatch):
    """页面没有 <title> 时回落到链接本身，不落成空标题。"""
    html = '<html><head></head><body><p>没有标题的页面</p></body></html>'.encode('utf-8')
    monkeypatch.setattr(
        url_fetch,
        'fetch_public_url',
        lambda url, **k: url_fetch.FetchedPage(
            url=url,
            site='example.com',
            title='',
            text='没有标题的页面',
            raw=html,
            mime='text/html',
        ),
    )
    resp = _feed(client, data=_base({'url': 'https://example.com/no-title', 'source_type': 'URL 链接'}))
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['title'] == 'https://example.com/no-title'


def test_screenshot_source_marked_no_original_link_and_ocr_on_summarize(client, db, monkeypatch):
    """截图来源标「截图（无原文链接）」，摘要阶段走视觉档 OCR。"""
    resp = _feed(
        client,
        data=_base(
            {
                'file': (io.BytesIO(parsers.PNG_MAGIC + b'img'), 'shot.png'),
                'mime': 'image/png',
                'url': '',
                'source_type': '截图',
            }
        ),
    )
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['source_type'] == 'image' and data['url'] is None

    seen = []

    def _fake_vision(content, system, **kwargs):
        seen.append(content)
        return json.dumps(
            {
                'gist': '图中为季度持仓表',
                'key_data': ['白酒 38%'],
                'caliber_stated': False,
                'anchors': ['白酒 38%'],
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(ai_summary.llm, 'call_llm', _fake_vision)
    monkeypatch.setattr(ai_summary.llm_user_scope, 'resolve_user_selection', lambda *a, **k: llm_selection.Selection())
    summarized = client.post(
        f'/api/research/materials/{data["id"]}/summarize/',
        json={'image_base64': 'aW1hZ2U='},
        headers={'X-User-Id': '1'},
    )
    assert summarized.status_code == 200
    assert len(seen) == 2  # 第 1 次视觉 OCR，第 2 次结构化摘要
    assert any('image_url' in part for part in seen[0])
    assert '白酒 38%' in summarized.get_json()['data']['ai_summary']
    assert db.query(ResearchSnapshot).count() == 0
