# -*- coding: utf-8 -*-
"""统一对账框架三表模型（#1232 §8.1 / P1）。

- discrepancies：活跃差异（按业务键 upsert，非按 run 重建，is_permanent 逃生舱挂行）。
- reconciliation_runs：对账运行记录（历史与摘要，幂等可重跑）。
- adjustment_logs：审计日志（仅用户主动操作；系统自动行为不写，§5.5）。

四表均含 family_id → user 域，须在 db_factory.DATA_DOMAIN_REGISTRY 登记。
"""

from sqlalchemy import Boolean, Column, Date, DateTime, Index, Integer, String, Text, UniqueConstraint

from app.core.database import Base, FamilyScopedMixin, PrimaryKeyMixin, TimestampMixin


class ReconciliationDiscrepancy(Base, PrimaryKeyMixin, TimestampMixin, FamilyScopedMixin):
    """活跃对账差异（按业务键 upsert，非按 run 重建）。

    差异是持续状态（没解决就一直存在）；is_permanent 永久忽略挂在本行，
    否则下期 run 重建会丢失（设计文档 §8.1）。
    """

    __tablename__ = 'discrepancies'

    domain = Column(String(2), nullable=False, comment='对账域: A|B|C')
    ledger_id = Column(Integer, nullable=False, comment='账户ID')
    symbol = Column(String(30), nullable=False, comment='资产代码')
    discrepancy_type = Column(String(20), nullable=False, comment='差异类型: quantity|cost|cash|orphan')
    expected_value = Column(Integer, nullable=True, comment='理论值（分/最小单位，按类型口径）')
    actual_value = Column(Integer, nullable=True, comment='实际值')
    diff = Column(Integer, nullable=True, comment='差值 = actual - expected（正数=实际多于理论）')
    status = Column(String(20), default='pending', comment='pending|cleared|ignored')
    is_permanent = Column(Boolean, default=False, comment='永久忽略逃生舱')
    ignored_reason = Column(Text, nullable=True, comment='忽略原因')
    ignored_at = Column(DateTime, nullable=True, comment='忽略时间')
    ignored_by = Column(Integer, nullable=True, comment='操作用户ID')
    last_run_id = Column(Integer, nullable=True, comment='最近一次 run ID')
    first_detected_at = Column(DateTime, nullable=True, comment='首次发现时间')

    __table_args__ = (
        # 业务键唯一：同一域+账户+标的+差异类型只保留一条活跃记录（upsert 定位）
        UniqueConstraint(
            'family_id',
            'domain',
            'ledger_id',
            'symbol',
            'discrepancy_type',
            name='uq_discrepancies_business_key',
        ),
        # 查询加速：按域 + 状态筛
        Index('idx_discrepancies_family_status', 'family_id', 'status'),
        Index('idx_discrepancies_domain', 'family_id', 'domain'),
    )


class ReconciliationRun(Base, PrimaryKeyMixin, TimestampMixin, FamilyScopedMixin):
    """对账运行记录（历史与摘要，幂等可重跑）。"""

    __tablename__ = 'reconciliation_runs'

    domain = Column(String(2), nullable=False, comment='对账域: A|B|C')
    data_date = Column(Date, nullable=True, comment='数据日期（快照/导入日）')
    started_at = Column(DateTime, nullable=True, comment='开始时间')
    finished_at = Column(DateTime, nullable=True, comment='结束时间')
    triggered_by = Column(
        String(20),
        nullable=True,
        comment='manual|import|schedule；import 含「导入完成后自动触发」（域C）；'
        'schedule 为未来扩展保留，当前未实现（项目无队列基础设施）',
    )
    summary_json = Column(Text, nullable=True, comment='pending/cleared/ignored 计数')

    __table_args__ = (
        Index('idx_runs_family_domain', 'family_id', 'domain'),
        Index('idx_runs_started_at', 'family_id', 'started_at'),
    )


class GhostDuplicateIgnore(Base, PrimaryKeyMixin, TimestampMixin, FamilyScopedMixin):
    """跨账本重复交易（「幽灵重复」）的忽略记录（域 D，#2151）。

    WHY 单独一张表而不是复用 `discrepancies`：
    - 域 D 的行是**一组**跨账本重复（一个指纹对应 N 条流水、≥2 个账本），
      而 `discrepancies` 的业务键唯一约束是 `(family_id, domain, ledger_id, symbol,
      discrepancy_type)`——按「单个账本 + 标的」定位。若把组塞进去，要么一个组占 N 行
      （去重逻辑分裂）、要么 `ledger_id` 填伪值（唯一约束语义被污染）。
    - 且域 D 的扫描是**实时派生**（`summary_service.scan_cross_ledger_duplicates` 现算），
      没有「本期 run 重建」这一步，不需要 `discrepancies` 的状态机（pending/cleared）。

    因此本表**只存「忽略」这一个事实**：扫描结果减去本表已忽略的指纹，即为对用户可见的组。
    `fingerprint` 由 `services.ghost.ghost_duplicate_service.build_fingerprint` 生成，
    含账本集合 → 「忽略了 2 家，第 3 家又导入」会得到新指纹，不会被旧忽略静默吞掉。
    """

    __tablename__ = 'ghost_duplicate_ignores'

    fingerprint = Column(
        String(64), nullable=False, comment='组指纹（sha256，含 confirm_date/身份/txn_type/金额/账本集合）'
    )
    ignored_reason = Column(Text, nullable=True, comment='忽略原因')
    ignored_at = Column(DateTime, nullable=True, comment='忽略时间')
    ignored_by = Column(Integer, nullable=True, comment='操作用户ID')
    # 建卡时快照的组摘要，供「已忽略清单」在扫描结果变化后仍能解释「当初忽略的是什么」
    snapshot_json = Column(Text, nullable=True, comment='忽略时的组快照(JSON)')

    __table_args__ = (
        # 同一家庭内一个指纹只有一条忽略记录（ignore 幂等；撤销 = 删行，故无状态列）
        UniqueConstraint('family_id', 'fingerprint', name='uq_ghost_dup_ignore_fingerprint'),
        Index('idx_ghost_dup_ignore_family', 'family_id', 'created_at'),
    )


class BondConversionIgnore(Base, PrimaryKeyMixin, TimestampMixin, FamilyScopedMixin):
    """「这一对不是转股，别再提示」的用户确认记录（#3644）。

    WHY 单独一张表，而不是复用 `discrepancies` / `ghost_duplicate_ignores`：

    - 转股候选是**实时派生**的（`services.bond.bond_conversion_candidates` 现扫同日
      `withdraw` + `deposit`，再逐对跑 `plan_carryover`），没有「本期 run 重建」这一步，
      `discrepancies` 的业务键（按账本 + 标的 + 差异类型）与 pending/cleared 状态机都用不上；
    - `ghost_duplicate_ignores` 的键是**内容指纹**（金额 / 账本集合参与哈希），
      而这里的幂等键必须是**两条腿的流水身份**：用户说的是「这一对业务不是转股」，
      它不会因为后来金额被修正、或者均价被补录就变成转股。

    撤销 = 删行（与 `GhostDuplicateIgnore` / `DividendTaxAck` 同形态，不引入状态列）。
    """

    __tablename__ = 'bond_conversion_ignores'

    pair_key = Column(String(64), nullable=False, comment='两腿有序对：bond_id:stock_id')
    ignored_reason = Column(Text, nullable=True, comment='忽略原因')
    ignored_at = Column(DateTime, nullable=True, comment='忽略时间')
    ignored_by = Column(Integer, nullable=True, comment='操作用户ID')
    # 建记录时快照的候选摘要，供「已忽略清单」在流水变动后仍能解释「当初忽略的是什么」
    snapshot_json = Column(Text, nullable=True, comment='忽略时的候选快照(JSON)')

    __table_args__ = (
        # 同一家庭内一对流水只有一条忽略记录（ignore 幂等；撤销 = 删行，故无状态列）
        UniqueConstraint('family_id', 'pair_key', name='uq_bond_conversion_ignore_pair'),
        Index('idx_bond_conversion_ignore_family', 'family_id', 'created_at'),
    )


class DividendTaxAck(Base, PrimaryKeyMixin, TimestampMixin, FamilyScopedMixin):
    """「这笔分红确实没有税，别再提醒」的用户确认记录（域 E，2026-11-08）。

    WHY 单独一张表，而不是复用 `discrepancies` 或 `notifications`：

    - 域 E 的行是**实时派生**（`services.dividend.dividend_tax_service` 现算），没有「本期 run
      重建」这一步，`discrepancies` 的业务键与状态机都用不上；硬塞还会造出一列假的
      「应有税额」——那正是域 E 刻意不做的事。
    - 「用户看过通知」不等于「账务上确认无需记账」：通知会被清理、会按新 dedup_key
      重发，而这条确认必须在**每一次扫描**时稳定生效，否则提醒去而复返，用户就不再信它。

    粒度与派生键一致：`(symbol, account_name, dividend_on)` 唯一确定一笔现金分红
    （与 `PendingTaxItem` 的 dedup_key 同源），故确认后同一笔不会再冒出来。
    撤销 = 删行（与 `GhostDuplicateIgnore` 同形态，不引入状态列）。
    """

    __tablename__ = 'dividend_tax_acks'

    symbol = Column(String(30), nullable=False, comment='标的代码（与流水的 symbol 同口径）')
    account_name = Column(String(100), nullable=False, default='', comment='账户名；空串代表未归账户')
    dividend_on = Column(Date, nullable=False, comment='分红确认日（这笔分红的身份之一）')
    reason = Column(Text, nullable=True, comment='用户填写的确认原因（可空）')

    __table_args__ = (
        # 同一笔分红只有一条确认（确认幂等；撤销 = 删行，故无状态列）
        UniqueConstraint('family_id', 'symbol', 'account_name', 'dividend_on', name='uq_dividend_tax_ack'),
        Index('idx_dividend_tax_ack_family', 'family_id', 'dividend_on'),
    )


class AdjustmentLog(Base, PrimaryKeyMixin, TimestampMixin, FamilyScopedMixin):
    """审计日志（仅用户主动操作，§5.5）。

    action 语义：ignore_temporary / ignore_permanent / unignore / supplement / adjust / cover。
    """

    __tablename__ = 'adjustment_logs'

    run_id = Column(Integer, nullable=True, comment='关联 run ID')
    discrepancy_id = Column(Integer, nullable=True, comment='关联差异 ID')
    action = Column(
        String(30), nullable=False, comment='ignore_temporary|ignore_permanent|unignore|supplement|adjust|cover'
    )
    before_json = Column(Text, nullable=True, comment='操作前快照(JSON)')
    after_json = Column(Text, nullable=True, comment='操作后快照(JSON)')
    reason = Column(Text, nullable=True, comment='用户填写的操作原因')
    operator = Column(Integer, nullable=True, comment='操作用户ID')

    __table_args__ = (
        Index('idx_adjustment_logs_family', 'family_id', 'created_at'),
        Index('idx_adjustment_logs_disc', 'discrepancy_id'),
        Index('idx_adjustment_logs_run', 'run_id'),
    )
