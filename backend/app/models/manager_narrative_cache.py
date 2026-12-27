# -*- coding: utf-8 -*-
"""经理研究报告 LM 判断层叙事缓存（#4148，契约 §2）。

缓存键 ``(mgr_code, legs, fact_fingerprint, prompt_version)`` 与事实层
``manager_analysis_cache`` 彻底分离：改提示词只让叙事失效，不污染事实缓存、
不重复扣「首次分析」额度。``audience`` 不进键——一份完整叙事服务公开态与
私人决策卡两档，渲染前经 ``strip_for_audience`` 裁剪。

只缓存通过 QC 的叙事；QC 不过一律降级回事实层、不落缓存，不把坏输出冒充好结果。

数据域：``market``（无 user_id / family_id，与 ``manager_analysis_cache`` 同域同读者），
登记见 ``app.core.db_factory.DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import JSON, Column, DateTime, Index, String, UniqueConstraint

from app.core.database import Base, PrimaryKeyMixin
from app.core.time_utils import now_shanghai


class ManagerNarrativeCache(Base, PrimaryKeyMixin):
    """一条通过机器质检的 LM 判断层输出。"""

    __tablename__ = 'manager_narrative_cache'
    __table_args__ = (
        UniqueConstraint(
            'mgr_code',
            'legs',
            'fact_fingerprint',
            'prompt_version',
            name='uq_manager_narrative_cache_key',
        ),
        Index('ix_manager_narrative_mgr_time', 'mgr_code', 'computed_at'),
    )

    mgr_code = Column(String(24), nullable=False, comment='managers.mgr_code（归一后的小写裸码）')
    legs = Column(String(32), nullable=False, comment='因子腿预设 key')
    fact_fingerprint = Column(String(64), nullable=False, comment='事实层输入指纹（来自 manager_analysis_cache）')
    prompt_version = Column(String(16), nullable=False, comment='提示词/契约质检版本；改文案必须 bump')
    contract_version = Column(String(8), nullable=False, comment='输出契约版本（v1）')
    payload_json = Column(JSON, nullable=False, comment='通过 QC 的叙事 JSON（含代表作，渲染时按 audience 裁剪）')
    computed_at = Column(DateTime, nullable=False, default=now_shanghai, comment='生成时刻（LRU 淘汰依据）')
