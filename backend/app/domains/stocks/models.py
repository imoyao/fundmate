# -*- coding: utf-8 -*-
"""个股域模型（market 域）：个股估值快照（#4035）。

个股估值是公开市场数据（估值随交易日变动、读多写少），归 market 域，与
``index_valuations`` 同域。数据源为 Wind 股票域（``adapters/wind_stock_valuation.py``，
#2944 真机验证），按 ``(wind_code, trade_date)`` 覆盖式 upsert。

与 #2944 只读端点的边界：``stock_valuation_service`` 是「按需取 + 缓存 + 不落库」
（给用户打开个股详情页时实时问 Wind）；本表是「每日调度落库」，供自选页 stock
品类视图页内批量读取（列表页不能逐行打实时上游）。两者口径同源、互不覆盖。

目标池遵循 ``conventions.md`` §16.2：只来自用户触达范围（active 持仓 ∪ 自选
的 A 股股票），由每日调度 ``target_kind='stock'`` 注入，禁止空池退化全市场扫描。
"""

from sqlalchemy import Column, Date, Index, String, UniqueConstraint

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin
from app.core.db_utils import SafeNumeric


class StockValuation(Base, PrimaryKeyMixin, TimestampMixin):
    """个股估值快照（market 域，#4035：自选 stock 品类视图 PE/PB + 5 年分位列）。

    口径（与 ``adapters/wind_stock_valuation.py`` 一致）：
    - ``pe`` = PE(TTM) 当前值，``pb`` = PB(LF) 当前值；
    - ``pe_percentile`` / ``pb_percentile`` = 近 5 年历史分位（0–100，越大越贵）；
    - 亏损股负 PE / 超界值由适配器区间校验丢弃为 ``None``（不写 0），读侧显 `—`。

    唯一键 ``(wind_code, trade_date)``：同一标的同一交易日只存一行，覆盖式 upsert。
    """

    __tablename__ = 'stock_valuations'

    wind_code = Column(String(20), nullable=False, comment='万得代码（如 600519.SH）')
    trade_date = Column(Date, nullable=False, comment='估值交易日（上游 date）')
    name = Column(String(60), comment='证券简称（上游返回，冗余便于排查）')
    pe = Column(SafeNumeric(12, 4), comment='PE(TTM) 当前值')
    pb = Column(SafeNumeric(12, 4), comment='PB(LF) 当前值')
    pe_percentile = Column(SafeNumeric(8, 4), comment='PE 近 5 年历史分位(%)（0–100，越大越贵）')
    pb_percentile = Column(SafeNumeric(8, 4), comment='PB 近 5 年历史分位(%)（0–100，越大越贵）')
    window = Column(String(10), default='5y', comment='分位窗口（5y=近 5 年）')
    source = Column(String(24), default='wind_stock_valuation', comment='数据来源')

    __table_args__ = (
        UniqueConstraint('wind_code', 'trade_date', name='uq_stock_valuation_code_date'),
        Index('ix_stock_valuation_code_date', 'wind_code', 'trade_date'),
    )
