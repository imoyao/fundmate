# -*- coding: utf-8 -*-
"""Agent 工具入参服务端规范化（#3801）：模糊指数名 / ETF → 显式指数代码。

## 为什么放在服务端执行层，而不是 prompt

2026-12-19 实测（隆基绿能会话）：模型把 ``get_index_fundamentals`` 的 ``question``
写成「隆基绿能所属行业指数（光伏产业指数）…」，Wind 上游按名称误解析成
``882003.WI 工业``；``get_index_basicinfo`` 问「光伏产业指数」返回
``884045.WI 万得光伏概念指数``。本地已有 ``index_catalog`` 与 ``channel_links``
（``index_etf``），可以在调用上游前确定性改写为显式代码（如 ``931151.CSI``），
不需要模型背代码，也不靠 prompt 自觉。

## 口径与边界（宁可保守不改，不猜错）

- **唯一命中才改写**：问句/参数里命中的指数（名称、裸代码、ETF 代码或 ETF 全称）
  必须映射到唯一一个指数代码；多候选（如「电力设备」有中证与国证两条）或未命中
  一律保持原样，并把 ``status`` / ``candidates`` 写进 note 供 trace 复盘。
- **只映射已证实后缀**：中证 ``.CSI`` 已实测可用（931151.CSI）；交易所 ``.SH`` /
  ``.SZ`` 是既定形态；国证 ``.CNI`` 尚未实测，命中时只记 ``unconfirmed_suffix``
  不改写（同 ``mcp/providers/wind.py`` 不做代码猜测的原则）。
- **返回校验只认名称/代码出现**：上游返回代码空间可能不一致（实测沪深300 可回
  ``399300.SZ`` 或 ``000300.SH``），故只检查返回文本是否含期望名称/代码，不拿
  返回代码反查；不匹配即抛错交回上层重试，不当作正常数据继续。
- 不做开放式语义匹配（个股所属行业→主题指数是数据缺口，见 issue #3803）。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from loguru import logger

from app.services.ai_recognizer.tool_session import tool_session

#: 只吃自然语言问句的指数工具（上游 inputSchema 只有 question 一个入参）
_QUESTION_TOOLS = frozenset({'get_index_fundamentals', 'get_index_basicinfo', 'get_index_technicals'})
#: 吃指数代码/名称的指数工具 → 字段名
_CODE_TOOLS = {'get_index_kline': 'windcode'}

#: 已带 Wind 后缀的显式代码（出现即视为已是规范入参，不再改写）
_WIND_CODE_RE = re.compile(r'(?<![0-9A-Za-z])([0-9A-Za-z]{5,9})\.(SH|SZ|CSI|CNI|BJ)(?![0-9A-Za-z])', re.IGNORECASE)
#: 裸代码 token（ETF 6 位数字 / 指数 5~9 位字母数字）
_TOKEN_RE = re.compile(r'(?<![0-9A-Za-z])([0-9A-Za-z]{5,9})(?![0-9A-Za-z])')

#: 名称子串匹配的最小长度：短名（如「电子」）容易在问句里误命中，只用 >=3 字
_MIN_NAME_LEN = 3
#: 已证实可拼 Wind 代码的命名空间（CNI 未证实，WIND/空不走）
_CONFIRMED_SUFFIX = frozenset({'SH', 'SZ', 'CSI'})
_CODE_PREFIXES = ('CSI', 'SH', 'SZ', 'CNI')
_MAX_CANDIDATES = 5
_CLIP = 80


@dataclass(frozen=True)
class _IndexRef:
    """解析出的指数实体（catalog 行 + 可拼出的 Wind 代码）。"""

    index_code: str
    name: str
    exchange: Optional[str]

    @property
    def wind_code(self) -> Optional[str]:
        suffix = (self.exchange or '').strip().upper()
        if suffix in _CONFIRMED_SUFFIX:
            return f'{self.index_code}.{suffix}'
        return None


def _clip(text: str) -> str:
    return text if len(text) <= _CLIP else text[:_CLIP] + '…'


def _note(tool_name: str, status: str, **extra: Any) -> dict:
    """统一 note 形状；None/空值不进 trace。"""
    note: Dict[str, Any] = {'tool': tool_name, 'status': status}
    note.update({k: v for k, v in extra.items() if v not in (None, '', [], {})})
    return note


def _ref_of(row: Any) -> _IndexRef:
    return _IndexRef(index_code=str(row.index_code), name=str(row.name or ''), exchange=getattr(row, 'exchange', None))


def _candidate_list(resolved: Dict[str, _IndexRef]) -> List[str]:
    return [f'{ref.index_code} {ref.name}' for ref in list(resolved.values())[:_MAX_CANDIDATES]]


def _compact(text: str) -> str:
    # 去空白后去 LIKE 通配符，避免用户问句里的 % / _ 让名录匹配过宽
    return re.sub(r'[\s%_]+', '', text)


def _matches_name(db: Any, text: str) -> List[_IndexRef]:
    """问句中出现的指数名录名称（SQL 侧过滤，避免拉全表）。"""
    from sqlalchemy import func, literal

    from app.domains.indices.models import IndexCatalog

    compact = _compact(text)
    if not compact:
        return []
    name_col = func.replace(IndexCatalog.name, ' ', '')
    rows = (
        db.query(IndexCatalog)
        .filter(func.length(IndexCatalog.name) >= _MIN_NAME_LEN)
        .filter(literal(compact).contains(name_col))
        .all()
    )
    return [_ref_of(r) for r in rows]


def _matches_etf_names(db: Any, text: str) -> List[Tuple[str, str]]:
    """问句中出现的 ETF 全称（channel_links.to_name）→ (名称, 跟踪指数裸码)。"""
    from sqlalchemy import func, literal

    from app.domains.funds.models import ChannelLink

    compact = _compact(text)
    if not compact:
        return []
    name_col = func.replace(ChannelLink.to_name, ' ', '')
    rows = (
        db.query(ChannelLink)
        .filter(ChannelLink.link_type == 'index_etf')
        .filter(func.length(ChannelLink.to_name) >= _MIN_NAME_LEN)
        .filter(literal(compact).contains(name_col))
        .all()
    )
    return [(str(r.to_name), str(r.from_symbol)) for r in rows if r.to_name and r.from_symbol]


def _catalog_by_code(db: Any, index_code: str) -> Optional[_IndexRef]:
    from app.domains.indices.models import IndexCatalog

    row = db.query(IndexCatalog).filter(IndexCatalog.index_code == index_code).first()
    return _ref_of(row) if row is not None else None


def _code_matches(db: Any, tokens: List[str]) -> Tuple[List[_IndexRef], List[Tuple[str, str]]]:
    """裸代码 token → 指数/ETF 关联（返回解析出的指数 + (mention, index_code)）。"""
    from app.domains.funds.models import ChannelLink
    from app.domains.indices.models import IndexCatalog

    refs: List[_IndexRef] = []
    mentions: List[Tuple[str, str]] = []
    # token → 查询用裸码（原样 + 去掉 CSI/SH/SZ/CNI 前缀）
    by_bare: Dict[str, List[str]] = {}
    for tok in tokens:
        upper = tok.upper()
        by_bare.setdefault(upper, []).append(tok)
        for prefix in _CODE_PREFIXES:
            if upper.startswith(prefix) and len(upper) > len(prefix):
                by_bare.setdefault(upper[len(prefix) :], []).append(tok)
    if not by_bare:
        return refs, mentions
    catalog = db.query(IndexCatalog).filter(IndexCatalog.index_code.in_(sorted(by_bare))).all()
    ref_by_code = {str(r.index_code): _ref_of(r) for r in catalog}
    for bare, toks in by_bare.items():
        ref = ref_by_code.get(bare)
        if ref is not None:
            refs.append(ref)
            mentions.extend((tok, ref.index_code) for tok in toks)
    etf_links = (
        db.query(ChannelLink)
        .filter(ChannelLink.link_type == 'index_etf')
        .filter(ChannelLink.to_symbol.in_(sorted(by_bare)))
        .all()
    )
    for link in etf_links:
        ref = ref_by_code.get(str(link.from_symbol)) or _catalog_by_code(db, str(link.from_symbol))
        if ref is None:
            continue  # 跟踪指数不在名录（#1419 缺口）：不猜
        refs.append(ref)
        mentions.extend((tok, ref.index_code) for tok in by_bare.get(str(link.to_symbol), []))
    return refs, mentions


def _collect_matches(db: Any, text: str) -> Tuple[Dict[str, _IndexRef], List[Tuple[str, str]]]:
    """收集文本里可解析的指数实体：{index_code: ref} 与 mentions[(提及原文, code)]。"""
    resolved: Dict[str, _IndexRef] = {}
    mentions: List[Tuple[str, str]] = []
    refs, code_mentions = _code_matches(db, _TOKEN_RE.findall(text))
    for ref in refs:
        resolved.setdefault(ref.index_code, ref)
    mentions.extend(code_mentions)

    for ref in _matches_name(db, text):
        resolved.setdefault(ref.index_code, ref)
        mentions.append((ref.name, ref.index_code))

    for etf_name, index_code in _matches_etf_names(db, text):
        ref = resolved.get(index_code) or _catalog_by_code(db, index_code)
        if ref is None:
            continue
        resolved.setdefault(ref.index_code, ref)
        mentions.append((etf_name, ref.index_code))
    return resolved, mentions


def _pick_mention(mentions: List[Tuple[str, str]], index_code: str) -> Optional[str]:
    """同一指数被多处提及时挑最长的一段做替换（如 ETF 全称优先于内嵌的指数简称）。"""
    candidates = sorted({m for m, code in mentions if code == index_code and m}, key=len, reverse=True)
    return candidates[0] if candidates else None


def _rewrite_question(text: str, mention: Optional[str], ref: _IndexRef) -> str:
    """把首次提及替换为「名称（Wind 代码）」；找不到提及则原样返回。"""
    if not mention or not ref.wind_code:
        return text
    alnum_head = mention[0].isascii() and mention[0].isalnum()
    alnum_tail = mention[-1].isascii() and mention[-1].isalnum()
    body = r'\s*'.join(re.escape(ch) for ch in mention)
    pattern = re.compile(
        (r'(?<![0-9A-Za-z])' if alnum_head else '') + body + r'(?:指数)?' + (r'(?![0-9A-Za-z])' if alnum_tail else ''),
        re.IGNORECASE,
    )
    replacement = f'{ref.name}（{ref.wind_code}）'
    new_text, count = pattern.subn(replacement, text, count=1)
    return new_text if count else text


def _rewrite_from_matches(
    tool_name: str, raw: str, resolved: Dict[str, _IndexRef], mentions: List[Tuple[str, str]], field: str
) -> Tuple[str, dict]:
    """唯一命中 + 后缀已证实才改写；其余状态保持入参原样并在 note 留痕。"""
    if not resolved:
        return raw, _note(tool_name, 'no_match')
    if len(resolved) > 1:
        return raw, _note(tool_name, 'ambiguous', candidates=_candidate_list(resolved))
    ref = next(iter(resolved.values()))
    if ref.wind_code is None:
        return raw, _note(tool_name, 'unconfirmed_suffix', code=ref.index_code, name=ref.name)
    if field == 'windcode':
        new_value = ref.wind_code
    else:
        new_value = _rewrite_question(raw, _pick_mention(mentions, ref.index_code), ref)
    if new_value == raw:
        return raw, _note(tool_name, 'no_match')
    return new_value, _note(
        tool_name,
        'rewritten',
        code=ref.wind_code,
        name=ref.name,
        before=_clip(raw),
        after=_clip(new_value),
    )


def normalize(tool_name: str, params: Any) -> Tuple[Any, Optional[dict]]:
    """规范化指数类工具的模糊入参；返回 ``(params, note)``。

    note 恒非空（目标工具且入参非空时），状态：
    ``rewritten`` / ``already_code`` / ``ambiguous`` / ``no_match`` / ``unconfirmed_suffix``。
    任何内部失败都旁路退回原参数，不打断工具链路。
    """
    if not isinstance(params, dict):
        return params, None
    field = 'question' if tool_name in _QUESTION_TOOLS else _CODE_TOOLS.get(tool_name)
    if not field:
        return params, None
    raw = params.get(field)
    if not isinstance(raw, str) or not raw.strip():
        return params, None
    try:
        if field == 'question' and _WIND_CODE_RE.search(raw):
            code = _WIND_CODE_RE.search(raw).group(0)  # type: ignore[union-attr]
            return params, _note(tool_name, 'already_code', code=code)
        with tool_session() as db:
            entity_text = raw.strip() if field == 'windcode' else raw
            if field == 'windcode' and _WIND_CODE_RE.fullmatch(entity_text):
                return params, _note(tool_name, 'already_code', code=entity_text)
            resolved, mentions = _collect_matches(db, entity_text)
            new_value, note = _rewrite_from_matches(tool_name, raw, resolved, mentions, field)
    except Exception:  # noqa: BLE001  旁路：规范化失败退回原参数，不影响工具主链路
        logger.exception('[agent.argnorm] normalize failed tool={}', tool_name)
        return params, None
    if new_value == raw:
        return params, note
    out = dict(params)
    out[field] = new_value
    return out, note


def check_result(tool_name: str, note: Optional[dict], data: Any) -> Optional[str]:
    """返回一致性校验：改写过的问句工具，返回文本须出现期望指数名称或代码。

    Returns:
        不一致时的错误文案（交上层按工具失败重试）；一致/未改写时返回 ``None``。
    """
    if tool_name not in _QUESTION_TOOLS or not note or note.get('status') != 'rewritten':
        return None
    code = str(note.get('code') or '')
    name = str(note.get('name') or '')
    if not code:
        return None
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, default=str)
    haystack = text.lower()
    bare = code.split('.')[0].lower()
    if (name and name.lower() in haystack) or code.lower() in haystack or (bare and bare in haystack):
        return None
    return (
        f'指数返回校验未通过：请求「{name}（{code}）」，但返回内容中未出现该指数，'
        '疑似上游把指数名误解析成其他指数；请核对代码后重试，或向用户说明无法确认。'
    )


__all__ = ['check_result', 'normalize']
