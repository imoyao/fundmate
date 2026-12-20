# -*- coding: utf-8 -*-
"""温度计目录（唯一真相源）：有哪些温度计、各自读哪条数据、五档怎么分。

## 为什么要一张目录

「我们现在的温度计已经有好多个指标了」——指标散落在
``MarketSingleValue`` 的不同 source/name 组合里（``youzhiyouxing`` / ``jisilu_cb`` /
``jiucaishuo_industry.军工PH值`` …），前端此前只硬编码了 4 个核心指标
（``useCoreMetrics.ts``）。每加一个温度计就要改前端一处映射，且「哪个指标算温度计」
没人说得清。本模块把「指标的展示属性」收成声明式目录：

- 只有 :class:`ThermometerSpec` 里登记过的指标才会出现在温度计矩阵中；
- 取值一律按 ``(source, name)`` 定位，**不复制**任何上游计算公式；
- 五档阈值与标签在此统一定义，禁止前端再写一份。

## 为什么 military 读「军工PH值」而不是行业拥挤度

行业拥挤度（``industry_crowding``，申万一级）与行业恐贪（``jiucaishuo_industry``）
都能表示「军工热不热」，但后者是上游已合成的 0-100 情绪值、且逐日留痕
（``MarketSingleValue`` 永久保留），前者是本地 PB 倍数分位。选后者是因为
它与其他温度计**同量纲**（0-100），可以直接放进同一条色带比较。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import func

from app.domains.temperature.models import MarketSingleValue
from app.services.thermometer.composite_history import build_composite_history
from app.services.thermometer.southern_bonus import ZONE_RANGES, zone_of

# ── 能力声明取值（#3571 信息架构准入规则①）──
# 每个温度计必须声明它能提供什么，UI 按声明降级，不许出现「图是空的但没人知道为什么」。
# 取值集中在此，禁止在 spec 里裸写字符串。
ZONE_GENERIC = 'generic'  # 通用五档（zone_of），可直接贴 TemperatureLevelBadge
ZONE_CUSTOM = 'custom'  # 有自定义区间说明（如红利的 zone_distribution），仍可贴档
ZONE_NONE = 'none'  # 语义未实证，不贴档——只显示裸值 + 来源（如 PH/TF）

#: 少于此天数的序列不算「有历史分位」（不足口径时宁可不显示，也不给假精度）
MIN_PERCENTILE_DAYS = 20
#: 走势/涨跌比较窗口（交易日）
TREND_DAYS = 30


@dataclass(frozen=True)
class ThermometerSpec:
    """一个温度计的展示口径。"""

    key: str
    name: str
    group: str
    group_name: str
    description: str
    signal: str
    source: str
    item_name: str
    unit: str = '°'
    link: str = ''
    #: 产品主题关键词：绑定判定用（见 binding.py），空表示不参与主题绑定
    topic_keywords: Tuple[str, ...] = ()
    #: 是否参与「产品 → 温度计」绑定（综合温度作为兜底，始终可选）
    bindable: bool = False
    #: 是否具备可回看的历史序列（无历史时 UI 显示「无历史」而非画空图，#3571）
    has_history: bool = True
    #: 档位方案：generic / custom / none（none=语义未实证不贴档，#3571）
    zone_scheme: str = ZONE_GENERIC
    extra: Dict[str, Any] = field(default_factory=dict)


#: 目录。顺序即前端展示顺序：先大盘、再主题、最后情绪/债性。
#: 新增一条即可出现在矩阵中——前端不再需要改映射（这是本模块存在的理由）。
SPECS: Tuple[ThermometerSpec, ...] = (
    ThermometerSpec(
        key='composite',
        name='综合市场温度',
        group='broad',
        group_name='大盘',
        description='多源市场指标加权合成：情绪、股债性价比、中位估值等 6 个维度',
        signal='回答「现在整体贵不贵」，与均衡型产品绑定',
        source='composite_temperature',
        item_name='',
        bindable=True,
        has_history=True,  # #3568 起按分项回算历史；矩阵卡亦由 load_all_series 补齐序列（#3590）
        extra={'fallback': True},
    ),
    ThermometerSpec(
        key='wide',
        name='全市场温度',
        group='broad',
        group_name='大盘',
        description='有知有行全市场温度（按全 A 估值水位折算）',
        signal='与综合温度交叉验证：两个源都热才是真热',
        source='youzhiyouxing',
        item_name='全市场温度',
        unit='°',
        link='https://youzhiyouxing.cn/thermometer',
    ),
    ThermometerSpec(
        key='qieman',
        name='中证全A温度',
        group='broad',
        group_name='大盘',
        description='且慢市场温度计（中证全 A 估值分位）',
        signal='单一指数的估值水位，适合宽基产品',
        source='qieman',
        item_name='市场温度计(中证全A)',
        unit='°',
        link='https://qieman.com/',
    ),
    ThermometerSpec(
        key='dividend',
        name='红利温度',
        group='theme',
        group_name='主题',
        description='标普中国 A 股大盘红利低波 50（SPCLLHCP.SPI）三维合成：估值 + 拥挤度 + 情绪',
        signal='红利类产品专用：回答「红利资产现在是不是人挤人」',
        source='southern_bonus',
        item_name='红利温度',
        unit='°',
        link='https://wap.southernfund.com/new/#/micro/bonusThermometer/index',
        topic_keywords=('红利', '股息', '低波'),
        bindable=True,
        zone_scheme=ZONE_CUSTOM,
    ),
    ThermometerSpec(
        key='military',
        name='军工温度',
        group='theme',
        group_name='主题',
        description='韭圈儿军工 PH 值（行业估值/情绪合成，0-100）',
        signal='军工类产品专用：上游只给一日一值，历史仅 30+ 交易日，分位仅供参考',
        source='jiucaishuo_industry',
        item_name='军工PH值',
        unit='°',
        link='https://app.jiucaishuo.com/',
        topic_keywords=('军工', '国防', '航天', '航空'),
        bindable=True,
        zone_scheme=ZONE_NONE,  # PH 值语义未实证，五档贴档是伪解读（#3570）
    ),
    ThermometerSpec(
        key='fear',
        name='恐惧贪婪',
        group='emotion',
        group_name='情绪',
        description='韭圈儿短期情绪（0=极度恐惧，100=极度贪婪）',
        signal='回答「短线情绪在哪个极端」，不构成估值判断',
        source='jiucaishuo_fear',
        item_name='恐惧贪婪指数',
        unit='°',
        link='https://funddb.cn/tool/fear/',
    ),
    ThermometerSpec(
        key='medium',
        name='中长期温度',
        group='emotion',
        group_name='情绪',
        description='韭圈儿中长期温度（股债性价维度）',
        signal='回答「中期性价比」',
        source='jiucaishuo_medium',
        item_name='中长期温度(股债性价)',
        unit='°',
        link='https://app.jiucaishuo.com/',
    ),
    ThermometerSpec(
        key='convertible',
        name='可转债温度',
        group='bond',
        group_name='债性',
        description='集思录可转债温度（价格分位 + 溢价率分位近似）',
        signal='可转债 / 固收+ 产品专用',
        source='jisilu_cb',
        item_name='可转债温度',
        unit='°',
        link='https://www.jisilu.cn/data/indicator/',
        topic_keywords=('转债', '可转债'),
        bindable=True,
    ),
    ThermometerSpec(
        key='portfolio_crowding',
        name='持仓拥挤度',
        group='portfolio',
        group_name='我的持仓',
        description='按你的真实持仓（基金披露持仓 + 直持，申万一级）加权的行业拥挤度分位（0-100）',
        signal='回答「我压的这些行业现在挤不挤」：只在你登录后按家庭持仓现算，不落库、无历史',
        source='portfolio_crowding',
        item_name='',
        unit='°',
        # 无历史序列：每次按当前持仓现算，故声明 has_history=False（UI 显示「无历史」而非空图）
        has_history=False,
        bindable=False,
    ),
)

SPECS_BY_KEY: Dict[str, ThermometerSpec] = {spec.key: spec for spec in SPECS}
FALLBACK_KEY = 'composite'


def zone_label(value: Optional[float]) -> str:
    """统一五档（与红利温度计同阈值，见 southern_bonus.ZONE_RANGES）。"""
    return zone_of(value)


def zone_range(label: str) -> str:
    return ZONE_RANGES.get(label, '')


def percentile_of(series: Sequence[float], current: Optional[float]) -> Optional[float]:
    """当前值在序列中的分位（严格小于的占比，避免「历史最高」恒为 100）。"""
    if current is None or len(series) < MIN_PERCENTILE_DAYS:
        return None
    below = sum(1 for v in series if v < current)
    return round(below / len(series) * 100, 1)


def load_series(db, spec: ThermometerSpec) -> List[Tuple[date, float]]:
    """按 (source, name) 取全量非失效序列，日期升序。"""
    # composite 与 portfolio_crowding 都不落库：前者按分项现算、后者按当前持仓现算
    if spec.source in ('composite_temperature', 'portfolio_crowding'):
        return []
    rows = (
        db.query(MarketSingleValue.collected_at, MarketSingleValue.value)
        .filter(
            MarketSingleValue.source == spec.source,
            MarketSingleValue.name == spec.item_name,
            MarketSingleValue.stale.is_(False),
            MarketSingleValue.value.isnot(None),
        )
        .order_by(MarketSingleValue.collected_at)
        .all()
    )
    return [(r[0], float(r[1])) for r in rows if r[1] is not None]


def load_all_series(db) -> Dict[str, List[Tuple[date, float]]]:
    """一次取齐所有 spec 的序列（每 spec 一条查询，避免按需 N+1 反复）。

    composite 不落库，但 #3568 已能按日回算；这里用同一份逻辑补进序列表，
    下游只需判断「有没有序列」，不必为某个 spec 特判来源（#3590）。
    """
    out = {spec.key: load_series(db, spec) for spec in SPECS}
    hist = build_composite_history(TREND_DAYS * 3, db=db)
    out['composite'] = [(date.fromisoformat(day), float(value)) for day, value in zip(hist['dates'], hist['values'])]
    return out


def _latest_from_series(series: Sequence[Tuple[date, float]]) -> Tuple[Optional[float], Optional[date]]:
    """序列末位即最新值：非综合温度一律从序列取值，不再依赖 overview.singles 的
    「每 source 只保留最新日期一行」口径（行业恐贪一个 source 下多行业共用，
    按 source 取最新行会取到别的行业）。"""
    if not series:
        return None, None
    last_date, last_value = series[-1]
    return float(last_value), last_date


def _trend(series: Sequence[Tuple[date, float]], days: int = TREND_DAYS) -> List[float]:
    return [round(v, 1) for _, v in series[-days:]]


def history_capability(spec: ThermometerSpec, series: Sequence[Tuple[date, float]]) -> Dict[str, Any]:
    """历史能力的唯一产出点（#3590）。

    能力声明（has_history）、空态理由（no_history）、趋势序列（trend）与天数
    在这里一次算清；新增指标只填 spec 并提供序列，三处不会再各写各的。
    纯函数：不读库、不依赖 overview，便于单测与反向验证。
    """
    return {
        'has_history': spec.has_history,
        'no_history': not spec.has_history,
        'trend': _trend(series),
        'history_days': len(series),
        'history_from': series[0][0].isoformat() if series else None,
    }


def build_card(
    spec: ThermometerSpec,
    *,
    value: Optional[float],
    as_of: Optional[date],
    series: Sequence[Tuple[date, float]],
    bound: Optional[Dict[str, Any]] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """单个温度计卡片（纯函数，便于单测）。"""
    zone = zone_label(value)
    history_values = [v for _, v in series]
    delta = None
    if len(history_values) >= 2 and value is not None:
        base = history_values[-TREND_DAYS - 1] if len(history_values) > TREND_DAYS else history_values[0]
        delta = round(value - base, 1)
    cap = history_capability(spec, series)
    return {
        'key': spec.key,
        'name': spec.name,
        'group': spec.group,
        'group_name': spec.group_name,
        'description': spec.description,
        'signal': spec.signal,
        'unit': spec.unit,
        'link': spec.link,
        # 能力声明（#3571 / #3590）：三处同源，UI 据此降级，不再靠 trend 空数组猜
        'has_history': cap['has_history'],
        'zone_scheme': spec.zone_scheme,
        'bindable': spec.bindable,
        'value': value,
        'level': zone or ('暂无数据' if value is None else ''),
        'zone': zone,
        'zone_range': zone_range(zone),
        'as_of': as_of.isoformat() if as_of else None,
        'percentile': percentile_of(history_values, value),
        'history_days': cap['history_days'],
        'history_from': cap['history_from'],
        'delta_30d': delta,
        'trend': cap['trend'],
        'bound': bound or {'count': 0, 'names': []},
        # no_history 由能力声明派生，调用方不再各塞一份（#3590）
        'extra': {**(extra or {}), **({'no_history': True} if cap['no_history'] else {})},
    }


def resolve_cards(
    overview: Dict[str, Any],
    series_map: Dict[str, List[Tuple[date, float]]],
    bindings: Optional[Dict[str, Dict[str, Any]]] = None,
    portfolio: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """把概览数据 + 序列 + 绑定汇总拼成前端直接可渲染的卡片列表。

    ``composite`` 不在 ``MarketSingleValue`` 里（它是每次现算的），故从
    ``overview.composites.composite_temperature`` 取；其余一律取各自序列末位。

    ``portfolio`` 是登录后现算的「我的持仓拥挤度」摘要（``portfolio_crowding.summarise``，
    匿名 / 无持仓时为 None）——它**不是公共温度**，没有家庭身份就不该出现读数。
    """
    composite = (overview.get('composites') or {}).get('composite_temperature') or {}
    bindings = bindings or {}
    cards = []

    for spec in SPECS:
        series = series_map.get(spec.key, [])
        if spec.source == 'composite_temperature':
            value = composite.get('value')
            as_of = _parse_date(overview.get('updated_at'))
            extra: Dict[str, Any] = {'fallback': True}
        elif spec.source == 'portfolio_crowding':
            value, as_of, extra = _portfolio_card_parts(portfolio)
        else:
            value, as_of = _latest_from_series(series)
            extra = {}

        card = build_card(spec, value=value, as_of=as_of, series=series, bound=bindings.get(spec.key), extra=extra)
        if spec.key == 'dividend':
            card['extra'] = {**extra, **_dividend_extra(overview), 'zone_distribution': zone_distribution(series)}
        elif spec.key == 'military':
            card['extra'] = {**extra, 'partial_history': len(series) < 250}
        cards.append(card)
    return cards


def _portfolio_card_parts(
    portfolio: Optional[Dict[str, Any]],
) -> Tuple[Optional[float], Optional[date], Dict[str, Any]]:
    """持仓拥挤度卡的 (值, 数据日, 附加信息)；无家庭身份 / 无持仓时值恒为 None。"""
    if not portfolio:
        return None, None, {'basis_label': '', 'covered_ratio': 0.0, 'mapped_ratio': 0.0}
    value = portfolio.get('value')
    extra = {
        'basis': portfolio.get('basis'),
        'basis_label': portfolio.get('basis_label') or '',
        'covered_ratio': portfolio.get('covered_ratio') or 0.0,
        'mapped_ratio': portfolio.get('mapped_ratio') or 0.0,
        'hhi': portfolio.get('hhi'),
        'top_industry': portfolio.get('top_industry') or '',
        'top_share': portfolio.get('top_share'),
    }
    return (float(value) if value is not None else None), _parse_date(portfolio.get('as_of')), extra


def _dividend_extra(overview: Dict[str, Any]) -> Dict[str, Any]:
    """红利温度的三维分解与区间回测（来自 NQ078 快照，job 落 composite）。"""
    detail = (overview.get('composites') or {}).get('southern_bonus_detail') or {}
    return {
        'breakdown': detail.get('breakdown') or {},
        'backtest': detail.get('backtest') or [],
        'zone_note': detail.get('zone_note') or '',
    }


def _parse_date(raw: Any) -> Optional[date]:
    text = str(raw or '').strip()[:10]
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def zone_distribution(series: Sequence[Tuple[date, float]]) -> Dict[str, int]:
    """五档天数分布（红利温度 1680 天历史才够看，短序列由前端决定是否展示）。"""
    dist: Dict[str, int] = {}
    for _, value in series:
        label = zone_label(value)
        if label:
            dist[label] = dist.get(label, 0) + 1
    return dict(sorted(dist.items(), key=lambda kv: -kv[1]))


def count_series(db, source: str, item_name: str) -> int:
    """某序列已有天数（job 用它判断是否需要回填历史）。"""
    return (
        db.query(func.count(MarketSingleValue.id))
        .filter(
            MarketSingleValue.source == source,
            MarketSingleValue.name == item_name,
        )
        .scalar()
        or 0
    )


def latest_date(db, source: str, item_name: str) -> Optional[date]:
    return (
        db.query(func.max(MarketSingleValue.collected_at))
        .filter(MarketSingleValue.source == source, MarketSingleValue.name == item_name)
        .scalar()
    )
