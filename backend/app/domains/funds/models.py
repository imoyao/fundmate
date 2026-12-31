# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/5/11 19:31
# File : models.py
"""场外基金元数据模型"""

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import relationship

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin
from app.core.db_utils import SafeNumeric
from app.core.time_utils import now_shanghai


class FundCompany(Base, PrimaryKeyMixin, TimestampMixin):
    """基金公司主数据（**唯一可写表**，简称/全称同表双字段）。

    命名约定（与 `Fund` 一致）：
    - `name`：简称，如「易方达基金」——**界面默认显示这个**；
    - `full_name`：权威全称，如「易方达基金管理有限公司」——详情页/核对用。

    为什么要两个字段而不是两行：2026-09-10 实测库里存在 8 组「简称一行 + 全称一行」
    的重复实体（如 `华安基金` 与 `华安基金管理有限公司` 各占一行），同一家公司的
    经理被分裂挂到两行（招商基金 103 + 9）。**同一法人主体只能有一行**，
    全称是这一行的属性，不是另一行。

    单一写者原则（防跨源漂移，每个字段只有一个同步任务有写权）：
    - `code` / `name` / `scale` ← 东财链路（`company_resolver` 解析 code，
      `fund_detail_enrich_job` / 基金列表任务写名与规模）；
    - `full_name` / `register_addr` / `office_addr` / `website` / `phone` /
      `is_active` ← 仅 AMAC 名录任务（`amac_institution_job`）写。

    历史：曾另有 `fund_management_companies`（user 域）表达同一概念——实测零读者、
    零外键、零接口，2026-09-10 合并入本表后删除（见 `docs/spec/decisions.md`）。
    """

    __tablename__ = 'fund_companies'

    code = Column(String(20), unique=True, nullable=False, comment='公司编码（东财 jjjz_gs，8 位）')
    name = Column(String(60), nullable=False, comment='简称（界面默认显示）')
    full_name = Column(String(100), comment='权威全称（AMAC 公示）')
    scale = Column(Float, comment='管理规模(亿)')
    # ── 以下 5 列仅 AMAC 名录任务写（原 fund_management_companies 表字段，合并而来）──
    register_addr = Column(String(200), comment='注册地址（AMAC 公示）')
    office_addr = Column(String(200), comment='办公地址（AMAC 公示）')
    website = Column(String(200), comment='官网（AMAC 公示）')
    phone = Column(String(100), comment='客服电话（AMAC 公示）')
    is_active = Column(Boolean, default=True, server_default=text('1'), comment='是否在 AMAC 基金管理人公示名单内')


class FundVariety(Base, PrimaryKeyMixin):
    __tablename__ = 'fund_varieties'

    name = Column(String(50), unique=True, nullable=False, comment='大类名称')
    fund_types = relationship('FundType', back_populates='variety')


class FundType(Base, PrimaryKeyMixin):
    __tablename__ = 'fund_types'

    name = Column(String(50), unique=True, nullable=False, comment='类型名称')
    variety_id = Column(Integer, ForeignKey('fund_varieties.id'), comment='所属大类')
    variety = relationship('FundVariety', back_populates='fund_types')


class FundSaleOrg(Base, PrimaryKeyMixin):
    __tablename__ = 'fund_sales_orgs'

    org_id = Column(Integer, unique=True, comment='机构编号')
    name = Column(String(100), comment='机构名称')
    known_name = Column(String(50), comment='常用简称')


class Manager(Base, PrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'managers'

    mgr_code = Column(String(30), unique=True, comment='管理人编码')
    name = Column(String(60), nullable=False, comment='姓名')
    mgr_type = Column(String(20), default='fund_manager', comment='类型: fund_manager, portfolio_manager, individual')
    company_id = Column(Integer, ForeignKey('fund_companies.id'), comment='所属公司')
    appointment_date = Column(Date, comment='任职起始日')
    sum_scale = Column(Float, comment='管理资产规模(亿)')
    best_return = Column(Float, comment='最佳回报(%)')
    avatar_url = Column(String(300))
    em_manager_id = Column(
        String(32),
        nullable=True,
        comment='天天基金官方经理 ID（fund.eastmoney.com/manager/{id}.html）；同名天然区分，仅现任有',
    )
    person_id = Column(
        Integer,
        ForeignKey('manager_persons.id'),
        nullable=True,
        comment='自然人身份（#4197）；NULL = 同名候选待确认，不自动合并',
    )

    company = relationship('FundCompany', foreign_keys=[company_id])
    funds = relationship('Fund', secondary='fund_managers', back_populates='managers')


class Fund(Base, PrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'funds'

    fund_code = Column(String(6), unique=True, nullable=False, comment='基金代码')
    name = Column(String(80), nullable=False, comment='简称')
    full_name = Column(String(100), comment='全称')
    pinyin_abbr = Column(String(30), comment='拼音缩写')
    pinyin_full = Column(String(80), comment='拼音全称')
    fund_type_id = Column(Integer, ForeignKey('fund_types.id'), comment='基金小类')
    fund_variety_id = Column(Integer, ForeignKey('fund_varieties.id'), comment='基金大类')
    company_id = Column(Integer, ForeignKey('fund_companies.id'), comment='基金公司')
    # ── #1286 品种差异化维度：基金规模 / 近似股票仓位 ──
    # 回填见 FundScaleSyncJob（全市场一次拉取）与 FundPositionSyncJob（逐只，仅核心池）
    # （2026-09-11 起由原 FundMetaSyncJob 拆分，见 #1403：逐只抓取必须按目标池限量）
    # 精度说明（PR #1358 review）：虽为市场参照估算字段（非用户记账链路），
    # 仍按份额/金额精度规范用 SafeNumeric，避免 Float 精度漂移。
    scale = Column(SafeNumeric(20, 6), comment='基金规模估算(亿元)=最近总份额×单位净值，来源 fund_scale_open_sina')
    recent_shares = Column(SafeNumeric(20, 4), comment='最近总份额(份)，来源 fund_scale_open_sina')
    # 口径（#870 修正）：改取**行业配置合计**（由 fund_industry_allocs 派生），不再取「前十大重仓之和」。
    # 为什么改：前十大只是季报/半年报里的前 10 名求和，对分散型基金系统性低估——实测
    # 005827 前十大 38.95% vs 全量 76.43%（偏差 −37.5pp）、000001 −36.2pp；且季报期只有
    # 前十大，与半年报口径不可比。而证监会要求季报**也**披露行业分类比例，故行业配置合计
    # 在任何报告期都是全量口径，且与持仓全量合计交叉吻合到小数点后两位
    # （110022: 87.18% vs 87.19%；005827: 76.42% vs 76.43%）。
    # 无源数据时**不覆盖**原值（明细是源、标量是派生，无源即不派生）。
    equity_position = Column(
        SafeNumeric(5, 2), comment='近似股票仓位(%)=行业配置合计，来源 fund_portfolio_industry_allocs（全量口径）'
    )
    equity_position_period = Column(String(8), comment='上述仓位对应的报告期，如 2026Q2（口径与版本留痕）')
    # ── #2478 风格箱维度：当前主导风格（派生标量，明细是 FundStyleExposure）──
    # 口径 = FundStyleExposure 最新 stat_date 时点暴露值最大的风格名（上游原文，
    # 如 '大盘成长' / '固收风格'）。同 equity_position 的「无源即不派生」：
    # 抓不到风格箱的基金保持 NULL，不用 '未知' 或旧值冒充新值。
    # QDII 不适用：韭圈儿对海外资产映射存疑（270042 纳指100 实测固收风格 81.28，
    # 见 fund_style_tag_feasibility.md §4），筛选场景应排除 QDII 后使用本字段。
    dominant_style = Column(String(20), comment='当前主导风格（韭圈儿风格箱暴露值最大项，上游原文）')
    style_period = Column(String(10), comment='上述主导风格对应的时点，如 2026-10-16（口径与版本留痕）')
    # ── #1440 晨星星级评级（当期值，3 年期口径）──
    # 数据源：东财评级总汇页 fundrating.html（晨星授权、东财聚合展示），job 为
    # FundRatingSyncJob。口径坐实：三家机构专页反证字段顺序（pos14=晨星）+
    # 晨星官方 MCP starRatingDetails ratingPeriod=36；探针对账 000001/110011/161725
    # 逐只一致。存储为当期值列而非快照表（D1：无消费者即无历史需求，delta 含义
    # 在写入期已定格）；空=无评级（货基/新基金常态，见 migrations 同名校验）。
    morningstar_rating = Column(SmallInteger, comment='晨星星级评级 1-5（3年期口径，东财评级总汇页），空=无评级')
    morningstar_rating_delta = Column(SmallInteger, comment='晨星评级较上期变化（-4~4，如 000001=-1 降一星），空=未知')
    morningstar_rating_asof = Column(Date, comment='评级数据快照日期（东财页当日），供前端标注时效')
    risk_level = Column(Integer, comment='风险等级 1-5')
    is_fe_charge = Column(Boolean, default=False, comment='前端收费')
    benchmark = Column(String(200), comment='业绩比较基准')
    create_time = Column(Date, comment='成立日期')
    symbol_prefix = Column(String(10), comment='代码前缀')
    is_active = Column(Boolean, default=True, server_default=text('1'), comment='是否参与净值同步')
    last_nav_check = Column(DateTime, comment='最后一次净值检查时间')
    nav_fail_count = Column(Integer, default=0, comment='连续获取净值失败次数')

    fund_type = relationship('FundType', foreign_keys=[fund_type_id])
    variety = relationship('FundVariety', foreign_keys=[fund_variety_id])
    company = relationship('FundCompany', foreign_keys=[company_id])
    managers = relationship('Manager', secondary='fund_managers', back_populates='funds')
    daily_worth = relationship('DailyWorth', back_populates='fund', order_by='DailyWorth.date.desc()')
    money_fund_daily_worth = relationship(
        'MoneyFundDailyWorth', back_populates='fund', order_by='MoneyFundDailyWorth.date.desc()'
    )


class FundManager(Base, PrimaryKeyMixin):
    """基金-经理**关联**：只表达「谁在管谁」（#2239 拆分后）。

    ## 为什么拆成两张表（#2239）

    本表原先同时承担「关联存在性」与「任职时间」两个职责，且**没有**
    ``(fund_id, mgr_id)`` 唯一约束。后果（真实库实测，#2239 卡内有数）：

    - ``fund_managers`` 69,684 行里只有 34,846 个唯一 ``(fund_id, mgr_id)`` 组合
      —— 几乎每行重复一份，且每次同步都会再写一遍（表持续膨胀，IO/存储白耗）；
    - ``start_date`` / ``end_date`` 填充率恒为 0%，前端「任职起止」永远是「—」；
    - 同一经理**多次任职同一基金**这种真实场景根本表达不了（一行一格）。

    #2229 只在**结果层**去重（``SELECT DISTINCT`` / 应用层过滤），表本身照旧膨胀，
    且任何写入路径漏做去重都会静默产生重复行 —— 根因是**表结构**，不是查询写法。
    故此处：关联归本表（带唯一约束），任期归 :class:`ManagerTenure`。

    ## 唯一约束是这套改造的**承重墙**

    ``uq_fund_managers_fund_mgr`` 是幂等的**数据库层**保证：写侧可以直接用
    ``INSERT OR IGNORE`` / ``ON CONFLICT DO NOTHING``（见
    ``sync/jobs/fund_manager_job``），不必再靠「先查已有、再过滤」的应用层两步法
    ——后者在并发或分批边界上仍会漏，且每次都多一轮查询。

    存量库由 :func:`app.core.migrations.migrate_fund_managers_split_tenures`
    整表重建补齐（SQLite 不支持给已存在的表加约束，只能「建新表→拷贝→删旧→改名」）。
    """

    __tablename__ = 'fund_managers'
    __table_args__ = (UniqueConstraint('fund_id', 'mgr_id', name='uq_fund_managers_fund_mgr'),)

    fund_id = Column(Integer, ForeignKey('funds.id'), nullable=False)
    mgr_id = Column(Integer, ForeignKey('managers.id'), nullable=False)
    is_classic = Column(Boolean, default=False, comment='代表作品')


class ManagerTenure(Base, PrimaryKeyMixin, TimestampMixin):
    """基金经理**任期分段**（#2239 从 ``fund_managers`` 拆出）。

    ## 语义

    一段任期 = 「某经理在某基金的某段时间内在任」。同一 ``(fund_id, mgr_id)``
    **允许多段**（张坤在 005827 就有两段，见 ``adapters/manager_tenure.find_tenure``），
    这是拆表的核心收益：原表一行一格，表达能力上就写不下「两进两出」。

    ## 字段口径

    - ``start_date`` 非空、``end_date`` 可空：**NULL 表示仍在任**。展示层据此判在任
      （``manager_profile._managed_funds`` 的 ``is_active``），所以**不要**用「未来的
      end_date」或占位日期表示在任 —— 那会让「卸任日」这个词失去意义；
    - ``current`` 标记**当前在任段**，供「代表作」等需要快速筛选的场景用
      （``manager_holdings`` 原先按 ``start_date`` 最早挑，改为读本表后仍以任期长短为准，
      见该服务注释）。它与 ``end_date IS NULL`` 在正常数据下等价，但**不冗余**：
      数据源只给「截止某日」而调仓尚未确认时，两者会短暂分叉，届时以 ``current`` 为准；
    - ``source`` 记来源标识（``jjjl_f10`` = 天天基金 F10 经理页），便于日后换源时区分批次。

    ## 为什么仓位类字段不在这里

    本表**只存时间**。``is_classic``（代表作品）是「关联的属性」而非「任期的属性」，
    留在 :class:`FundManager` —— 一段任期结束时它不该跟着消失。

    ## 幂等键

    ``uq_manager_tenures_fund_mgr_start``：同一人、同一基金、同一入职日只允许一条。
    重复抓取（同一只基金反复 ``--targets``）因此天然幂等，不需要「删了重写」。
    """

    __tablename__ = 'manager_tenures'
    __table_args__ = (
        UniqueConstraint(
            'fund_id',
            'mgr_id',
            'start_date',
            name='uq_manager_tenures_fund_mgr_start',
        ),
        Index('ix_manager_tenures_mgr_id', 'mgr_id'),
        Index('ix_manager_tenures_fund_id', 'fund_id'),
    )

    fund_id = Column(Integer, ForeignKey('funds.id'), nullable=False)
    mgr_id = Column(Integer, ForeignKey('managers.id'), nullable=False)
    start_date = Column(Date, nullable=False, comment='任职起始')
    end_date = Column(Date, nullable=True, comment='任职结束；NULL = 仍在任')
    current = Column(
        Boolean,
        default=False,
        server_default=text('0'),
        comment='当前在任段（供「代表作」等快速筛选）；正常数据下等价于 end_date IS NULL',
    )
    source = Column(String(20), default='jjjl_f10', comment='来源标识（jjjl_f10 = 天天基金 F10 经理页）')


class ManagerPerson(Base, PrimaryKeyMixin, TimestampMixin):
    """基金经理**自然人**身份层（#4197）。

    ``managers`` 的一行 = (姓名 + 公司)，同一人跨公司会裂成多行、多个 ``mgr_code``。
    本表把「人」从「人×公司」里拎出来：只有同名候选经人工确认（``confirmed``）后才
    把多个 ``managers.person_id`` 绑到同一行；``managers.person_id IS NULL`` 表示
    同名候选尚未确认，**任何读路径都不得把 NULL 的行猜成同一个人**。
    """

    __tablename__ = 'manager_persons'

    canonical_name = Column(String(60), nullable=False, comment='自然人规范姓名')
    status = Column(
        String(20),
        nullable=False,
        default='confirmed',
        server_default=text("'confirmed'"),
        comment='confirmed = 已确认（唯一姓名自动确认或人工确认）',
    )
    evidence = Column(JSON, comment='身份确认依据（唯一姓名 / 人工确认信号快照）')
    note = Column(String(500), comment='人工备注')


class ManagerStint(Base, PrimaryKeyMixin, TimestampMixin):
    """基金经理**公司级任职段**（#4197）：一段 = 某人在某机构的一届任期。

    与 ``manager_tenures``（人×基金×时间段）分工不同：本表只表达「在哪家公司、
    从哪天到哪天、公募还是私募」，是职业生涯收益链分段与公司边界色带的锚点。
    """

    __tablename__ = 'manager_stints'
    __table_args__ = (
        UniqueConstraint('stint_key', name='uq_manager_stints_key'),
        Index('ix_manager_stints_person_id', 'person_id'),
        Index('ix_manager_stints_mgr_id', 'mgr_id'),
    )

    stint_key = Column(String(160), nullable=False, comment='幂等键（anchor|公司|起始日）')
    person_id = Column(Integer, ForeignKey('manager_persons.id'), nullable=True, comment='自然人')
    mgr_id = Column(Integer, ForeignKey('managers.id'), nullable=True, comment='派生来源的 (姓名×公司) 经理行')
    company_id = Column(Integer, ForeignKey('fund_companies.id'), nullable=True, comment='基金管理人（私募可空）')
    company_name = Column(String(100), nullable=False, comment='公司名（私募/未知公司保留原文，不编造）')
    org_type = Column(
        String(20),
        nullable=False,
        default='public_fund',
        server_default=text("'public_fund'"),
        comment='public_fund / private_fund / broker_asset / unknown',
    )
    role = Column(
        String(30),
        nullable=False,
        default='fund_manager',
        server_default=text("'fund_manager'"),
        comment='角色: fund_manager / portfolio_manager / unknown',
    )
    start_date = Column(Date, nullable=True, comment='任职起始（未知为空，不编日期）')
    end_date = Column(Date, nullable=True, comment='任职结束；NULL = 在任或未知')
    is_current = Column(Boolean, nullable=False, default=False, server_default=text('0'), comment='当前在任')
    leave_reason = Column(String(200), comment='离任原因（人工/履历文本，可空）')
    source = Column(
        String(30),
        nullable=False,
        default='derived_fund_history',
        server_default=text("'derived_fund_history'"),
        comment='derived_fund_history / manual / resume_text',
    )
    confidence = Column(Float, comment='置信度 0~1（派生信号强度）')
    confirmed_by = Column(String(60), comment='人工确认人（manual 行）')
    note = Column(String(500))


class ManagerFundHistory(Base, PrimaryKeyMixin, TimestampMixin):
    """基金经理**历任基金**明细（#4197）：来自天天基金 F10 ``jjjl`` 页的 9 列表 B。

    B 表挂在「某只基金页 × 某位现任经理」下，列出该经理管过的全部基金（可跨公司），
    但没有公司列；公司归属由写入器按「本地 funds.company_id → 基金名匹配」解析后
    落 ``fund_company_id`` / ``company_source``，解析不到留 NULL，**不猜**。
    """

    __tablename__ = 'manager_fund_history'
    __table_args__ = (
        UniqueConstraint(
            'manager_name',
            'source_company_name',
            'fund_code',
            'start_date',
            name='uq_mgr_fund_history_key',
        ),
        Index('ix_manager_fund_history_mgr_id', 'mgr_id'),
        Index('ix_manager_fund_history_fund_code', 'fund_code'),
    )

    manager_name = Column(String(60), nullable=False, comment='经理姓名（B 表段落标题）')
    mgr_id = Column(Integer, ForeignKey('managers.id'), nullable=True, comment='按 姓名+页面管理人 解析的经理行')
    source_company_id = Column(
        Integer, ForeignKey('fund_companies.id'), nullable=True, comment='抓取页「管理人」公司 id'
    )
    source_company_name = Column(
        String(100),
        nullable=False,
        default='',
        server_default=text("''"),
        comment='抓取页「管理人」原文（幂等键组成部分）',
    )
    fund_code = Column(String(6), nullable=False, comment='历任基金代码（可能不在本地 funds）')
    fund_name = Column(String(120), comment='历任基金名称')
    fund_type = Column(String(40), comment='历任基金类型（如 混合型-偏股）')
    start_date = Column(Date, nullable=False, comment='任职起始')
    end_date = Column(Date, nullable=True, comment='任职截止；NULL = 至今')
    days_text = Column(String(30), comment='任职天数原文')
    return_text = Column(String(30), comment='任职回报原文（-- 表示无披露）')
    peer_avg_text = Column(String(30), comment='同类平均原文')
    peer_rank_text = Column(String(30), comment='同类排名原文')
    fund_company_id = Column(
        Integer, ForeignKey('fund_companies.id'), nullable=True, comment='该历任基金的归属公司（解析）'
    )
    fund_company_name = Column(String(100), comment='该历任基金归属公司名（解析）')
    company_source = Column(String(30), comment='funds_company_id / name_match / unknown')
    source = Column(
        String(30),
        nullable=False,
        default='jjjl_f10_table_b',
        server_default=text("'jjjl_f10_table_b'"),
        comment='来源标识',
    )
    fetched_at = Column(DateTime, default=now_shanghai, comment='抓取时间')


class ManagerIdentityCandidate(Base, PrimaryKeyMixin, TimestampMixin):
    """同名经理身份候选组（#4197）：只记证据与裁决，不自动合并。"""

    __tablename__ = 'manager_identity_candidates'
    __table_args__ = (
        UniqueConstraint('group_key', name='uq_manager_identity_candidates_group'),
        Index('ix_manager_identity_candidates_status', 'status'),
    )

    group_key = Column(String(300), nullable=False, comment='幂等签名：姓名 + 排序后的 mgr_code 列表')
    name = Column(String(60), nullable=False, comment='同名姓名')
    mgr_codes = Column(JSON, nullable=False, comment='候选 managers.mgr_code 列表')
    evidence = Column(JSON, comment='信号证据、冲突标记与评分')
    score = Column(Float, comment='相似度评分 0~1')
    status = Column(
        String(20),
        nullable=False,
        default='pending',
        server_default=text("'pending'"),
        comment='pending / confirmed / rejected',
    )
    decided_by = Column(String(60), comment='裁决人')
    decided_at = Column(DateTime, comment='裁决时间')
    note = Column(String(500), comment='裁决备注')


class ManagerIdentityAudit(Base, PrimaryKeyMixin, TimestampMixin):
    """身份裁决留痕（#4197）：append-only，记录确认 / 否决 / 冲突。"""

    __tablename__ = 'manager_identity_audits'

    candidate_id = Column(Integer, ForeignKey('manager_identity_candidates.id'), nullable=True, comment='候选组')
    action = Column(String(20), nullable=False, comment='confirm / reject / conflict / bootstrap')
    actor = Column(String(60), comment='操作者')
    note = Column(String(500), comment='说明')
    payload = Column(JSON, comment='当时证据快照')


class ChannelLink(Base, PrimaryKeyMixin, TimestampMixin):
    """跨渠道关联（#1285 设计 §3.8）：指数↔ETF、ETF↔联接基金。

    同一底层资产在多个渠道的同义标的（指数 / 场内 ETF / 场外联接），用于自选页的
    「关联入口」（角标数量 + 浮层）。存**有向**关系 `from_symbol → to_symbol`，
    语义是「从该标的出发可跳转的关联标的」。

    - `link_type='index_etf'`：from=指数（裸代码，如 000300），to=ETF（裸代码，如 510300）
    - `link_type='etf_feeder'`：from=ETF（如 510300），to=联接基金（如 000051）

    **统一存裸代码**（不含 SH/SZ/CSI 前缀）：自选行的 symbol 前缀形态不统一
    （SH000300 / CSI000300 / SZ399006），按裸代码 join 才能前缀无关地命中；
    展示所需的名称冗余在 `from_name` / `to_name`。

    **为什么靠名称匹配**：akshare `fund_etf_spot_em` **无「跟踪标的」字段**、交易所规模表
    亦无（2026-09-11 实测），只能靠产品名。第一版（PR #1399）用东财**场内简称**
    （指数名被压没，覆盖 41.1%）→ 降级为 13 个宽基白名单、实落 274 条。2026-09-11 改版：
    换同花顺**基金全称**作匹配文本 + 最长核心名匹配（覆盖 89.0% 毛 / 66.4% 落库口径），
    并补齐 `etf_feeder` 第二层（68.3%）。算法与实测依据见 `services/sync/name_match.py`。
    仍匹配不上的（跨境/商品 ETF 的跟踪标的不在 `index_catalog` 内）留 `—`，缺口记 #1419。

    `match_type` 记录匹配置信方式，便于后续人工校正/扩面。
    """

    __tablename__ = 'channel_links'

    link_type = Column(String(20), nullable=False, comment='关系类型: index_etf / etf_feeder')
    from_symbol = Column(String(30), nullable=False, comment='起点裸代码（指数代码 / ETF 代码）')
    to_symbol = Column(String(30), nullable=False, comment='终点裸代码（ETF 代码 / 联接基金代码）')
    from_name = Column(String(80), comment='起点名称（冗余，浮层直接展示）')
    to_name = Column(String(80), comment='终点名称（冗余）')
    match_type = Column(
        String(20),
        comment='匹配置信方式: name_longest_core（指数↔ETF）/ feeder_core_manager（ETF↔联接）/ manual',
    )
    source = Column(String(20), default='auto', comment='来源: auto / manual')

    # #1491 评审：to_symbol 是查询/join 字段（见类注释），缺索引会全表扫描；
    # 存量库由 migrate_channel_link_indexes 在启动期补建（create_all 不给存量表加索引）
    __table_args__ = (
        UniqueConstraint('link_type', 'from_symbol', 'to_symbol', name='uk_channel_link'),
        Index('ix_channel_links_to_symbol', 'to_symbol'),
    )


class DailyWorth(Base, PrimaryKeyMixin, TimestampMixin):
    """基金每日净值"""

    __tablename__ = 'daily_worth'

    fund_code = Column(String(6), ForeignKey('funds.fund_code'), nullable=False, comment='基金代码')
    date = Column(Date, nullable=False, comment='净值日期')
    unit_nav = Column(SafeNumeric(18, 6), comment='单位净值（元），精度6位小数')
    acc_nav = Column(SafeNumeric(18, 6), comment='累计净值（元），精度6位小数')

    fund = relationship('Fund', back_populates='daily_worth')

    __table_args__ = (UniqueConstraint('fund_code', 'date', name='uq_daily_worth_code_date'),)


class FundValuationDaily(Base, PrimaryKeyMixin, TimestampMixin):
    """场外基金收盘估值定格（#2141）

    收盘后按固定时点（15:15 / 19:15 / 21:15）抓取天天基金估值快照，
    供「收盘后估值」定格展示与 pnl_calendar 当日估算回退。
    估值是时点数据：净值发布后源端会清空 GSZ，故同一 (fund_code, est_date)
    可能被多个时点覆盖——采用 REPLACE 语义，后写入的时点覆盖先写入的。
    fund_code 不设 FK：估值覆盖全市场场外基金，本地 funds 表可能不存在该基金
    （与 AdvisorHolding 同款业务键模式），跨域 join 本就禁止。

    ## 对照语义（#2142）

    官方净值（`daily_worth.unit_nav`）到位后，`fund_valuation_reconcile` job 把
    status 翻 `confirmed`，并把官方值**副本**与偏差记在本表（official_nav /
    deviation / deviation_pct），供「预估 vs 官方」对照与数据源质量观察。
    副本不是权威：唯一权威始终是 daily_worth，本表从不反向写它；
    官方迟到/缺失时行保持 estimated、三列 NULL（诚实降级，前端标注即可）。
    """

    __tablename__ = 'fund_valuation_daily'

    fund_code = Column(String(16), nullable=False, comment='基金代码')
    est_date = Column(Date, nullable=False, comment='估值日期（源端 PDATE）')
    estimated_nav = Column(SafeNumeric(18, 6), nullable=False, comment='估算净值（元），精度6位小数')
    change_pct = Column(SafeNumeric(10, 4), comment='估算涨跌幅（%），如 1.2345 表示 +1.2345%')
    source_time = Column(String(32), comment='源端估值时间字符串（GZTIME，原样存储，如 "2026-10-13 15:00"）')
    source = Column(String(32), default='tiantian_gsz', comment='数据源标识，默认天天基金 GSZ')
    status = Column(
        String(16), default='estimated', comment='估值状态: estimated / confirmed（官方到位后由对照 job 翻 confirmed）'
    )
    official_nav = Column(SafeNumeric(18, 6), comment='官方净值副本（元），对照用；权威仍是 daily_worth.unit_nav')
    deviation = Column(SafeNumeric(18, 6), comment='偏差（元）= 预估 − 官方')
    deviation_pct = Column(SafeNumeric(10, 4), comment='偏差率（%）= deviation / official_nav × 100')

    __table_args__ = (UniqueConstraint('fund_code', 'est_date', name='uq_fund_valuation_code_date'),)


class PurchaseRule(Base, PrimaryKeyMixin, TimestampMixin):
    """申购/认购费率阶梯的金额区间规则"""

    __tablename__ = 'purchase_rules'

    start_quota = Column(Integer, comment='起始金额(分)，包含')
    end_quota = Column(Integer, comment='结束金额(分)，不包含，NULL表示正无穷')

    # 同一金额区间只能有一条规则（2026-10-18）。**必须用表达式索引**：最后一档的
    # end_quota 恒为 NULL，而 SQLite 里 NULL 不参与唯一性判断——普通唯一索引对
    # 「无上限」那一档形同虚设。
    __table_args__ = (
        Index(
            'uq_purchase_rules_quota',
            text('COALESCE(start_quota, -1)'),
            text('COALESCE(end_quota, -1)'),
            unique=True,
        ),
    )


class RedeemRule(Base, PrimaryKeyMixin, TimestampMixin):
    """赎回费率阶梯的持有天数区间规则"""

    __tablename__ = 'redeem_rules'

    start_day = Column(Integer, nullable=False, default=0, comment='起始天数, 包含')
    end_day = Column(Integer, nullable=True, comment='结束天数, 不包含, NULL表示正无穷')

    # 同一持有天数区间只能有一条规则（2026-10-18）。表达式索引的理由同 PurchaseRule：
    # 最后一档 end_day 恒为 NULL，普通唯一索引管不到它。
    __table_args__ = (
        Index(
            'uq_redeem_rules_range',
            text('COALESCE(start_day, -1)'),
            text('COALESCE(end_day, -1)'),
            unique=True,
        ),
    )


class EtfFeeRate(Base, PrimaryKeyMixin, TimestampMixin):
    """ETF 运作费率缓存小表（market 域，#2333）。

    与 ``fee_ratios`` 的区别：那张是场外基金申购/赎回费率阶梯（外键 → funds）；
    本表只存**场内 ETF 的管理费率 + 托管费率**（%/年），是对比表费率列的
    「缓存即兜底」——免费 JSON 源经逐一排查实测不存在运作费用字段（#2333），
    只能走 HTML 双源（东财 F10 / 同花顺），双源都挂时沿用旧值。
    **只写对比表触达的 ETF**（读路径 = etf_compare 服务），不做全市场回填 job。
    """

    __tablename__ = 'etf_fee_rates'

    etf_code = Column(String(6), unique=True, nullable=False, comment='ETF 代码（裸 6 位码）')
    mgmt_fee_pct = Column(SafeNumeric(8, 4), comment='管理费率(%/年)，如 0.15')
    custody_fee_pct = Column(SafeNumeric(8, 4), comment='托管费率(%/年)，如 0.05')
    source = Column(String(10), comment='抓取来源: em=东财 F10 / ths=同花顺')
    # 读取时超 30 天尝试重抓（费率年频变化，30 天窗口足够新），失败沿用旧值
    fetched_at = Column(DateTime, nullable=False, comment='最近一次成功抓取时间（超 30 天读取时尝试重抓）')


class FeeRatio(Base, PrimaryKeyMixin, TimestampMixin):
    """基金费率与规则的关联表"""

    __tablename__ = 'fee_ratios'

    fund_code = Column(String(6), ForeignKey('funds.fund_code'), nullable=False, comment='基金代码')
    fee_type = Column(
        String(20),
        nullable=False,
        comment='费率类型: subscribe/purchase/redeem/management/custody/sales_service',
    )
    rate = Column(SafeNumeric(10, 6), comment='费率(如0.015000=1.5%)')
    fee_amount = Column(Integer, comment='固定金额(分)，与rate互斥')
    currency = Column(String(10), nullable=False, default='CNY', comment='计费币种(ISO 4217)，默认CNY')
    purchase_rule_id = Column(Integer, ForeignKey('purchase_rules.id'), nullable=True)
    redeem_rule_id = Column(Integer, ForeignKey('redeem_rules.id'), nullable=True)

    # 「同一基金 + 同一费率类型 + 同一规则」只能有一条费率（2026-10-18）。
    #
    # ## 为什么补这条约束
    #
    # 本表此前**一个索引都没有**，于是 2026-05-31 的一次整表复制在库里留下 12,732 组
    # 逐字相同的副本行（fee_ratios 25,471 行，重复行的 rate/currency/created_at/
    # updated_at 全同），表现为「赎回费率分布每档显示两次」。应用层已收口为
    # upsert + 结构校验 + 清残档，但那些闸只在**已知写路径**上生效；唯一约束是最后
    # 一道、也是唯一会让错误**当场报错**而不是静默通过的一道。
    #
    # ## 为什么用表达式索引
    #
    # redeem 行的 purchase_rule_id 恒为 NULL、purchase 行的 redeem_rule_id 恒为 NULL，
    # 而 SQLite 里 NULL 不参与唯一性判断 → 普通唯一索引对一半的行形同虚设。
    # 故两个 rule id 都先 COALESCE(..., -1) 再比。
    __table_args__ = (
        Index(
            'uq_fee_ratios_scope',
            'fund_code',
            'fee_type',
            text('COALESCE(purchase_rule_id, -1)'),
            text('COALESCE(redeem_rule_id, -1)'),
            unique=True,
        ),
    )


class MoneyFundDailyWorth(Base, PrimaryKeyMixin, TimestampMixin):
    """货币基金每日万份收益与七日年化。

    nav_per_10k 语义（#863 复核）：存储单位为「元」——万份收益如 000198 余额宝
    2026-08-14 为 0.2233 元/万元/日。早期实现按「分」处理导致收益恒 0 的 bug 已修
    （见 money_fund_income.py 模块 docstring），此处类型从 Integer 修为小数精度。
    """

    __tablename__ = 'money_fund_daily_worth'

    fund_code = Column(String(6), ForeignKey('funds.fund_code'), nullable=False, comment='基金代码')
    date = Column(Date, nullable=False, comment='日期')
    nav_per_10k = Column(SafeNumeric(10, 4), default=0, comment='万份收益(元)，如 0.2233')
    annual_return_7d = Column(Float, comment='七日年化收益率(%)，精度0.0001')
    # #863 数据治理：写入来源/算法版本标记。存量旧数据在迁移脚本中置 'legacy_dirty'
    # （旧算法脏数据，需清空重建），新写入由 fund_nav_job / async_backfill 显式标 'v2_recalc'。
    # server_default='legacy_dirty' 保证新增行默认脏数据标记；存量 NULL 行由迁移脚本回填。
    source_version = Column(
        String(20),
        nullable=False,
        server_default='legacy_dirty',
        comment='数据来源版本（#863）：legacy_dirty/v2_recalc',
    )

    fund = relationship('Fund', back_populates='money_fund_daily_worth')

    __table_args__ = (UniqueConstraint('fund_code', 'date', name='uq_money_fund_daily_worth_code_date'),)


class AdvisorPortfolio(Base, PrimaryKeyMixin, TimestampMixin):
    """投顾/基金组合公开参照（market 域，Turso）。

    覆盖且慢/蛋卷/中欧财富/天天基金等平台的「投顾组合 / 实盘组合 / 基金组合」实体
    （如且慢「远足」「成长五剑」、蛋卷策略组合、中欧财富 qiangungun 组合）。
    属公开、读多写少的参照数据，
    与用户私有 portfolios（组合归属）无关，落 market 域。

    用户侧「自选投顾」只存 platform+code 业务键（见 watchlist 设计），
    经 CrossDomainQuery 两步法回查本表，零跨域外键、零 SQL join。
    """

    __tablename__ = 'advisor_portfolios'

    code = Column(
        String(30),
        unique=True,
        nullable=False,
        comment='平台组合代码(且慢ZHxxxx/蛋卷CSIxxxx/中欧财富81000000xx/天天基金combo)',
    )
    platform = Column(String(20), nullable=False, comment='来源平台: QIEMAN/DANJUAN/QIANGUNGUN/TIANTIAN/YINGMI')
    name = Column(String(100), nullable=False, comment='组合名称')
    host = Column(String(60), comment='主理人')
    org_name = Column(String(100), comment='主理人所属机构/平台方')
    risk_level = Column(String(20), comment='风险等级')
    strategy_type = Column(String(40), comment='策略类型(均衡/进取/稳健)·无写者，见 tech-debt')
    cum_return = Column(SafeNumeric(7, 2), comment='累计收益(%)（与 return_since_incep 同一 SYL_LN 的两个读者）')
    annual_return = Column(SafeNumeric(7, 2), comment='年化收益(%)（天天 ANNSYL_LN）')
    running_days = Column(Integer, comment='运行天数（天天 RUN_DATE）')
    is_active = Column(Boolean, default=True, comment='是否在售/有效')
    # ── #1167 概览补充字段（天天基金 FundIATGInfoAggr / 平台元数据）──
    estab_date = Column(Date, comment='组合成立日期')
    strategy_desc = Column(String(500), comment='策略说明（STGCONCEPT）')

    # ── #1392 数据来历与平台特有字段（Ports & Adapters 收口）──
    # source：本行概览/指标**最近一次写入**的来源（tiantian / qieman / seed），
    #   与 advisor_holdings.source 同口径，用于回答「这行数据是谁写的」；
    #   抓取失败（空概览）时**不改写**，保留上一次成功来源。
    # extra：canonical 概览（见 adapters/advisor_source.CANONICAL_OVERVIEW_COLUMNS）
    #   覆盖不到的**平台特有字段**原样 JSON 保留 —— 新增平台不必为此加列，
    #   日后真要补列时可从这里回填，无需重新抓取。当前消费侧不读它。
    source = Column(String(20), comment='概览/指标最近一次写入来源: tiantian/qieman/seed')
    extra = Column(JSON, nullable=True, comment='平台特有字段（canonical 未覆盖的原始键值）')

    # ── #1392 投顾品类差异化指标（区间收益 / 回撤 / 超额，落库供自选投顾列展示）──
    # 数据源：天天基金 FundIATGInfoAggr 的 SYL_*，映射已实测核对（见 tiantian_advisor_adapter）。
    # ⚠️ 2026-10-29 更正：旧注释称「回撤/超额 API 不直接提供」，那是**只探测了 AGGR 一个接口**
    # 得出的结论。实网复测 `getTGQuoteByFavor` 现成给出 MAXRETRA_LN 24.33 / SHARPE_LN 0.16 /
    # RUN_DATE 1556 / ANNSYL_LN 4.19，AGGR 给出 BENCHSYL_* 全区间 ⇒ 回撤、夏普、年化、
    # 运行天数、基准收益都能取，属「适配器没请求」而非数据源缺失。别再照旧注释把这些列留空。
    return_1w = Column(SafeNumeric(7, 2), comment='近1周收益(%)（SYL_Z）')
    return_1m = Column(SafeNumeric(7, 2), comment='近1月收益(%)（SYL_Y）')
    return_1y = Column(SafeNumeric(7, 2), comment='近1年收益(%)（SYL_1N）')
    return_ytd = Column(SafeNumeric(7, 2), comment='今年以来收益(%)（SYL_JN）')
    return_since_incep = Column(SafeNumeric(7, 2), comment='成立以来收益(%)（SYL_LN）')
    #: 业绩比较基准**名称**（如「沪深300指数收益率×90%」）。
    #: ⚠️ 现状：**无写者**——天天两个接口都只给基准的**收益数值**（BENCHSYL_*），不给名称；
    #: 登记于 docs/spec/tech-debt.md「投顾组合无写者字段」。保留列不删（删列不可逆，且换平台
    #: 接口后可能有值）。不要因为「它一直为空」就删掉或填一个猜的字符串。
    benchmark = Column(String(50), comment='业绩比较基准（名称）· 无写者，见 tech-debt')
    max_drawdown = Column(SafeNumeric(6, 2), comment='最大回撤(%)（天天 MAXRETRA_LN）')
    #: 相对基准超额收益(%)。**读取侧现算**（`advisor_profile` 用 成立以来收益 − 基准成立以来收益），
    #: 库内不写：超额是纯派生值，按数据策略「能算出就不存」不落库。列保留给历史值/兼容。
    excess_return = Column(SafeNumeric(7, 2), comment='超额收益(%)·读取侧现算，不写库')

    # ── #1468 且慢组合策展元数据（调研注册表 + GetStrategyDetails 实时抓取）──
    # 与上方 #1392 指标列一样，属「列已就绪、不影响主链路」的补充字段；
    # allocation 沿用 assets/positions 的「五笔钱」词表（见 core.constants.ALLOCATION_LABELS），
    # 且慢「四笔钱」活钱/稳钱/长钱 依次映射为 liquid/stable/longterm。
    volatility = Column(SafeNumeric(6, 2), comment='年化波动率(%)')
    sharpe_ratio = Column(SafeNumeric(6, 3), comment='夏普比率')
    allocation = Column(String(20), comment='配置目标（五笔钱：liquid/stable/longterm/...）')
    product_type = Column(String(20), comment='产品类型(货币/货币+/纯债/固收+/平衡/权益(偏股))')
    # 概览其余可用字段（一次抓取全部落库，避免日后为拿单个字段再手动抓）
    strategy_summary = Column(String(300), comment='策略简介（短，GetStrategyDetails 策略简介）')
    source_url = Column(String(120), comment='组合官方页面链接（且慢 qieman.com/alfa/portfolio/<code>）')
    nav = Column(SafeNumeric(12, 6), comment='组合最新净值')
    nav_date = Column(Date, comment='组合净值日期')
    return_1d = Column(SafeNumeric(7, 2), comment='近1日收益(%)')
    return_1q = Column(SafeNumeric(7, 2), comment='近1季度收益(%)（SYL_3Y 近3月）')
    return_6m = Column(SafeNumeric(7, 2), comment='近半年收益(%)（SYL_6Y）')

    # ── 投顾详情页 P0（2026-10-29 实网探测）：2/3 年区间 + 业绩基准同区间收益 ──
    # 读者：详情页「业绩表现」表——8 个区间 × 三列（本组合 / 业绩基准 / 超额），
    #   设计见 docs/working-notes/advisor-detail-page-design-2026-10-29.md §3.1-2。
    # 为什么是「全区间 8 列」而不是设计稿当初估的「3 列」：那 3 列是**只探测了 BENCHSYL_LN /
    #   BENCHSYL_1N 两个键**时的保守估计；2026-10-29 复测把 BENCHSYL_D/Z/Y/3Y/6Y/JN/1N/2N/3N/LN
    #   一次性要回，**全部有值**（如 BENCHSYL_Y -6.37 / 2N 6.12 / 3N 16.87），且每列都对得上
    #   表格里的一个格子（数据策略硬约束 1「新列必须当场指定读者」）。少建列 = 让几行永远 `—`。
    # 超额列不存：`return_x − benchmark_return_x` 是纯派生值，读取侧现算（见 excess_return 注释）。
    return_2y = Column(SafeNumeric(7, 2), comment='近2年收益(%)（SYL_2N）')
    return_3y = Column(SafeNumeric(7, 2), comment='近3年收益(%)（SYL_3N）')
    benchmark_return_1m = Column(SafeNumeric(7, 2), comment='业绩基准近1月收益(%)（BENCHSYL_Y）')
    benchmark_return_1q = Column(SafeNumeric(7, 2), comment='业绩基准近3月收益(%)（BENCHSYL_3Y）')
    benchmark_return_6m = Column(SafeNumeric(7, 2), comment='业绩基准近半年收益(%)（BENCHSYL_6Y）')
    benchmark_return_ytd = Column(SafeNumeric(7, 2), comment='业绩基准今年以来收益(%)（BENCHSYL_JN）')
    benchmark_return_1y = Column(SafeNumeric(7, 2), comment='业绩基准近1年收益(%)（BENCHSYL_1N）')
    benchmark_return_2y = Column(SafeNumeric(7, 2), comment='业绩基准近2年收益(%)（BENCHSYL_2N）')
    benchmark_return_3y = Column(SafeNumeric(7, 2), comment='业绩基准近3年收益(%)（BENCHSYL_3N）')
    benchmark_return_since_incep = Column(SafeNumeric(7, 2), comment='业绩基准成立以来收益(%)（BENCHSYL_LN）')


class AdvisorHolding(Base, PrimaryKeyMixin, TimestampMixin):
    """投顾组合当前基金级持仓（#1167）。

    语义：最新一次调仓后的基金占比快照（天天基金 getAdjustWarehouse tag=0 的
    afterRatio；且慢为 BatchGetStrategiesComposition 持仓占比，手动导入）。
    同一组合同一调仓日整体覆盖式更新。

    fund_code 用业务键不建硬外键：组合成分基金可能暂缺于本地 funds 表，
    硬外键会阻塞写入；关联查询走应用层两步法。
    """

    __tablename__ = 'advisor_holdings'

    portfolio_id = Column(
        Integer, ForeignKey('advisor_portfolios.id'), nullable=False, index=True, comment='所属投顾组合'
    )
    as_of_date = Column(Date, nullable=False, index=True, comment='调仓日期（快照日）')
    fund_code = Column(String(6), nullable=False, index=True, comment='成分基金代码（业务键）')
    fund_name = Column(String(100), comment='成分基金名称')
    pre_ratio = Column(SafeNumeric(5, 2), comment='调仓前占比(%)')
    after_ratio = Column(SafeNumeric(5, 2), comment='调仓后/当前占比(%)')
    op_code = Column(Integer, comment='操作类型: 1建仓/2加仓/3减仓/4新增/5持平')
    op_name = Column(String(10), comment='操作名称')
    source = Column(String(20), nullable=False, comment='数据来源: tiantian/qieman(自动)/qieman_manual(手动导入)')

    __table_args__ = (UniqueConstraint('portfolio_id', 'fund_code', 'as_of_date', name='uq_advisor_holding_p_f_d'),)


class AdvisorIndustryAlloc(Base, PrimaryKeyMixin, TimestampMixin):
    """投顾组合持仓行业配置（#1167，天天基金 getHoldWarehouseIndustryRatio）。"""

    __tablename__ = 'advisor_industry_allocs'

    portfolio_id = Column(
        Integer, ForeignKey('advisor_portfolios.id'), nullable=False, index=True, comment='所属投顾组合'
    )
    as_of_date = Column(Date, nullable=False, index=True, comment='快照日期')
    industry_name = Column(String(50), nullable=False, comment='行业名称')
    ratio = Column(SafeNumeric(5, 2), comment='行业占比(%)')
    source = Column(String(20), nullable=False, comment='数据来源: tiantian（当前仅天天提供行业配置）')

    __table_args__ = (
        UniqueConstraint('portfolio_id', 'industry_name', 'as_of_date', name='uq_advisor_industry_p_i_d'),
    )


class AdvisorAdjustHistory(Base, PrimaryKeyMixin, TimestampMixin):
    """投顾组合历史调仓明细（#1167，天天基金 getAdjustWarehouse tag=1）。

    每条 = 某次调仓中单只基金的前后占比；同一(组合, 调仓日, 基金)唯一，
    重复同步按唯一键覆盖，调仓理由 reason 随行冗余存储。
    """

    __tablename__ = 'advisor_adjust_histories'

    portfolio_id = Column(
        Integer, ForeignKey('advisor_portfolios.id'), nullable=False, index=True, comment='所属投顾组合'
    )
    adjust_date = Column(Date, nullable=False, index=True, comment='调仓日期')
    reason = Column(String(300), comment='调仓理由')
    fund_code = Column(String(6), nullable=False, comment='成分基金代码（业务键）')
    fund_name = Column(String(100), comment='成分基金名称')
    pre_ratio = Column(SafeNumeric(5, 2), comment='调仓前占比(%)')
    after_ratio = Column(SafeNumeric(5, 2), comment='调仓后占比(%)')
    op_code = Column(Integer, comment='操作类型: 1建仓/2加仓/3减仓/4新增/5持平')
    op_name = Column(String(10), comment='操作名称')
    source = Column(
        String(20),
        nullable=False,
        comment='数据来源: tiantian/qieman_official(官方接口)/qieman(快照推导)/qieman_manual(手动)',
    )

    __table_args__ = (UniqueConstraint('portfolio_id', 'adjust_date', 'fund_code', name='uq_advisor_adjust_p_d_f'),)


class AdvisorPortfolioNav(Base, PrimaryKeyMixin, TimestampMixin):
    """投顾组合净值日序列（投顾详情页走势图）。

    ## 为什么需要这张表

    详情页 `/trend/` 的其它品类都有序列底座（``daily_worth`` / ``price_history`` /
    ``index_daily``），唯独投顾组合没有——``product_trend._NO_SERIES_TYPES`` 直接把
    ``portfolio`` 判成「无序列数据源」，走势卡整块不渲染。事实并非没有数据源：
    且慢 MCP 的 ``GetPortfolioNavHistoryV2`` 一次调用就能返回该组合**成立至今**的
    日频净值（实测 ZH012926 = 2250 行，2017-07-24 → 2026-10-30）。缺的是落库。

    ## 为什么落库而不是每次现拉

    MCP 是外部依赖：单次 1~2s、有额度、且可能抖动。详情页是「点进去就看」的场景，
    每次现拉等于把外部依赖的可用性直接绑在首屏。落库后读库即回，与其它品类同构；
    首次查看（库里还没有这个组合）走按需拉取并当场落库，之后走日更同步。

    ## 数据口径

    - ``nav``：组合**单位净值**（且慢返回的是组合净值，非累计净值；组合无分红拆份额，
      故不需要复权口径——这一点与场外基金不同，见 ``product_trend`` 的 ``basis`` 文案）；
    - ``source``：写者来源（``qieman``），与 ``advisor_holdings.source`` 同口径；
    - 同一(组合, 净值日)唯一，重复同步按唯一键覆盖。

    ## 为什么 FK 指向 advisor_portfolios.id 而不是存 code

    同一份数据里 ``advisor_holdings`` / ``advisor_adjust_histories`` 都是这么做的
    （组合是 market 域内部实体，不存在跨域外键问题），跟随既有口径比另起一套更省心；
    ``code`` 的归一（大小写 / 平台命名空间）由 ``advisor_portfolios`` 承担。
    """

    __tablename__ = 'advisor_portfolio_navs'

    portfolio_id = Column(
        Integer, ForeignKey('advisor_portfolios.id'), nullable=False, index=True, comment='所属投顾组合'
    )
    nav_date = Column(Date, nullable=False, index=True, comment='净值日期')
    nav = Column(SafeNumeric(12, 6), nullable=False, comment='组合单位净值')
    source = Column(String(20), nullable=False, comment='数据来源: qieman(MCP GetPortfolioNavHistoryV2)')

    __table_args__ = (
        UniqueConstraint('portfolio_id', 'nav_date', name='uq_advisor_nav_p_d'),
        Index('idx_advisor_nav_portfolio_date', 'portfolio_id', 'nav_date'),
    )


# ── 基金持仓明细 / 行业配置（#870 基金持仓穿透）─────────────────────────────────
# 语义是**报告期快照**，不是日期序列：东财只提供报告期粒度（`季度`），无任意日期查询。
# 版本键统一用 `report_period`（如 '2026Q2'），不用日期。
#
# 两表都用 `fund_code` 业务键、**不建硬外键**（与 AdvisorHolding 同因：成分标的有可能
# 暂缺于本地 funds 表，硬外键会阻塞写入；关联查询走应用层两步法）。


class FundHolding(Base, PrimaryKeyMixin, TimestampMixin):
    """基金持仓明细（#870，来源：东财基金档案-投资组合 / ccmx）。"""

    __tablename__ = 'fund_holdings'

    fund_code = Column(String(6), nullable=False, index=True, comment='基金代码（业务键）')
    report_period = Column(String(8), nullable=False, index=True, comment='报告期，如 2026Q2（版本键）')
    report_date = Column(Date, comment='报告期截止日')
    holding_basis = Column(String(8), nullable=False, comment='披露口径: full(半年报/年报全量) / top10(季报前十大)')
    stock_code = Column(String(10), nullable=False, comment='股票代码（A 股 6 位 / 港股 5 位，不做补零）')
    stock_name = Column(String(50), comment='股票名称')
    ratio = Column(SafeNumeric(5, 2), comment='占净值比例(%)')
    shares = Column(SafeNumeric(20, 4), comment='持股数(万股)')
    market_value = Column(SafeNumeric(20, 4), comment='持仓市值(万元)')
    rank = Column(Integer, comment='期内序号（1 起，按披露顺序）')
    source = Column(String(20), nullable=False, comment='数据来源: eastmoney(东财基金档案)')

    __table_args__ = (
        # 前十大与全量**并存**、不做单值覆盖：季报只有前十大，若与半年报合并成一个口径，
        # 季报期数据会莫名其妙"缩水"，被误读成大幅减仓。
        UniqueConstraint(
            'fund_code', 'report_period', 'holding_basis', 'stock_code', name='uq_fund_holding_code_period_basis_stock'
        ),
        Index('ix_fund_holding_period_basis', 'report_period', 'holding_basis'),
    )


class FundIndustryAlloc(Base, PrimaryKeyMixin, TimestampMixin):
    """基金行业配置（#870，来源：东财 f10/HYPZ）。

    **独立成表而非并入 `fund_holdings`**：值是「占净值比例」而非持仓数量，分类体系也不同。

    `scheme` 标记分类体系——东财同一端点**混用两套且不做标记**：境内股票走证监会门类
    （`csrc`，单字母 A~S），港股等走 GICS 板块（`gics`，两位数字）。两套体系语义不重叠
    （GICS 的「非必需消费品」在证监会门类里并入「制造业」），**聚合时按 `scheme` 分区
    各自求和，禁止跨体系相加**，否则会得出「制造业与非必需消费品同级并列」的荒谬结论。
    """

    __tablename__ = 'fund_industry_allocs'

    fund_code = Column(String(6), nullable=False, index=True, comment='基金代码（业务键）')
    report_period = Column(String(8), nullable=False, index=True, comment='报告期，如 2026Q2（版本键）')
    report_date = Column(Date, comment='报告期截止日')
    industry_code = Column(String(10), nullable=False, comment='行业代码（csrc 单字母 / gics 两位数字）')
    industry_name = Column(String(50), comment='行业名称')
    scheme = Column(String(10), nullable=False, comment='分类体系: csrc(证监会门类) / gics(GICS 板块)')
    ratio = Column(SafeNumeric(5, 2), comment='行业占净值比例(%)')
    source = Column(String(20), nullable=False, comment='数据来源: eastmoney(f10/HYPZ)')

    __table_args__ = (
        UniqueConstraint('fund_code', 'report_period', 'industry_code', name='uq_fund_industry_code_period'),
        Index('ix_fund_industry_period_scheme', 'report_period', 'scheme'),
    )


class FundStyleExposure(Base, PrimaryKeyMixin, TimestampMixin):
    """基金投资风格箱暴露明细（#2478，来源：韭圈儿免登录 API `get-style-history`）。

    晨星式 8 分类（大盘成长/大盘价值/中盘成长/中盘价值/小盘成长/小盘价值/港股风格/
    固收风格），**月度频率**，每时点 8 个风格值合计 = 100（百分比暴露）。

    **long 格式（每风格一行）而非 wide（8 列一行）**：风格名保留上游原文、
    上游增删分类时免迁移表结构；与 `MarketSingleValue`（温度计）同构。

    **append-only**：某 stat_date 的上游值落库后不修改（上游按月重算，历史点不变），
    故 job 侧按 `(fund_code, style_name, stat_date)` 去重后纯插入。

    **无清理策略**：与 composite/multi 的 1 年保留不同——风格漂移历史是「自建历史」
    的唯一来源（上游不提供回补），断档即永久缺口，故无限保留。

    ⚠️ QDII 口径存疑：韭圈儿对海外资产映射不合理（270042 纳指100 实测
    「固收风格 81.28」），落库原值但展示层须注明来源；风格筛选应排除 QDII
    （评估文档：fund_style_tag_feasibility.md §4）。
    """

    __tablename__ = 'fund_style_exposures'

    fund_code = Column(String(6), nullable=False, index=True, comment='基金代码（业务键）')
    stat_date = Column(Date, nullable=False, index=True, comment='上游时点（月末或当月最新日，原样保留）')
    style_name = Column(String(20), nullable=False, comment='风格名（上游原文，如 大盘成长/固收风格）')
    value = Column(SafeNumeric(6, 2), comment='该风格暴露值(%)，每时点 8 风格合计=100')
    source = Column(String(30), nullable=False, default='jiucaishuo_style', comment='数据来源: jiucaishuo_style')

    __table_args__ = (
        UniqueConstraint('fund_code', 'style_name', 'stat_date', name='uq_fund_style_code_name_date'),
        Index('ix_fund_style_code_date', 'fund_code', 'stat_date'),
    )


class FundRiskMetrics(Base, PrimaryKeyMixin, TimestampMixin):
    """基金风险收益指标日快照（#167 P0：最大回撤 / 本轮回撤 / 夏普族）。

    为什么落库（而不只像 ``fund_risk_metrics`` 那样纯函数现算）
    -----------------------------------------------------------
    产品要的是「按指标横向筛」与「回撤序列」——前者要跨基金排序，后者要按时间看。
    两者都无法靠「一次请求现算一只」满足：

    - 横向筛：页面打开时不可能对全市场逐只现算（逐只读 3 年日净值）；
    - 回撤序列：现算只能返回当次窗口内的极值，历史进程不可回溯。

    故本表是 ``daily_worth`` 的可复现**派生投影**（L2 派生计算），落**最新一交易日一行**，
    口径由 ``caliber_version`` 标记（与 ``pnl_daily_snapshots`` 同范式）。

    「本轮回撤」的定义（#167 用户明确要求「本轮回撤」）
    ----------------------------------------------------
    不是「最近 N 天跌了多少」，而是**当前所处回撤区间**：从**最近一次净值新高**到
    **最新一日**的跌幅（新高日之后没有更新的新高，即「还在坑里」）。
        - ``current_drawdown`` = (最新净值 − 最近高点) / 最近高点，负数；
        - 最新一日即新高时 = **0.0**（不是 NULL）——「此刻在最高点」是事实，不是缺数据；
        - ``drawdown_peak_date`` / ``drawdown_days`` 是它的口径元数据（哪天掉下来的、熬了多久）。
    与 ``max_drawdown``（窗口内**历史上最深**的那一次）是两个不同问题：前者问「现在疼不疼」，
    后者问「最疼过多少」。

    字段读者（AGENTS.md 数据策略硬约束 §1，新列必须当场指定读者）
    -------------------------------------------------------------
    - ``max_drawdown`` / ``current_drawdown`` → 详情页「业绩与风险」区块 + 按指标筛选列表；
    - ``sharpe`` / ``sortino`` / ``calmar`` / ``ulcer_index`` / ``upi`` / ``return_drawdown_ratio``
      → 风险指标表（同类内排序，跨类别不比绝对值）；
    - ``win_rate`` / ``win_rate_period`` → 同上；
    - ``ret_1m`` / ``ret_3m`` / ``ret_1y`` → 同类风险榜「近1月/近3月/近1年」三列（#2284）；
    - ``basis`` / ``sample_points`` / ``as_of`` / ``caliber_version`` → 口径元数据，
      随值下发（不告诉口径的数字不可复核）。

    ⚠️ 跨类别不可直接比绝对值（债基波动小 ⇒ 夏普系统性偏高），排序一律**同类内**，
    故 ``fund_type_id`` 随行落库，供读路径分组。
    """

    __tablename__ = 'fund_risk_metrics'

    fund_code = Column(String(6), nullable=False, comment='基金代码（业务键）')
    as_of = Column(Date, nullable=False, comment='指标截至日（= 该基金最后一根净值日期）')
    # 同类内排序的分组键。不设外键（与 fund_industry_allocs 同范式：本表是派生投影，
    # 上游 fund_types 重建时不应因引用而阻塞），值由 job 从 Fund 冗余写入。
    fund_type_id = Column(Integer, nullable=True, comment='基金类型 ID（读路径同类内排序的分组键）')

    max_drawdown = Column(SafeNumeric(10, 4), nullable=True, comment='窗口内最大回撤(%)，负数')
    max_drawdown_peak_date = Column(Date, nullable=True, comment='最大回撤的高点日')
    max_drawdown_trough_date = Column(Date, nullable=True, comment='最大回撤的低点日')
    current_drawdown = Column(SafeNumeric(10, 4), nullable=True, comment='本轮回撤(%)，负数；0=正在新高')
    drawdown_peak_date = Column(Date, nullable=True, comment='本轮回撤起点（最近一次新高日）')
    drawdown_days = Column(Integer, nullable=True, comment='本轮自高点起熬过的自然日数')

    annual_return = Column(SafeNumeric(10, 4), nullable=True, comment='年化收益(%)')
    annual_volatility = Column(SafeNumeric(10, 4), nullable=True, comment='年化波动率(%)')
    sharpe = Column(SafeNumeric(10, 4), nullable=True, comment='夏普（(年化−rf)/年化波动）')
    sortino = Column(SafeNumeric(10, 4), nullable=True, comment='索提诺（只罚下行波动）')
    calmar = Column(SafeNumeric(10, 4), nullable=True, comment='卡玛（年化/|最大回撤|）')
    ulcer_index = Column(SafeNumeric(10, 4), nullable=True, comment='溃疡指数 UI(%)')
    upi = Column(SafeNumeric(10, 4), nullable=True, comment='UPI（年化/UI，参考方简化式）')
    return_drawdown_ratio = Column(SafeNumeric(10, 4), nullable=True, comment='波回比')
    win_rate = Column(SafeNumeric(10, 4), nullable=True, comment='胜率(%)')
    win_rate_period = Column(String(8), nullable=True, comment='胜率周期 day/week/month')
    # 区间收益（#2284）：自然日端点（30/90/365），与拟涨幅共用取数规则，见
    # fund_risk_metrics.PERIOD_RETURN_SPANS；可空列，历史不足该窗口为 NULL（诚实降级）。
    ret_1m = Column(SafeNumeric(10, 4), nullable=True, comment='近1月区间收益率(%)，30 自然日端点')
    ret_3m = Column(SafeNumeric(10, 4), nullable=True, comment='近3月区间收益率(%)，90 自然日端点')
    ret_1y = Column(SafeNumeric(10, 4), nullable=True, comment='近1年区间收益率(%)，365 自然日端点')

    sample_points = Column(Integer, nullable=False, default=0, comment='参与计算的净值点数')
    basis = Column(String(16), nullable=False, comment='口径/可信度：acc_nav / distorted / insufficient')
    window_label = Column(String(16), nullable=False, comment='窗口中文标签（如「近3年」）')
    caliber_version = Column(
        Integer,
        nullable=False,
        default=2,
        server_default=text('2'),
        comment='口径版本；与 fund_risk_metrics_job.CALIBER_VERSION 不符即作废（改口径先 bump）',
    )

    __table_args__ = (
        UniqueConstraint('fund_code', 'as_of', name='uq_fund_risk_metrics_code_asof'),
        # 按指标横向筛：`WHERE basis='acc_nav' ORDER BY sharpe DESC` 走它
        Index('ix_fund_risk_metrics_basis_sharpe', 'basis', 'sharpe'),
        Index('ix_fund_risk_metrics_type', 'fund_type_id'),
        Index('ix_fund_risk_metrics_caliber', 'caliber_version'),
    )


class FundLeaderboardSnapshot(Base, PrimaryKeyMixin):
    """基金池优选：第三方榜单的**每日快照**（探市页，2026-12 产品决策）。

    数据来源（谁的数据）
    --------------------
    `GET https://www.fundfof.com/api/fund-rankings/all`（免鉴权，实测 200、约 24KB）。
    返回 13 个榜单：recovery / aggressive / excess / defensive / sentiment / newhigh /
    rebalance / highfall / upi / hk_stock / overseas_qdii / rolling_upi / stepwise_rising。
    这是**第三方算好的榜单结果**，不是我们的净值计算结果。

    为什么只存快照、不抓全市场历史净值（为什么借数据）
    --------------------------------------------------
    产品决策：抓全市场历史净值再自行复现 13 套榜单口径，成本过高（请求量/存储/口径对齐
    都是另一张卡的量级）；探市页要的只是「今天第三方怎么看」的结果快照。因此本表只落
    「榜单 × 基金 × 日期」一行，不复制上游的净值历史，也不重算任何指标。

    `payload` 的语义边界（严禁跨榜混算 / 统一染色）
    ------------------------------------------------
    `yield_value` 在不同榜含义完全不同：收益（aggressive / highfall）、新高天数（newhigh）、
    情绪值（sentiment）、UPI（upi / rolling_upi）……所以整行原样存 JSON，**不抽数值列、
    不跨榜排序、不按统一色阶染色**，由前端按 board_key 自行解释。只冗余 `fund_name` /
    `rank` 两个通用展示列（且 rank 也只是名次，不是可比的业绩数值）。

    降级与换源自实现条件
    --------------------
    - 上游失败 / 关停开关：job 不写库，读侧按 `as_of` 判 `stale`，无快照返回空榜（绝不造数）；
    - 换源自实现触发条件：上游加鉴权 / 改结构 / 限流封禁，或我们要自定义榜单口径（自有净值
      覆盖足够）时，按 `fund_leaderboard_provider.fetch_from_eastmoney_fallback` 的 TODO 口径
      切到东财开放式基金排行（偏收益维度），或切自研计算；切换时保留 (board_key, fund_code,
      as_of) 幂等键与 payload 原样语义，避免读侧契约跟着改。

    字段读者（AGENTS.md 数据策略硬约束 §1）
    ---------------------------------------
    `board_key` / `fund_code` / `as_of` → 唯一约束 + 读侧分组；`fund_name` / `rank` → 榜单行
    通用展示；`payload` → 前端按榜解释全部原始字段；`fetched_at` → 抓取审计 / 排障。
    """

    __tablename__ = 'fund_leaderboard_snapshots'

    board_key = Column(String(40), nullable=False, comment='榜单 key（源端 board_key，13 个固定值）')
    fund_code = Column(String(24), nullable=False, comment='基金代码，保留源端后缀（如 000001.OF / 513000.SH）')
    fund_name = Column(
        String(120), nullable=False, default='', comment='基金名称（冗余展示列，来自 payload 同名行字段）'
    )
    rank = Column(Integer, nullable=True, comment='源端名次（1 起；缺失为 NULL；仅榜内有序，跨榜不可比）')
    # 源端绝大多数榜不带净值日期（实测仅 overseas_qdii 逐行有 nav_end）。优先取行内 nav_end，
    # 缺失时取抓取日（上海时区）——那是**快照日**而非净值日，前端不得把它当净值日解读。
    as_of = Column(Date, nullable=False, comment='榜单日期：优先行内 nav_end，缺失为抓取日（上海）')
    payload = Column(JSON, nullable=False, comment='源端整行原样 JSON；yield_value 各榜口径不同，禁止跨榜混算/染色')
    fetched_at = Column(DateTime, nullable=False, default=now_shanghai, comment='实际抓取时刻（东八区，审计用）')

    __table_args__ = (
        UniqueConstraint('board_key', 'fund_code', 'as_of', name='uq_fund_leaderboard_board_code_asof'),
        # 读路径：先取 MAX(as_of)，再按 (as_of, board_key) 整批取回当前快照
        Index('ix_fund_leaderboard_asof_board', 'as_of', 'board_key'),
        Index('ix_fund_leaderboard_code', 'fund_code'),
    )


class BlackhorseCandidate(Base, PrimaryKeyMixin):
    """黑马基金经理候选池（#3718，预计算快照，**请求时只读本表**）。

    谁在用 / 什么场景
    -----------------
    探市「黑马候选」面板：按任期年化回报排序展示候选经理、规模、代表作。
    请求路径只读 ``MAX(as_of)`` 那一批快照，**不直连 fundfof**：
    全市场 4309 位逐个实时调 API 要数小时，与 owner 约束冲突。

    口径
    ----
    - ``median_annualized_return`` 是**主信号**：源端每段任期的
      ``(1+RETURN_IN_OFFICE)^(365/DAYS_IN_OFFICE)-1`` 取中位数（实测于洋 ~11.3%、
      张坤 ~4.1%）。**不用 managers.best_return**——那是累计值、口径不可比；
    - 代表作取「在任（``END_DATE IS NULL``）且任期满一年」中年化最高的一只，
      选择逻辑只在 ``services/manager/representative_fund.py`` 一份；
    - ``as_of`` 是抓取日快照，季度刷新；无候选时表里没有该日行，前端显示「暂无候选」，
      不写 0、不造数。

    字段读者（数据策略硬约束 §1）
    ------------------------------
    ``mgr_id`` / ``as_of`` → 唯一键 + 读侧筛选；``manager_name`` / ``company_name`` /
    ``sum_scale`` → 列表展示与规模门槛审计；``median_annualized_return`` /
    ``tenure_count`` → 排序与「可比样本数」提示；``representative_*`` → 代表作展示；
    ``fetched_at`` → 抓取审计。
    """

    __tablename__ = 'blackhorse_candidates'

    mgr_id = Column(Integer, nullable=False, comment='managers.id（本地经理主键）')
    manager_name = Column(String(60), nullable=False, default='', comment='经理姓名（快照冗余，避免展示时再联表）')
    company_name = Column(String(80), nullable=False, default='', comment='公司名（fundfof 口径，只读展示）')
    sum_scale = Column(Float, nullable=True, comment='管理规模(亿)，来自 managers.sum_scale；缺失为 NULL')
    median_annualized_return = Column(Float, nullable=False, comment='主信号：全任期年化回报中位数（小数，0.08 = 8%）')
    tenure_count = Column(Integer, nullable=False, default=0, comment='参与中位数计算的任期段数（样本量提示）')
    passed_tenure_ratio = Column(Float, nullable=True, comment='可比任期中年化>=8%的占比（样本透明度）')
    representative_fund_code = Column(
        String(12), nullable=True, comment='代表作基金裸码（在管、满一年、年化最高且为正）'
    )
    representative_fund_name = Column(String(120), nullable=True, comment='代表作基金简称')
    representative_annualized_return = Column(Float, nullable=True, comment='代表作任期年化回报（小数）')
    representative_days = Column(Integer, nullable=True, comment='代表作任期天数（口径透明）')
    representative_max_drawdown_1y = Column(Float, nullable=True, comment='代表作近一年最大回撤绝对值；缺失为 NULL')
    representative_latest_scale = Column(Float, nullable=True, comment='代表作最新披露规模(亿)；缺失为 NULL')
    representative_scale_change = Column(Float, nullable=True, comment='代表作最新规模环比变化率；缺失为 NULL')
    representative_health_flags = Column(
        String(200), nullable=True, default='', comment='代表作健康度关注标签（JSON 数组字符串）'
    )
    as_of = Column(Date, nullable=False, comment='候选池快照日（抓取日，东八区）')
    fetched_at = Column(DateTime, nullable=False, default=now_shanghai, comment='实际抓取时刻（审计用）')

    __table_args__ = (
        UniqueConstraint('mgr_id', 'as_of', name='uq_blackhorse_mgr_asof'),
        # 读路径：先取 MAX(as_of)，再按 as_of + 年化倒序整批取回
        Index('ix_blackhorse_asof_return', 'as_of', 'median_annualized_return'),
    )


class BlackhorseCandidateRun(Base, PrimaryKeyMixin):
    """黑马候选池每轮预计算运行状态（2026-12-31：分批写库 + 断点续跑 + 完成闸门）。

    为什么要这张表：全市场一轮要跑约半小时，候选逐批提交后**中断会留下半批行**；
    读侧若直接取 ``MAX(as_of)`` 会把半批榜单当完整排名展示（静默少人）。
    故用 ``status`` 记本轮到没跑完，读侧只认 ``complete`` 的最新 ``as_of``；
    同一 ``as_of`` 的 ``running`` 行保留 ``last_mgr_id`` 断点，重启后从游标之后续跑。
    """

    __tablename__ = 'blackhorse_candidate_runs'

    as_of = Column(Date, nullable=False, unique=True, comment='本轮快照日（抓取日，东八区）')
    status = Column(String(16), nullable=False, default='running', comment='running / complete')
    last_mgr_id = Column(Integer, nullable=True, comment='断点：已处理到的最末 managers.id')
    processed = Column(Integer, nullable=False, default=0, comment='已处理经理数（含无可比任期 / 未过门槛）')
    candidates = Column(Integer, nullable=False, default=0, comment='已落库候选数')
    started_at = Column(DateTime, nullable=False, default=now_shanghai)
    finished_at = Column(DateTime, nullable=True)


class ManagerProfileCache(Base, PrimaryKeyMixin):
    """基金经理画像快照（经理详情页按需懒加载，**请求路径只读本表**）。

    谁在用 / 什么场景
    -----------------
    基金经理详情页（``/manager/MGR_xxx``）：首访某经理时若本表无快照或对应块过期，
    才经 ``manager_profile_on_demand`` 单只调一次见基行事 MCP（``sfg_manager``），
    把画像标量 + 分年度业绩 + 换手序列整块落这里。二次访问与长尾经理零外部请求。

    ## 为什么不写进 managers 实体表 / connector_trade_cache

    - ``managers`` 是实体主表，``sum_scale``/``best_return`` 把外部标量塞进实体列、
      又无 ``source``/``fetched_at``，是反面教材；FOF 的大块 JSON（分年度+换手）
      更不能撑宽主表。
    - ``connector_trade_cache`` 是 ``user_id + trade_id`` 用户交易维度，经理画像是
      全局共享、与用户无关，硬塞要伪造 user_id、语义崩坏。
    故单独建本表，只照搬「unique key + payload + fetched_at」范式。

    ## 数据生命周期（v5 分频，用户 2026-12-17 拍板）

    ``payload_json`` 整块存，但每块自带 ``as_of`` / ``source``；读侧按块判 stale：
    ``profile``(月) / ``annual``(月) / ``turnover``(季)。``upstream_updated_at`` 取上游
    ``HUPDATETIME`` 做变更检测——未变则只更 ``fetched_at``、不重写 payload（省 token）。

    字段读者：``mgr_code`` → 唯一键 + 读侧检索；``payload_json`` → 出参装配；
    ``fetched_at`` / ``upstream_updated_at`` → stale 判定与变更检测；``status`` →
    错误快照不覆盖好数据（``error`` 行不作快照）。
    """

    __tablename__ = 'manager_profile_cache'

    mgr_code = Column(String(24), nullable=False, comment='managers.mgr_code（业务唯一键，大小写敏感归一后）')
    #: JSON：{"profile": {...}, "annual": [...], "turnover": [...], "source": "...", "as_of": {...}}
    payload_json = Column(JSON, nullable=False)
    fetched_at = Column(DateTime, nullable=False, default=now_shanghai, comment='实际抓取时刻（审计 + stale 判定）')
    upstream_updated_at = Column(String(40), nullable=True, comment='上游 HUPDATETIME（变更检测：未变只更 fetched_at）')
    source = Column(String(30), nullable=False, default='seefundgo', comment='数据来源标识')
    status = Column(String(16), nullable=False, default='ok', comment='ok / error；error 行不作为快照展示')

    __table_args__ = (
        UniqueConstraint('mgr_code', name='uq_manager_profile_cache_mgr'),
        Index('ix_manager_profile_cache_fetched', 'mgr_code', 'fetched_at'),
    )


class ManagerScore(Base, PrimaryKeyMixin):
    """基金经理评分 / 画像当前快照（经理详情页「经理评分」区块，**不过期**）。

    ## 为什么单独建表（不塞进 manager_profile_cache）

    ``manager_profile_cache`` 是见基行事 FOF 画像（平台系统 Token，按块 TTL 30/90 天
    判 stale）；本表是**用户通道**能力（华泰经理评分 / 天天基金画像），两家的数据形态
    完全不同（7 维百分位 vs 业绩风险指标），且用户 2026-12-22 明确要求：**持久化、
    不要过期、旧数据不删**。按 ``(mgr_code, provider)`` 存当前值，上游内容变化时由
    :class:`ManagerScoreHistory` 追加一行历史（可观察指标）。

    ## 数据生命周期

    - 写入只在「用户已连接对应 provider 且详情页触发查询」时发生（懒加载，不跑全量）；
    - **不设 TTL、不因过期删除**：用户再次访问直接读本表，不重复烧用户额度；
    - 显式 ``refresh=1`` 才重拉；拉取失败保留旧行（好数据不被错误覆盖）；
    - ``payload_json`` 为归一化后的统一结构（见 ``services/manager/manager_score_sources``）。

    字段读者：``mgr_code`` + ``provider`` → 唯一键；``payload_json`` → 出参装配；
    ``as_of`` → 上游数据截止日（界面标注时效）；``fetched_at`` → 实际抓取时刻。
    """

    __tablename__ = 'manager_score'

    mgr_code = Column(String(24), nullable=False, comment='managers.mgr_code（归一后的小写裸码）')
    provider = Column(String(20), nullable=False, comment='数据源：htbr 华泰经理评分 / ttfund 天天基金画像')
    #: JSON：归一化后的统一结构（htbr: dimensions[]；ttfund: profile/performance/risk_metrics）
    payload_json = Column(JSON, nullable=False)
    as_of = Column(String(10), nullable=True, comment='上游数据截止日 YYYY-MM-DD（可空）')
    fetched_at = Column(DateTime, nullable=False, default=now_shanghai, comment='实际抓取时刻')

    __table_args__ = (
        UniqueConstraint('mgr_code', 'provider', name='uq_manager_score_mgr_provider'),
        Index('ix_manager_score_provider_fetched', 'provider', 'fetched_at'),
    )


class ManagerScoreHistory(Base, PrimaryKeyMixin):
    """经理评分 / 画像历史快照（**只在成功获取且内容变化时追加**）。

    用户要求把已算出的结果作为「可观察指标」留在系统里：同一经理同一 provider
    的 payload 与当前行不同（如华泰重新打分、天天基金风险指标滚动）时追加一行，
    内容未变只更新 :class:`ManagerScore` 的 ``fetched_at``，不产生重复历史。
    """

    __tablename__ = 'manager_score_history'

    mgr_code = Column(String(24), nullable=False, comment='managers.mgr_code')
    provider = Column(String(20), nullable=False, comment='数据源标识')
    payload_json = Column(JSON, nullable=False, comment='当次归一化后的完整结构')
    as_of = Column(String(10), nullable=True, comment='上游数据截止日 YYYY-MM-DD')
    fetched_at = Column(DateTime, nullable=False, default=now_shanghai, comment='实际抓取时刻')

    __table_args__ = (Index('ix_manager_score_history_mgr_provider', 'mgr_code', 'provider', 'fetched_at'),)


class ManagerScoreFetchState(Base, PrimaryKeyMixin, TimestampMixin):
    """经理评分批量预取的抓取状态 / 游标（每 ``(mgr_code, provider)`` 一行）。

    与 :class:`ManagerScore`（只有成功快照）分开：失败/空结果没有快照行，但仍需记录
    尝试时间、失败类型与冷却，否则每轮都会反复烧配额（实测已离任经理 `recordCount=0`）。
    字段读者：``last_success_at`` → 30 天到期判定；``next_retry_at`` → 冷却过滤；
    ``company_sig`` → 公司变更即解除冷却（经理换公司后能重新拉）；
    ``last_personal_code`` → 空结果重试直接按 id 复取、少一次 resolve。
    """

    __tablename__ = 'manager_score_fetch_state'

    mgr_code = Column(String(24), nullable=False, comment='managers.mgr_code（归一后的小写裸码）')
    provider = Column(String(20), nullable=False, comment='数据源：当前仅 htbr')
    last_attempt_at = Column(DateTime, nullable=True, comment='最近一次尝试时刻')
    last_success_at = Column(DateTime, nullable=True, comment='最近一次成功落库时刻')
    last_status = Column(String(16), nullable=False, default='pending', comment='ok/empty/ambiguous/error')
    last_message = Column(String(120), nullable=True, comment='失败说明（截断，仅排查用）')
    fail_count = Column(Integer, nullable=False, default=0, comment='连续失败次数（成功清零）')
    next_retry_at = Column(DateTime, nullable=True, comment='冷却截止（到期前不重试）')
    company_sig = Column(String(80), nullable=True, comment='上次尝试时的公司名（公司变则解除冷却）')
    last_personal_code = Column(String(32), nullable=True, comment='已解析的华泰 personalCode')

    __table_args__ = (
        UniqueConstraint('mgr_code', 'provider', name='uq_manager_score_fetch_state_mgr_provider'),
        Index('ix_manager_score_fetch_state_provider_retry', 'provider', 'next_retry_at'),
    )


class ProviderDailyUsage(Base, PrimaryKeyMixin, TimestampMixin):
    """外部数据源系统 Key 的每日调用计数（配额台账，market 域）。

    读者：批量预取 job 计算「今日还可调用几次」。配额是**整把 Key 共享**的
    （华泰 500/日，``etf_connectors/usage_ledger.py``），其它华泰 job 与批量预取
    都经 ``invoke_etf(user_id=None)`` 记同一本账。``usage_date`` 为东八区自然日。
    """

    __tablename__ = 'provider_daily_usage'

    provider = Column(String(20), nullable=False, comment='数据源标识（htbr 等）')
    usage_date = Column(Date, nullable=False, comment='统计日（东八区自然日）')
    count = Column(Integer, nullable=False, default=0, comment='当日系统 Key 已调用次数')

    __table_args__ = (UniqueConstraint('provider', 'usage_date', name='uq_provider_daily_usage_provider_date'),)


class FundScaleHistory(Base, PrimaryKeyMixin, TimestampMixin):
    """基金**季频规模与份额变动**（P1，2026-12-23）。

    ## 谁的什么问题

    深度分析有两条判据要靠它，而库里此前**一条历史规模都没有**：
    `funds.scale` / `recent_shares` 只是"最近一次快照"（`fund_scale_open_sina`），
    既算不出规模时序，也算不出申赎——于是「规模未过载」「无赎回负反馈」两条恒为
    「数据未接入」。

    ## 为什么一张表装两件事

    同一个上游（天天基金 F10 `FundArchivesDatas.aspx?type=gmbd`，一次请求给全史）
    同一报告期、同一行里就带着「期末净资产 + 期间申购 + 期间赎回」。
    拆两张表等于把一次抓取的结果劈成两半、还要靠 `(fund_code, report_date)` 再拼回去
    ——多一份时序表要维护，换不来任何东西。

    ## 口径（**别和 `funds.scale` 混**）

    - `net_assets` 是**季报披露的期末净资产**（含各类份额合计），可跨期比较；
    - `funds.scale` 是「最近总份额 × 单位净值」的**当前估算**（单一快照、来源不同）；
    - 两者数值接近但不等价，**不可互相替代**。判「容量过载」必须用本表（需要时序
      与同风格池横向比较），判「现在多大」用 `funds.scale` 即可。

    ## 按需存

    逐只抓取（每只 1 次请求），故只按**目标池**回填
    （持仓 ∪ 自选 ∪ 分析热集），不做全市场 —— `data-strategy.md` §4.3 第 3 条。

    字段读者：`(fund_code, report_date)` → 唯一键/时序查询；`net_assets` → 规模分位；
    `subscribe_shares` / `redeem_shares` / `total_shares` → 净赎回占比。
    """

    __tablename__ = 'fund_scale_history'

    fund_code = Column(String(6), nullable=False, comment='基金代码')
    report_date = Column(Date, nullable=False, comment='报告期截止日（季末）')
    #: 以下四个单位为**亿份 / 亿元**，与上游 F10 页面一致（不换算成元，避免大数精度问题）
    subscribe_shares = Column(SafeNumeric(18, 4), nullable=True, comment='期间申购（亿份）')
    redeem_shares = Column(SafeNumeric(18, 4), nullable=True, comment='期间赎回（亿份）')
    total_shares = Column(SafeNumeric(18, 4), nullable=True, comment='期末总份额（亿份）')
    net_assets = Column(SafeNumeric(18, 4), nullable=True, comment='期末净资产（亿元）')
    nav_change_rate = Column(SafeNumeric(12, 4), nullable=True, comment='净资产变动率（%，上游原文）')
    source = Column(String(30), nullable=False, default='em_f10_gmbd', comment='来源标识')

    __table_args__ = (
        UniqueConstraint('fund_code', 'report_date', name='uq_fund_scale_history_code_date'),
        Index('ix_fund_scale_history_report', 'report_date'),
    )


class ManagerAnalysisCache(Base, PrimaryKeyMixin, TimestampMixin):
    """经理深度分析的**派生结果**缓存（S3，2026-12-23）。

    ## 为什么存派生结果、不存原始序列

    一次分析的输入是日频净值 + 指数日线（一个窗口几百到几千个点），输出是几个标量
    （α / β / 象限均值 / 相关矩阵 / 回撤）。两者量级差三个数量级，故只存结论
    （`data-strategy.md` §1「数据策略由产品场景驱动」、§5「对 L3/L4 不存是默认选项」）。
    原始净值仍只在 `daily_worth`（热集）里，不因本功能另存一份。

    ## 为什么唯一键必须含 `fingerprint`（与 `manager_score` 的关键差别）

    `manager_score` 是「不过期、不删除」的当前快照——它的 payload 来自用户通道、口径
    固定，旧值只是「旧」。本表的值是**由输入算出来的**：算法版本一改、窗口一换、
    指数腿一替、上游多了一个交易日，旧值就不是「旧」而是**错**，且会静默冒充新值。

    故唯一键是 `(mgr_code, fingerprint)`，`fingerprint` 由「算法版本 + 标的 + 窗口 +
    各数据源最新日期」哈希得出；四要素任一变化即 miss、从头重算。
    **不要**为了省一次重算就把 fingerprint 里的数据截止日去掉——那正是它存在的理由。

    字段读者：`mgr_code` → 详情页查询入口；`fingerprint` → 命中判定；
    `payload_json` → 出参装配；`as_of` → 界面标注数据时效；
    `computed_at` → LRU 淘汰与「上次计算时间」。
    """

    __tablename__ = 'manager_analysis_cache'

    mgr_code = Column(String(24), nullable=False, comment='managers.mgr_code（归一后的小写裸码）')
    fingerprint = Column(String(64), nullable=False, comment='输入指纹（算法版本+标的+窗口+各源数据截止日）')
    algo_version = Column(String(16), nullable=False, comment='算法版本；改口径必须 bump，否则旧值冒充新值')
    as_of = Column(String(10), nullable=True, comment='数据截止日 YYYY-MM-DD（界面标注时效）')
    payload_json = Column(JSON, nullable=False, comment='四块派生结果（市值档/归因/象限/相关/回撤）')
    computed_at = Column(DateTime, nullable=False, default=now_shanghai, comment='计算时刻（LRU 淘汰依据）')

    __table_args__ = (
        UniqueConstraint('mgr_code', 'fingerprint', name='uq_manager_analysis_cache_key'),
        Index('ix_manager_analysis_cache_mgr_time', 'mgr_code', 'computed_at'),
    )


class ManagerSayDoCache(Base, PrimaryKeyMixin):
    """经理「说与做一致性」快照（P2，#4037 · 季报原文对账）。

    ## 为什么单独建表，不塞进 `manager_analysis_cache`

    `manager_analysis_cache` 的值是**本地库算出来的**，指纹含「算法版本 + 标的 + 窗口 +
    各数据源最新日期」，任何输入变化都必须重算。本表的值是**上游给的结构化结论**
    （行业对照明细 + 摘句），输入只有「上游某只基金某报告期」，判过期的维度完全不同
    （季报频 TTL，不是指纹）。塞一起会让「上游更新了季报」和「本地净值多了一天」
    互相触发重算——两件毫无关系的事绑在一个键上。

    ## 只存最新一期季报原文 + 摘句（2026-12-31 口径）

    `payload_json` 每行保存：行业名 / 上游标签原值 / 动作标签 / 一句原文引句 +
    该句在原文中的偏移 / **最新一期 `content` 原文**（约 3 KB/经理）。
    取数已走见基行事 MCP 的共享系统 Token，每次调用全量返回 58 期 ≈ 178 KB
    并记一次 `mcp_call_logs`；落一份本期原文用于页面阅读，缓存命中即不再调上游，
    省去重复 Token/积分成本。无 schema 变更，沿用 `payload_json`。

    ## 生命周期

    - `mgr_code` 唯一：同一经理只留最新一期，不堆历史（历史对账没有产品场景）；
    - `fetched_at` 判 stale（`CACHE_TTL_DAYS`）；过期先尝试刷新，刷新失败**保留旧行**
      并标注 stale——十天前的对账比一句「取不到」有用；
    - `status='error'` 的行不覆盖好数据（同 `manager_profile_cache` 口径）。

    字段读者：`mgr_code` → 详情页查询入口；`payload_json` → 出参装配；
    `fetched_at` → stale 判定与界面时效标注；`source` / `status` → 来源与健康度审计。
    """

    __tablename__ = 'manager_say_do_cache'

    mgr_code = Column(String(24), nullable=False, comment='managers.mgr_code（归一后的小写裸码）')
    #: JSON：{label, summary, fund_code, report_date, counts, nodes[{industry, label, quote, ...}]}
    payload_json = Column(JSON, nullable=False, comment='结构化对账结果（摘句 + 枚举标签 + 报告期，不含原文全文）')
    fetched_at = Column(DateTime, nullable=False, default=now_shanghai, comment='抓取时刻（stale 判定 + 界面时效）')
    source = Column(String(30), nullable=False, default='seefundgo', comment='数据来源标识')
    status = Column(String(16), nullable=False, default='ok', comment='ok / error；error 行不作为快照展示')

    __table_args__ = (
        UniqueConstraint('mgr_code', name='uq_manager_say_do_cache_mgr'),
        Index('ix_manager_say_do_cache_fetched', 'mgr_code', 'fetched_at'),
    )


class ExternalIdMapping(Base, PrimaryKeyMixin):
    """跨平台外部 ID 解析缓存（2026-12-19，华泰经理内码等）。

    ## 解决谁的什么问题

    各 ETF/数据平台各有自己的实体编码体系，互不相通：华泰经理 ``personalCode``
    （恒生聚源内码，如张坤 ``101001615``）、天天基金 ``manager_id``、聚源 ``innerCode``…
    用户只知道「经理姓名 / 基金名」，不知道任何一家的内码。此前能力卡把华泰经理评分
    直接暴露给用户，模型被迫自己猜 ID，把天天基金的 ``30189744`` 填进华泰参数 → 400。

    本表缓存「平台 + 实体类型 + 名称(+公司) → 该平台内码」，让 Agent 先用**姓名**查
    缓存/解析、再拿真实内码调业务接口。**这是解析结果的投影缓存，不是第二套真源**：
    写入只来自各平台真实 resolve 接口的返回（``source='resolve'``）；唯一例外是原有
    ``INNER_CODE_BY_FUND`` 策展映射迁移过来的种子（``source='seed'``），绝不人工猜值。

    ## 为什么唯一键含 company

    姓名不唯一（本地 ``managers`` 实测 119 组重名，最多「吴昊」6 位）。华泰
    ``fund-manager-resolve`` 返回的候选自带 ``companyAbbrName``，故用
    ``(platform, entity_type, name, company)`` 四元组消歧；同公司同名仍冲突时由
    调用方按候选列表让用户选（不落库，避免覆盖错行）。

    ## 生命周期

    同 ``manager_profile_cache`` 范式：``fetched_at`` 判 stale（默认 30 天），
    命中未 stale 即返回；``status='error'`` 的行不覆盖既有好数据。
    """

    __tablename__ = 'external_id_mapping'

    platform = Column(String(30), nullable=False, comment='平台标识（英文）：htbr/ttfund/efund/fsfund/etfirst')
    entity_type = Column(String(20), nullable=False, default='manager', comment='实体类型：manager/fund/index')
    name = Column(String(120), nullable=False, comment='查询名（经理姓名/基金名，归一后）')
    company = Column(String(80), nullable=False, default='', comment='公司简称（消歧用，空串表示不区分）')
    external_id = Column(String(64), nullable=False, comment='该平台内码（如华泰 personalCode）')
    payload_json = Column(JSON, nullable=True, comment='解析候选快照（含公司/性别等，供展示复用）')
    fetched_at = Column(DateTime, nullable=False, default=now_shanghai, comment='解析时刻（审计 + stale 判定）')
    source = Column(String(30), nullable=False, default='resolve', comment='数据来源标识')
    status = Column(String(16), nullable=False, default='ok', comment='ok / error；error 行不覆盖好数据')

    __table_args__ = (
        UniqueConstraint('platform', 'entity_type', 'name', 'company', name='uq_ext_id_platform_type_name_co'),
        Index('ix_ext_id_lookup', 'platform', 'entity_type', 'name'),
    )


class EtfPcfDaily(Base, PrimaryKeyMixin, TimestampMixin):
    """ETF 申赎成份清单（华泰 ``etf-pcf-data`` 实测 17 字段，公开市场参考数据）。

    与 ``fund_holdings`` 的区别：后者是基金**季报**披露持仓（滞后、口径由基金公司
    决定），本表是 ETF 做市商每日公布的**申赎清单**——含现金替代标志/比例、申购
    溢价/赎回折价、申万一级行业直出与清单日收盘价，是主动 ETF 穿透的「明牌」。

    非用户账本事实：这里的 ``stock_amount`` 是申赎单位下的成份股数量，**不是**
    用户持仓份额，绝不可与 ``positions`` 混用。写链路
    ``services/sync/jobs/etf_pcf_daily_job.py`` 按 (fund_code, trading_day, secu_code)
    覆盖式 upsert，``source`` 记来源。
    """

    __tablename__ = 'etf_pcf_daily'

    fund_code = Column(String(10), nullable=False, comment='ETF 基金代码（如 581090）')
    trading_day = Column(Date, nullable=False, comment='清单交易日')
    inner_code = Column(Integer, comment='ETF 上游内码')
    secu_code = Column(String(10), nullable=False, comment='成份股代码')
    secu_abbr = Column(String(40), comment='成份股简称')
    secu_inner_code = Column(Integer, comment='成份股上游内码')
    stock_amount = Column(SafeNumeric(16, 4), comment='申赎单位下的成份股数量（非用户持仓）')
    cash_substitute_sign = Column(Integer, comment='现金替代标志（上游 sign 原值）')
    cash_substitute_sign_descrip = Column(String(20), comment='现金替代标志说明（如「允许」）')
    cash_substitute_proportion = Column(SafeNumeric(10, 4), comment='现金替代比例')
    apply_cash_premium_rate = Column(SafeNumeric(10, 4), comment='申购现金溢价率')
    redeem_cash_discount_rate = Column(SafeNumeric(10, 4), comment='赎回现金折价率')
    fixed_substitute_sum = Column(SafeNumeric(16, 4), comment='固定替代金额')
    apply_substitute_sum = Column(SafeNumeric(16, 4), comment='申购替代金额')
    redeem_substitute_sum = Column(SafeNumeric(16, 4), comment='赎回替代金额')
    first_industry_name = Column(String(40), comment='申万一级行业（上游直出）')
    close_price = Column(SafeNumeric(12, 4), comment='清单日成份股收盘价')
    update_time = Column(String(30), comment='上游清单更新时间')
    source = Column(String(20), default='htbr', comment='数据来源')

    __table_args__ = (
        UniqueConstraint('fund_code', 'trading_day', 'secu_code', name='uq_etf_pcf_daily'),
        Index('ix_etf_pcf_daily_day', 'trading_day', 'fund_code'),
    )


class FundHolderStructure(Base, PrimaryKeyMixin, TimestampMixin):
    """基金半年报 / 年报的**持有人结构**（P5-2 #4181）。

    上游为天天基金 F10 `FundArchivesDatas.aspx?type=cyrjg`，一次请求给全史：
    公告日期 / 机构持有比例 / 个人持有比例 / 内部持有比例 / 总份额（亿份）。
    比例单位与上游一致为百分数（0.43 表示 0.43%），不换算成小数。

    口径提示：F10 的「内部持有比例」是基金管理公司内部从业人员持有份额占比
    （含 ETF 联接基金所持份额），映射到事实层的 `employee_holding_ratio`；
    上游**没有**基金经理自持比例，该字段保持 `null` + `reason`，不臆造。
    """

    __tablename__ = 'fund_holder_structure'

    fund_code = Column(String(6), nullable=False, comment='基金代码')
    report_date = Column(Date, nullable=False, comment='定期报告公告日期（半年末 / 年末）')
    institution_ratio = Column(SafeNumeric(8, 4), nullable=True, comment='机构持有比例（%，上游原文）')
    retail_ratio = Column(SafeNumeric(8, 4), nullable=True, comment='个人持有比例（%，上游原文）')
    employee_holding_ratio = Column(SafeNumeric(8, 4), nullable=True, comment='内部持有比例（%，上游原文）')
    total_shares_yi = Column(SafeNumeric(18, 4), nullable=True, comment='总份额（亿份，上游原文）')
    source = Column(String(30), nullable=False, default='em_f10_cyrjg', comment='来源标识')

    __table_args__ = (
        UniqueConstraint('fund_code', 'report_date', name='uq_fund_holder_structure_code_date'),
        Index('ix_fund_holder_structure_report', 'report_date'),
    )


class FundProfitStatement(Base, PrimaryKeyMixin, TimestampMixin):
    """基金半年报 / 年报的**利润表**（P5-2 #4181）。

    上游为天天基金 F10 `FundArchivesDatas.aspx?type=lrfpb`，一次请求给多个报告期，
    金额单位为**元**（与上游一致，不换算成万元/亿元）。本表只存事实层用到的科目，
    与 `fee_ratios` 的「年化费率快照」严格分列：这里存的是**本期实际计提金额**。

    字段读者：`(fund_code, report_date)` → 唯一键与最新期查询；
    `net_profit` / `investment_income` / `fair_value_change` / `trading_fee` → 维度④。
    """

    __tablename__ = 'fund_profit_statement'

    fund_code = Column(String(6), nullable=False, comment='基金代码')
    report_date = Column(Date, nullable=False, comment='定期报告截止日（半年末 / 年末）')
    total_income = Column(SafeNumeric(20, 2), nullable=True, comment='一、收入（元）')
    investment_income = Column(SafeNumeric(20, 2), nullable=True, comment='2.投资收益（元）')
    fair_value_change = Column(SafeNumeric(20, 2), nullable=True, comment='3.公允价值变动收益（元）')
    total_expenses = Column(SafeNumeric(20, 2), nullable=True, comment='减：二、费用（元）')
    management_fee = Column(SafeNumeric(20, 2), nullable=True, comment='1.管理人报酬（元，本期实际计提）')
    custody_fee = Column(SafeNumeric(20, 2), nullable=True, comment='2.托管费（元，本期实际计提）')
    sales_service_fee = Column(SafeNumeric(20, 2), nullable=True, comment='3.销售服务费（元，本期实际计提）')
    trading_fee = Column(SafeNumeric(20, 2), nullable=True, comment='4.交易费用（元，本期实际计提）')
    total_profit = Column(SafeNumeric(20, 2), nullable=True, comment='三、利润总额（元）')
    income_tax = Column(SafeNumeric(20, 2), nullable=True, comment='减：所得税费用（元）')
    net_profit = Column(SafeNumeric(20, 2), nullable=True, comment='四、净利润（元，即本期利润）')
    source = Column(String(30), nullable=False, default='em_f10_lrfpb', comment='来源标识')

    __table_args__ = (
        UniqueConstraint('fund_code', 'report_date', name='uq_fund_profit_statement_code_date'),
        Index('ix_fund_profit_statement_report', 'report_date'),
    )


class FundPeriodicReportMetrics(Base, PrimaryKeyMixin, TimestampMixin):
    """基金半年报/年报正文扩展指标（P6-1 #4194）。

    上游为东方财富公告正文接口（JJGG 定期报告列表 + ann 分页全文）。比例单位为
    百分数（96.65 表示 96.65%），份额区间单位为万份且按原文档位结构化，不折算点估计；
    金额单位为元。与 `fund_holder_structure` / `fund_profit_statement` 并列按报告期
    唯一键存，缺失字段显式 `NULL`，不填 0、不估算、不以员工持有冒充经理自持。
    """

    __tablename__ = 'fund_periodic_report_metrics'

    fund_code = Column(String(6), nullable=False, comment='基金代码')
    report_date = Column(Date, nullable=False, comment='定期报告截止日（半年末 / 年末）')
    holder_accounts = Column(Integer, nullable=True, comment='期末基金份额持有人户数（户）')
    avg_shares_per_account = Column(SafeNumeric(18, 2), nullable=True, comment='户均持有的基金份额（份）')
    institution_shares = Column(SafeNumeric(24, 2), nullable=True, comment='机构投资者持有份额合计（份）')
    retail_shares = Column(SafeNumeric(24, 2), nullable=True, comment='个人投资者持有份额合计（份）')
    institution_share_ratio = Column(SafeNumeric(8, 4), nullable=True, comment='机构占总份额比例（%，合计）')
    retail_share_ratio = Column(SafeNumeric(8, 4), nullable=True, comment='个人占总份额比例（%，合计）')
    employee_shares = Column(SafeNumeric(24, 2), nullable=True, comment='从业人员持有份额合计（份）')
    employee_share_ratio = Column(SafeNumeric(8, 4), nullable=True, comment='从业人员占基金总份额比例（%，合计）')
    executive_holding_range = Column(String(60), nullable=True, comment='高管/投研负责人持有份额总量区间原文（万份）')
    manager_holding_range = Column(String(60), nullable=True, comment='基金经理持有本开放式基金份额总量区间原文')
    manager_holding_lower_wan = Column(SafeNumeric(14, 2), nullable=True, comment='经理自持区间下限（万份）')
    manager_holding_upper_wan = Column(SafeNumeric(14, 2), nullable=True, comment='经理自持区间上限（万份，NULL=开放）')
    manager_name = Column(String(64), nullable=True, comment='自持区间对应的基金经理姓名')
    profitable_investor_ratio = Column(SafeNumeric(8, 4), nullable=True, comment='过去一年盈利投资者数量占比（%）')
    weighted_avg_nav_profit_rate = Column(SafeNumeric(10, 4), nullable=True, comment='本期加权平均净值利润率（%）')
    nav_growth_rate = Column(SafeNumeric(10, 4), nullable=True, comment='本期基金份额净值增长率（%）')
    begin_shares = Column(SafeNumeric(24, 2), nullable=True, comment='期初基金份额总额（份）')
    subscribe_shares = Column(SafeNumeric(24, 2), nullable=True, comment='期间总申购份额（份）')
    redeem_shares = Column(SafeNumeric(24, 2), nullable=True, comment='期间总赎回份额（份）')
    end_shares = Column(SafeNumeric(24, 2), nullable=True, comment='期末基金份额总额（份）')
    stock_buy_cost = Column(SafeNumeric(24, 2), nullable=True, comment='买入股票成本（成交）总额（元）')
    stock_sell_income = Column(SafeNumeric(24, 2), nullable=True, comment='卖出股票收入（成交）总额（元）')
    source = Column(String(30), nullable=False, default='em_notice_report', comment='来源标识')
    art_code = Column(String(40), nullable=True, comment='定期报告公告 ID（可回溯）')
    report_title = Column(String(255), nullable=True, comment='定期报告公告标题')
    parse_version = Column(String(30), nullable=True, comment='正文解析规则版本')

    __table_args__ = (
        UniqueConstraint('fund_code', 'report_date', name='uq_fund_periodic_metrics_code_date'),
        Index('ix_fund_periodic_metrics_report', 'report_date'),
    )
