#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""定期报告正文分批回填的**可断点续跑**状态机（#4211）。

把东财公告正文接口的 IP 级限流当作背压信号，而不是错误来硬重试：

1. **不制造限流**：单次请求零隐式重试、单批页数预算、页间礼貌抖动，
   四项核心字段已齐备的报告期直接跳过；
2. **撞墙即熔断**：连接类失败连续 2 次即停批，记录断点与建议冷却时间；
3. **跨窗口累积**：按 ``art_code:page_index`` 缓存原始页，只有整份页齐才调用
   ``parse_periodic_report`` 与 ``save_periodic_report_metrics``，绝不写半截指标。

本模块只用标准库、不做任何网络/数据库操作，依赖全部由调用方注入；
真实取数与写库装配见 ``scripts/backfill_fund_periodic_report.py`` 的 ``--resumable`` 分支。
"""

from __future__ import annotations

import json
import random
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

_ART_CODE_RE = re.compile(r'^[A-Za-z0-9_-]{4,64}$')
_STATE_VERSION = 1
#: 定向取页**不依赖固定页码**：不同基金公司 / 年报与中报的 §8 位置差异很大。
#: 采用「正文锚点动态定位 + 缺项自动回退全量」两级策略：
#: 1. §3.1 财务指标总在开头（第 1 页恒为封面/目录，财务正文从 2 页起）；
#: 2. §8 持有人结构 / 经理自持总在后段，从末页向前回扫至命中正文锚点，
#:    并多取前后各 1 页防止表格跨页；
#: 3. 解析后若四项核心字段仍缺（且非原文明确披露 `-`），自动补齐全部页重解析。
_HEAD_PROBE_PAGES = (2, 3)
_MAX_TAIL_SCAN = 8
_HOLDER_ANCHORS = (
    '期末基金份额持有人户数',
    '持有人户数及持有人结构',
    '本基金基金经理持有',
    '从业人员持有本开放式基金份额总量区间',
)
#: 第 1 页为目录，含全部章节标题却无数值；锚点探测必须排除目录页。
_DIRECTORY_ANCHOR = '重要提示'


def has_holder_anchor(content: str) -> bool:
    """正文页是否出现持有人/经理自持章节锚点（排除目录页）。"""
    if not content or _DIRECTORY_ANCHOR in content:
        return False
    return any(anchor in content for anchor in _HOLDER_ANCHORS)


def dynamic_plan(page_size: int, anchor_page: int) -> List[int]:
    """按探测到的 §8 锚点页生成关键页集合（含前后兜底页）。"""
    if page_size <= 0:
        return []
    plan = {1} | {p for p in _HEAD_PROBE_PAGES if p <= page_size}
    if anchor_page >= 2:
        plan.update(range(max(2, anchor_page - 1), min(page_size, anchor_page + 1) + 1))
    else:
        plan.update(range(max(1, page_size - _MAX_TAIL_SCAN + 1), page_size + 1))
    return sorted(plan)


class CircuitBreak(Exception):
    """上游连续断连，触发熔断（由调用方转成分批状态，不抛给终端用户）。"""


def _iso_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(text, encoding='utf-8')
    tmp.replace(path)


def _read_json(path: Path, default: Dict[str, Any]) -> Dict[str, Any]:
    if not path.exists():
        return dict(default)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (ValueError, OSError):
        return dict(default)
    return data if isinstance(data, dict) else dict(default)


class PageStore:
    """按 ``art_code:page_index`` 落盘原始公告正文页，支持跨窗口续抓。"""

    def __init__(self, pages_dir: Path):
        self.pages_dir = Path(pages_dir)

    def _report_dir(self, art_code: str) -> Path:
        if not _ART_CODE_RE.match(art_code or ''):
            raise ValueError(f'非法 art_code: {art_code!r}')
        return self.pages_dir / art_code

    def meta_path(self, art_code: str) -> Path:
        return self._report_dir(art_code) / 'meta.json'

    def page_path(self, art_code: str, page: int) -> Path:
        if page < 1:
            raise ValueError(f'非法页码: {page}')
        return self._report_dir(art_code) / f'page-{page:03d}.txt'

    def load_meta(self, art_code: str) -> Dict[str, Any]:
        return _read_json(self.meta_path(art_code), {'art_code': art_code, 'page_size': 0, 'pages': []})

    def save_meta(self, art_code: str, meta: Dict[str, Any]) -> None:
        _atomic_write(self.meta_path(art_code), json.dumps(meta, ensure_ascii=False, indent=2))

    def read_page(self, art_code: str, page: int) -> str:
        path = self.page_path(art_code, page)
        return path.read_text(encoding='utf-8') if path.exists() else ''

    def write_page(self, art_code: str, page: int, content: str) -> None:
        _atomic_write(self.page_path(art_code, page), content)

    def has_page(self, art_code: str, page: int) -> bool:
        return self.page_path(art_code, page).exists()

    def missing_pages(self, art_code: str, page_size: int) -> List[int]:
        return [p for p in range(1, page_size + 1) if not self.has_page(art_code, p)]

    def full_text(self, art_code: str, page_size: int) -> str:
        """按页序拼接完整正文；缺页时返回空串，绝不把半截正文交给解析器。"""
        if page_size <= 0 or self.missing_pages(art_code, page_size):
            return ''
        return ''.join(self.read_page(art_code, p) for p in range(1, page_size + 1))

    def missing_selected_pages(self, art_code: str, pages: Iterable[int]) -> List[int]:
        return [p for p in sorted(set(pages)) if not self.has_page(art_code, p)]

    def selected_text(self, art_code: str, pages: Iterable[int]) -> str:
        """按页序拼接所选页正文；任一页缺失返回空串，不把半截正文交给解析器。"""
        ordered = sorted(set(pages))
        if not ordered or self.missing_selected_pages(art_code, ordered):
            return ''
        return ''.join(self.read_page(art_code, p) for p in ordered)


@dataclass
class ResumeState:
    """跨窗口断点状态：熔断计数、冷却窗口与最后处理的代码。"""

    path: Path
    consecutive_failures: int = 0
    last_trip_at: Optional[str] = None
    suggested_cooldown_sec: int = 180
    trip_count: int = 0
    cursor_code: Optional[str] = None
    updated_at: str = field(default_factory=_iso_now)

    def __post_init__(self) -> None:
        raw = _read_json(self.path, {})
        if raw.get('version') == _STATE_VERSION:
            self.consecutive_failures = int(raw.get('consecutive_failures') or 0)
            self.last_trip_at = raw.get('last_trip_at')
            self.suggested_cooldown_sec = int(raw.get('suggested_cooldown_sec') or 180)
            self.trip_count = int(raw.get('trip_count') or 0)
            self.cursor_code = raw.get('cursor_code')
            self.updated_at = raw.get('updated_at') or _iso_now()

    def save(self) -> None:
        self.updated_at = _iso_now()
        payload = {
            'version': _STATE_VERSION,
            'updated_at': self.updated_at,
            'consecutive_failures': self.consecutive_failures,
            'last_trip_at': self.last_trip_at,
            'suggested_cooldown_sec': self.suggested_cooldown_sec,
            'trip_count': self.trip_count,
            'cursor_code': self.cursor_code,
        }
        _atomic_write(self.path, json.dumps(payload, ensure_ascii=False, indent=2))

    def cooling_remaining(self, now: Optional[float] = None) -> float:
        if not self.last_trip_at or self.consecutive_failures <= 0:
            return 0.0
        try:
            tripped = datetime.fromisoformat(self.last_trip_at).timestamp()
        except ValueError:
            return 0.0
        return max(0.0, self.suggested_cooldown_sec - ((now if now is not None else time.time()) - tripped))


@dataclass
class ResumeRunner:
    """单次分批回填：预算内抓缺页，整份齐才解析入库，撞墙即保存断点。"""

    store: PageStore
    state: ResumeState
    fetch_json: Callable[[str, Dict[str, Any]], Dict[str, Any]]
    parse_list: Callable[[Any], List[Dict[str, Any]]]
    parse_report: Callable[[str, str, str], Optional[Dict[str, Any]]]
    save_rows: Callable[[str, List[Dict[str, Any]]], Tuple[int, int]]
    is_complete: Callable[[str, str], bool]
    jjgg_url: str
    ann_url: str
    page_budget: int = 16
    pace: float = 2.5
    jitter: float = 0.8
    backoff_sec: float = 12.0
    max_consecutive_failures: int = 2
    report_periods: int = 2
    targeted: bool = True
    needs_full_fallback: Callable[[Optional[Dict[str, Any]]], bool] = lambda _row: False
    cooldown: float = 0.0
    sleep: Callable[[float], None] = time.sleep
    now: Callable[[], float] = time.time
    on_event: Callable[[str, Dict[str, Any]], None] = lambda _event, _data: None

    def _pace_sleep(self) -> None:
        if self.pace <= 0:
            return
        delay = self.pace + (random.uniform(0.0, self.jitter) if self.jitter > 0 else 0.0)
        self.sleep(delay)

    def _fetch_page(self, art_code: str, page: int, stats: Dict[str, Any]) -> Optional[Tuple[str, int]]:
        """抓一页并落盘；返回 ``(正文, 总页数)``，失败返回 ``None``。"""
        # 显式最多尝试 max_consecutive_failures 次（禁用 urllib3 隐式重试），
        # 两次之间按 backoff_sec 退避让上游短窗口恢复；仍失败才熔断停批。
        for attempt in range(self.max_consecutive_failures):
            try:
                data = self.fetch_json(self.ann_url, {'art_code': art_code, 'client_source': 'web', 'page_index': page})
            except (ConnectionError, OSError, TimeoutError) as exc:
                self._record_failure(stats, 'network_fail', {'art_code': art_code, 'page': page, 'reason': str(exc)})
            else:
                info = (data or {}).get('data') or {}
                content = info.get('notice_content') or ''
                if content:
                    self.state.consecutive_failures = 0
                    self.state.last_trip_at = None
                    self.state.trip_count = 0
                    self.state.suggested_cooldown_sec = 180
                    self.store.write_page(art_code, page, content)
                    stats['pages_fetched'] += 1
                    return content, int(info.get('page_size') or 0)
                self._record_failure(stats, 'empty_page', {'art_code': art_code, 'page': page})
            if attempt + 1 < self.max_consecutive_failures and self.backoff_sec > 0:
                self.sleep(self.backoff_sec)
        return None

    def _record_failure(self, stats: Dict[str, Any], event: str, detail: Dict[str, Any]) -> None:
        self.state.consecutive_failures += 1
        self.state.last_trip_at = _iso_now()
        stats['network_failures'] += 1
        self.on_event(event, detail)
        if self.state.consecutive_failures >= self.max_consecutive_failures:
            self.state.trip_count += 1
            self.state.suggested_cooldown_sec = min(600, 180 * (2 ** (self.state.trip_count - 1)))
            self.state.save()
            raise CircuitBreak(str(detail.get('reason') or event))

    def _detect_plan(
        self, art_code: str, page_size: int, meta: Dict[str, Any], stats: Dict[str, Any]
    ) -> Tuple[Optional[List[int]], int, str]:
        """从末页向前回扫 §8 正文锚点，返回 ``(关键页计划, 锚点页, 中止原因)``。"""
        anchor_page = int(meta.get('anchor_page') or 0)
        if not anchor_page:
            for page in range(page_size, max(1, page_size - _MAX_TAIL_SCAN), -1):
                content = self.store.read_page(art_code, page) if self.store.has_page(art_code, page) else ''
                if not content:
                    if stats['pages_fetched'] >= self.page_budget:
                        return None, 0, 'budget_exhausted'
                    fetched = self._fetch_page(art_code, page, stats)
                    if fetched is None:
                        return None, 0, 'paused'
                    content = fetched[0]
                    meta['pages'] = sorted(set(meta.get('pages') or []) | {page})
                    meta['mode'] = 'targeted'
                    self.store.save_meta(art_code, meta)
                    self._pace_sleep()
                if has_holder_anchor(content):
                    anchor_page = page
                    meta['anchor_page'] = anchor_page
                    self.store.save_meta(art_code, meta)
                    break
        return dynamic_plan(page_size, anchor_page), anchor_page, ''

    def _consume_report(self, code: str, notice: Dict[str, Any], stats: Dict[str, Any]) -> str:
        """返回 'complete' / 'saved' / 'parse_failed' / 'budget_exhausted' / 'paused'。"""
        art_code = str(notice.get('art_code') or '')
        title = str(notice.get('title') or '')
        report_date = str(notice.get('report_date') or '')
        if not art_code or not report_date:
            return 'parse_failed'

        meta = self.store.load_meta(art_code)
        if self.is_complete(code, report_date) or meta.get('done'):
            stats['complete_skipped'] += 1
            self.on_event('complete_skipped', {'code': code, 'report_date': report_date})
            return 'complete'

        page_size = int(meta.get('page_size') or 0)
        if page_size <= 0:
            if stats['pages_fetched'] >= self.page_budget:
                return 'budget_exhausted'
            first = self._fetch_page(art_code, 1, stats)
            if first is None:
                return 'paused'
            page_size = first[1]
            if page_size <= 0 or page_size > 40:
                stats['parse_failed'] += 1
                self.on_event('bad_page_size', {'art_code': art_code, 'page_size': page_size})
                return 'parse_failed'
            meta = {
                'art_code': art_code,
                'title': title,
                'report_date': report_date,
                'page_size': page_size,
                'pages': [1],
            }
            self.store.save_meta(art_code, meta)
            self._pace_sleep()
        else:
            meta.setdefault('title', title)
            meta.setdefault('report_date', report_date)

        if self.targeted and meta.get('mode') != 'full' and page_size > _MAX_TAIL_SCAN + 1:
            plan, anchor_page, blocker = self._detect_plan(art_code, page_size, meta, stats)
            if blocker:
                if blocker == 'budget_exhausted':
                    self.state.cursor_code = code
                    self.state.save()
                return blocker
            meta['mode'] = 'targeted'
            meta['plan'] = plan
            meta['anchor_page'] = anchor_page
        else:
            plan = list(range(1, page_size + 1))
            meta['mode'] = 'full'
            meta['plan'] = plan
        self.store.save_meta(art_code, meta)

        for page in self.store.missing_selected_pages(art_code, plan):
            if stats['pages_fetched'] >= self.page_budget:
                self.state.cursor_code = code
                self.state.save()
                return 'budget_exhausted'
            if self._fetch_page(art_code, page, stats) is None:
                return 'paused'
            meta['pages'] = sorted(set(meta.get('pages') or []) | {page})
            self.store.save_meta(art_code, meta)
            self._pace_sleep()

        text = self.store.selected_text(art_code, plan)
        if not text:
            return 'paused'
        row = self.parse_report(text, title, art_code)
        # 定向页解析后核心字段仍缺（且非原文明确披露 '-'）→ 自动回退全量补齐再解析。
        if row is not None and self.targeted and meta['mode'] == 'targeted' and self.needs_full_fallback(row):
            self.on_event('targeted_fallback', {'code': code, 'art_code': art_code, 'anchor_page': meta.get('anchor_page')})
            meta['mode'] = 'full'
            meta['plan'] = list(range(1, page_size + 1))
            self.store.save_meta(art_code, meta)
            return self._consume_report(code, notice, stats)
        if row is None:
            stats['parse_failed'] += 1
            self.on_event('parse_failed', {'code': code, 'art_code': art_code})
            return 'parse_failed'
        ins, upd = self.save_rows(code, [row])
        stats['inserted'] += ins
        stats['updated'] += upd
        meta['done'] = True
        self.store.save_meta(art_code, meta)
        self.on_event('saved', {'code': code, 'report_date': report_date, 'inserted': ins, 'updated': upd})
        return 'saved'

    def run(self, codes: Iterable[str], *, force: bool = False) -> Dict[str, Any]:
        stats: Dict[str, Any] = {
            'inserted': 0,
            'updated': 0,
            'complete_skipped': 0,
            'parse_failed': 0,
            'pages_fetched': 0,
            'network_failures': 0,
            'codes_processed': 0,
        }
        remaining = self.state.cooling_remaining(self.now())
        if remaining > 0 and not force:
            self.on_event('cooling_down', {'remaining_sec': round(remaining, 1)})
            return {'status': 'cooling_down', 'remaining_sec': round(remaining, 1), 'stats': stats}

        code_list = list(codes)
        status = 'success'
        try:
            for idx, code in enumerate(code_list):
                if idx and self.cooldown > 0:
                    self.sleep(self.cooldown)
                try:
                    notices = self.fetch_json(
                        self.jjgg_url, {'fundcode': code, 'pageIndex': 1, 'pageSize': 20, 'type': 3}
                    )
                except (ConnectionError, OSError, TimeoutError) as exc:
                    self._record_failure(stats, 'network_fail', {'code': code, 'reason': str(exc)})
                    self.state.save()
                    continue
                self.state.consecutive_failures = 0
                self.state.last_trip_at = None
                self.state.cursor_code = code
                self.state.save()
                stats['codes_processed'] += 1
                for notice in (self.parse_list(notices) or [])[: self.report_periods]:
                    outcome = self._consume_report(code, notice, stats)
                    if outcome == 'budget_exhausted':
                        status = 'budget_exhausted'
                        break
                    if outcome == 'paused':
                        status = 'paused'
                        break
                if status != 'success':
                    break
        except CircuitBreak as exc:
            status = 'circuit_open'
            stats['circuit_reason'] = str(exc)
        self.state.save()
        return {'status': status, 'stats': stats}


__all__ = ['CircuitBreak', 'PageStore', 'ResumeRunner', 'ResumeState']
