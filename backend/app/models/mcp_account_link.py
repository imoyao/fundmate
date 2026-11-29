# -*- coding: utf-8 -*-
"""MCP 账户绑定表（#3315 阶段②）：上游账户 ↔ 本地账本的持久关联。

为什么必须持久化：同步向导每次手选账户是交互债，且「拉到的数据对到本地
哪个账本」没有载体就只能靠用户每次口述。绑定一次后，后续同步自动预选、
差异报告（阶段③）与流水草案（阶段④）都以此为锚。

权威方向（``authority``）在绑定时按账户组默认推导，阶段④直接读字段：
- 自动账户（证券 / 两融 / 爱基金客户号）：真实交易在上游 → ``upstream``；
- 手动账户（手工券商 / 手工基金）：数据本身手工建、本地可能记得更细 → ``local``。

数据域：``user``（含 user_id），登记见 ``app.core.db_factory.DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import Column, ForeignKey, Integer, String, UniqueConstraint

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin

#: 权威方向（绑定即定，阶段④读）：upstream = 上游为准；local = 本地为准
AUTHORITIES = ('upstream', 'local')


class McpAccountLink(Base, PrimaryKeyMixin, TimestampMixin):
    """一行 = 一个上游账户在本地账本里的落点。

    同一上游账户重复绑定按唯一键 **upsert**（改绑 = 覆盖 ledger_id / authority），
    不报错——绑定是用户意图的当前态，不是历史事实（历史在同步审计里）。
    """

    __tablename__ = 'mcp_account_links'
    __table_args__ = (
        UniqueConstraint(
            'user_id',
            'provider',
            'account_group',
            'upstream_account_id',
            name='uq_mcp_account_links_identity',
        ),
    )

    user_id = Column(
        Integer,
        ForeignKey('users.id', ondelete='CASCADE'),
        nullable=False,
        index=True,
        comment='绑定归属用户（多用户隔离键）',
    )
    provider = Column(String(50), nullable=False, comment='MCP provider 名（tzzb 等）')
    #: 账户组键（上游原文：fund_key / rzrq_fund_key / manual_id / fund_id / cust_id）
    account_group = Column(String(30), nullable=False, comment='上游账户组键')
    #: 上游账户 id（字符串形态，与账户发现返回一致）
    upstream_account_id = Column(String(100), nullable=False, comment='上游账户 id')
    ledger_id = Column(
        Integer,
        ForeignKey('ledgers.id', ondelete='CASCADE'),
        nullable=False,
        comment='落点本地账本（同步数据对齐的归属）',
    )
    #: upstream / local（按组默认推导，见模块 docstring）
    authority = Column(String(10), nullable=False, comment='权威方向')

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return (
            f'<McpAccountLink {self.provider}:{self.account_group}'
            f':{self.upstream_account_id} → ledger {self.ledger_id} ({self.authority})>'
        )
