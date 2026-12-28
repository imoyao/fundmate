# -*- coding: utf-8 -*-
"""#4069 验收 2：公网 URL 抓取 SSRF、重定向、超时与失败回执判据。"""

import urllib.error

import pytest

from app.services.research import url_fetch


class _FakeResponse:
    def __init__(self, body: bytes, status: int = 200, content_type: str = 'text/html'):
        self.body = body
        self.status = status
        self.headers = _Headers(content_type)

    def read(self, size=-1):
        if not self.body:
            return b''
        if size is None or size < 0:
            out, self.body = self.body, b''
            return out
        out, self.body = self.body[:size], self.body[size:]
        return out

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Headers:
    def __init__(self, content_type):
        self._ct = content_type

    def get_content_type(self):
        return self._ct


class _FakeOpener:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.last_request = None

    def open(self, req, timeout=None):
        self.last_request = req
        if self.error:
            raise self.error
        return self.response


def _public_dns(monkeypatch):
    monkeypatch.setattr(
        url_fetch._assert_public_host.__globals__['socket'],
        'getaddrinfo',
        lambda host, *a, **k: [(2, 1, 6, '', ('93.184.216.34', 0))],
    )


@pytest.mark.parametrize(
    'bad_url',
    [
        'http://127.0.0.1/admin',
        'http://localhost/internal',
        'http://10.0.0.1/secret',
        'http://192.168.1.9/secret',
        'file:///etc/passwd',
        'https://user:pass@example.com/article',
    ],
)
def test_ssrf_and_scheme_rejections_keep_original_url(monkeypatch, bad_url):
    """内网 / 环回 / 非 http(s) / userinfo 一律拒绝，回执含原因与原链接。"""
    monkeypatch.setattr(
        url_fetch._assert_public_host.__globals__['socket'],
        'getaddrinfo',
        lambda host, *a, **k: [(2, 1, 6, '', ('127.0.0.1', 0))],
    )
    with pytest.raises(url_fetch.FetchError) as exc:
        url_fetch.fetch_public_url(bad_url, opener=_FakeOpener(_FakeResponse(b'secret')))
    assert exc.value.url == bad_url
    assert exc.value.reason


def test_dns_resolving_to_private_ip_rejected_even_for_public_hostname(monkeypatch):
    """即使域名看似公网，DNS 全解析命中私网也拒绝。"""
    monkeypatch.setattr(
        url_fetch._assert_public_host.__globals__['socket'],
        'getaddrinfo',
        lambda host, *a, **k: [(2, 1, 6, '', ('10.1.2.3', 0))],
    )
    with pytest.raises(url_fetch.FetchError, match='内网'):
        url_fetch.fetch_public_url('https://example.com/x', opener=_FakeOpener(_FakeResponse(b'x')))


def test_redirect_is_not_followed(monkeypatch):
    """禁自动重定向：302 跳内网不得跟随，回执说明未跟随。"""
    _public_dns(monkeypatch)
    err = urllib.error.HTTPError('https://example.com/a', 302, 'Found', {'Location': 'http://127.0.0.1/admin'}, None)
    with pytest.raises(url_fetch.FetchError, match='未跟随') as exc:
        url_fetch.fetch_public_url('https://example.com/a', opener=_FakeOpener(error=err))
    assert exc.value.url == 'https://example.com/a'


def test_anti_bot_timeout_and_oversize_return_explicit_receipt(monkeypatch):
    """反爬 / 超时 / 超 8MB / 空正文均显式回执并保留原链接。"""
    _public_dns(monkeypatch)
    url = 'https://example.com/post'
    with pytest.raises(url_fetch.FetchError, match='反爬'):
        url_fetch.fetch_public_url(url, opener=_FakeOpener(_FakeResponse(b'Just a moment...')))
    with pytest.raises(url_fetch.FetchError, match='超时'):
        url_fetch.fetch_public_url(url, opener=_FakeOpener(error=urllib.error.URLError('timed out')))
    with pytest.raises(url_fetch.FetchError, match='8MB'):
        url_fetch.fetch_public_url(url, opener=_FakeOpener(_FakeResponse(b'x' * (url_fetch.MAX_URL_BYTES + 1))))
    with pytest.raises(url_fetch.FetchError, match='提取正文'):
        url_fetch.fetch_public_url(url, opener=_FakeOpener(_FakeResponse(b'<html><body></body></html>')))


def test_request_uses_browser_user_agent(monkeypatch):
    """微信文章对自定义抓取 UA 回 302 验证码页，仅浏览器 UA 能拿到正文。"""
    _public_dns(monkeypatch)
    opener = _FakeOpener(_FakeResponse(b'<html><body><p>ok</p></body></html>'))
    url_fetch.fetch_public_url('https://example.com/post', opener=opener)
    assert opener.last_request.get_header('User-agent') == url_fetch.REQUEST_USER_AGENT
    assert url_fetch.REQUEST_USER_AGENT.startswith('Mozilla/5.0')


def test_public_page_extracts_title_and_body(monkeypatch):
    _public_dns(monkeypatch)
    html = '<html><head><title>访谈纪要</title></head><body><p>张坤谈长期持有</p><script>x()</script></body></html>'.encode(
        'utf-8'
    )
    page = url_fetch.fetch_public_url('https://example.com/interview', opener=_FakeOpener(_FakeResponse(html)))
    assert page.title == '访谈纪要' and page.site == 'example.com'
    assert '张坤谈长期持有' in page.text and 'x()' not in page.text
    assert page.url == 'https://example.com/interview'
