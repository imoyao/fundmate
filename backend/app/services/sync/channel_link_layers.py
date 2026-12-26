# -*- coding: utf-8 -*-
"""跨渠道关联第 3 层 + A/C 份额关联的建链规则（#2504 · 设计 §3.8）。

与第一/二层（`channel_link_job.py` 的 `index_etf` / `etf_feeder`）同属「名称匹配」路线：
建链结果落同一张 `channel_links`，由 `channel_link` job 统一覆盖式重建（只清 `source='auto'`）。

## 层 3：指数 ↔ 场外指数基金（`index_otc`）

候选 = 名称含「指数 / 联接 / 增强」或基金大类=指数型的**场外**基金
（排除非联接 ETF——场内 ETF 已由层 1 覆盖；「ETF 联接」是场外基金，纳入）。
匹配复用层 1 的 `ChannelNameMatcher.match_index`（归一化 + 最长核心名），
另加**两道宁缺毋滥闸门**（2026-12-26 在实库 4920 只候选上实测得出）：

1. **纯数字核心名拒绝**：`index_catalog` 的 `中金300` 归一后核心名只剩 `300`，
   于是「平安 300ETF 联接」/「国金 300 指数增强」全被错配到中金 300——拒绝 match.core 纯数字；
2. **地域词一致**：基金名含「美国 / 全球 / 标普 / 纳斯达克 / 恒生 / 港股 / 富时 …」等
   地域限定词时，命中的指数名必须也含同词——否则「广发美国房地产」会被错配到
   境内 `房地产`(931775)、「易方达标普医疗保健」错配到 `医疗保健`(H30178)。

实测（backend/invest.db，2026-12-26）：候选 4920，命中 **3140（63.8%）**；
被闸门拒绝 102 条（复核样本均为错配或疑似错配——宁缺毋滥）。

**被动 vs 增强分型**：基金名含「增强」记为 `match_type='otc_enhanced_core'`，
其余 `otc_passive_core`；读侧按此把分组标签区分成「指数增强基金」/「场外指数基金」。

## A/C 份额关联（`share_class`）

同一基金的不同份额（看 A 业绩、买 C 费率）：复用 `manager_correlation.parse_share_class`
的份额后缀口径（单个大写字母 + 可选「类/份额」，前面不是字母数字，避免切掉 ETF/FOF 的尾字母）。

- **按基础名分组**（不按 `company_id`）：实库 `funds.company_id` 稀疏且同一基金的 A/C 可一侧为空
  （实测「易方达天天理财货币」A/D 为 None、B/C 为 24），按公司分组会把同一只基金劈开；
- 组内**至少两个不同份额字母**才算多份额（单个 A 不构成证据）；
- 组内**两两成链**（组规模实测最大 6，全部组两两展开实测 14064 对）：
  只做「主份额→其他」会让 C 份额看不到 E/I 等兄弟，详情页每次只能看到 A。
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from app.domains.funds.models import Fund
from app.services.manager.manager_correlation import parse_share_class
from app.services.sync.name_match import ChannelNameMatcher

#: 场外指数基金候选的名称关键词（或基金大类=指数型）
_OTC_INDEX_KEYWORDS = ('指数', '联接', '增强')

#: 地域限定词：基金名出现而命中指数名不含 → 判为错配（见模块 docstring 第 2 条闸门）
_REGION_TOKENS = (
    '美国',
    '全球',
    '标普',
    '纳斯达克',
    '恒生',
    '港股',
    '香港',
    '富时',
    '日本',
    '德国',
    '法国',
    '印度',
    '越南',
    '东南亚',
    '沙特',
    '亚太',
    '欧洲',
    '中概',
    '海外',
    '中美',
)

#: 份额字母的展示/排序优先级（A 最前，C 次之；未知字母排最后）
_SHARE_CLASS_ORDER = {letter: i for i, letter in enumerate('ACEIDBYHRZX')}


def _is_otc_index_candidate(name: str, variety_id: Optional[int]) -> bool:
    """场外指数基金候选：非联接 ETF 的场内基金；名称含关键词或大类=指数型(3)。"""
    if 'ETF' in name.upper() and '联接' not in name:
        return False
    return any(k in name for k in _OTC_INDEX_KEYWORDS) or variety_id == 3


def _rejected_by_guard(cleaned: str, index_name: str, core: str) -> Optional[str]:
    """两道闸门；命中返回拒绝原因（写日志/统计），通过返回 None。"""
    if core.isdigit():
        return 'numeric_core'
    for token in _REGION_TOKENS:
        if token in cleaned and token not in index_name:
            return f'region:{token}'
    return None


def build_index_otc_links(db, matcher: ChannelNameMatcher, logger=None) -> List[dict]:
    """层 3：指数 → 场外指数基金（被动 / 增强分型记在 match_type）。"""
    rows = db.query(Fund.fund_code, Fund.name, Fund.fund_variety_id).filter(Fund.name.isnot(None)).all()
    out: List[dict] = []
    candidates = 0
    rejected = 0
    for fund_code, name, variety_id in rows:
        if not name or not _is_otc_index_candidate(name, variety_id):
            continue
        candidates += 1
        hit = matcher.match_index(name)
        if hit is None:
            continue
        if _rejected_by_guard(matcher.clean(name), hit.index_name, hit.core):
            rejected += 1
            continue
        out.append(
            {
                'link_type': 'index_otc',
                'from_symbol': hit.index_code,
                'from_name': hit.index_name,
                'to_symbol': fund_code,
                'to_name': name,
                'match_type': 'otc_enhanced_core' if '增强' in name else 'otc_passive_core',
                'source': 'auto',
            }
        )
    if logger is not None:
        ratio = f'{len(out) / candidates:.1%}' if candidates else 'n/a'
        logger.info(f'指数↔场外指数基金：命中 {len(out)} / {candidates} = {ratio}（闸门拒绝 {rejected}）')
    return out


def build_share_class_links(db, logger=None) -> List[dict]:
    """A/C 份额关联：同一基础名的不同份额两两成链。"""
    groups: Dict[str, List[Tuple[str, str, str]]] = {}
    for fund_code, name in db.query(Fund.fund_code, Fund.name).filter(Fund.name.isnot(None)).all():
        base, share = parse_share_class(name)
        if base and share:
            groups.setdefault(base, []).append((fund_code, share, name))

    out: List[dict] = []
    multi_groups = 0
    for members in groups.values():
        if len({share for _code, share, _name in members}) < 2:
            continue
        multi_groups += 1
        ordered = sorted(
            members,
            key=lambda item: (_SHARE_CLASS_ORDER.get(item[1], 99), item[0]),
        )
        for i, (code_a, _share_a, name_a) in enumerate(ordered):
            for code_b, _share_b, name_b in ordered[i + 1 :]:
                out.append(
                    {
                        'link_type': 'share_class',
                        'from_symbol': code_a,
                        'from_name': name_a,
                        'to_symbol': code_b,
                        'to_name': name_b,
                        'match_type': 'share_class_suffix',
                        'source': 'auto',
                    }
                )
    if logger is not None:
        logger.info(f'A/C 份额关联：{multi_groups} 组多份额基金 → {len(out)} 对')
    return out


def build_extra_links(db, matcher: ChannelNameMatcher, logger=None) -> List[dict]:
    """层 3 + 份额关联的合并入口（供 `ChannelLinkSyncJob._fetch_data` 调用）。"""
    out = build_index_otc_links(db, matcher, logger)
    out.extend(build_share_class_links(db, logger))
    return out
