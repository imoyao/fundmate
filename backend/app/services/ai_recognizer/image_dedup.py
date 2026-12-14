# -*- coding: utf-8 -*-
"""同一图片 / 同一段文本短时窗重复识别检测（提示，不拦截）。

背景（2026-12-08 用户反馈）：同一张截图连续识别几次，前端没有任何「刚识别过」
的提示，用户不确定系统是否拦截。实测识别链路只有 rate limit / 熔断 / 配额 /
token 预算四层防护（见 guards.py），没有指纹检测——既无提示也无拦截，
每次都真实调用 LLM 并扣配额。

文本通道（2026-12-08 补齐）：parse() 粘贴同一段文本重复识别同样无提示。文本按
**规范化后内容**（去首尾空白、折叠内部空白）取 sha256，与图片指纹共用同一窗口
与条目结构——识别方式不同但「刚识别过同一份内容」是同一个事实。

为什么**提示而不硬拦截**：
1. 模型输出有波动，识别不完整时用户确实需要重识别；硬拦会破坏合理重试；
2. 识别结果与场景/账户绑定，同一张图换账户重新识别是合法用例；
3. 提示 + 如实告知本次仍消耗配额，把决定权交还用户。

实现口径：
- 进程内内存（与 guards 的限流/熔断同层，单实例是硬约束，见 #1294）；
  重启即清零可接受——本模块只提供 UX 提示，不承载正确性保证。
- 图片指纹用**原始字节**的 sha256，不受 base64 编码差异影响；文本指纹用
  规范化内容（空白折叠）的 sha256。两者前缀区分，不会互相命中。
- 只在识别**成功后**登记：失败的调用已返还配额，不该被算作「识别过」。
- 窗口期 env 可调，默认 10 分钟；条目数上限防内存无限增长。
"""

import hashlib
import os
import re
import threading
import time
from typing import Optional

#: 重复识别判定窗口（秒）。超过窗口视为新的一次识别，不再提示。
IMAGE_DEDUP_WINDOW_SECONDS = int(os.getenv('IMAGE_DEDUP_WINDOW_SECONDS', '600'))

#: 指纹条目上限：超限按最旧访问时间淘汰（FIFO 近似），防长期运行内存膨胀。
_MAX_ENTRIES = 500

_entries: dict = {}  # {(user_id, sha256): {'last': float, 'count': int}}
_lock = threading.Lock()


def fingerprint(image_bytes: bytes) -> str:
    """图片内容指纹：sha256 原始字节（同一张图 base64 填充差异不影响结果）。"""
    return 'img:' + hashlib.sha256(image_bytes).hexdigest()


def text_fingerprint(text: str) -> str:
    """文本内容指纹：折叠空白后 sha256（同一段文本复制粘贴时的换行/空格差异忽略）。

    加 `txt:` 前缀与图片指纹隔离：同一份数据以图片和文本两种方式识别，不算「重复」。
    """
    normalized = re.sub(r'\s+', ' ', text).strip()
    return 'txt:' + hashlib.sha256(normalized.encode('utf-8')).hexdigest()


def _evict_locked(now: float) -> None:
    """在持锁状态下淘汰过期条目 + 超限裁剪。"""
    expired = [k for k, v in _entries.items() if now - v['last'] > IMAGE_DEDUP_WINDOW_SECONDS]
    for k in expired:
        _entries.pop(k, None)
    if len(_entries) >= _MAX_ENTRIES:
        # 按最后访问时间排序，淘汰最旧的若干条目
        oldest = sorted(_entries, key=lambda k: _entries[k]['last'])[: _MAX_ENTRIES // 4]
        for k in oldest:
            _entries.pop(k, None)


def _check_and_record_fp(user_id: int, fp: str) -> Optional[dict]:
    """按内容指纹登记并查历史命中（图片 / 文本共用同一窗口与条目结构）。"""
    key = (user_id, fp)
    now = time.time()
    with _lock:
        _evict_locked(now)
        entry = _entries.get(key)
        if entry is None:
            _entries[key] = {'last': now, 'count': 1}
            return None
        seconds_ago = int(now - entry['last'])
        count = entry['count'] + 1
        _entries[key] = {'last': now, 'count': count}
        return {'count': count, 'seconds_ago': max(0, seconds_ago)}


def check_and_record(user_id: int, image_bytes: bytes) -> Optional[dict]:
    """图片识别成功后调用：返回窗口内的历史命中信息，并登记本次识别。

    Returns:
        None —— 窗口内首次识别该图，前端不提示；
        dict —— ``{'count': int, 'seconds_ago': int}``，count 含本次，
                seconds_ago 为距上次识别的秒数，供前端生成「X 分钟前识别过」文案。
    """
    return _check_and_record_fp(user_id, fingerprint(image_bytes))


def check_and_record_text(user_id: int, text: str) -> Optional[dict]:
    """文本识别成功后调用：与图片共用窗口/结构，返回值同 check_and_record。"""
    return _check_and_record_fp(user_id, text_fingerprint(text))


def reset_for_test() -> None:
    """清空内存状态（测试隔离用；生产代码不调用）。"""
    with _lock:
        _entries.clear()
