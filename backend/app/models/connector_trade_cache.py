# -*- coding: utf-8 -*-
"""连接器上游详情缓存（如天天基金 ``trade_detail``）。

为什么必须落库缓存：上游单用户配额约 300 次/天，而一次全历史流水初始化需要
约 200 次 ``trade_detail``（每笔一条）。预览是用户反复查看的动作，不缓存等于
每次点预览都把当天配额打穿。已确认的详情是**终态事实**（确认份额/净值/日期
不会再变），缓存后重跑预览、跨日续拉都零调用成本。

只缓存上游成功返回的 ``trade_detail_result``；失败（如偶发「网络不给力」）也
落一条带时间的错误记录，供短 TTL 内避免重复撞同一个失败，不在本表承诺长期有效。

数据域：``user``（含个人交易明细，不落 market 库），登记见
``app.core.db_factory.DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import Column, DateTime, Integer, String, Text, UniqueConstraint

from app.core.database import Base, PrimaryKeyMixin


class ConnectorTradeCache(Base, PrimaryKeyMixin):
    """一条上游交易详情缓存（按 ``provider + trade_id`` 唯一，归属校验用 user_id）。"""

    __tablename__ = 'connector_trade_cache'
    __table_args__ = (UniqueConstraint('provider', 'trade_id', name='uq_connector_trade_cache'),)

    user_id = Column(Integer, nullable=False, index=True)
    provider = Column(String(30), nullable=False)
    trade_id = Column(String(80), nullable=False)
    trade_type = Column(String(20), nullable=False, default='')
    #: JSON：{"detail": {...} | null, "error": str}；解析失败按「无缓存」处理
    payload_json = Column(Text, nullable=False)
    fetched_at = Column(DateTime, nullable=False)
