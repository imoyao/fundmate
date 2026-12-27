# -*- coding: utf-8 -*-
"""经理深度报告交付快照（#4168 / P3，设计稿 §4 / §9.12）。

一份报告快照 = 事实包 + 叙事 + 序列的轻量 JSON 与内容哈希，**不存 1.2MB 内联
ECharts 的 HTML 全文**：按需由 :func:`render_snapshot_html` 确定性重渲染，
既避免 user 域被同一份 1.2MB 厂商脚本重复占满，又保证历史版本可跨设备回看、
可与上期对比、可多版本并列。

幂等键 ``(user_id, family_id, mgr_code, legs, audience, fact_fingerprint,
prompt_version, content_hash)``；按 ``user_id + family_id`` 严格隔离，
公开态与私人决策卡两档分存，绝不混读。

数据域：``user``（含 user_id / family_id），登记见
``app.core.db_factory.DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import JSON, Column, DateTime, Index, Integer, String, Text, UniqueConstraint

from app.core.database import Base, PrimaryKeyMixin
from app.core.time_utils import now_shanghai


class ManagerReportSnapshot(Base, PrimaryKeyMixin):
    """一条用户可回看的经理深度报告交付快照。"""

    __tablename__ = 'manager_report_snapshot'
    __table_args__ = (
        UniqueConstraint(
            'user_id',
            'family_id',
            'mgr_code',
            'legs',
            'audience',
            'fact_fingerprint',
            'prompt_version',
            'content_hash',
            name='uq_manager_report_snapshot_content',
        ),
        Index(
            'ix_manager_report_snapshot_history',
            'user_id',
            'family_id',
            'mgr_code',
            'created_at',
        ),
    )

    user_id = Column(Integer, nullable=False, comment='user.id；按用户隔离，绝不跨用户可读')
    family_id = Column(Integer, nullable=False, comment='家庭 id，随 user 域')
    mgr_code = Column(String(24), nullable=False, comment='managers.mgr_code')
    legs = Column(String(32), nullable=False, default='default', comment='因子腿预设 key')
    audience = Column(String(16), nullable=False, default='public', comment='public / private')
    fact_fingerprint = Column(String(64), nullable=False, comment='事实层指纹，事实变化即换快照')
    prompt_version = Column(String(16), nullable=False, comment='LM 判断层提示词版本；多版本对照主轴')
    contract_version = Column(String(8), nullable=False, default='', comment='叙事输出契约版本')
    model_source = Column(String(64), nullable=False, default='', comment='模型来源标识；未知留空不臆造')
    render_version = Column(String(16), nullable=False, default='html-2026-12-27', comment='渲染器口径版本')
    content_hash = Column(String(64), nullable=False, comment='事实+叙事+序列+渲染口径的 SHA-256')
    payload_json = Column(JSON, nullable=False, comment='轻量可重渲染载荷：{fact, series, narrative}')
    summary = Column(Text, nullable=False, default='', comment='总判断一句话，供历史列表与上期对比')
    key_numbers_json = Column(JSON, nullable=False, default=lambda: {}, comment='关键数字快照，供上期对比')
    html_bytes = Column(Integer, nullable=False, default=0, comment='当次渲染 HTML 字节数（仅记录，不入库）')
    created_at = Column(DateTime, nullable=False, default=now_shanghai, comment='快照生成时间')
    archived_media_id = Column(String(64), nullable=True, comment='用户主动归档到 IMA 后的 media_id')
    archived_kb_id = Column(String(128), nullable=True, comment='用户主动归档到的 IMA 目标库 id')
