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
from typing import Dict, List, Optional, Sequence, Tuple

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from app.domains.funds.models import FundHolding, FundScaleHistory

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

    市值档要靠持仓披露判定（`manager_cap_tier.classify_cap_tier`，纯函数）。旧实现逐只
    调 `build_fund_cap_tier`，而它在每只内部重建 `build_index_membership` +
    `build_a_share_universe`（两张全库参照表）——池成本退化成「基金数 × 2 次全表读」，
    实测 337 只 ≈ 674 次全表扫描、33 秒（逐只查 1500+ 条 SQL）。现改为：

    1. 参照表（成分 / A 股名录）**整池只建一次**；
    2. 最新报告期持仓：一次 `GROUP BY fund_code, max(report_date)` + 一次 IN 取行，
       内存里按「每只自己的最新报告期」筛选（与 `build_fund_cap_tier` 缺省 report_date 同口径）；
    3. 最新规模：一次 IN 查询按 (fund_code, report_date desc) 排序取每只首行
       （与 `load_scale_history(limit=1)` + `latest_net_assets` 同口径）；
    4. 逐只调纯函数 `classify_cap_tier` 判档。

    只取近一年内有规模数据的基金（`as_of` 起 400 天）。

    `tier` 为 `None` 时返回空列表：档位没判出来就不该混进任何一个池。
    """
    if not tier:
        return []
    from app.services.manager.manager_cap_tier import (  # noqa: PLC0415
        build_a_share_universe,
        build_index_membership,
        classify_cap_tier,
    )

    cutoff = as_of or (date.today() - timedelta(days=400))
    codes = [
        code
        for (code,) in db.query(FundScaleHistory.fund_code)
        .filter(FundScaleHistory.report_date >= cutoff)
        .distinct()
        .all()
    ]
    if not codes:
        return []

    membership = build_index_membership(db)
    universe = build_a_share_universe(db)

    # 每只基金的最新报告期持仓。**必须用 max 子查询回表**，不能「取 min(最新报告期) 当
    # 下界再内存过滤」——后者行数随库增长（实测 397 只 × 一年以上报告期 = 69k 行 /
    # 65k 行被丢弃，光 TypeDecorator 行处理就吃掉 1.6s），回表后只剩 3.7k 行。
    # `report_date` 可空（旧数据 / 测试夹具）：NULL 组单独取，与 `build_fund_cap_tier`
    # 的「最新一期」口径一致。
    latest_holding_sub = (
        db.query(
            FundHolding.fund_code.label('fund_code'),
            func.max(FundHolding.report_date).label('max_report_date'),
        )
        .filter(FundHolding.fund_code.in_(codes))
        .group_by(FundHolding.fund_code)
        .subquery()
    )
    holdings_by_code: Dict[str, List[Tuple[str, Optional[float]]]] = {}
    for code, stock_code, ratio in (
        db.query(FundHolding.fund_code, FundHolding.stock_code, FundHolding.ratio)
        .join(
            latest_holding_sub,
            and_(
                FundHolding.fund_code == latest_holding_sub.c.fund_code,
                FundHolding.report_date == latest_holding_sub.c.max_report_date,
            ),
        )
        .all()
    ):
        holdings_by_code.setdefault(code, []).append((stock_code, ratio))
    undated_rows = (
        db.query(FundHolding.fund_code, FundHolding.stock_code, FundHolding.ratio)
        .filter(FundHolding.fund_code.in_(codes), FundHolding.report_date.is_(None))
        .all()
    )
    for code, stock_code, ratio in undated_rows:
        # 有日期行的基金以「max(report_date)」那一期为最新期，无日期旧行不参与（同单只实现）
        if code in holdings_by_code:
            continue
        holdings_by_code.setdefault(code, []).append((stock_code, ratio))

    # 每只基金最新一期的净资产（按报告期降序首行；首行 net_assets 为 NULL 即视为缺失，
    # 与 `load_scale_history(limit=1)` + `latest_net_assets` 的行为一致）。同样只回表
    # 最新一期，不把整段规模历史读进内存（15.6k 行 → 397 行）。
    latest_scale_sub = (
        db.query(
            FundScaleHistory.fund_code.label('fund_code'),
            func.max(FundScaleHistory.report_date).label('max_report_date'),
        )
        .filter(FundScaleHistory.fund_code.in_(codes))
        .group_by(FundScaleHistory.fund_code)
        .subquery()
    )
    latest_assets: Dict[str, Optional[float]] = {}
    for code, assets in (
        db.query(FundScaleHistory.fund_code, FundScaleHistory.net_assets)
        .join(
            latest_scale_sub,
            and_(
                FundScaleHistory.fund_code == latest_scale_sub.c.fund_code,
                FundScaleHistory.report_date == latest_scale_sub.c.max_report_date,
            ),
        )
        .all()
    ):
        latest_assets[code] = float(assets) if assets is not None else None

    assets: List[float] = []
    for code in codes:
        holdings = holdings_by_code.get(code)
        if not holdings:
            continue
        try:
            result = classify_cap_tier(holdings, membership, universe)
        except Exception:  # noqa: BLE001 - 单只判档失败不该拖垮池子统计
            continue
        if result is None or result.tier != tier:
            continue
        value = latest_assets.get(code)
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
