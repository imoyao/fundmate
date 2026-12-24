# -*- coding: utf-8 -*-
"""探市概览锚点卡的**摘要纯函数**（无 IO、无 DB，可单测）。

与 derive 的分工：derive 回答「该给订阅家庭发什么通知」（判据层，按配置过滤），
本模块回答「概览一屏该怎么一句话展示」（展示层，永远取全核心类里 |z| 最大的那个，
不受任何用户配置影响——概览卡是公共市场信息，不是订阅视图）。

阈值与档位枚举复用 derive 的常量（Z_ANOMALY / Z_EXTREME），避免两处漂移；
本层**不做**综合指数越界判定：卡片契约只有「类别 + 方向 + z + 档位徽章」，
综合指数在 ETF 档有完整呈现，概览不重复第二套口径。
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from app.services.nt_signal import derive


def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def summarize(dashboard: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """从 dashboard 缓存提取概览摘要。

    取数口径：
    - 信号日 = `dates` 末位（T+1 最新交易日，与 derive._latest_idx 无水印时的口径一致）；
    - top_mover = 该日 6 类核心宽基（is_watch=True 的观察层类别不计）中 |z| 最大者，
      **不限阈值**——|z|<3 时也照常展示数值，由前端结论行区分「无显著异动」；
    - max_level = top_mover 的档位（P1 / P2 / None）。top_mover 已是 |z| 最大的
      类别，其档位天然就是全场的最高档，无需再扫一遍。

    Returns:
        ``{'signal_date', 'top_mover': {...}|None, 'max_level'}``；
        dashboard 结构不完整（无 dates）返回 None，端点转 data=null 空态。
    """
    dates = dashboard.get('dates') or []
    if not dates:
        return None
    idx = len(dates) - 1
    day = str(dates[idx])
    series = dashboard.get('series') or {}

    top: Optional[Dict[str, Any]] = None
    top_abs = -1.0
    for cat in dashboard.get('categories') or []:
        cid = str(cat.get('id') or '')
        if not cid or cat.get('is_watch'):
            continue  # 概览口径 = 核心类（与订阅「全部核心类」口径一致）
        zs = (series.get(cid) or {}).get('z') or []
        if idx >= len(zs):
            continue
        z = _num(zs[idx])
        if z is None:
            continue
        if abs(z) > top_abs:
            top_abs = abs(z)
            top = {
                'category': cid,
                'name': str(cat.get('name') or cid),
                'direction': 'buy' if z > 0 else 'sell',
                'z': round(z, 1),
            }

    max_level: Optional[str] = None
    if top is not None:
        if top_abs >= derive.Z_EXTREME:
            max_level = 'P1'
        elif top_abs >= derive.Z_ANOMALY:
            max_level = 'P2'

    return {
        'signal_date': day[:10],
        'top_mover': top,
        'max_level': max_level,
    }
