# -*- coding: utf-8 -*-
"""研究档案公网 URL 受控抓取（#4069 验收 2）。

单一 SSRF 口径：复用 ``llm_user_config._assert_public_host``（禁本机 / 内网 /
环回 / 组播 / 保留地址，DNS 全地址解析后逐项判定），不复制第二套校验。
另加三道防线：禁自动重定向（逐跳复验改为显式拒绝）、超时、响应体字节上限。
反爬 / 需登录 / 空正文一律显式回执，保留原链接并允许转手工粘贴。
"""

from __future__ import annotations

import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.services.ai_recognizer.llm_user_config import _assert_public_host
from app.services.research import parsers

URL_FETCH_TIMEOUT = 8
# 微信文章页实测约 4.5MB（大量内联数据），2MB 会把正常公开文章误拒。
MAX_URL_BYTES = 8 * 1024 * 1024
MAX_URL_LENGTH = 500
READ_CHUNK = 64 * 1024

# 用通用浏览器 UA，而非自定义抓取器标识：实测 mp.weixin.qq.com 文章对自定义 UA
# 返回 302 到 wappoc_appmsgcaptcha 验证码页，浏览器 UA 直接 200。
REQUEST_USER_AGENT = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
)

ANTI_BOT_HINTS = ('请登录', '需要登录', '验证码', '访问受限', 'Access Denied', 'Just a moment', 'checking your browser')


class FetchError(Exception):
    """抓取失败回执：含原因与原链接，前端可转手工粘贴。"""

    def __init__(self, reason: str, url: str = ''):
        super().__init__(reason)
        self.reason = reason
        self.url = url


@dataclass
class FetchedPage:
    url: str
    site: str
    title: str
    text: str
    raw: bytes
    mime: str


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """禁自动重定向：3xx 一律显性报错，杜绝「先过公网校验再跳内网」。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _assert_fetchable_url(url: str) -> tuple[str, str]:
    raw = (url or '').strip()
    if not raw or len(raw) > MAX_URL_LENGTH:
        raise FetchError('链接为空或超过 500 字符，请填写有效公网链接', raw)
    parsed = urlsplit(raw)
    if parsed.scheme.lower() not in ('http', 'https'):
        raise FetchError('只支持以 http:// 或 https:// 开头的公网链接', raw)
    if parsed.username or parsed.password:
        raise FetchError('链接不允许包含账号密码', raw)
    if not parsed.hostname:
        raise FetchError('链接缺少主机名', raw)
    try:
        _assert_public_host(parsed.hostname)
    except Exception as exc:  # noqa: BLE001  统一转为抓取回执，不暴露内部 Base URL 文案
        raise FetchError('不允许抓取本机或内网地址，请提供公网链接或手工粘贴正文', raw) from exc
    return raw, parsed.hostname.lower()


def _read_bounded(response, url: str) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = response.read(READ_CHUNK)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_URL_BYTES:
            raise FetchError('页面超过 8MB 上限，请手工粘贴需要的正文', url)
        chunks.append(chunk)
    return b''.join(chunks)


def _status_reason(code: int) -> str:
    if code in (401, 403, 429):
        return '目标站点需要登录或触发了反爬限制，请手工粘贴正文'
    if 300 <= code < 400:
        return '链接跳转到其他地址，出于安全考虑未跟随，请提供最终链接或手工粘贴正文'
    if code >= 500:
        return '目标站点暂时不可用，请稍后再试或手工粘贴正文'
    return f'目标站点返回 HTTP {code}，请手工粘贴正文'


def fetch_public_url(url: str, *, opener=None) -> FetchedPage:
    """抓取公网页面正文；任何失败都抛 ``FetchError``（含原因与原链接）。"""
    safe_url, host = _assert_fetchable_url(url)
    client = opener or urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(
        safe_url,
        headers={'User-Agent': REQUEST_USER_AGENT, 'Accept': 'text/html,text/plain'},
    )
    try:
        with client.open(req, timeout=URL_FETCH_TIMEOUT) as resp:
            raw = _read_bounded(resp, safe_url)
            status = getattr(resp, 'status', 200)
            mime = resp.headers.get_content_type() if hasattr(resp, 'headers') else 'text/html'
    except urllib.error.HTTPError as exc:
        raise FetchError(_status_reason(exc.code), safe_url) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise FetchError('链接抓取失败或超时，请检查地址或手工粘贴正文', safe_url) from exc

    if status >= 300:
        raise FetchError(_status_reason(status), safe_url)
    try:
        body = raw.decode('utf-8-sig')
    except UnicodeDecodeError as exc:
        raise FetchError('网页不是 UTF-8 编码，请手工粘贴正文', safe_url) from exc
    if any(hint in body[:4000] for hint in ANTI_BOT_HINTS):
        raise FetchError('目标站点需要登录或触发了反爬限制，请手工粘贴正文', safe_url)

    if 'html' in mime.lower():
        title, text = parsers.parse_html_text(body)
    else:
        title, text = '', body.strip()
    if not text:
        raise FetchError('未能从页面提取正文，请手工粘贴正文', safe_url)
    return FetchedPage(url=safe_url, site=host, title=title, text=text[: parsers.MAX_EXTRACT_CHARS], raw=raw, mime=mime)
