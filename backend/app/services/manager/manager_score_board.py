# -*- coding: utf-8 -*-
"""探市「经理评分前 20% 榜」：华泰经理评分（htbr）当前快照的只读装配。

## 数据准入四问（AGENTS.md 强制）

1. **谁在用**：探市「优选基金池」档的「经理评分」榜（免登录页面）；
2. **什么场景**：用户在探市页按综合评分与 6 个能力维度，筛出同类前 20% 的经理，
   并一眼看出谁「只有一腿长」（单维度高、其余差）；
3. **缺了会怎样**：空态「暂无同类百分位数据」，不影响记账 / 温度 / 其它榜单；
4. **成本**：请求路径只读 ``manager_score`` + ``managers`` + ``fund_companies``，
   零外部请求、零写入、零新表。

## 口径（不要换）

- 数据源：``manager_score`` 表 ``provider='htbr'`` 的**当前快照**（每人一条，``as_of``
  上游截止日）；``payload_json.dimensions`` 是上游返回的 7 条并列记录
  （``overall`` 综合评价 + 6 个能力维度），见 ``manager_score_sources.HTBR_ASPECTS``。
- ``percent`` 是同类百分位 0~100（越高越靠前），``percent >= TOP_PERCENT``（80）⇔ 同类前 20%。
- 各维度同类池大小不同（``peer_count``），跨维度的绝对差不可比；``overall`` 是上游独立记录，
  **不是**我们加权算出来的总分——禁止在后端或前端「自算总分」。
- **缺失维度不参与该维度榜**（实测 ``stock_selection`` / ``timing`` 只有部分经理有），
  该经理仍出现在其余维度榜，行内 ``scores`` 对应键为 ``None``。
- 榜内排序：当前维度 ``percent`` 降序 → tie-break ``overall`` 降序 → ``mgr_code`` 升序。
- 经理姓名 / 公司查不到时为 ``None``（不丢行、不造名）。
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func

from app.core.time_utils import today_shanghai
from app.domains.funds.models import FundCompany, Manager, ManagerScore
from app.services.manager.manager_score_sources import HTBR_ASPECTS

#: 唯一数据源：华泰经理评分（7 条并列百分位记录）
PROVIDER = 'htbr'
#: 纳入门槛：percent >= 80 ⇔ 同类前 20%
TOP_PERCENT = 80.0
#: 月度滚动刷新（30 天窗口 + 余量）；超过即标 stale，但旧数据仍展示
STALE_DAYS = 45
DEFAULT_LIMIT = 200
MAX_LIMIT = 500

#: 无任何评分行时的空态文案
EMPTY_MESSAGE = '暂无同类百分位数据'
#: 综合维度的展示名：上游没有 0~100 评分字段，percent 是同类百分位排名，
#: 统一叫「综合百分位」（不写「综合评分」，避免与经理详情页已定的口径冲突）
OVERALL_TITLE = '综合百分位'
#: 7 张榜共用的口径说明
BOARD_DESCRIPTION = '同类百分位前 20%（≥ 80）'
#: 固定 7 个 score 键，顺序同 HTBR_ASPECTS
DIMENSION_KEYS: Tuple[str, ...] = tuple(key for _aspect, key, _label in HTBR_ASPECTS)


def _text(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _payload_dict(raw: Any) -> Dict[str, Any]:
    """``payload_json`` 可能是 dict 也可能是 JSON 字符串，两种都吃下（坏数据降级为空）。"""
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw:
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _percent(value: Any) -> Optional[float]:
    """百分位只认 int/float（拒 bool / NaN / 字符串），避免把脏数据当 0。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if number != number:
        return None
    return number


def _rank(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(round(value))


def _dimensions(payload: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """``payload_json.dimensions`` → ``{稳定 key: {percent, rank, peer_count}}``。"""
    items = payload.get('dimensions')
    if not isinstance(items, list):
        return {}
    dims: Dict[str, Dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        key = _text(item.get('key'))
        if key not in DIMENSION_KEYS:
            continue
        percent = _percent(item.get('percent'))
        if percent is None:
            continue
        dims[key] = {
            'percent': percent,
            'rank': _rank(item.get('rank')),
            'peer_count': _rank(item.get('peer_count')),
        }
    return dims


def _iso_date(value: Any) -> Optional[str]:
    """``as_of``（String(10) / date / datetime）→ ``YYYY-MM-DD``。"""
    if value is None:
        return None
    if isinstance(value, date):
        return value.isoformat()[:10]
    text = _text(value)
    return text[:10] if text else None


def _load_entries(db: Any) -> List[Dict[str, Any]]:
    """按列取全部 htbr 快照（不整 ORM 实例化几千个对象），顺手解析出 7 维百分位。"""
    rows = (
        db.query(ManagerScore.mgr_code, ManagerScore.payload_json, ManagerScore.as_of)
        .filter(ManagerScore.provider == PROVIDER)
        .all()
    )
    entries: List[Dict[str, Any]] = []
    for mgr_code, payload_raw, as_of in rows:
        entries.append(
            {
                'mgr_code': _text(mgr_code) or '',
                'as_of': _iso_date(as_of),
                'dims': _dimensions(_payload_dict(payload_raw)),
            }
        )
    return entries


def _latest_as_of(entries: List[Dict[str, Any]]) -> Optional[str]:
    values = [entry['as_of'] for entry in entries if entry.get('as_of')]
    return max(values) if values else None


def _is_stale(as_of: Optional[str]) -> bool:
    """无 ``as_of`` 或距今超 ``STALE_DAYS`` 天即视为陈旧。"""
    if not as_of:
        return True
    try:
        latest = date.fromisoformat(as_of)
    except ValueError:
        return True
    return (today_shanghai() - latest).days > STALE_DAYS


def _board_candidates(entries: List[Dict[str, Any]], key: str) -> List[Dict[str, Any]]:
    """该维度进榜的人：有该维度记录且 ``percent >= TOP_PERCENT``（缺失该维度即不参与）。"""
    picked: List[Dict[str, Any]] = []
    for entry in entries:
        dim = entry['dims'].get(key)
        if dim is None or dim['percent'] < TOP_PERCENT:
            continue
        picked.append(entry)
    return picked


def _sort_key(entry: Dict[str, Any], key: str) -> Tuple[float, float, str]:
    """当前维度 percent 降序 → overall 降序 → mgr_code 升序（缺 overall 排最后）。"""
    percent = entry['dims'][key]['percent']
    overall = entry['dims'].get('overall')
    overall_percent = overall['percent'] if overall is not None else -1.0
    return (-percent, -overall_percent, entry['mgr_code'])


def _manager_identity(db: Any, codes: List[str]) -> Dict[str, Dict[str, Optional[str]]]:
    """批量取经理姓名 + 所属公司（一次 outerjoin，禁 N+1）；查不到就是缺键、由调用方降级 None。"""
    lowered = sorted({code.lower() for code in codes if code})
    if not lowered:
        return {}
    rows = (
        db.query(Manager.mgr_code, Manager.name, FundCompany.name)
        .outerjoin(FundCompany, Manager.company_id == FundCompany.id)
        .filter(func.lower(Manager.mgr_code).in_(lowered))
        .all()
    )
    identity: Dict[str, Dict[str, Optional[str]]] = {}
    for mgr_code, name, company in rows:
        key = (mgr_code or '').lower()
        if key and key not in identity:
            identity[key] = {'manager_name': _text(name), 'company_name': _text(company)}
    return identity


def _scores(entry: Dict[str, Any]) -> Dict[str, Optional[float]]:
    """固定 7 个键全给；该经理缺该维度时为 None（不写 0）。"""
    return {key: (entry['dims'][key]['percent'] if key in entry['dims'] else None) for key in DIMENSION_KEYS}


def _manager_row(entry: Dict[str, Any], identity: Dict[str, Dict[str, Optional[str]]]) -> Dict[str, Any]:
    """榜单行：经理身份 + 全部 7 维 scores + 综合排名 / 同类人数（来自 overall 维度）。"""
    person = identity.get(entry['mgr_code'].lower(), {})
    overall = entry['dims'].get('overall') or {}
    return {
        'mgr_code': entry['mgr_code'],
        'manager_name': person.get('manager_name'),
        'company_name': person.get('company_name'),
        'as_of': entry['as_of'],
        'scores': _scores(entry),
        'overall_rank': overall.get('rank'),
        'overall_peer_count': overall.get('peer_count'),
    }


def resolve_manager_score_board(db: Any, *, limit: int = DEFAULT_LIMIT) -> Dict[str, Any]:
    """装配 7 张「同类前 20%」榜（``overall`` + 6 个能力维度，顺序同 ``HTBR_ASPECTS``）。

    Args:
        db: market 域会话（只读）。
        limit: 每张榜返回的最大行数，夹在 ``[1, MAX_LIMIT]``；``total`` 恒为未截断真实人数。

    Returns:
        ``{'as_of', 'stale', 'threshold', 'total_scored', 'empty_message', 'boards': [...]}``；
        无任何评分行时 ``as_of=None``、``stale=True``、``boards=[]``、``empty_message='暂无同类百分位数据'``。
    """
    cap = max(1, min(int(limit), MAX_LIMIT))
    entries = _load_entries(db)
    if not entries:
        return {
            'as_of': None,
            'stale': True,
            'threshold': TOP_PERCENT,
            'total_scored': 0,
            'empty_message': EMPTY_MESSAGE,
            'boards': [],
        }

    as_of = _latest_as_of(entries)
    ranked = []
    for _aspect, key, title in HTBR_ASPECTS:
        if key == 'overall':
            title = OVERALL_TITLE
        candidates = _board_candidates(entries, key)
        candidates.sort(key=lambda item: _sort_key(item, key))
        ranked.append((key, title, candidates))

    displayed = [entry['mgr_code'] for _key, _title, candidates in ranked for entry in candidates[:cap]]
    identity = _manager_identity(db, displayed)

    boards = [
        {
            'key': key,
            'title': title,
            'description': BOARD_DESCRIPTION,
            'total': len(candidates),
            'managers': [_manager_row(entry, identity) for entry in candidates[:cap]],
        }
        for key, title, candidates in ranked
    ]
    return {
        'as_of': as_of,
        'stale': _is_stale(as_of),
        'threshold': TOP_PERCENT,
        'total_scored': len(entries),
        'empty_message': '',
        'boards': boards,
    }


__all__ = [
    'BOARD_DESCRIPTION',
    'DEFAULT_LIMIT',
    'DIMENSION_KEYS',
    'EMPTY_MESSAGE',
    'MAX_LIMIT',
    'OVERALL_TITLE',
    'PROVIDER',
    'STALE_DAYS',
    'TOP_PERCENT',
    'resolve_manager_score_board',
]
