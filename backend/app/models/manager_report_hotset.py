# -*- coding: utf-8 -*-
"""经理深度报告热集动态表（#4150，设计稿 §6）。

热集 = 关注度 ∩ 数据完备，**不按收益率排序**：按稳定性代理（规模/在管产品数/任职
年限）+ 数据完备度冷启动，有站内行为数据后叠加行为维度；每周重算动态表，不硬编码名单。

数据域：``market``（公开市场派生、无 user_id / family_id），登记见
``app.core.db_factory.DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import JSON, Column, DateTime, Float, String

from app.core.database import Base, PrimaryKeyMixin
from app.core.time_utils import now_shanghai


class ManagerReportHotset(Base, PrimaryKeyMixin):
    """一条 = 本周热集中的一位经理及其维度打分留痕。"""

    __tablename__ = 'manager_report_hotset'

    mgr_code = Column(String(30), nullable=False, unique=True, comment='经理编码（归一后的小写裸码）')
    week_key = Column(String(10), nullable=False, index=True, comment='周标识 YYYY-Www')
    score = Column(Float, nullable=False, comment='综合热度分（非收益率）')
    stability_score = Column(Float, nullable=False, comment='稳定性代理分（规模/产品数/任职年限）')
    completeness_score = Column(Float, nullable=False, comment='数据完备度分（事实缓存/持仓/净值覆盖）')
    behavior_score = Column(Float, nullable=False, default=0.0, comment='站内行为分（冷启动为 0）')
    reasons_json = Column(JSON, nullable=False, comment='各维度可解释明细')
    computed_at = Column(DateTime, nullable=False, default=now_shanghai, comment='最近一次重算时刻')
