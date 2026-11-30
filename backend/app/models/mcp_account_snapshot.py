# -*- coding: utf-8 -*-
"""账户快照表（D140）：一次同步时上游报的账户级汇总，按天留存。

为什么必须单独一张表，而不是把「总资产」写进 ledger / positions：

1. 上游给的是**余额快照**（某时点的总资产 / 可用资金 / 总负债），本地账本记的是
   **流水累加**（#3135 份额不变量）。两者口径不同，直接把上游总资产贴到本地
   总资产上，等于让一次同步覆盖掉一整年的流水事实——这正是 #3304 被判「假导入」
   的那个坑，只是换了个字段。
2. 「可用资金」本地根本没有对应概念（不单独记现金），它只能作为**上游事实**存档，
   用来解释「为什么上游总资产比本地持仓市值多一截」。
3. 用户会不定期手动同步（账户详情页的同步入口），多次同步之间的差额本身是信息：
   外部资金进出、分红到账都会先在这里出现。按天一行才能看出趋势，覆盖式存储
   会把历史抹掉。

金额一律整数分（×100），与 ``asset_snapshots`` 同口径：上游是字符串小数，
浮点在跨表求和时会漂。唯一键 ``(user, provider, group, account_id, snapshot_date)``
让「同一天同步多次」幂等覆盖当天那一行（保留最后一次），跨天则各留一行。

数据域：``user``（含 user_id），登记见 ``app.core.db_factory.DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import Column, Date, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin

#: 快照来源：目前只有对账（同一次上游取数顺带存档），保留字段以便将来分渠道
SNAPSHOT_SOURCES = ('reconcile',)


class McpAccountSnapshot(Base, PrimaryKeyMixin, TimestampMixin):
    """一行 = 某上游账户在某个自然日最后一次同步时的账户级汇总。"""

    __tablename__ = 'mcp_account_snapshots'
    __table_args__ = (
        UniqueConstraint(
            'user_id',
            'provider',
            'account_group',
            'upstream_account_id',
            'snapshot_date',
            name='uq_mcp_account_snapshots_daily',
        ),
        Index('idx_mcp_account_snapshots_ledger_date', 'ledger_id', 'snapshot_date'),
    )

    user_id = Column(
        Integer,
        ForeignKey('users.id', ondelete='CASCADE'),
        nullable=False,
        index=True,
        comment='快照归属用户（多用户隔离键）',
    )
    provider = Column(String(50), nullable=False, comment='MCP provider 名')
    account_group = Column(String(30), nullable=False, comment='上游账户组键')
    upstream_account_id = Column(String(100), nullable=False, comment='上游账户 id')
    ledger_id = Column(
        Integer,
        ForeignKey('ledgers.id', ondelete='SET NULL'),
        nullable=True,
        comment='同步落点账本（账本删除后保留快照，故 SET NULL）',
    )
    snapshot_date = Column(Date, nullable=False, comment='自然日（东八区，按天去重键）')
    as_of = Column(DateTime, nullable=False, comment='同步时刻（东八区墙钟）')
    # ── 上游侧（全部可空：上游缺字段就是缺，不补 0 冒充「零资产」）──
    available_funds_cents = Column(Integer, nullable=True, comment='可用资金（分）')
    total_market_value_cents = Column(Integer, nullable=True, comment='持仓总市值（分）')
    total_asset_cents = Column(Integer, nullable=True, comment='账户总资产（分）')
    total_liability_cents = Column(Integer, nullable=True, comment='总负债（分）')
    # ── 本地侧（同步那一刻的对照值，事后本地变了也不回写）──
    local_market_value_cents = Column(Integer, nullable=True, comment='本地持仓市值（分）')
    local_position_count = Column(Integer, nullable=True, comment='本地持仓笔数（份额>0）')
    #: high / low（沿用对账置信度，便于读侧区分「可信快照」与「可能需要人确认」）
    confidence = Column(String(10), nullable=True, comment='当次对账置信度')
    source = Column(String(30), nullable=False, default='reconcile', comment='快照来源')

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return (
            f'<McpAccountSnapshot {self.provider}:{self.account_group}:{self.upstream_account_id}@{self.snapshot_date}>'
        )
