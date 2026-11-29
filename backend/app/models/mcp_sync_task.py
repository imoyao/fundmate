# -*- coding: utf-8 -*-
"""同步任务表（异步化）：一行 = 一次正在/已经跑完的同步任务。

为什么独立成表，而不复用 ``mcp_sync_audits``：两者语义相反——
审计行是**不可变事实**（这次判成什么置信度、导没导入、用了哪个账户），只追加；
任务行是**可变状态**（running → success/error），要被反复 UPDATE。混成一行的话，
「审计可追溯」就有了被后续覆盖的风险，而审计恰恰是污染溯源的最后一道证据。
``audit_id`` 只做单向关联（任务完成时回填），审计行不反向依赖任务的生命周期。

为什么必须落库（不能只放进程内字典）：前端轮询是**跨请求**的，页面刷新/多标签
都要看到同一个状态；而且进程重启后留在 running 的行要能被读侧识别成超时
（见 ``services/mcp/sync_task`` 的 ``RUNNING_TTL_SECONDS`` 自愈）。

数据域：``user``（含 user_id），登记见 ``app.core.db_factory.DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin

#: 任务状态：running 为进行中，success / error 为终态（终态不再变更）
STATUS_RUNNING = 'running'
STATUS_SUCCESS = 'success'
STATUS_ERROR = 'error'
TASK_STATUSES = (STATUS_RUNNING, STATUS_SUCCESS, STATUS_ERROR)


class McpSyncTask(Base, PrimaryKeyMixin, TimestampMixin):
    """一行 = 用户发起的一次异步同步（含进行中的）。"""

    __tablename__ = 'mcp_sync_tasks'

    user_id = Column(
        Integer,
        ForeignKey('users.id', ondelete='CASCADE'),
        nullable=False,
        index=True,
        comment='发起同步的用户（多用户隔离键）',
    )
    provider = Column(String(50), nullable=False, comment='MCP provider 名')
    #: 所选账户（一次一个）：组键是上游五组原文，id 是上游账户 id
    account_group = Column(String(30), nullable=False, comment='账户组键（上游五组之一）')
    upstream_account_id = Column(String(100), nullable=False, comment='上游账户 id')
    ledger_id = Column(
        Integer,
        ForeignKey('ledgers.id', ondelete='SET NULL'),
        nullable=True,
        index=True,
        comment='落点本地账本（同步即绑定）',
    )
    #: 低置信仍要导入（用户在结果页二次确认后重发）
    force = Column(Boolean, nullable=False, default=False, comment='低置信强制导入')
    #: running / success / error
    status = Column(String(10), nullable=False, default=STATUS_RUNNING, comment='任务状态')
    #: 成功时的同步结果（与 run_sync 返回同构，前端结果页直接消费）
    result_json = Column(Text, nullable=True, comment='同步结果 JSON')
    #: 失败时给用户看的中文原因（已脱敏，不透传上游报文）
    error_message = Column(String(500), nullable=True, comment='失败原因（中文，可直接展示）')
    #: 对应审计行（完成时回填；审计行本身不受任务状态影响）
    audit_id = Column(Integer, nullable=True, index=True, comment='关联的同步审计行 id')
    #: 结束时间（终态才有；running 时为空。naive 东八区墙钟，同 mcp_call_logs 口径）
    finished_at = Column(DateTime, nullable=True, comment='结束时间')
