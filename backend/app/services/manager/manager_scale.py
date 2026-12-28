# -*- coding: utf-8 -*-
"""规模与份额的两条判据（P1，2026-12-23）：规模分位 + 净赎回占比。

对应深度分析结论层的两条规则：

- **规模未过载**：规模在「同市值档池」中的分位 < P80。
  刻意不用绝对阈值——微盘 30 亿即到容量上限、大盘价值可容百亿，同一个数字套所有档必然错。
- **无赎回负反馈**：近两季净赎回占期初份额 ≤ 20%。高位涌入 + 持续净赎回是最典型的
  「规模反噬超额」路径（郑希那份报告讲的就是这件事）。

## 池子不够大时必须说「不够」，不能算个位数得出分位

同市值档池要求：既要有规模时序、又要能判定市值档（需持仓披露）。当前库里满足的
基金很少，**池子小于 `MIN_POOL_SIZE` 时分位没有意义**（3 只基金算出的 P80 是噪音）。
此时返回 `available=False` + 池子实际大小，让用户知道是"数据还不够"而不是"你过载了"。
"""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import List, Optional, Sequence

from sqlalchemy.orm import Session

from app.domains.funds.models import FundScaleHistory

#: 规模分位判据的阈值（同市值档池中的分位上限）
SIZE_PERCENTILE_LIMIT = 80.0
#: 净赎回判据：近 N 个报告期（= N 季）净赎回 / 期初份额
REDEEM_LOOKBACK_QUARTERS = 2
REDEEM_RATIO_LIMIT = 20.0
#: 池子少于这么多只时不给分位（个位数样本算出的 P80 是噪音）
MIN_POOL_SIZE = 20
#: 无规模与份额历史时的用户可见原因（不暴露回填脚本等内部操作指令）
SCALE_HISTORY_MISSING_REASON = '暂未收录该基金的季报规模与份额数据'


@dataclass(frozen=True)
class ScalePoint:
    report_date: date
    net_assets: Optional[float]
    total_shares: Optional[float]
    subscribe_shares: Optional[float]
    redeem_shares: Optional[float]


def load_scale_history(db: Session, fund_code: str, limit: int = 20) -> List[ScalePoint]:
    """按报告期**降序**取最近 N 期（降序便于"近两季"直接切片）。"""
    rows = (
        db.query(
            FundScaleHistory.report_date,
            FundScaleHistory.net_assets,
            FundScaleHistory.total_shares,
            FundScaleHistory.subscribe_shares,
            FundScaleHistory.redeem_shares,
        )
        .filter(FundScaleHistory.fund_code == fund_code)
        .order_by(FundScaleHistory.report_date.desc())
        .limit(limit)
        .all()
    )
    return [
        ScalePoint(
            report_date=d,
            net_assets=float(a) if a is not None else None,
            total_shares=float(s) if s is not None else None,
            subscribe_shares=float(sub) if sub is not None else None,
            redeem_shares=float(red) if red is not None else None,
        )
        for d, a, s, sub, red in rows
    ]


def latest_net_assets(points: Sequence[ScalePoint]) -> Optional[float]:
    for p in points:
        if p.net_assets is not None:
            return p.net_assets
    return None


@dataclass(frozen=True)
class RedeemStat:
    """净赎回占比。`ratio` 为「近 N 季净赎回 / 期初份额」的百分数，**正数=净流出**。"""

    ratio: Optional[float]
    quarters: int
    subscribe: Optional[float] = None
    redeem: Optional[float] = None
    opening_shares: Optional[float] = None
    reason: Optional[str] = None


def redeem_stat(points: Sequence[ScalePoint], quarters: int = REDEEM_LOOKBACK_QUARTERS) -> RedeemStat:
    """计算近 `quarters` 季的净赎回占比。

    分母用**期初份额**（最老那一期的期末总份额，作为窗口起点），不是当前份额：
    用当前份额做分母会在"已经赎掉一半"之后把比例算小，恰好把最严重的情形掩盖掉。
    """
    if len(points) < quarters + 1:
        return RedeemStat(
            ratio=None,
            quarters=quarters,
            reason=f'规模数据不足 {quarters + 1} 期（现有 {len(points)} 期）',
        )
    window = points[:quarters]  # 降序：最近 quarters 期
    opening = points[quarters].total_shares
    sub = sum(p.subscribe_shares or 0.0 for p in window)
    red = sum(p.redeem_shares or 0.0 for p in window)
    if opening is None or opening <= 0:
        return RedeemStat(
            ratio=None,
            quarters=quarters,
            subscribe=sub,
            redeem=red,
            reason='窗口期初份额缺失，无法计算占比',
        )
    return RedeemStat(
        ratio=(red - sub) / opening * 100.0,
        quarters=quarters,
        subscribe=sub,
        redeem=red,
        opening_shares=opening,
    )


@dataclass(frozen=True)
class ScalePercentile:
    available: bool
    percentile: Optional[float] = None
    pool_size: int = 0
    self_assets: Optional[float] = None
    reason: Optional[str] = None


def scale_percentile(pool_assets: Sequence[float], self_assets: Optional[float]) -> ScalePercentile:
    """自身规模在池中的分位（0=最小，100=最大）。

    `pool_assets` 是**同市值档**全部基金的规模（含自己）。池子太小直接判不可用——
    3 只基金算出的分位是噪音，而它会被当成「规模过载」的判据去影响结论档。
    """
    clean = sorted(v for v in pool_assets if v is not None and v > 0)
    if self_assets is None or self_assets <= 0:
        return ScalePercentile(available=False, pool_size=len(clean), reason='自身规模缺失')
    if len(clean) < MIN_POOL_SIZE:
        return ScalePercentile(
            available=False,
            pool_size=len(clean),
            self_assets=self_assets,
            reason=f'同市值档池样本不足（{len(clean)} 只 < {MIN_POOL_SIZE}），分位不可用',
        )
    below = sum(1 for v in clean if v < self_assets)
    return ScalePercentile(
        available=True,
        percentile=below / len(clean) * 100.0,
        pool_size=len(clean),
        self_assets=self_assets,
    )


def pool_assets_for_tier(db: Session, tier: Optional[str], as_of: Optional[date] = None) -> List[float]:
    """取「同市值档池」的规模列表。

    ⚠️ 市值档要靠持仓披露判定（`manager_cap_tier.build_fund_cap_tier`，逐只查表，
    成本随时间线性增长），故这里**只取近一年内有规模数据的基金**，且调用方需自行
    控制频次（结论层在分析缓存里，不会每次打开页面都重算）。

    `tier` 为 `None` 时返回空列表：档位没判出来就不该混进任何一个池。
    """
    if not tier:
        return []
    from app.services.manager.manager_cap_tier import build_fund_cap_tier  # noqa: PLC0415

    cutoff = as_of or (date.today() - timedelta(days=400))
    codes = [
        code
        for (code,) in db.query(FundScaleHistory.fund_code)
        .filter(FundScaleHistory.report_date >= cutoff)
        .distinct()
        .all()
    ]
    assets: List[float] = []
    for code in codes:
        try:
            result = build_fund_cap_tier(db, code)
        except Exception:  # noqa: BLE001 - 单只判档失败不该拖垮池子统计
            continue
        if result is None or result.tier != tier:
            continue
        points = load_scale_history(db, code, limit=1)
        value = latest_net_assets(points)
        if value and value > 0:
            assets.append(value)
    return assets


__all__ = [
    'SIZE_PERCENTILE_LIMIT',
    'REDEEM_LOOKBACK_QUARTERS',
    'REDEEM_RATIO_LIMIT',
    'MIN_POOL_SIZE',
    'ScalePoint',
    'RedeemStat',
    'ScalePercentile',
    'load_scale_history',
    'latest_net_assets',
    'redeem_stat',
    'scale_percentile',
    'pool_assets_for_tier',
]
