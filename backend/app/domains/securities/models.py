# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/5/11 18:47
# File : models.py
# app/domains/securities/models.py

"""证券元数据模型（股票、ETF、可转债、期货等）"""

from sqlalchemy import Column, Date, DateTime, Index, Integer, String, UniqueConstraint

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin
from app.core.db_utils import SafeNumeric


class Security(Base, PrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'securities'

    symbol = Column(String(30), unique=True, nullable=False, comment='代码，如 00700.HK, BTC-USD')
    name = Column(String(100), nullable=False, comment='名称')
    market = Column(String(20), nullable=False, comment='市场: CN_A, CN_HK, US, CRYPTO, COMMODITY')
    type = Column(String(20), nullable=False, comment='产品类型: stock, etf, bond, future, crypto')
    currency = Column(String(10), default='CNY', comment='交易币种')
    sector = Column(String(50), comment='行业/板块')


class SecurityIndustryMap(Base, PrimaryKeyMixin, TimestampMixin):
    """**个股 / 可转债 → 行业**映射（#1981· 组合穿透补强）。

    ## 为什么需要这张表

    组合穿透（`services/penetration/`）原先只对**基金**做行业层穿透：基金的行业配置
    来自 `fund_industry_allocs`（季报披露）。而**直持的股票 / 可转债**没有这条披露链，
    只能拿到市值、回答不了「这笔钱压在哪些行业」，于是被归为
    `industry_map_missing` —— 实测占组合 35.9%，是穿透率上不去的两大原因之一。

    这张表就是那条缺失的映射链：**证券代码 → 行业**，落库后读侧一次查询即可并入
    行业分布。

    ## `scheme` 必须存在，且**禁止跨体系相加**

    与 `fund_industry_allocs.scheme` 同理：证监会门类（`csrc`，19 个，粒度粗但稳定）
    与申万一级（`sw1`，31 个，粒度细、市场研究的事实标准）**语义不重叠**——同一家
    公司在两套里归属不同行业，跨体系求和会得出荒谬结论。读侧按 `scheme` 分区，
    主口径与基金侧对齐（`csrc`），其余单列。

    ## `source` / `effective_date` 是**必需**的，不是装饰

    行业分类会随财报与监管口径调整（申万每年调整、证监会门类偶有修订），映射会**过期**。
    故必须记来源（便于按 #897 的数据源优先级切换与追责）与来源侧标注的生效日期
    （判断新鲜度），否则表里会静默躺着一批无人知晓已失效的映射。

    ## 数据源（#1981 选型实证）

    - `swsresearch`（申万宏源研究官网 `www.swsresearch.com`）：**31 个一级行业 × 1 个请求**
      即可拿到全 A 映射，是本表全量刷新的主通道；
    - `cninfo`（巨潮资讯）：证监会门类，**逐只**取，成本高，故只按需补持仓实际出现的标的；
    - **东财已否决**（实证：同一端点分钟级从 200 变 `RemoteDisconnected`，且项目
      `core/requests_patch` 已注入东财头 + Referer + 退避重试仍失败）——间歇性不可达，
      不能作批量通道，详见 #1431。
    """

    __tablename__ = 'security_industry_maps'

    symbol = Column(String(30), nullable=False, index=True, comment='证券代码（归一裸码，如 600519）')
    scheme = Column(String(10), nullable=False, comment='分类体系: csrc(证监会门类) / sw1(申万一级)')
    industry_code = Column(String(20), nullable=False, comment='行业代码（csrc 单字母 / sw1 六位如 801010）')
    industry_name = Column(String(50), comment='行业名称')
    source = Column(String(30), nullable=False, comment='数据来源: swsresearch(申万宏源) / cninfo(巨潮资讯)')
    source_ref = Column(String(50), comment='来源侧原始代码（申万 801010 / 巨潮行业类别码），便于回溯')
    effective_date = Column(Date, comment='来源侧标注的生效或发布日期（分类会调整，用于判断映射新鲜度）')

    __table_args__ = (
        UniqueConstraint('symbol', 'scheme', name='uq_security_industry_symbol_scheme'),
        Index('ix_security_industry_scheme_symbol', 'scheme', 'symbol'),
    )


class ConvertibleBondTerm(Base, PrimaryKeyMixin, TimestampMixin):
    """可转债条款（#1285 消费侧 / #1393，market 域）。

    可转债的决策核心是**条款博弈**（强赎 / 下修 / 回售），条款状态优先于行情。
    本表落**静态条款**：触发价、转股价值/溢价率、评级、到期日、规模、强赎天计数
    （akshare `bond_cb_redeem_jsl` 已含计数），外加**正股 PB** 与**到期收益 YTM**
    （#1400 / #2575；二者均为当期快照值，不回填历史行）。动态计数（自算、含取整规则）为后期项。

    命名遵循「自解释、禁拼音简称」：`premium_rate` 而非 `syl_*`，`redeem_count` 而非缩写。
    """

    __tablename__ = 'convertible_bond_terms'

    symbol = Column(String(30), unique=True, nullable=False, comment='标准化转债代码，如 SH113050')
    bond_code = Column(String(10), comment='转债原始 6 位代码')
    name = Column(String(50), comment='转债名称')
    stock_symbol = Column(String(30), comment='正股标准化代码')
    stock_name = Column(String(50), comment='正股名称')

    price = Column(SafeNumeric(18, 6), comment='转债现价（元）')
    change_pct = Column(SafeNumeric(10, 4), comment='当日涨跌幅(%)')
    convert_price = Column(SafeNumeric(18, 6), comment='转股价（元）')
    convert_value = Column(SafeNumeric(18, 6), comment='转股价值（元）=100/转股价×正股价')
    premium_rate = Column(SafeNumeric(10, 4), comment='转股溢价率(%)')
    force_redeem_price = Column(SafeNumeric(18, 6), comment='强赎触发价（元）')
    put_convert_price = Column(SafeNumeric(18, 6), comment='回售触发价（元）')

    redeem_count = Column(Integer, comment='强赎天计数（近 30 交易日中收盘价达触发价的天数）')
    redeem_required = Column(Integer, comment='强赎触发所需达标天数（通常 15）')
    redeem_trigger_ratio = Column(SafeNumeric(6, 2), comment='强赎触发比(%)，如 130')
    redeem_status = Column(String(20), comment='强赎状态：已公告强赎 / 公告要强赎 / 公告不强赎 / 已满足强赎条件')
    redeem_clause = Column(String(200), comment='强赎条款原文')

    rating = Column(String(10), comment='信用评级，如 AA+')
    maturity_date = Column(Date, comment='到期日')
    # ── 转股期 / 强赎 / 摘牌日期（M29/P2；东财 RPT_BOND_CB_LIST 批量口，可空）──
    transfer_start_date = Column(Date, comment='转股期起始日（TRANSFER_START_DATE）')
    transfer_end_date = Column(Date, comment='最后转股日（TRANSFER_END_DATE）')
    cease_date = Column(Date, comment='停止交易日（CEASE_DATE）')
    redeem_notice_date = Column(Date, comment='强赎提示性公告日（NOTICE_DATE_HS/SH）')
    delist_date = Column(Date, comment='摘牌日（DELIST_DATE）')
    issue_size = Column(SafeNumeric(18, 4), comment='发行规模（亿元）')
    remain_size = Column(SafeNumeric(18, 4), comment='剩余规模（亿元）')
    source = Column(String(20), comment='数据来源')

    # ── 条款增强两列（#1400 / #2575）────────────────────────────────────────
    # 数据源：东财 RPT_BOND_CB_LIST 批量报表口（带 quoteColumns），免 cookie。
    # 「三个缺口需登录态」的前提在 2026-10-24 实测后被推翻。
    stock_pb = Column(
        SafeNumeric(10, 4),
        comment='正股市净率 PB（东财 quoteColumns 关联带出；覆盖 99.1%）',
    )
    ytm = Column(
        SafeNumeric(12, 4),
        comment=(
            '到期税前收益 YTM（%，单利年化持有到期总回报，自算；'
            '口径同集思录。**深度价内债不出此值**——持有到期不成立，'
            '算出来是 -500% 这种无意义数）'
        ),
    )


class ConvertibleBondAdjustLog(Base, PrimaryKeyMixin, TimestampMixin):
    """可转债**下修历史**（#2585；market 域）。

    ## 为什么单开一张表，而不是塞进 `convertible_bond_terms`

    `convertible_bond_terms` 是**一只债一行**的当前状态表（按 `symbol` 覆盖式
    upsert）。下修是**一对多**的历史事件：一只债可能下修 0 次，也可能下修 5 次
    （实测洪涛转债 128013 有 3 次），且每次的「下修前/后转股价」「生效日」
    「下修底价」都不同。塞进条款表只能保留最后一次，而**最近一次下修的时间与
    幅度**恰是判断「下修意愿」的信号（频繁下修的发行人后续再下修概率更高）。

    ## 为什么唯一键是 (symbol, 股东大会日)

    下修必须经股东大会决议，**同一只债在同一天不可能决议两次**；而
    `生效日期` 可能被后续公告顺延，不适合作幂等键。故按 `(symbol, 股东大会日)`
    去重，重复抓取走覆盖式 upsert（不会长出重复行）。

    ## 下修底价为什么每行都要存

    底价不是固定条款：它取「股东大会召开前一日 / 前二十交易日」的每股净资产与
    股票面值（多数条款为二者孰高），**随年报净资产变化**。实测洪涛转债三次下修
    的底价分别是 3.100 / 3.120 / 2.320——同一条款读出来的数不一样。所以它必须
    跟着事件走，不能提到条款表当单一列。
    """

    __tablename__ = 'convertible_bond_adjust_logs'

    symbol = Column(String(30), nullable=False, comment='标准转债代码，如 SH128013')
    bond_code = Column(String(10), comment='转债原始 6 位代码')
    name = Column(String(50), comment='转债名称')
    shareholder_meeting_date = Column(Date, nullable=False, comment='股东大会日（下修决议日）')
    convert_price_before = Column(SafeNumeric(18, 6), comment='下修前转股价（元）')
    convert_price_after = Column(SafeNumeric(18, 6), comment='下修后转股价（元）')
    effective_date = Column(Date, comment='新转股价生效日期（可被公告顺延，不作幂等键）')
    adjust_floor_price = Column(SafeNumeric(18, 6), comment='该次下修的底价（元，随每股净资产变化）')
    source = Column(String(20), comment='数据来源')

    __table_args__ = (
        UniqueConstraint(
            'symbol',
            'shareholder_meeting_date',
            name='uq_cb_adjust_log_symbol_meeting',
        ),
        Index('ix_cb_adjust_log_symbol_effective', 'symbol', 'effective_date'),
    )


class ConvertibleBondAdjustCoverage(Base, PrimaryKeyMixin, TimestampMixin):
    """可转债下修历史**回填覆盖标记**（#1875；market 域）。

    ## 为什么需要这张表（D68 的已知限制）

    下修历史 job（``bond_adjust_log_job``，手动回填型）**按目标池**逐只抓取。
    一只债在 ``convertible_bond_adjust_logs`` 里没有行，有两种完全不同的含义：

    1. **job 根本没抓过它**（未回填）——可能有下修史，只是我们还没去取；
    2. **抓过、源侧答复「暂无数据」**（确无下修）。

    两者在下修明细表里**长得一模一样**（都是空集），于是自选列表三列与详情页
    「下修历史」表都只能显示 ``—``，读起来像「确认无下修」——把「不知道」说成
    「没有」（与 #1685 / #171「空 ≠ 没拿到」同族）。

    本表由 job 在**每一只目标**上写一行结论（``status``），读侧据此把两态分开：
    有无下修看明细表，**「抓没抓过」看本表**。

    ## 唯一键为什么是 symbol

    一只债一行（覆盖式 upsert）：结论随时间可变（未回填 → 无下修 → 有下修），
    只留**最近一次**抓取结论即可，历史留在 ``sync_logs`` 审计里。

    ## 为什么与明细表分表而不是加列

    明细表是**事件流**（一对多，每行 = 一次下修决议）；「抓过没有」是**每债一条
    的覆盖面事实**（一对零）。往明细表加列时「无下修」这种情形**没有行可挂**，
    也永远表达不了。
    """

    __tablename__ = 'convertible_bond_adjust_coverages'

    symbol = Column(String(30), unique=True, nullable=False, comment='标准转债代码，如 SH113050')
    bond_code = Column(String(10), comment='转债原始 6 位代码')
    #: 抓取结论：with_records（有已生效下修）/ no_records（源侧暂无数据）/
    #: no_adjust（源侧有行但无已生效下修）/ failed（抓取失败，结论不可信）
    status = Column(String(20), nullable=False, comment='抓取结论枚举（见 adm_job 分桶）')
    detail_rows = Column(Integer, comment='该次抓取落库的已生效下修行数')
    checked_at = Column(DateTime, comment='最近一次抓取时间（东八区墙钟）')
    source = Column(String(20), comment='数据来源')


class SecurityCodeAlias(Base, PrimaryKeyMixin, TimestampMixin):
    """申购代码 → 上市代码 别名表（打新中签建仓用，#打新折叠器第二阶段）。

    ## 为什么独立成表，而不是加到 securities / convertible_bond_terms

    - 申购代码**不是可交易标的**（仅在申购窗口存在几天），放进证券主数据等于污染身份；
    - ``securities`` 的 ``market`` / ``type`` / ``currency`` 都是 ``NOT NULL``，解析器若想
      upsert 一条证券记录去挂这个字段，就必须**猜**这些字段，违反「不猜」纪律；
    - 订阅码**跨年份会复用**（实测 ``070887`` → 2011 年中海转债），需要 ``(apply_code,
      issue_date)`` 联合判定，单字段放证券表承载不了；
    - **新股**订阅码（73/00/30 段）走同一张表，用 ``asset_kind`` 区分，不必为它再开表。

    本表是「全局参考数据」（与 ``convertible_bond_terms`` 同性质，不含 ``family_id``），
    由东财 ``RPT_BOND_CB_LIST`` 引导填充，落库后离线/跨文件/跨券商复用，导入不再依赖外网。

    ## 唯一键为什么不只锁 apply_code

    订阅码复用意味着同一 ``apply_code`` 可能对应**多个** ``listed_code``（不同年份）。
    唯一键取 ``(apply_code, listed_code, asset_kind)``：允许两条，但禁止完全相同的重复行；
    真正「哪个上市码属于这笔中签」由读取侧按 ``issue_date`` 与中签日做**日期就近**消歧。
    """

    __tablename__ = 'security_code_aliases'

    apply_code = Column(String(20), nullable=False, index=True, comment='申购代码（打新时输入），如 754112')
    listed_code = Column(String(20), nullable=False, comment='上市代码（交易用），如 113703')
    asset_kind = Column(String(10), nullable=False, default='cb', comment='资产类别: cb(可转债) / stock_ipo(新股)')
    issue_date = Column(Date, comment='申购日（东财 PUBLIC_START_DATE），用于跨年复用消歧')
    source = Column(String(20), default='eastmoney', comment='数据来源')
    fetched_at = Column(DateTime, comment='最近一次从来源刷新的时间')

    __table_args__ = (
        UniqueConstraint('apply_code', 'listed_code', 'asset_kind', name='uq_security_alias_apply_listed_kind'),
        Index('ix_security_alias_apply_kind', 'apply_code', 'asset_kind'),
    )
