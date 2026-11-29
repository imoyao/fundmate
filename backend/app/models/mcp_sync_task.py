# -*- coding: utf-8 -*-
"""同步任务表（异步化）：一行 = 一次正在/已经跑完的同步任务。

为什么独立成表，而不复用 ``mcp_sync_audits``：两者语义相反——
审计行是**不可变事实**（这次判成什么置信度、导没导入、用了哪个账户），只追加；
任务行是**可变状态**（running → success/error），要被反复 UPDATE。混成一行的话，
「审计可追溯」就有了被后续覆盖的风险，而审计恰恰是污染溯源的最后一道证据。
两张表也不用外键互指：任务跑完时审计行已由 ``run_sync`` 自己写好，谁也不必为谁
的存在负责——加一个恒为 NULL 的 ``audit_id`` 只会让人猜「为什么没填」。

为什么必须落库（不能只放进程内字典）：前端轮询是**跨请求**的，页面刷新/多标签
都要看到同一个状态；而且进程重启后留在 running 的行要能被读侧识别成超时
（见 ``services/mcp/sync_task`` 的 ``RUNNING_TTL_SECONDS`` 自愈）。

数据域：``user``（含 user_id），登记见 ``app.core.db_factory.DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text, text

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin

#: 任务状态：running 为进行中，success / error 为终态（终态不再变更）
STATUS_RUNNING = 'running'
STATUS_SUCCESS = 'success'
STATUS_ERROR = 'error'
TASK_STATUSES = (STATUS_RUNNING, STATUS_SUCCESS, STATUS_ERROR)


class McpSyncTask(Base, PrimaryKeyMixin, TimestampMixin):
    """一行 = 用户发起的一次异步同步（含进行中的）。"""

    __tablename__ = 'mcp_sync_tasks'

    #: 幂等的**硬约束**（不是优化）：同一账户最多只能有一条 running 任务。
    #: 应用层的「先查在跑的、没有就插」在两个独立事务之间留了窗口——两个请求完全
    #: 可能都读到空（双击、两个标签页、超时重试都是这个形态）。这条部分唯一索引
    #: 让第二个 INSERT 必然失败，再由 ``sync_task`` 捕获后重查复用，才真正幂等。
    #: 只约束 running：终态行可以有很多条（每次同步的审计事实），互不干扰。
    __table_args__ = (
        Index(
            'uq_mcp_sync_task_running_account',
            'user_id',
            'provider',
            'account_group',
            'upstream_account_id',
            unique=True,
            sqlite_where=text("status = 'running'"),
            postgresql_where=text("status = 'running'"),
        ),
    )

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
    #: worker 认领时间（CAS）：null = 还没被任何线程接管，非 null = 已认领。
    #: 同一个任务被重复 spawn 时，只有把 null 写成时间的那一个能执行——防「一次同步
    #: 调两次上游、写两行审计」。同时也是「跑没跑过」的观测点（区别于 created_at：
    #: 建行到起线程之间还有一小段排队）。
    started_at = Column(DateTime, nullable=True, comment='worker 认领时间')
    #: 结束时间（终态才有；running 时为空。naive 东八区墙钟，同 mcp_call_logs 口径）
    finished_at = Column(DateTime, nullable=True, comment='结束时间')
