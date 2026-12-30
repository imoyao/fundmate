# -*- coding: utf-8 -*-
"""国家队信号**纯函数**层：配置归一化 + 当日新异动派生（无 DB、无 IO，可单测）。

判据与前端 `utils/fundfofSources.ts` 严格对齐，「算一次，别处只读」：
  · |z| 分级：<2 正常、2~3 关注、3~6 异动(P2)、≥6 极端(P1)；
  · 方向：z>0 申购(护盘/buy)、z<0 赎回(减持/sell)；
  · 综合指数越界：≥65 强申购、≤35 强赎回（作为 P1 的补充信号）；
  · 类别共振 / 连续性不在本层判——dashboard 已算好 streak/resonance，本层只按
    「最新交易日 |z| 越档」产出可订阅信号，避免与前端展示口径分叉。

「新发生」的定义：以订阅水印 `last_scan_day` 为界，只处理日期严格晚于水印的
交易日。dashboard 是 T+1 全历史序列，故取 `dates` 末尾一个 > 水印的下标即可；
一个家庭若多日没扫，也只针对最新一日发提醒（宁可漏报，不可滥报）。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional, Sequence, Tuple

# 档位枚举与阈值（与前端 zLevel 对齐）
LEVELS = ('P1', 'P2')
DIRECTIONS = ('buy', 'sell')
Z_EXTREME = 6.0  # |z|≥6 → P1 极端
Z_ANOMALY = 3.0  # 3≤|z|<6 → P2 异动
COMPOSITE_STRONG_BUY = 65.0  # 综合指数 ≥65 强申购
COMPOSITE_STRONG_SELL = 35.0  # 综合指数 ≤35 强赎回


def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def parse_csv(raw: Optional[str], valid: Sequence[str]) -> List[str]:
    """解析 CSV 选项，过滤非法值、去重保序。"""
    if not raw:
        return []
    out: List[str] = []
    for part in str(raw).split(','):
        token = part.strip()
        if token in valid and token not in out:
            out.append(token)
    return out


def normalize_config(
    *,
    is_enabled: bool,
    levels_raw: Optional[str],
    directions_raw: Optional[str],
    category_ids_raw: Optional[str],
) -> Dict[str, Any]:
    """把 DB 行（CSV 列）归一化为运行时配置 dict。缺省回落到字段默认值。"""
    levels = parse_csv(levels_raw, LEVELS) or ['P1', 'P2']
    directions = parse_csv(directions_raw, DIRECTIONS) or ['buy', 'sell']
    categories = [c.strip() for c in (category_ids_raw or '').split(',') if c.strip()]
    return {
        'is_enabled': bool(is_enabled),
        'levels': levels,
        'directions': directions,
        'category_ids': categories,  # 空 = 全部核心类
    }


def _level_of(z: float) -> Optional[str]:
    a = abs(z)
    if a >= Z_EXTREME:
        return 'P1'
    if a >= Z_ANOMALY:
        return 'P2'
    return None


def _latest_idx(dates: Sequence[str], last_scan_day: Optional[date]) -> Optional[int]:
    """取严格晚于水印的最后一个交易日下标；无新数据返回 None。"""
    if not dates:
        return None
    watermark = last_scan_day.isoformat() if last_scan_day else ''
    idx = len(dates) - 1
    # 末尾日期必须 > 水印才可能有新信号；早于/等于水印一律跳过（不重放历史）。
    return idx if str(dates[idx]) > watermark else None


def derive_signals(
    dashboard: Dict[str, Any],
    config: Dict[str, Any],
    last_scan_day: Optional[date],
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """派生「本次扫描新发生」的信号候选。

    Args:
        dashboard: `source.fetch_dashboard()` 的原始 dict。
        config: `normalize_config()` 的运行时配置。
        last_scan_day: 订阅水印（已扫到的交易日）。

    Returns:
        `(candidates, signal_day)`。每个候选是 emit_many 可直接消费的 dict
        （含 level/category/title/dedup_key/source_type/source_key）；
        `signal_day` 为本轮最新交易日字符串（供调用方推进水印），无新数据为 None。
    """
    if not config.get('is_enabled'):
        return [], None
    dates = dashboard.get('dates') or []
    idx = _latest_idx(dates, last_scan_day)
    if idx is None:
        return [], None
    day = str(dates[idx])
    series = dashboard.get('series') or {}
    cats = dashboard.get('categories') or []
    wanted = set(config.get('category_ids') or [])
    levels = set(config.get('levels') or [])
    directions = set(config.get('directions') or [])

    out: List[Dict[str, Any]] = []
    for cat in cats:
        candidate = _category_candidate(cat, series, idx, day, wanted, levels, directions)
        if candidate is not None:
            out.append(candidate)
    composite = _composite_signal(dashboard, idx, day, levels, directions)
    if composite is not None:
        out.append(composite)
    return out, day


def _category_candidate(
    cat: Dict[str, Any],
    series: Dict[str, Any],
    idx: int,
    day: str,
    wanted: set,
    levels: set,
    directions: set,
) -> Optional[Dict[str, Any]]:
    """单个类别的越档判定：命中返回候选，否则 None（把所有过滤分支收在此子函数）。"""
    cid = str(cat.get('id') or '')
    if not cid or (wanted and cid not in wanted):
        return None
    # 观察层类别在「用户指定全部核心类」时跳过，与前端「6 核心类」口径一致。
    if not wanted and cat.get('is_watch'):
        return None
    zs = (series.get(cid) or {}).get('z') or []
    if idx >= len(zs):
        return None
    z = _num(zs[idx])
    if z is None:
        return None
    level = _level_of(z)
    if level not in levels:
        return None
    direction = 'buy' if z > 0 else 'sell'
    if direction not in directions:
        return None
    return _signal_candidate(cid, str(cat.get('name') or cid), level, direction, z, day)


def _composite_signal(
    dashboard: Dict[str, Any], idx: int, day: str, levels: set, directions: set
) -> Optional[Dict[str, Any]]:
    """综合指数越界：一条全局 P1 信号（与类别信号键不同，同日不冲突）。"""
    if 'P1' not in levels:
        return None
    composite = dashboard.get('composite') or []
    if idx >= len(composite):
        return None
    cv = _num(composite[idx])
    if cv is None:
        return None
    if cv >= COMPOSITE_STRONG_BUY and 'buy' in directions:
        return _composite_candidate('buy', cv, day)
    if cv <= COMPOSITE_STRONG_SELL and 'sell' in directions:
        return _composite_candidate('sell', cv, day)
    return None


def _signal_candidate(cid: str, name: str, level: str, direction: str, z: float, day: str) -> Dict[str, Any]:
    """构造单条类别异动通知候选（客观陈述，无投资建议措辞）。"""
    from app.core.notification_categories import NotificationCategory, NotificationSourceType
    from app.services.notification.notification_service import build_dedup_key

    verb = '申购' if direction == 'buy' else '赎回'
    tag = '极端' if level == 'P1' else '异动'
    source_key = f'{cid}:{direction}:{level}'
    return {
        'level': level,
        'title': f'国家队信号｜{name}{verb}{tag}（|z|={abs(z):.1f}）',
        'body': (
            f'{day} 宽基份额监控：{name} 类别当日 z={z:+.1f}，'
            f'触及{"极端(≥6σ)" if level == "P1" else "异动(3σ)"}阈值。'
            '净额为全市场申赎数据，非特定机构行为；仅供研究，不构成投资建议。'
        ),
        'category': NotificationCategory.STRATEGY.value,
        'source_type': NotificationSourceType.NT_SIGNAL.value,
        'source_key': source_key,
        'dedup_key': build_dedup_key(NotificationSourceType.NT_SIGNAL.value, source_key, _parse_day(day)),
    }


def _composite_candidate(direction: str, cv: float, day: str) -> Dict[str, Any]:
    """构造综合指数越界的全局候选。"""
    from app.core.notification_categories import NotificationCategory, NotificationSourceType
    from app.services.notification.notification_service import build_dedup_key

    verb = '强申购' if direction == 'buy' else '强赎回'
    source_key = f'composite:{direction}'
    return {
        'level': 'P1',
        'title': f'国家队信号｜综合指数{verb}（{cv:.0f}）',
        'body': (
            f'{day} 6 类核心宽基综合指数={cv:.0f}（50 中性，≥65 强申购/≤35 强赎回）。'
            '为全市场申赎统计信号，非特定机构行为；仅供研究，不构成投资建议。'
        ),
        'category': NotificationCategory.STRATEGY.value,
        'source_type': NotificationSourceType.NT_SIGNAL.value,
        'source_key': source_key,
        'dedup_key': build_dedup_key(NotificationSourceType.NT_SIGNAL.value, source_key, _parse_day(day)),
    }


def _parse_day(day: str) -> date:
    try:
        return date.fromisoformat(day[:10])
    except ValueError:
        return date.today()
