# -*- coding: utf-8 -*-
"""经理深度报告异步生成任务表（#4150，设计稿 §5）。

一行 = 用户发起的一次报告生成（含进行中的）。复用 ``McpSyncTask`` 范式：
- **独立可变状态表**：阶段 ``facts_ready → enriching → drafting → qcing → ready / failed``；
  与不可变的叙事缓存 ``manager_narrative_cache`` 分离，缓存是事实结果、任务是过程状态。
- **部分唯一索引保证幂等**：同一 ``(user_id, mgr_code, legs, fact_fingerprint,
  prompt_version)`` 最多只有一条未终态任务，连点/双标签页必然复用同一行。
- **``started_at`` CAS 认领 + running TTL 自愈**：进程重启留下的孤儿不会永久挡住新任务。

数据域：``user``（含 user_id / family_id），登记见 ``app.core.db_factory.DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Index, Integer, String, text

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin

STATUS_FACTS_READY = 'facts_ready'
STATUS_ENRICHING = 'enriching'
STATUS_DRAFTING = 'drafting'
STATUS_QCING = 'qcing'
STATUS_READY = 'ready'
STATUS_FAILED = 'failed'

ACTIVE_STATUSES = (STATUS_FACTS_READY, STATUS_ENRICHING, STATUS_DRAFTING, STATUS_QCING)
TASK_STATUSES = ACTIVE_STATUSES + (STATUS_READY, STATUS_FAILED)

ACTIVE_WHERE = "status IN ('facts_ready', 'enriching', 'drafting', 'qcing')"


class ManagerReportTask(Base, PrimaryKeyMixin, TimestampMixin):
    """一行 = 一次异步报告生成（跨请求轮询读同一行）。"""

    __tablename__ = 'manager_report_task'
    __table_args__ = (
        Index(
            'uq_manager_report_task_active',
            'user_id',
            'mgr_code',
            'legs',
            'fact_fingerprint',
            'prompt_version',
            unique=True,
            sqlite_where=text(ACTIVE_WHERE),
            postgresql_where=text(ACTIVE_WHERE),
        ),
        Index('ix_manager_report_task_user_mgr', 'user_id', 'mgr_code', 'created_at'),
    )

    user_id = Column(
        Integer,
        ForeignKey('users.id', ondelete='CASCADE'),
        nullable=False,
        index=True,
        comment='发起用户（多用户隔离键）',
    )
    family_id = Column(Integer, nullable=False, index=True, comment='通知落点家庭（不跨库 join）')
    mgr_code = Column(String(30), nullable=False, comment='经理编码（归一后的小写裸码）')
    legs = Column(String(32), nullable=False, comment='因子腿预设 key')
    fact_fingerprint = Column(String(64), nullable=False, comment='事实层输入指纹')
    prompt_version = Column(String(16), nullable=False, comment='提示词版本')
    audience = Column(String(16), nullable=False, default='public', comment='渲染档位（仅 public）')
    status = Column(String(16), nullable=False, default=STATUS_FACTS_READY, comment='任务阶段')
    result_json = Column(JSON, nullable=True, comment='ready 时的叙事 JSON（轮询直读，免跨库 join）')
    error_message = Column(String(500), nullable=True, comment='失败原因（中文，已脱敏）')
    started_at = Column(DateTime, nullable=True, comment='worker CAS 认领时间')
    finished_at = Column(DateTime, nullable=True, comment='终态时间')
    notified_at = Column(DateTime, nullable=True, comment='就绪通知发出时间（每任务至多一次）')
