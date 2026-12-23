# -*- coding: utf-8 -*-
"""规模暴增（RF2）：近 4 个报告期**总份额**增幅 + 绝对规模地板，**纯函数**。

回答的客观问题：**「这只基金近一年是不是被大量申购、规模骤增」**。
源能力来自 fund-xray 的 RF2（`data_holders.py::scale_surge_pct_4q`，最近一期 vs 4 期前
的份额增幅），本模块把判据固定成本仓口径，并补两条源实现没有的约束：

1. **份额口径，不用净资产**：净值涨了也会让净资产翻倍，但那不是「涌入的钱」。
   实测 380 只样本里「净资产翻倍而份额未涨 50%」仅 1 例，两个口径几乎同值，
   但含义不同——规模暴增说的是申赎带来的规模变化，只能看份额。
2. **绝对规模地板 2 亿元**（= ``fund_checkup.SCALE_WARN``，同一个数，不另造）：
   份额 0.01→0.02 亿份也是 +100%，但那是小基数放大，不是「暴增」；
   同样口径下「规模偏小」（RF3b）已经覆盖了这类迷你基金，两条不要互相冒充。
3. **样本不足不说「没暴增」**：不足 5 期（最新 + 4 期前）给 ``available=False`` +
   ``reason``，由调用方写进 ``unavailable_checks``，不静默当作未触发。

阈值（2026-12-23 随首次标定写死，改动须在决策里留痕）：
- 份额增幅 **≥ +100%**（源 RF2 原阈值，未改）
- 期末净资产 **≥ 2 亿元**
380 只随机样本命中率 **9.7%**（37/380）——同批样本里 RF3（<0.5 亿）30%、
RF3b（<2 亿）54.5%，故这个阈值不会几乎天天亮、也不会永不触发。
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Sequence

#: 回看期数：最近一期 vs 4 个报告期之前（与 fund-xray ``scale_surge_pct_4q`` 同）。
SCALE_SURGE_LOOKBACK_QUARTERS = 4
#: 份额增幅阈值（%）：近 4 期份额翻倍。
SCALE_SURGE_PCT = 100.0
#: 绝对规模地板（亿元）：与 ``fund_checkup.SCALE_WARN`` 同值。
SCALE_SURGE_MIN_NET_ASSETS_YI = 2.0


def build_scale_surge(points: Sequence[Any]) -> Dict[str, Any]:
    """按报告期**降序**的规模史 → 规模暴增事实块（零 DB、零 IO）。

    ``points`` 是 ``manager_scale.ScalePoint`` 序列（只读 ``report_date`` /
    ``total_shares`` / ``net_assets`` 三个属性，不依赖那个具体类）。
    """
    need = SCALE_SURGE_LOOKBACK_QUARTERS + 1
    if len(points) < need:
        return {
            'available': False,
            'reason': f'规模数据不足 {need} 期（现有 {len(points)} 期），无法判断规模暴增',
            'share_growth_pct': None,
            'net_asset_growth_pct': None,
            'triggered': False,
        }
    latest, base = points[0], points[SCALE_SURGE_LOOKBACK_QUARTERS]
    latest_shares, base_shares = latest.total_shares, base.total_shares
    if not latest_shares or not base_shares or base_shares <= 0:
        return {
            'available': False,
            'reason': '窗口起止期的期末总份额缺失或非正，无法计算规模暴增',
            'share_growth_pct': None,
            'net_asset_growth_pct': None,
            'triggered': False,
        }
    growth = (latest_shares / base_shares - 1.0) * 100.0
    net_growth: Optional[float] = None
    if latest.net_assets and base.net_assets and base.net_assets > 0:
        net_growth = (latest.net_assets / base.net_assets - 1.0) * 100.0
    latest_assets = latest.net_assets
    triggered = bool(
        growth >= SCALE_SURGE_PCT
        and isinstance(latest_assets, (int, float))
        and latest_assets >= SCALE_SURGE_MIN_NET_ASSETS_YI
    )
    return {
        'available': True,
        'reason': None,
        'share_growth_pct': round(growth, 1),
        'net_asset_growth_pct': None if net_growth is None else round(net_growth, 1),
        'latest_shares_yi': round(float(latest_shares), 2),
        'base_shares_yi': round(float(base_shares), 2),
        'latest_net_assets_yi': None if latest_assets is None else round(float(latest_assets), 2),
        'base_report_date': base.report_date.isoformat()
        if hasattr(base.report_date, 'isoformat')
        else str(base.report_date),
        'latest_report_date': latest.report_date.isoformat()
        if hasattr(latest.report_date, 'isoformat')
        else str(latest.report_date),
        'lookback_quarters': SCALE_SURGE_LOOKBACK_QUARTERS,
        'threshold_pct': SCALE_SURGE_PCT,
        'min_net_assets_yi': SCALE_SURGE_MIN_NET_ASSETS_YI,
        'triggered': triggered,
    }


def scale_surge_flag(surge: Any) -> Optional[Dict[str, Any]]:
    """事实块 → 红旗条目（未触发或不可算返回 None，不产出一条「没暴增」的旗）。"""
    if not isinstance(surge, dict) or not surge.get('triggered'):
        return None
    growth = surge.get('share_growth_pct')
    return {
        'id': 'RF2',
        'level': 'mid',
        'title': '规模暴增',
        'detail': (
            f'近 {surge.get("lookback_quarters")} 个报告期份额 '
            f'{surge.get("base_shares_yi"):.2f}→{surge.get("latest_shares_yi"):.2f} 亿份'
            f'（{growth:+.1f}%，达到 +{surge.get("threshold_pct"):.0f}% 观察线），'
            '规模骤增会稀释超额收益'
        ),
        'checkup_label': None,
        'evidence': {
            'share_growth_pct': growth,
            'base_shares_yi': surge.get('base_shares_yi'),
            'latest_shares_yi': surge.get('latest_shares_yi'),
            'latest_net_assets_yi': surge.get('latest_net_assets_yi'),
            'base_report_date': surge.get('base_report_date'),
            'latest_report_date': surge.get('latest_report_date'),
        },
    }


__all__ = [
    'SCALE_SURGE_LOOKBACK_QUARTERS',
    'SCALE_SURGE_MIN_NET_ASSETS_YI',
    'SCALE_SURGE_PCT',
    'build_scale_surge',
    'scale_surge_flag',
]
