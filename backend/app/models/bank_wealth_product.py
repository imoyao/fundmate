# -*- coding: utf-8 -*-
"""银行理财全市场产品目录（#3407 二期 / 成本闭环）。

## 为什么要有这张表

上游（金牛 ``open.jnami.cn``）是**按次计费**的接口（0.1 分/次）。若搜索每次都打到上游，
「敲一个字一次调用」会把钱烧在无意义的重复查询上 —— 用户搜的绝大多数关键词，
要么昨天搜过、要么别人已经搜过。故：

- **目录落本地**：全市场 11.4 万只产品按快照日同步进本表，搜索只查本地库（零延迟零成本）；
- **上游只负责补**：本地未命中时定向拉一次（并落库），此后该关键词永久命中。

## ``symbol`` 为什么是金牛代码，不是产品登记编码

D121 定 ``symbol`` = 银登中心登记编码，理由是「用户能核对」。但 2026-12-03 实测
上游数据否掉了这个前提 —— **登记编码按「产品」登记，不区分份额类别**::

    产品登记编码 Z7001620000047
      ├─ 金牛代码 80039020  招银理财招睿青葵…002号…C款
      ├─ 金牛代码 80039021  招银理财招睿青葵…002号…A款
      └─ 金牛代码 80039022  招银理财招睿青葵…002号…B款

A/B/C 三款的登记编码完全相同，费率与净值不同。若 ``symbol`` 仍取登记编码，三款会合并成
**一条持仓**（市值加总碰巧对，收益与费率必然错）。

用户裁定：**与基金同等对待 —— 一类份额一条持仓**。基金的做法是每类份额一个独立
``fund_code``；理财对应的份额级代码就是 ``金牛代码``（上游主键 ``产品ID``，纯数字 8 位）。
故 ``symbol`` 改取金牛代码，``reg_code``（登记编码）降级为**可核对的展示/检索字段**。

⚠️ 一期手填存量持仓的 ``symbol`` 是登记编码，**不迁移**：静默改身份键会让历史流水与
持仓对不上（D80 同族纪律：不知道的正确形态就不动它）。两种键共存，检索时都覆盖。

## 两级缓存，成本各自不同

======================  ==========================  ==============================
层                       数据来源                      成本
======================  ==========================  ==============================
目录行（本表主列）         ``query_wide_daily`` 宽表     按页计（约 1241 条/页，全量 ~92 页）
详情列（``detail_*``）    ``query_product`` 单只详情     按次计（每只产品一生一次）
======================  ==========================  ==============================

宽表分页拉一次全市场约 92 次调用（≈9 分钱）；详情只在用户**选中某只产品**时补一次
（该产品此后永久命中缓存）。两条路径都不在搜索请求里重复付费。

宽表没有「到期日 / 产品状态 / 业绩基准 / 产品代码」，这些只有详情接口给 —— 故列分两组：
主列缺值时不要猜，读 ``detail_fetched_at`` 判断「没补过」还是「上游确实没有」。

数据域：``market``（公开产品目录，无家庭私有字段），登记见
``app.core.db_factory.DATA_DOMAIN_REGISTRY``。
"""

from sqlalchemy import Column, Date, DateTime, Float, Index, String, Text

from app.core.database import Base, PrimaryKeyMixin, TimestampMixin

#: 详情「已补全」判定：``detail_fetched_at`` 非空即已向上游要过一次。
#: 判据集中在这里，避免各处写 ``if row.detail_fetched_at is not None`` 时口径漂移。


class BankWealthProduct(Base, PrimaryKeyMixin, TimestampMixin):
    """一行 = 一只**可记账的份额**（A/B/C 款各一行）。

    身份键 ``symbol`` 取金牛代码（见模块 docstring）；``reg_code`` 相同不代表同一行。
    """

    __tablename__ = 'bank_wealth_products'

    # ── 身份（宽表给，唯一约束） ──────────────────────────────────────────
    symbol = Column(
        String(30),
        nullable=False,
        unique=True,
        comment='金牛代码（份额级身份键，如 80039020）；与 positions.symbol 同一口径',
    )
    reg_code = Column(
        String(32),
        index=True,
        comment='产品登记编码（产品级，A/B/C 份额共享，如 Z7001620000047）：检索与核对用',
    )
    product_code = Column(
        String(32),
        comment='产品代码（人工，如 301080C）：说明书上印的号，仅详情补全后有',
    )

    # ── 名称与发行方（宽表给） ────────────────────────────────────────────
    name = Column(String(200), nullable=False, comment='产品全名（含份额类别）')
    short_name = Column(String(120), comment='名称简称（新华），详情补全后有')
    issuer = Column(String(120), index=True, comment='发行机构名称')
    issuer_type = Column(String(40), comment='机构类型（全国性银行 / 城商行…）')

    # ── 产品属性（宽表给） ────────────────────────────────────────────────
    operation_mode = Column(String(20), comment='运作模式：开放式 / 封闭式')
    raise_mode = Column(String(20), comment='募集方式：公募 / 私募')
    invest_type = Column(String(30), comment='投资类型一级：固定收益类 / 现金管理类…')
    invest_type_sub = Column(String(40), comment='投资类型二级')
    term_type = Column(String(40), comment='期限类型（日开放 / 6-12个月(含)…）')
    risk_level = Column(String(20), comment='产品风险等级：低 / 中低 / 中 / 中高 / 高')
    currency = Column(String(20), comment='币种')
    balance_yi = Column(Float, comment='存续余额（亿元），宽表默认按它降序')

    #: 收益与回撤指标（宽表 10 列）：记账不用，但「参考收益」展示要用，
    #: 且它们随快照日变化，逐列建会变成 10 个稀疏列 —— 压成一个 JSON 更省。
    #: 键名沿用上游中文列名，避免自造英文键后与上游对不上。
    metrics_json = Column(Text, comment='收益/回撤指标快照 JSON（上游列名 → 数值）')

    # ── 详情列（query_product 给；NULL = 未补过） ─────────────────────────
    status = Column(String(20), comment='产品状态：运行期 / 已到期 / 终止（详情补全后有）')
    established_on = Column(Date, comment='产品成立日期（详情补全后有）')
    maturity_date = Column(
        Date,
        comment='到期日；上游用 2099-12-31 表示「无固定期限」⇒ 落库转 NULL（不猜）',
    )
    bench_low = Column(Float, comment='业绩比较基准下限（%，详情补全后有）')
    bench_high = Column(Float, comment='业绩比较基准上限（%，详情补全后有）')
    bench_desc = Column(String(300), comment='业绩基准描述（详情补全后有）')
    min_holding = Column(String(40), comment='最低持有期 / 投资运作周期（带单位）')
    open_cycle = Column(String(40), comment='开放周期')
    min_buy_wan = Column(Float, comment='最低认购金额（万元）')
    sale_target = Column(String(20), comment='销售对象：个人 / 机构')
    detail_json = Column(Text, comment='详情原文（上游 60+ 字段，未逐列建模的部分留档）')
    detail_fetched_at = Column(
        DateTime,
        comment='详情补全时间；NULL = 从未补过（区别于「上游确实没这个值」）',
    )

    # ── 同步元信息 ────────────────────────────────────────────────────────
    snapshot_date = Column(Date, index=True, comment='宽表快照日（上游「统计日期」）')
    upstream_written_at = Column(String(20), comment='上游写入时间（宽表「写入时间」）')
    synced_at = Column(DateTime, comment='本地落库时间')

    __table_args__ = (
        # 目录检索的主路径：按产品名模糊 + 按机构筛。name 走 LIKE '%x%' 用不上 B-tree，
        # 但前缀匹配（'招银理财%'）与排序能用；真正的模糊检索靠 SQLite 全表扫（11 万行可接受）。
        Index('ix_bank_wealth_products_name', 'name'),
        Index('ix_bank_wealth_products_issuer_name', 'issuer', 'name'),
    )


#: 宽表来源列（目录同步只写这些，**不碰详情列**）
CATALOG_COLUMNS = (
    'symbol',
    'reg_code',
    'name',
    'issuer',
    'issuer_type',
    'operation_mode',
    'raise_mode',
    'invest_type',
    'invest_type_sub',
    'term_type',
    'risk_level',
    'currency',
    'balance_yi',
    'metrics_json',
    'snapshot_date',
    'upstream_written_at',
    'synced_at',
)

#: 详情来源列（``upsert_detail`` 只写这些，不覆盖目录列）
DETAIL_COLUMNS = (
    'product_code',
    'name',
    'short_name',
    'status',
    'established_on',
    'maturity_date',
    'bench_low',
    'bench_high',
    'bench_desc',
    'min_holding',
    'open_cycle',
    'min_buy_wan',
    'sale_target',
    'detail_json',
    'detail_fetched_at',
)
