# -*- coding: utf-8 -*-
"""指数估值「目标池」解析：宽基 / 申万一级 / 用户触达 / 核心池（#3804）。

## 为什么单独成模块

目标池就是**要花钱的那部分**：每多一个代码，每日调度就多一次 Wind 请求（单块 10 个
约 2~4s）。故池的组装必须能被单独测试、单独审阅，而不是散在 job 里顺手 `+ [code]`。

``thermometer/wind_valuation.py`` 已在体量基线里冻结（只减不增），把「池怎么来的」
塞进去既超基线、又让「取数」与「选谁取数」混成一件事——故上提到本模块。

## 池的三层（按优先级，去重保序）

1. **宽基**（``BROAD_INDEX_TARGETS``）与 **申万一级**（``SW_LEVEL1_INDUSTRIES``）：
   #2749 既有口径，逐日全取，与本卡无关（由调用方传入，见 ``base_names``）；
2. **核心池** ``THEME_INDEX_CORE_POOL``：**代码内显式配置**，只收已验证的主题指数；
3. **用户触达**：``positions ∪ watchlist`` 里出现的指数代码，以及它们持有的 ETF/联接
   经 ``channel_links``（``link_type='index_etf'``）反查出的跟踪指数。

## 三条硬边界（AGENTS「数据策略」硬约束）

- **空池 = 跳过**，不是「全量」。本模块任何路径都不会退化成「扫全库指数」——没有
  触达、没有核心池就返回空列表，调用方据空跳过（判据见
  ``tests/services/test_index_valuation_pool.py::test_empty_pool_never_falls_back_to_full_market``）。
- **认不出就不猜**：ETF 没有 ``index_etf`` 关联（跨境/商品 ETF 的跟踪标的不在
  ``index_catalog``，#1419 缺口）时直接不入选，不按名字拼代码。
- **上限** ``MAX_TOUCH_INDICES``：触达面按数量截断（取排序后的前 N 个，行为可复现），
  防止持仓几百只时把每日调度吃光。
"""

from typing import Dict, List, Optional, Sequence, Tuple

from loguru import logger
from sqlalchemy.orm import Session

from app.core.symbol_utils import bare_code

#: 触达面每日最多补取的指数个数。取 30：委托上限 3 块（每块 10 个实体，见 CHUNK_SIZE）
#: ≈ +10s，相对既有 4 块（宽基 6 + 申万 31）是可控增量。
MAX_TOUCH_INDICES = 30

#: 核心池：**只登记已在真机确认过的码**（与 ``etf_index_valuation_job`` 的
#: ``INDEX_OBJECT_BY_CODE`` 同一纪律——没实测过的码宁可不取，也不猜）。
#: 2026-12-20 真机实测（Wind 指数域 ``get_index_fundamentals``）：
#: ``931151`` → ``931151.CSI``「光伏产业」，PB 1.5915 / 股息率 1.1553 / 日期 2026-12-18，
#: **PE 回 0.0**（无 PE 的指数，上游用 0 表示缺失——读侧必须把它当「—」，见 #3804）。
#:
#: 万得系（2026-12-20 真机）：裸 ``881001`` / ``881001.WI`` 都回 ``881001.WI``，
#: PE 19.6668 / PB 1.6174 / 股息率 2.0801 / 分位 36.3636。万得基金指数（885xxx）
#: 上游按名称/代码均可解析，但**不必逐个实测才登记**——这一路是 best-effort 数据源，
#: 取不到由适配器降级为「—」（不是数据源故障，见 wind_index_valuation 的区间校验），
#: 登记后详情页估值三格才能从空壳变有值。清单与 index_catalog_job 的静态名录同源。
WIND_INDEX_POOL: Dict[str, str] = {
    '881001': '万得全A',
    '881003': '万得全A(除金融、石油石化)',
    '881007': '万得300除金融',
    '8841425': '万得小市值指数',
    '8841431': '万得微盘股指数',
    '885000': '万得普通股票型基金指数',
    '885001': '万得偏股混合型基金指数',
    '885002': '万得平衡混合型基金指数',
    '885003': '万得偏债混合型基金指数',
    '885005': '万得债券型基金指数',
    '885006': '万得混合债券型一级基金指数',
    '885007': '万得混合债券型二级基金指数',
    '885008': '万得中长期纯债型基金指数',
    '889033': '万得可转债等权指数',
    '885072': '万得混合型FOF指数',
    '885073': '万得偏股混合型FOF指数',
    '885074': '万得平衡混合型FOF指数',
    '885075': '万得偏债混合型FOF指数',
}
THEME_INDEX_CORE_POOL: Dict[str, str] = {
    '931151': '光伏产业',
    **WIND_INDEX_POOL,
}

#: ``in_`` 分块（SQLite 构建的变量上限，与 ``sync/jobs/base.py`` 的 IN_CHUNK_SIZE 同因）。
_IN_CHUNK_SIZE = 900


def _chunks(values: Sequence[str], size: int = _IN_CHUNK_SIZE):
    values = list(values)
    for i in range(0, len(values), size):
        yield values[i : i + size]


def _touch_symbols(db: Session) -> List[str]:
    """用户触达的**裸 6 位码**（持仓 ∪ 自选，去重保序）。

    ``positions.symbol`` 是对外展示形态（``SH510300`` / ``004369``），指数代码前缀
    不统一（``SH000300`` / ``CSI931151``），故先 ``bare_code`` 再入库匹配。
    """
    from app.domains.positions.models import Position
    from app.domains.watchlist.models import WatchlistItem

    out: Dict[str, None] = {}
    for model in (Position, WatchlistItem):
        for (symbol,) in db.query(model.symbol).distinct().all():
            code = bare_code(symbol or '')
            if len(code) == 6 and code.isdigit():
                out[code] = None
    return list(out)


def _index_names(db: Session, codes: Sequence[str]) -> Dict[str, str]:
    """按裸码批量取名（``index_catalog`` 是 market 域名录，认不出就不给名字）。"""
    from app.domains.indices.models import IndexCatalog

    names: Dict[str, str] = {}
    for part in _chunks(sorted(set(codes))):
        rows = db.query(IndexCatalog.index_code, IndexCatalog.name).filter(IndexCatalog.index_code.in_(part)).all()
        for index_code, name in rows:
            if name:
                names[str(index_code)] = str(name)
    return names


def collect_touched_index_codes(db: Optional[Session], *, limit: int = MAX_TOUCH_INDICES) -> List[str]:
    """用户触达的指数代码（自选里的指数本身 + 持仓/自选 ETF 的跟踪指数）。

    Args:
        db: 可读 ``positions`` / ``watchlist_items`` / ``channel_links`` 的会话。
            ``None`` ⇒ 直接返回 ``[]``（没有会话就是没有触达，**不是**「取全量」）。
        limit: 返回上限；``<=0`` 同样视为空。

    Returns:
        排序后的裸 6 位码（可复现，便于日志与测试比对）；无触达时为空列表。
    """
    if db is None or limit <= 0:
        return []
    symbols = _touch_symbols(db)
    if not symbols:
        return []

    from app.domains.funds.models import ChannelLink

    # ① 自选/持仓本身就是指数（#2271 自选可挂指数）
    matched = set(_index_names(db, symbols))

    # ② ETF/联接 → 跟踪指数（有向表 from=指数 to=ETF；统一存裸码，见 ChannelLink 注释）
    for part in _chunks(symbols):
        links = (
            db.query(ChannelLink.from_symbol)
            .filter(ChannelLink.link_type == 'index_etf', ChannelLink.to_symbol.in_(part))
            .all()
        )
        matched.update(str(from_symbol) for (from_symbol,) in links if from_symbol)

    codes = sorted(matched)[:limit]
    if len(matched) > limit:
        logger.info(f'指数估值触达池 {len(matched)} 个，按上限截断为 {limit} 个')
    return codes


def resolve_index_valuation_targets(
    db: Optional[Session],
    base_names: Dict[str, str],
    *,
    limit: int = MAX_TOUCH_INDICES,
) -> Tuple[List[str], Dict[str, str]]:
    """拼出 Wind 指数域的取数清单：``base + 核心池 + 触达``（去重保序）。

    Args:
        db: 触达池解析用会话；``None`` ⇒ 只有 base 与核心池（测试 / 无用户上下文）。
        base_names: 调用方既有的 ``{代码: 名称}``（宽基 + 申万一级）。
        limit: 触达面上限。

    Returns:
        ``(entities, names)``：``names`` 覆盖 ``entities`` 里所有已知名称的代码，
        调用方据此补 ``item_name``（名录与映射表都给不出名字的行会被跳过，见 _to_multi_record）。
    """
    names: Dict[str, str] = dict(base_names)
    names.update(THEME_INDEX_CORE_POOL)

    touched = collect_touched_index_codes(db, limit=limit)
    # 触达码的名字优先取名录（资本内部自带），名录没有就留空——不拿代码冒充名字，
    # 由上游证券简称兜底（都拿不到的行会被 _to_multi_record 跳过）。
    names.update(_index_names(db, touched) if db is not None else {})

    # 保序去重：同一代码不得请求两次（上游按问句解析，重复只会多耗一次往返）
    entities: List[str] = list(base_names)
    seen = set(entities)
    for code in list(THEME_INDEX_CORE_POOL) + touched:
        if code not in seen:
            seen.add(code)
            entities.append(code)
    return entities, names


__all__ = [
    'MAX_TOUCH_INDICES',
    'THEME_INDEX_CORE_POOL',
    'collect_touched_index_codes',
    'resolve_index_valuation_targets',
]
