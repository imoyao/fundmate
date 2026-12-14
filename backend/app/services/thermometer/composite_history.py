# -*- coding: utf-8 -*-
"""
综合温度：权重合成纯函数 + 按日回算历史（#3568）。

背景：`composite_temperature` 从不落库——概览接口实时算完只放进响应，
`/api/temperature/history` 查 `market_composites WHERE source='composite_temperature'`
结构上永远为空。本模块按日取 6 个分项源当日值、复用同一份权重实时回算，
让「趋势」在**不新增表 / 不等日终累积**的前提下立刻有数据。

分层理由：`service.py` 是 679 行冻结文件（体量守卫只减不增），权重表与回算
逻辑放这里，`service.py` 只做适配与委托，不再长胖。

唯一权重表：fear .25 / qieman .20 / self_calc .25（反向）/ jisilu_pe .10 /
youzhi .10 / medium .10。概览实时值与历史回算**共用本函数**，不会出现
「图上的今天 ≠ 卡片上的今天」。

方向冲突另案（#3568 明确不顺手改）：`_compute_temperature_bands.long` 对
self_calc 直接用 percent，本函数用 100 - percent，两处方向相反是已知问题，
修本卡时不合并处理，避免把两个问题搅在一起。
"""

from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from app.core import database  # 晚绑定：属性在调用时解析，勿改成 from-import（#1608）
from app.core.time_utils import today_shanghai
from app.domains.temperature.models import MarketComposite, MarketSingleValue
from app.services.thermometer.constants import label_temp
from app.services.thermometer.record_date import as_date

# 权重表唯一真相源（概览实时 + 历史回算共用，禁止抄第二份）
COMPOSITE_WEIGHTS = (
    ('fear', 0.25),
    ('qieman', 0.20),
    ('self_calc', 0.25),
    ('jisilu_pe', 0.10),
    ('youzhi', 0.10),
    ('medium', 0.10),
)

# 综合温度依赖的 6 个分项：4 个 single 源 + 2 个 composite 内的字段
SINGLE_SOURCES = ('jiucaishuo_fear', 'qieman', 'youzhiyouxing', 'jiucaishuo_medium')
COMPOSITE_SOURCES = ('self_calc', 'jisilu_indicator')


def _normalize_day(value: Any) -> date:
    """归一 collected_at 到 date——解析统一走 `as_date`，别再抄第四份。

    字符串（含带时间戳的存量脏行）由 `as_date` 内的 `coerce_date` 按 ISO
    前 10 位解析；全库 Date 列的可读性另由 `date_column_guard` 兜底。
    """
    return as_date(value)


def compute_composite_temperature(values: Dict[str, Optional[float]]) -> Optional[dict]:
    """按权重合成综合温度（纯函数，无 IO）。

    Args:
        values: 键为分项名（fear/qieman/self_calc/jisilu_pe/youzhi/medium），
            值为该分项的温度原值 0-100；`self_calc` 传的是原始 percent，
            函数内部做反向（股债利差高=冷）。缺失分项传 None。
    Returns:
        {'value': float, 'level': str} 或全缺时 None。
        缺 3 个源时按 total_w 归一，不把缺失当 0。
    """
    acc, total_w = 0.0, 0.0
    for name, weight in COMPOSITE_WEIGHTS:
        raw = values.get(name)
        if name == 'self_calc' and raw is not None:
            raw = 100 - raw  # 股债利差反向（高=冷）
        if raw is not None and 0 <= raw <= 100:
            acc += weight * raw
            total_w += weight

    if total_w <= 0:
        return None

    value = round(acc / total_w, 1)
    return {'value': value, 'level': label_temp(value)}


def build_composite_history(days: int, db=None) -> Dict[str, Any]:
    """按日回算综合温度历史（读库 + 逐日调用纯函数）。

    对窗口内每个日期，取 6 个分项源当日非 stale 的值合成；某源当日缺行则该
    分项为 None（按 total_w 归一）。日期集合取各源 collected_at 的并集并升序，
    当日全部分项缺失的日期不产出点。

    Args:
        days: 最近天数（调用方已将 >365 截断为 365）
        db: 可选会话——传入时复用调用方连接且不关闭，未传时自开自关（#3590：
            矩阵概览已持有 db，不应为同一份回算再开一个连接）
    Returns:
        {'source': 'composite_temperature', 'dates': [...], 'values': [...], 'levels': [...]}
    """
    start = today_shanghai() - timedelta(days=days)
    own_session = db is None
    db = db if db is not None else database.get_session()
    try:
        singles = (
            db.query(MarketSingleValue)
            .filter(MarketSingleValue.source.in_(SINGLE_SOURCES))
            .filter(MarketSingleValue.collected_at >= start)
            .filter(MarketSingleValue.stale.is_(False))
            .all()
        )
        composites = (
            db.query(MarketComposite)
            .filter(MarketComposite.source.in_(COMPOSITE_SOURCES))
            .filter(MarketComposite.collected_at >= start)
            .filter(MarketComposite.stale.is_(False))
            .all()
        )

        # 日期 -> 各分项当日值；single 用 source 映射，composite 取 JSON 字段
        single_key = {
            'jiucaishuo_fear': 'fear',
            'qieman': 'qieman',
            'youzhiyouxing': 'youzhi',
            'jiucaishuo_medium': 'medium',
        }
        by_day: Dict[date, Dict[str, Optional[float]]] = {}

        def slot(day: date) -> Dict[str, Optional[float]]:
            return by_day.setdefault(day, {k: None for k, _ in COMPOSITE_WEIGHTS})

        for r in singles:
            # 库内历史脏值有 collected_at 带时间戳（SQLite Date 列不强制），
            # as_date 归一到 date，避免 x 轴出现带时分秒的字符串
            slot(_normalize_day(r.collected_at))[single_key[r.source]] = float(r.value) if r.value is not None else None
        for r in composites:
            day_slot = slot(_normalize_day(r.collected_at))
            payload = r.data or {}
            if r.source == 'self_calc':
                day_slot['self_calc'] = payload.get('percent')
            elif r.source == 'jisilu_indicator':
                day_slot['jisilu_pe'] = payload.get('median_pe_temperature')

        dates: List[str] = []
        values: List[float] = []
        levels: List[str] = []
        for day in sorted(by_day):
            result = compute_composite_temperature(by_day[day])
            if result is None:
                continue
            dates.append(day.strftime('%Y-%m-%d'))
            values.append(result['value'])
            levels.append(result['level'])

        return {
            'source': 'composite_temperature',
            'dates': dates,
            'values': values,
            'levels': levels,
        }
    finally:
        if own_session:
            db.close()
