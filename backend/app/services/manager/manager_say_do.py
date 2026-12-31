# -*- coding: utf-8 -*-
"""经理「说与做一致性」（P2，#4037）：季报原文 → 可定位引句 → 受限枚举标签。

## 回答谁的什么问题

深度分析的前八块回答「他做到了什么」（归因 / 象限 / 回撤 / 规模）。这一块回答
**「他说的话和实际持仓对不对得上」**——口头框架与仓位的温差，是当初（2026-12-23）
划定的「深度研究」与「数据罗列」分水岭。

## 为什么不做成深度分析聚合里的一块

`manager_deep_analysis` 的硬规则是「请求链路里不跨网络」（`architecture.md`：请求级
事务跨网络会占满写锁）。而本块的原料只有上游一个来源，且**按季更新**——把它塞进
聚合会让「打开经理页」变成一次外部请求，代价与收益完全不对等。

故本模块走**独立端点 + 独立表**（同 `manager_profile_on_demand` 范式）：
前端并发取、独立降级，P2 拿不到不影响其余八块。

## 「说」这一端的事实边界（真机实测，必须写清楚）

上游 `analysis_detail[].manager_view` **不是**季报原文，而是上游对「小作文」的**改写摘要**
（例：原文「医药生物产业BD授权保持双位数甚至三位数增长」，上游摘要「看好医药生物产业
BD授权与创新带来的结构性机会。」）。把改写当原文引用，就是给自己造一条无法复核的引文。

故本模块把两者**分开命名**：
- `quote`：从 `content` 里摘出的**原句**，附 `matched`（命中的行业名或公共短语），
  `offset` 给出该句在 `content` 中的字符位置——**可在原文中定位是这层的验收标准**；
- `statement`：上游摘要原样透传，另带 `statement_verbatim` 标明它是否本身就在原文里。

定位算法（确定性，无模型）：
1. 先在 `content` 的分句里找**行业名**（一级/二级/括号内细分，如 `电子（元件/半导体）`
   会拆出 `电子` / `元件` / `半导体`）；
2. 找不到再找 `manager_view` 与分句的**最长公共子串**（≥ `MIN_OVERLAP` 字），
   并剔除 `_GENERIC_PHRASES` 里的空话（「行业配置」「结构性机会」这类命中了也没有信息量）。
两步都不中 ⇒ `quote=None` + `quote_reason`，**绝不编一句出来**。

## 标签从哪来（数值层不许模型碰）

枚举只有三档：`一致` / `有温差` / `信息不足`。判定**完全来自上游结构化字段**
（`consistency_status` / `action_tag` / 计数），一行 if 而已：
- `一致` ⇒ 一致；
- `不一致` ⇒ 有温差；
- `隐形看好` / `隐形看空` ⇒ 有温差（原文未提及却已重仓，正是「说」与「做」错位）；
- 缺字段 ⇒ 信息不足。
不引入任何 LLM：一旦模型参与，同一份季报两次输出不同标签，这层就无法回归测试，
也无法回答「这个结论是怎么来的」。

## 缓存边界（2026-12-23 口径）

- 经见基行事 MCP（``sfg_call_api`` → ``/api/funds/{code}/manager-consistency``）取数，
  与系统已付的共享 Token 同源，不另起一条直连 REST 链路；
- 只落**最新一期的摘句 + 标签 + 报告期 + `content` 原文**（约 3 KB/经理，零 schema 变更）：
  季报频数据且 MCP 每次全量返回 58 期 ≈ 178 KB，落一份本期原文让页面可直接阅读季报，
  命中缓存时不再付 MCP 调用、不记 ``mcp_call_logs``、不耗 Token/积分；
- TTL `CACHE_TTL_DAYS=30`：季报频数据按 30 天保鲜，新季报滞后由 ``refresh=True`` 兜底；
- 负缓存 `_NEG_CACHE_TTL_SECONDS`：拉不到时 30 分钟内不再重试，避免「每次冷开都白等一次超时」；
- 单飞锁 + 全局最小间隔：同一经理双击 / 多端同开不重复打上游；
- `MANAGER_SAY_DO_ENABLED=0` 一键关停，一次外部请求都不发。
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

from loguru import logger
from sqlalchemy.orm import Session

from app.core.time_utils import now_shanghai

try:  # requests 缺失时整块降级，不影响其它块
    import requests

    HAS_REQUESTS = True
except Exception as e:  # noqa: BLE001
    HAS_REQUESTS = False
    logger.warning(f'说与做一致性依赖 requests 缺失，将整块降级: {e}')

#: 结构算法版本：定位规则 / 标签映射一变就 bump（否则旧摘句冒充新口径）
ALGO_VERSION = 'v1'

BASE = 'https://www.fundfof.com'
CONSISTENCY_PATH = '/api/funds/{fund_code}/manager-consistency'
_PROVIDER = 'seefundgo'
_CAPABILITY = 'manager_consistency'
TIMEOUT = 20
_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36'

#: 快照保鲜期（天）。季报频 + MCP 全量返回 58 期，30 天内同报告期重复打开不再调用上游。
CACHE_TTL_DAYS = 30
#: 负缓存（秒）：拉不到时短时不再重试。
_NEG_CACHE_TTL_SECONDS = 30 * 60
#: 全局最小抓取间隔（秒）：防遍历式连打上游。
_MIN_FETCH_INTERVAL_SECONDS = 1.0
#: 引句定位的最短公共子串长度：低于 4 字几乎都是「市场」「基金」这类巧合。
MIN_OVERLAP = 4
#: 一次最多探测几只基金（代表作优先）：经理常见在管 5~10 只，全探就是遍历。
MAX_PROBE_FUNDS = 3

LABEL_CONSISTENT = '一致'
LABEL_DRIFT = '有温差'
LABEL_UNKNOWN = '信息不足'

#: 上游 `consistency_status` → 本层枚举。**只做等价映射，不做二次推断**：
#: 「隐形看好/看空」是原文没提却已重仓，属"说的范围"与"做的范围"错位，故归有温差。
_STATUS_TO_LABEL: Dict[str, str] = {
    '一致': LABEL_CONSISTENT,
    '不一致': LABEL_DRIFT,
    '隐形看好': LABEL_DRIFT,
    '隐形看空': LABEL_DRIFT,
}

#: 空话短语：公共子串命中它们说明「句式相同」而不是「讲的是同一件事」。
_GENERIC_PHRASES = {
    '行业配置',
    '结构性机会',
    '投资机会',
    '总体观点',
    '报告期内',
    '配置比例',
    '产业趋势',
    '我们认为',
    '市场',
    '基金',
    '组合',
    '持仓',
    '估值',
    '业绩',
    '风险',
}

_SOURCE_NOTE = '数据来源：见基行事MCP（fundfof.com）·「经理观点与持仓一致性」'
_TRUTHY_OFF = {'0', 'false', 'no', 'off'}

_LOCK = threading.Lock()
_last_fetch_at: Optional[float] = None


def enabled() -> bool:
    """外部源开关：默认开启，显式置 `0/false/no/off` 才关停（关停后不发任何外部请求）。"""
    return os.getenv('MANAGER_SAY_DO_ENABLED', '1').strip().lower() not in _TRUTHY_OFF


def reset_state() -> None:
    """清进程内节流状态（测试与「立刻重试」场景用）。"""
    global _last_fetch_at
    with _LOCK:
        _last_fetch_at = None


# ── 文本层：纯函数，无网络、无模型 ──


def normalize_fund_code(code: str) -> str:
    """补市场后缀。**上游必须带 `.OF`** —— 裸码（`002863`）实测返回空列表。

    2026-12-24 的误判就出在这里：拿裸码调 MCP 得到空结果，一度被当成「上游没有原文」。
    实体编码格式是查询键的一部分，不是展示细节。
    """
    value = (code or '').strip()
    if not value:
        return ''
    if '.' in value:
        return value.upper()
    return f'{value}.OF'


def split_sentences(text: str) -> List[str]:
    """按句末标点 + 换行切句，保留标点（引句要能原样贴回原文）。"""
    out: List[str] = []
    buf = ''
    for ch in text or '':
        buf += ch
        if ch in '。！？；\n':
            piece = buf.strip()
            if piece:
                out.append(piece)
            buf = ''
    tail = buf.strip()
    if tail:
        out.append(tail)
    return out


def _industry_names(node: Dict[str, Any]) -> List[str]:
    """节点涉及的行业名：一级 + 二级 + 括号内细分（`电子（元件/半导体）` → 三个）。

    顺序保留「一级在前」：定位时优先用一级行业名，它比细分名更可能出现在原文里。
    """
    raw: List[str] = []
    if node.get('industry_name'):
        raw.append(str(node['industry_name']))
    for item in node.get('industry_data') or []:
        if isinstance(item, dict) and item.get('name'):
            raw.append(str(item['name']))

    names: List[str] = []
    for value in raw:
        if value not in names:
            names.append(value)
        base = value.split('（')[0].split('(')[0].strip()
        if base and base not in names:
            names.append(base)
        for sep_open, sep_close in (('（', '）'), ('(', ')')):
            if sep_open in value:
                inner = value.split(sep_open, 1)[1].split(sep_close, 1)[0]
                for part in inner.replace('、', '/').split('/'):
                    part = part.strip()
                    if part and part not in names:
                        names.append(part)
    return [n for n in names if n and n not in _GENERIC_PHRASES]


def _longest_common_substring(a: str, b: str) -> str:
    """最长公共子串（动态规划）。确定性、可解释：命中的那段字能直接给人看。"""
    if not a or not b:
        return ''
    best_len = 0
    best_end = 0
    prev = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        ai = a[i - 1]
        for j in range(1, len(b) + 1):
            if ai == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best_len:
                    best_len = cur[j]
                    best_end = i
        prev = cur
    return a[best_end - best_len : best_end] if best_len else ''


def locate_quote(
    node: Dict[str, Any],
    sentences: Sequence[str],
) -> Tuple[Optional[str], Optional[str], Optional[int]]:
    """在原文分句里定位一句能支撑该节点的句子。

    返回 `(quote, matched, index)`：`matched` 是命中的行业名或公共短语（给人复核用），
    `index` 是该句在分句列表里的序号。找不到返回 `(None, None, None)`。

    **两步都失败就返回空**：宁可这一条没有引句，也不拿一句无关的话凑数——引句是
    这层唯一可复核的东西，凑出来的引句比没有更糟。
    """
    names = _industry_names(node)
    for idx, sentence in enumerate(sentences):
        for name in names:
            if name in sentence:
                return sentence, name, idx

    statement = str(node.get('manager_view') or '')
    if statement:
        best_len = 0
        best: Tuple[Optional[str], Optional[str], Optional[int]] = (None, None, None)
        for idx, sentence in enumerate(sentences):
            matched = _longest_common_substring(statement, sentence)
            if len(matched) < MIN_OVERLAP or matched in _GENERIC_PHRASES:
                continue
            if len(matched) > best_len:
                best_len = len(matched)
                best = (sentence, matched, idx)
        if best[0]:
            return best
    return None, None, None


def map_label(status: Optional[str]) -> str:
    """上游 `consistency_status` → 三档枚举；缺字段一律「信息不足」。"""
    return _STATUS_TO_LABEL.get(str(status or '').strip(), LABEL_UNKNOWN)


def _node_view(node: Dict[str, Any], sentences: Sequence[str], content: str) -> Dict[str, Any]:
    quote, matched, index = locate_quote(node, sentences)
    statement = str(node.get('manager_view') or '').strip() or None
    label = map_label(node.get('consistency_status'))
    reason = None
    if quote is None:
        reason = '原文未出现该行业表述（上游摘要无法在原文中定位）'
    return {
        'industry': node.get('industry_name'),
        'node_type': node.get('node_type'),
        'upstream_status': node.get('consistency_status'),
        'action_tag': node.get('action_tag'),
        'label': label,
        'statement': statement,
        # 上游摘要是改写过的：标出它是否本身就在原文里，避免被当引文
        'statement_verbatim': bool(statement and statement in content),
        'quote': quote,
        'quote_matched': matched,
        'quote_offset': (content.find(quote) if quote else None),
        'quote_reason': reason,
        'industries': [
            {
                'name': item.get('name'),
                'tier': item.get('tier'),
                'ratio_in_nv': item.get('ratio_in_nv'),
                'change_label': item.get('change_label'),
                'ratio_change': item.get('ratio_change'),
            }
            for item in (node.get('industry_data') or [])
            if isinstance(item, dict)
        ],
    }


def build_say_do_block(record: Dict[str, Any], fund_code: str) -> Dict[str, Any]:
    """把一条上游记录结构化成 P2 块（纯函数，**不碰网络、不碰库**）。

    计数一律**从节点重算**，不直接采信上游 `mentioned_industry_count` 等字段：
    两套计数并存时，一旦上游改了其中一个，页面就会出现「5 个行业但列了 4 条」。
    上游原值只作为 `upstream_counts` 保留，供事后对账。
    """
    content = str(record.get('content') or '')
    sentences = split_sentences(content)
    nodes = [
        _node_view(node, sentences, content) for node in (record.get('analysis_detail') or []) if isinstance(node, dict)
    ]

    consistent = sum(1 for n in nodes if n['label'] == LABEL_CONSISTENT)
    drift = sum(1 for n in nodes if n['label'] == LABEL_DRIFT)
    unknown = sum(1 for n in nodes if n['label'] == LABEL_UNKNOWN)
    if drift:
        label = LABEL_DRIFT
    elif consistent:
        label = LABEL_CONSISTENT
    else:
        label = LABEL_UNKNOWN

    verbatim = sum(1 for n in nodes if n['quote'])
    if not nodes:
        summary = '上游未给出该报告期的行业对照明细'
    elif label == LABEL_CONSISTENT:
        summary = f'{consistent} 个提及行业与持仓方向一致，未见反向动作'
    elif label == LABEL_DRIFT:
        summary = f'{drift} 个行业出现「说」与「做」的温差（{consistent} 个一致）'
    else:
        summary = '明细缺少可判定的方向标签'

    return {
        'available': True,
        'label': label,
        'summary': summary,
        'fund_code': fund_code,
        'fund_name': record.get('fund_name'),
        'report_date': record.get('report_date'),
        'report_type': record.get('report_type_des'),
        'counts': {
            'total': len(nodes),
            'consistent': consistent,
            'drift': drift,
            'unknown': unknown,
            'quote_verbatim': verbatim,
        },
        'upstream_counts': {
            'mentioned_industry': record.get('mentioned_industry_count'),
            'consistent': record.get('consistent_count'),
            'inconsistent': record.get('inconsistent_count'),
            'implicitly_up': record.get('implicitly_up'),
            'implicitly_down': record.get('implicitly_down'),
        },
        'nodes': nodes,
        'report_content': content,
        'algo_version': ALGO_VERSION,
        'source_note': _SOURCE_NOTE,
        'basis': '观点引句与季报原文均来自见基行事；标签由上游结构化字段映射（一致 / 有温差 / 信息不足）',
    }


def pick_record(records: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """取**最新一期有明细**的报告（上游按时间正序返回，且同一天可能同时有季报与半年报）。

    只挑「有 `analysis_detail` 且有 `content`」的记录：没有明细的报告期无法做对账，
    拿它当「最新」会让页面显示一个空标签，而真实最新一期就在后面几条里。
    """
    usable = [r for r in records or [] if isinstance(r, dict) and r.get('analysis_detail') and r.get('content')]
    if not usable:
        return None

    def _key(rec: Dict[str, Any]) -> Tuple[str, int]:
        # 同一天多份报告时优先「季报」：季报是常态化披露，半年报/年报的明细往往更稀
        priority = 1 if '季' in str(rec.get('report_type_des') or '') else 0
        return (str(rec.get('report_date') or ''), priority)

    return max(usable, key=_key)


# ── 网络层：只在缓存未命中时发生 ──


def _throttle() -> None:
    """全局最小间隔节流（拿到锁之后调用）。"""
    global _last_fetch_at
    now = time.monotonic()
    if _last_fetch_at is not None:
        wait = _MIN_FETCH_INTERVAL_SECONDS - (now - _last_fetch_at)
        if wait > 0:
            time.sleep(wait)
    _last_fetch_at = time.monotonic()


def _build_mcp_transport():
    """构造一次见基行事 MCP 传输（系统级共享 Token，公开行情归属）。"""
    from app.services.mcp.credentials import DataScope, resolve_token  # noqa: PLC0415
    from app.services.mcp.registry import get_provider  # noqa: PLC0415

    provider = get_provider(_PROVIDER)
    token = resolve_token(_PROVIDER, DataScope.PLATFORM_PUBLIC)

    def post(payload: dict, sid: Optional[str]):
        headers = {
            'Content-Type': 'application/json',
            'Accept': 'application/json, text/event-stream',
            'User-Agent': _UA,
        }
        if sid:
            headers['Mcp-Session-Id'] = sid
        if token:
            headers['Authorization'] = f'Bearer {token}'
        return requests.post(provider.base_url(), json=payload, headers=headers, timeout=TIMEOUT)

    return provider, provider.build_transport(post), token


def _do_call(fund_code: str) -> str:
    """一次 MCP ``sfg_call_api`` 调用（握手 + tools/call），返回原始文本。"""
    from app.services.mcp.credentials import DataScope  # noqa: PLC0415

    provider, transport, token = _build_mcp_transport()
    return transport.call_tool(
        provider.tool_for(_CAPABILITY),
        {'method': 'GET', 'path': CONSISTENCY_PATH.format(fund_code=fund_code)},
        token=token,
        capability=_CAPABILITY,
        scope=DataScope.PLATFORM_PUBLIC,
    )


def fetch_consistency(fund_code: str) -> Tuple[Optional[List[Dict[str, Any]]], Optional[str]]:
    """经见基行事 MCP 拉一只基金的「经理观点与持仓一致性」记录。

    返回 `(records, error)`：成功给 `([...], None)`（可能为空列表），失败给 `(None, 原因)`。
    **单次请求、不重试**：失败自有负缓存兜着，重试只会把一次抖动放大成连续打击。
    调用记账由 ``transport.call_tool(capability=...)`` 唯一入口承担；快照命中不进这里。
    """
    if not HAS_REQUESTS:
        return None, 'requests 不可用'
    if not enabled():
        return None, '外部源已关停（MANAGER_SAY_DO_ENABLED=0）'

    suffix_code = normalize_fund_code(fund_code)
    if not suffix_code:
        return None, '基金代码为空'
    try:
        with _LOCK:
            _throttle()
        payload = json.loads(_do_call(suffix_code))
    except Exception as e:  # noqa: BLE001 - 外部源异常一律降级，不让详情页 500
        logger.warning(f'说与做一致性拉取失败 {suffix_code}: {e}')
        return None, f'上游请求失败：{type(e).__name__}'

    items = payload.get('items') if isinstance(payload, dict) else None
    if items is None and isinstance(payload, dict):
        items = payload.get('data')
    if not isinstance(items, list):
        return None, '上游返回结构异常（items 不是列表）'
    return items, None


# ── 缓存层 ──


def _cache():
    from app.core.cache import CacheService  # noqa: PLC0415 - 延迟 import，避免无 env 单测在 import 期初始化

    return CacheService()


def _miss_key(mgr_code: str) -> str:
    return f'manager_say_do_miss:{mgr_code.lower()}'


def _remember_miss(mgr_code: str) -> None:
    try:
        _cache().set(_miss_key(mgr_code), '1', ttl=_NEG_CACHE_TTL_SECONDS)
    except Exception as e:  # noqa: BLE001 - 缓存故障不影响主流程
        logger.warning(f'说与做一致性负缓存写入失败 {mgr_code}: {e}')


def _is_negative(mgr_code: str) -> bool:
    try:
        return _cache().get(_miss_key(mgr_code)) is not None
    except Exception:  # noqa: BLE001 - 读失败按「非负缓存」处理，宁可多拉一次
        return False


def _snapshot(db: Session, mgr_code: str):
    from app.domains.funds.models import ManagerSayDoCache  # noqa: PLC0415

    return db.query(ManagerSayDoCache).filter(ManagerSayDoCache.mgr_code == mgr_code).first()


def _naive(value: datetime) -> datetime:
    """统一去时区再比较。SQLite 读回来是 naive、`now_shanghai()` 带 tzinfo，
    两边直接相减会抛 `TypeError`（这条曾让「快照过期」分支整体不可用）。"""
    return value.replace(tzinfo=None) if value.tzinfo is not None else value


def _is_fresh(row, now: Optional[datetime] = None) -> bool:
    if row is None or row.fetched_at is None:
        return False
    current = _naive(now or now_shanghai())
    fetched = _naive(row.fetched_at)
    return (current - fetched) < timedelta(days=CACHE_TTL_DAYS)


def _write_snapshot(db: Session, mgr_code: str, payload: Dict[str, Any]) -> None:
    """写快照：`(mgr_code)` 唯一，命中即更新——**不新增行**（否则同一经理堆一串历史）。

    只在 `available=True` 时写：错误快照不覆盖好数据（同 `manager_profile_cache` 口径）。
    """
    from app.domains.funds.models import ManagerSayDoCache  # noqa: PLC0415

    row = _snapshot(db, mgr_code)
    if row is None:
        row = ManagerSayDoCache(
            mgr_code=mgr_code,
            payload_json=payload,
            fetched_at=now_shanghai(),
            source='seefundgo',
            status='ok',
        )
        db.add(row)
    else:
        row.payload_json = payload
        row.fetched_at = now_shanghai()
        row.source = 'seefundgo'
        row.status = 'ok'
    try:
        db.commit()
    except Exception as e:  # noqa: BLE001 - 并发写同键：回滚即可，本次结果照常返回
        db.rollback()
        logger.warning(f'说与做一致性快照写入失败 {mgr_code}: {e}')


# ── 编排 ──


def _fund_candidates(db: Session, manager) -> List[str]:
    """探测顺序：**代表作优先**，其余在管基金按代码补齐。

    为什么不止代表作：代表作按「在任满 1 年 + 任期年化」选，未必是最新季报最厚的那只；
    只认它会让一批经理显示「无数据」，而数据其实在另一只在管基金里。
    """
    from app.services.manager.manager_representative import select_representative_candidate  # noqa: PLC0415

    codes = [f.fund_code for f in (manager.funds or []) if f and f.fund_code]
    ordered: List[str] = []
    candidate = select_representative_candidate(db, manager.id)
    if candidate and candidate.get('fund_code') in codes:
        ordered.append(candidate['fund_code'])
    for code in codes:
        if code not in ordered:
            ordered.append(code)
    return ordered[:MAX_PROBE_FUNDS]


def _unavailable(reason: str, **extra: Any) -> Dict[str, Any]:
    payload = {
        'available': False,
        'label': LABEL_UNKNOWN,
        'summary': None,
        'reason': reason,
        'algo_version': ALGO_VERSION,
        'source_note': _SOURCE_NOTE,
    }
    payload.update(extra)
    return payload


def _cached_payload(row) -> Dict[str, Any]:
    """快照出参：`cached=True` + 抓取时刻（只读，不改行）。"""
    payload = dict(row.payload_json)
    payload['cached'] = True
    payload['fetched_at'] = row.fetched_at.isoformat() if row.fetched_at else None
    return payload


def _fallback_payload(row) -> Optional[Dict[str, Any]]:
    """过期快照留作兜底：刷新失败时，一份十天前的对账比一句「取不到」有用。"""
    if row is None or not isinstance(row.payload_json, dict) or not row.payload_json.get('available'):
        return None
    payload = _cached_payload(row)
    payload['stale'] = True
    return payload


def _degrade(fallback: Optional[Dict[str, Any]], reason: str, stale_reason: str) -> Dict[str, Any]:
    """降级出口：有旧快照就带 `stale` 返回，否则给可读原因。"""
    if fallback is None:
        return _unavailable(reason)
    fallback['reason'] = stale_reason
    return fallback


def _probe_funds(
    db: Session, mgr_code: str, candidates: Sequence[str]
) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
    """逐只探测上游，取到第一只有明细的就落快照并返回。

    返回 `(payload, probed, errors)`；全部落空时 `payload=None`，`probed` 说明每只为什么
    没数据——「为什么不是代表作那只」是用户有权知道的。
    """
    probed: List[Dict[str, Any]] = []
    errors: List[str] = []
    for fund_code in candidates:
        records, error = fetch_consistency(fund_code)
        if records is None:
            probed.append({'fund_code': fund_code, 'status': 'error', 'reason': error})
            errors.append(f'{fund_code}: {error}')
            continue
        record = pick_record(records)
        if record is None:
            probed.append({'fund_code': fund_code, 'status': 'empty', 'reason': '该基金无行业对照明细'})
            continue
        payload = build_say_do_block(record, fund_code)
        payload['probed_funds'] = probed + [{'fund_code': fund_code, 'status': 'ok', 'reason': None}]
        payload['cached'] = False
        payload['stale'] = False
        payload['fetched_at'] = now_shanghai().isoformat()
        _write_snapshot(db, mgr_code, payload)
        return payload, probed, errors
    return None, probed, errors


def build_manager_say_do(
    db: Session,
    mgr_code: str,
    refresh: bool = False,
) -> Optional[Dict[str, Any]]:
    """经理「说与做一致性」块。经理不存在返回 `None`（视图转 404）。

    读序：新鲜快照 → 过期快照（尝试刷新，失败则**返回旧值并标 `stale`**）→ 负缓存 →
    逐只探测上游。任何失败都返回 `available=False` + `reason`，不抛异常。
    """
    from app.services.manager.manager_code import bare_manager_code  # noqa: PLC0415

    code = bare_manager_code(mgr_code)
    if not code:
        return None
    from app.domains.funds.models import Manager  # noqa: PLC0415

    manager = db.query(Manager).filter(Manager.mgr_code == code).first()
    if manager is None:
        return None

    row = _snapshot(db, manager.mgr_code)
    if row is not None and not refresh and _is_fresh(row):
        return _cached_payload(row)

    fallback = _fallback_payload(row)

    if not enabled():
        return _degrade(fallback, '外部源已关停（MANAGER_SAY_DO_ENABLED=0）', '外部源已关停，展示上次结果')

    if not refresh and _is_negative(manager.mgr_code):
        return _degrade(fallback, '上次拉取失败，稍后再试', '上次拉取失败，展示上次结果')

    candidates = _fund_candidates(db, manager)
    if not candidates:
        return _unavailable('该经理名下无可查询的在管基金')

    payload, probed, errors = _probe_funds(db, manager.mgr_code, candidates)
    if payload is not None:
        return payload

    reason = '上游无该经理的行业对照明细'
    if errors:
        reason += '（' + '；'.join(errors) + '）'
    if fallback is not None:
        fallback['reason'] = reason
        return fallback
    _remember_miss(manager.mgr_code)
    return _unavailable(reason, probed_funds=probed)


__all__ = [
    'ALGO_VERSION',
    'LABEL_CONSISTENT',
    'LABEL_DRIFT',
    'LABEL_UNKNOWN',
    'MIN_OVERLAP',
    'MAX_PROBE_FUNDS',
    'CACHE_TTL_DAYS',
    'build_manager_say_do',
    'build_say_do_block',
    'enabled',
    'fetch_consistency',
    'locate_quote',
    'map_label',
    'normalize_fund_code',
    'pick_record',
    'reset_state',
    'split_sentences',
]
