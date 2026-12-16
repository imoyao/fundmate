# -*- coding: utf-8 -*-
"""流水预览任务表（异步化）：一行 = 一次正在/已经跑完的「拉流水预览」。

为什么独立成表，而不复用 ``mcp_sync_tasks``：两者跑的东西不同——对账任务跑
``run_reconcile``（改绑定、写审计），预览任务跑 ``preview_connector_flows``（只读、
产出勾选行），而且**预览比取数慢得多**（天天基金详情：120 条 × 0.6s ≈ 70s，
对账 10~35s）。共表就得给 result_json 塞两种结构、让唯一索引容忍两种业务键，
反而把两条已经各自稳定的链路搅在一起。

为什么必须落库（不能只放进程内字典）：前端轮询跨请求，页面刷新/多标签要看到同一
状态；进程重启后留在 running 的行要能被读侧识别成超时（见
``services/importer/flow_preview_task`` 的 ``RUNNING_TTL_SECONDS`` 自愈）。

进度两列 ``progress_done`` / ``progress_total`` 是本次的新增：worker 在客户端拉详情
时逐条回调写回（节流，非逐条），前端据此显示「已拉取 N / M 条」——这正是同步接口
做不到的那截可见性。

数据域：``user``（含 user_id），登记见 ``app.core.db_factory.DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text, text

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin

#: 与 mcp_sync_tasks 对齐的三态：running → success / error（终态不再变更）
STATUS_RUNNING = 'running'
STATUS_SUCCESS = 'success'
STATUS_ERROR = 'error'
TASK_STATUSES = (STATUS_RUNNING, STATUS_SUCCESS, STATUS_ERROR)


class McpFlowPreviewTask(Base, PrimaryKeyMixin, TimestampMixin):
    """一行 = 用户发起的一次异步流水预览（含进行中的）。"""

    __tablename__ = 'mcp_flow_preview_tasks'

    #: 同账户（用户 + provider + 组 + 上游 id）最多一条 running：双击/超时重试复用
    #: 同一任务，不重复打上游（配额 300/天，重复拉取是真金白银的消耗）。与对账任务
    #: 分表后，两条链路各自独立去重，互不占用对方的唯一索引。
    __table_args__ = (
        Index(
            'uq_mcp_flow_preview_running_account',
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
        comment='发起预览的用户（多用户隔离键）',
    )
    provider = Column(String(50), nullable=False, comment='连接器 provider 名（如 ttfund）')
    account_group = Column(String(30), nullable=False, comment='账户组键')
    upstream_account_id = Column(String(100), nullable=False, comment='上游账户 id')
    ledger_id = Column(
        Integer,
        ForeignKey('ledgers.id', ondelete='SET NULL'),
        nullable=True,
        index=True,
        comment='落点本地账本',
    )
    #: 预览请求原样落库，worker 线程里重放（不在请求上下文里持有参数）
    mode = Column(String(10), nullable=False, default='history', comment='预览模式')
    account_name = Column(String(100), nullable=True, comment='账户显示名（落库行文本）')
    as_of = Column(String(10), nullable=True, comment='截止日 YYYY-MM-DD')
    start = Column(String(10), nullable=True, comment='起始日（含）')
    end = Column(String(10), nullable=True, comment='结束日（含）')

    status = Column(String(10), nullable=False, default=STATUS_RUNNING, comment='任务状态')
    #: 拉取进度（详情条数）。total 由 fetch_trades 后确定，done 由 load_details 回调递增；
    #: 两者都是「本次实际拉取」口径，缓存命中的不计入（用户感知不到等待）。
    progress_done = Column(Integer, nullable=False, default=0, comment='已拉取详情条数')
    progress_total = Column(Integer, nullable=False, default=0, comment='待拉取详情总数')
    #: 成功时的预览结果（与 preview_connector_flows 返回同构，前端结果页直接消费）
    result_json = Column(Text, nullable=True, comment='预览结果 JSON')
    error_message = Column(String(500), nullable=True, comment='失败原因（中文，可直接展示）')
    started_at = Column(DateTime, nullable=True, comment='worker 认领时间（CAS）')
    finished_at = Column(DateTime, nullable=True, comment='结束时间')
