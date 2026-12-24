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

## 两个常量从哪来（**别当魔法数字改**，改之前先读这段）

    SCALE_SURGE_PCT              = 100.0   ← 份额口径，源 fund-xray RF2 原阈值，未改
    SCALE_SURGE_MIN_NET_ASSETS_YI = 2.0    ← = fund_checkup.SCALE_WARN（同一个数）

**+100% 是「源值」不是「我们标定出来的值」**：fund-xray 的 `single_redflag.py` 写的判据是
`surge >= 100`，本模块沿用，唯一的改动是**加了 2 亿元地板**（源实现没有）。
**2 亿元是「引用」不是「新造」**：`fund_checkup.SCALE_WARN = 2.0` 这条线在本仓已经用来
判「规模偏小」（RF3b），地板取同一个数，两条旗才不会互相打架。

### 为什么加了地板：2026-12-23 实测

工具：`scripts/calibrate_scale_surge.py`（可重跑，不写死结论）。
样本：东财全量 30966 只里 seed 抽 600 只 → 有效 197 只 / 3818 条**滚动窗口**观测
（每只基金每个季度都比一次 4 期前，不是只看最新一期）。

| 阈值 | 无地板命中率 | 加「期末净资产 ≥ 2 亿元」地板 |
|---|---|---|
| 份额 4 期 ≥ +50% | 20.7% | 13.0% |
| **份额 4 期 ≥ +100%** | **15.4%** | **9.6%** |
| 份额 4 期 ≥ +150% | 12.8% | 8.1% |
| 份额 4 期 ≥ +200% | 11.1% | 7.0% |

`+100%` 落在份额增幅分布的第 **84.6** 分位；无地板的 15.4% 里大半是「份额 0.01→0.02 亿份」
的小基数基金（与 RF3b 已覆盖的那批重叠），加地板后落到 **9.6%** —— 既不天天亮、
也不永不触发（同批对照：RF3 期末 <0.5 亿 30%、RF3b <2 亿 54.5%）。

### 这个阈值「有效」吗：前瞻区分度（同上脚本）

前瞻 180 天，**相对同类同期中位数**的超额（T+90 天买入，避开季报披露滞后的未来函数）：

| 判据 | n | 超额均值 | 未命中 | 置换检验 p |
|---|---|---|---|---|
| **≥ +100% 且 ≥ 2 亿元** | 216 | **−0.60pp** | +1.23pp | **0.021** |
| ≥ +100%（无地板） | 345 | +0.73pp | +1.12pp | 0.569 |
| ≥ +200% 且 ≥ 2 亿元 | 153 | −1.36pp | +1.23pp | 0.006 |

前瞻 365 天的结论同向（命中 −1.14pp / 未命中 +1.73pp，p≈0.026）。
**读法（照着念，别过度解读）**：

- **有用的不是 +100%，是「+100% 且 ≥ 2 亿元」这个组合**：无地板的 +100% 在统计上
  与「没命中」没有差别（p≈0.57），命中组超额均值甚至**更高**（+0.73pp）——
  那条判据单独用等于噪声。地板加进去之后才出现负超额且显著（p≈0.02 / 0.03）。
- **幅度小、只说明「值得核查」**：命中组超额中位数与未命中几乎一样（都是 0.00pp 附近），
  均值差 **约 −1.8pp / 年**。这不是「看到 RF2 就该卖」的证据——本仓的口径本来就是
  「客观事实 + 阈值信号」（D112），旗子说的是「这只基金规模在骤然变化，值得看一眼」。
- **样本不是全市场**：随机 600 只里只有 197 只有 ≥5 期规模史（东财 F10 只给有季报的），
  且前瞻窗口截在 2026-12，故结论是**这一刻**的；要更新就跑那个脚本。

### 想改阈值怎么办

1. 跑 `python scripts/calibrate_scale_surge.py --fetch`（重新抓样本）看新表；
2. 改下面两个常量 + 本 docstring 的表 + `docs/spec/decisions.md` 的 D204/D205；
   单测 `backend/tests/services/test_analytics_scale_surge.py` 钉着边界（改常量后边界用例
   用常量算，故不会假红，但**表里的数字必须手改**——它们是人读的凭据）。
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Sequence

#: 回看期数：最近一期 vs 4 个报告期之前（与 fund-xray ``scale_surge_pct_4q`` 同）。
SCALE_SURGE_LOOKBACK_QUARTERS = 4
#: 份额增幅阈值（%）：近 4 期份额翻倍。
#: **出自** fund-xray RF2 的 ``surge >= 100``（源值，未改）。单个用无区分度：
#: 2026-12-23 实测 3818 条观测里命中组超额与未命中**无统计差异**（p≈0.57），
#: 必须与下面的地板组合才成立——详见模块 docstring 的表。
SCALE_SURGE_PCT = 100.0
#: 绝对规模地板（亿元）：与 ``fund_checkup.SCALE_WARN`` 同值（**引用**，不是新造）。
#: 源头是「规模偏小」（RF3b）那条线；加在这里是为了挡掉「份额 0.01→0.02 亿份」
#: 的小基数放大（无地板命中率 15.4% → 加地板 9.6%）。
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
