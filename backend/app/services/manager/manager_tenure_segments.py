# -*- coding: utf-8 -*-
# app/services/manager/manager_tenure_segments.py
"""经理任期分段叠加的**纯函数**（#3719 · 净值图任期色带）。

只做数据变换，零 IO / 零 DB / 零网络：把上游任期段（本地 ``manager_tenures``
行或 fundfof ``manager-history`` 行）归一、排序、裁剪到净值图时间轴，并按
「每个交易日谁在任」合并成连续色带（band）——共管/独管/在任/重叠/空数据
全部在这里定性，前端只负责把 band 画成 ECharts ``markArea``。

## 为什么要独立成纯函数模块

- **共管判定最容易写错**：竞品口径是「对每个交易日判断哪些经理在任，同日多人
  = 共管，按连续段染色」。若按「段」而非「日」判，两段部分重叠会漏判共管。
  这里按日扫描再合并连续同集合，天然覆盖重叠 → 共管。
- **同名去重**：fundfof 实测 ``001763.OF`` 里「刘晓龙」有两行完全同日期、不同
  ``manager_code``（数据重复）。按姓名去重，避免把一个人误判成「共管自己」。
  ``manager_code`` 仍保留在出参供溯源，只是不参与「是否两个人」的判定。
- **在任段**：``end_date`` 为 ``None`` 表示在任，延伸到视图末端；不可写成未来
  日期充数（与 ``ManagerTenure.end_date`` 注释同口径）。
- **诚实降级**：无段 / 无日期 → 空色带，调用方不叠加、不报错（设计 §6）。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional

# end_date 的各种「没卸任」写法：None / 空 / 至今 / 占位符统一视为在任
_EMPTY_END = {'', '至今', '-', '--', 'null', 'none', 'now', 'present'}
_TRUE_TEXT = {'1', 'true', 'yes', 'y', 'on', '是'}


def as_date(value: Any) -> Optional[date]:
    """``date/datetime/'YYYY-MM-DD'`` → ``date``；无法解析返回 ``None``。

    同时吃 ``YYYY/MM/DD``（fundfof 偶发写法）。只取前 10 位，容忍末尾时间部分。
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    for fmt in ('%Y-%m-%d', '%Y/%m/%d'):
        try:
            return datetime.strptime(text[:10], fmt).date()
        except ValueError:
            continue
    return None


def as_bool(value: Any) -> bool:
    """``is_current`` 的多种形态（bool / 0-1 / 字符串）归一为 bool。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return str(value or '').strip().lower() in _TRUE_TEXT


def normalize_segments(rows: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """上游原始行 → 统一段（``begin_date``/``end_date`` 为 ``date`` 对象）。

    兼容两套字段名：fundfof 用 ``begin_date``/``is_current``，本地 ``manager_tenures``
    查询投影用 ``start_date``/``current``。丢弃「没有经理名」或「起始日无效」的行；
    ``end_date < begin_date`` 的脏数据同样丢弃（宁可少画一段，不画负区间）。
    """
    out: List[Dict[str, Any]] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get('manager_name') or '').strip()
        begin = as_date(row.get('begin_date') if row.get('begin_date') is not None else row.get('start_date'))
        if not name or begin is None:
            continue
        raw_end = row.get('end_date')
        if raw_end is None or str(raw_end).strip().lower() in _EMPTY_END:
            end = None
        else:
            end = as_date(raw_end)
            if end is not None and end < begin:
                continue
        is_current = (
            as_bool(row.get('is_current') if row.get('is_current') is not None else row.get('current')) or end is None
        )  # 没有卸任日必然在任，不看上游标记（源标记可能滞后）
        days = row.get('days_in_office')
        try:
            days_i = int(days) if days not in (None, '') else None
        except (TypeError, ValueError):
            days_i = None
        out.append(
            {
                'manager_name': name,
                'manager_code': str(row.get('manager_code') or '').strip() or None,
                'begin_date': begin,
                'end_date': end,
                'is_current': is_current,
                'days_in_office': days_i,
            }
        )
    return out


def sort_segments(segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """按起始日升序、同日按 code/姓名定序（结果确定，重复数据下也可复现）。"""
    return sorted(
        segments,
        key=lambda s: (s['begin_date'], s.get('manager_code') or s['manager_name'], s['manager_name']),
    )


def clip_segments(segments: List[Dict[str, Any]], view_start: date, view_end: date) -> List[Dict[str, Any]]:
    """裁剪到净值图时间轴 ``[view_start, view_end]``（闭区间）。

    在任段（``end_date is None``）视为延伸到 ``view_end`` 参与相交判定，但裁剪后
    ``end_date`` 仍保持 ``None`` —— 不能把「在任」写成「截至视图末日卸任」。
    完全在轴外的段丢弃；部分重叠的段把起始日夹到 ``view_start``。
    """
    clipped: List[Dict[str, Any]] = []
    for seg in segments:
        effective_end = seg['end_date'] or view_end
        if seg['begin_date'] > view_end or effective_end < view_start:
            continue
        item = dict(seg)
        item['begin_date'] = max(seg['begin_date'], view_start)
        if seg['end_date'] is not None:
            item['end_date'] = min(seg['end_date'], view_end)
        clipped.append(item)
    return clipped


def _active_managers(segments: List[Dict[str, Any]], day: date) -> List[Dict[str, Any]]:
    """某天在任的经理（按姓名去重，共管 = 返回 >1 人）。

    展示顺序按**上任先后**（起始日升序）而非姓名 Unicode——先上任者排前面，
    色带上的名字顺序才符合「谁先管」的直觉；同名不同 code 的重复行合并、
    code 取先出现者，在任标记取并集。
    """
    active = [
        seg for seg in segments if seg['begin_date'] <= day and (seg['end_date'] is None or seg['end_date'] >= day)
    ]
    active.sort(key=lambda s: (s['begin_date'], s['manager_name']))
    unique: Dict[str, Dict[str, Any]] = {}
    for seg in active:
        name = seg['manager_name']
        current = bool(seg.get('is_current'))
        if name in unique:
            unique[name]['is_current'] = unique[name]['is_current'] or current
        else:
            unique[name] = {'name': name, 'code': seg.get('manager_code'), 'is_current': current}
    return list(unique.values())


def build_overlay_bands(
    segments: List[Dict[str, Any]],
    view_start: Optional[date] = None,
    view_end: Optional[date] = None,
) -> List[Dict[str, Any]]:
    """按「每天谁在任」合并连续色带（#3719 核心判定）。

    对 ``[view_start, view_end]`` 每个自然日求在任经理集合；相邻日期集合相同则
    合并成一个 band。因此「两段部分重叠」会自然产生共管带，「某段结束」会断开
    新带，在任段延伸到 ``view_end``，无任何段时返回空列表（诚实降级）。

    band 出参：``start``/``end`` 为 ISO 日期（自然日，非交易日；前端映射到轴），
    ``managers`` 为去重后的经理列表，``is_co_managed`` = 多于一人，``is_current``
    取带末日的在任状态（末日仍在任才算在任带）。
    """
    if not segments:
        return []
    if view_end is None:
        view_end = date.today()
    if view_start is None:
        view_start = min(s['begin_date'] for s in segments)
    if view_start > view_end:
        return []

    bands: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    current_key: Optional[tuple] = None
    day = view_start
    while day <= view_end:
        managers = _active_managers(segments, day)
        key = tuple(m['name'] for m in managers)
        if not key:
            if current is not None:
                bands.append(current)
                current, current_key = None, None
        elif current is not None and key == current_key:
            current['end'] = day.isoformat()
            current['managers'] = managers
            current['is_current'] = any(m['is_current'] for m in managers)
        else:
            if current is not None:
                bands.append(current)
            current = {
                'start': day.isoformat(),
                'end': day.isoformat(),
                'managers': managers,
                'is_co_managed': len(managers) > 1,
                'is_current': any(m['is_current'] for m in managers),
            }
            current_key = key
        day = date.fromordinal(day.toordinal() + 1)
    if current is not None:
        bands.append(current)
    return bands


def to_dto(segment: Dict[str, Any]) -> Dict[str, Any]:
    """段的传输形态：``date`` → ISO 字符串（供端点出参）。"""
    return {
        'manager_name': segment['manager_name'],
        'manager_code': segment.get('manager_code'),
        'begin_date': segment['begin_date'].isoformat(),
        'end_date': segment['end_date'].isoformat() if segment.get('end_date') else None,
        'is_current': bool(segment.get('is_current')),
        'days_in_office': segment.get('days_in_office'),
    }
