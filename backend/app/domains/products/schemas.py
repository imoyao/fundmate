# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/10/9
# File : schemas.py
# app/domains/products/schemas.py
"""产品域请求契约。"""

from __future__ import annotations

import datetime as dt
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.asset_types import normalize_asset_type


class ProductResolveRequest(BaseModel):
    """`GET /api/products/resolve/` 的查询参数。

    ``asset_type`` 是**入口提示**（前端 URL 路径段传来的品类），后端只拿它做
    「无自选/无持仓可依时」的兜底；与后端判定不一致时**以后端返回为准**
    （设计 §3.3：路径可被手输 / 收藏夹可能过期，不可信任）。
    """

    symbol: str = Field(..., min_length=1, max_length=50, description='产品代码（大小写不敏感）')
    market: Optional[str] = Field(None, max_length=20, description='市场消歧（同品类跨市场同码，如 000001）')
    venue: Optional[str] = Field(
        None, max_length=10, description='交易场所消歧（EXCHANGE 场内 / OTC 场外；空串=无场所实体）'
    )
    asset_type: Optional[str] = Field(None, max_length=20, description='入口提示品类；后端判定优先于此')

    @field_validator('asset_type')
    @classmethod
    def _normalize_asset_type(cls, v: Optional[str]) -> Optional[str]:
        """归一为小写；非法值由 normalize_asset_type 抛 ValueError → 400。"""
        return normalize_asset_type(v) if v else v


class ProductTrendRequest(BaseModel):
    """`GET /api/products/trend/` 的查询参数（#1967 · 详情页走势区块）。

    与 `ProductResolveRequest` 分开而非合并：走势要的是**序列 + 区间**，解析要的是
    **身份**，两者生命周期也不同（走势按区间懒加载，解析进页面即取一次）。
    """

    symbol: str = Field(..., min_length=1, max_length=50, description='产品代码')
    range_: str = Field(
        '3M',
        alias='range',
        description='区间档位：1M / 3M / 6M / 1Y（默认 3M，设计 §12 ⑤）',
    )
    start: Optional[dt.date] = Field(
        None,
        description=(
            '显式起始日（YYYY-MM-DD）——「建仓期」区间用（#2171）：首笔买入日至今，'
            '区间长度因人而异，档位表达不了。给定时忽略 range 档位；'
            '晚于今天按今天算（空序列由前端降级）。'
        ),
    )
    asset_type: Optional[str] = Field(
        None,
        max_length=20,
        description='品类；由 #1963 的 resolver 判定后回传，本服务据此选净值口径还是收盘价口径',
    )

    model_config = ConfigDict(populate_by_name=True)


class ManagerTenureRequest(BaseModel):
    """`GET /api/products/manager-tenures/` 的查询参数（#3719 · 净值图任期色带）。

    只按基金代码取任期段，不接收品类（任期只对场外基金有意义，场内标的库内无
    ``manager_tenures`` 行，返回空段由前端降级）。``start`` / ``end`` 是净值图
    当前时间轴边界（前端按区间日期传入），把色带裁剪到可见窗口；缺省时按全部
    任期到今天。无任期数据时返回空段空带，不是错误。
    """

    symbol: str = Field(..., min_length=1, max_length=50, description='基金代码（带 .OF / 前缀均可）')
    start: Optional[dt.date] = Field(None, description='时间轴起始日 YYYY-MM-DD（可选）')
    end: Optional[dt.date] = Field(None, description='时间轴结束日 YYYY-MM-DD（可选）')


class StockProfileRequest(BaseModel):
    """`GET /api/products/stock-profile/` 的查询参数（#1969 · 详情页股票区块）。

    与 `ProductResolveRequest` 分开而非合并：本端点只要**资料 + 区间行情**，不关心
    自选 / 持仓状态，故不需要 `venue` / `asset_type` —— 品类已由详情页 resolver 判定并
    分派到本区块，前端不重复推断。
    """

    symbol: str = Field(..., min_length=1, max_length=50, description='产品代码（带市场前缀形态，如 SZ000001）')
    market: Optional[str] = Field(
        None,
        max_length=20,
        description='市场消歧；同码跨市场时由 resolve 结果带下来，为空则不按市场过滤',
    )


class BondProfileRequest(BaseModel):
    """`GET /api/products/bond-profile/` 的查询参数（#1875 · 详情页可转债区块）。

    只要 symbol：条款快照 / 下修历史 / 区间行情全在服务端一次查完。入参形态可能是
    裸 6 位码（用户手输 `/bond/113050`）或带前缀/后缀形态，归一在 service 内做
    （与「不信任入口形态」同源，见 `services/bond/bond_profile.normalize_bond_symbol`）。
    """

    symbol: str = Field(
        ..., min_length=1, max_length=50, description='可转债代码（裸 6 位 / SH113050 / 113050.SH 均可）'
    )


class IndexProfileRequest(BaseModel):
    """`GET /api/products/index-profile/` 的查询参数（#2028 · 详情页指数区块）。

    只要资料 + 估值 + 分位，不需要 market / venue 消歧——品类已由详情页 resolver
    判定，指数代码在 ``index_catalog`` 是全局唯一的裸 6 位码。
    """

    symbol: str = Field(
        ...,
        min_length=1,
        max_length=50,
        description='指数代码（裸 6 位码或带交易所前/后缀形态，service 内归一）',
    )


class ManagerProfileRequest(BaseModel):
    """`GET /api/products/manager-profile/` 的查询参数（#1970 · 详情页经理区块）。

    入参是 **``mgr_code`` 而非姓名**：``managers`` 表实测有 119 组重名（最多「吴昊」
    6 位），姓名不是唯一键；``mgr_code`` 是 12 位哈希、100% 唯一。
    详情页路由 ``/manager/<symbol>`` 传下来的就是它（与 ``lookup_manager`` 同源）。

    任职基金条数上限默认 20 条（经理最多管 42 只，属极端值）：详情页是「看一眼」的
    定位而非列表页，不做分页，故给一个上限防止极端值把首屏撑爆。
    """

    mgr_code: str = Field(
        ...,
        min_length=1,
        max_length=30,
        description='经理编码 mgr_code（12 位哈希；非姓名——库内存在重名）',
    )
    fund_limit: int = Field(
        20,
        ge=1,
        le=100,
        description='任职基金返回条数上限（默认 20；实测最多 42 只）',
    )


class ManagerScoreRequest(BaseModel):
    """`GET /api/products/manager-score/` 的查询参数（经理详情页「经理评分」区块）。

    与 `ManagerProfileRequest` 同族：入参是 `mgr_code` 而非姓名（库内重名）。
    数据走**用户自己的通道**（华泰柏瑞 ETF / 天天基金），未连接对应服务时该源
    返回 ``status='not_connected'``、不发上游请求；已连接则先读本地持久化快照。

    ``refresh=true`` 忽略本地快照重拉一次（前端「刷新」按钮用；默认 false 不烧额度）。
    """

    mgr_code: str = Field(
        ...,
        min_length=1,
        max_length=30,
        description='经理编码 mgr_code（12 位哈希；非姓名——库内存在重名）',
    )
    refresh: bool = Field(
        False,
        description='是否忽略本地快照强制刷新（默认 false：命中快照直接返回）',
    )


class ManagerSeriesRequest(BaseModel):
    """`GET /api/products/manager-series/` 的查询参数（报告页图表序列，#4056）。

    只比深度分析少一个 `refresh`：本端点**不缓存**（序列是纯派生数据，每天随净值变，
    缓存只会让「今天的图」和「昨天的结论」对不上），故没有强刷的概念。
    """

    mgr_code: str = Field(
        ...,
        min_length=1,
        max_length=30,
        description='经理编码 mgr_code（12 位哈希；非姓名——库内存在重名）',
    )
    legs: str = Field(
        'default',
        max_length=32,
        description='因子腿预设 key（见 `manager_legs.PRESETS`）；决定基准用哪条指数',
    )


class ManagerDeepAnalysisRequest(BaseModel):
    """`GET /api/products/manager-deep-analysis/` 的查询参数（经理深度分析，2026-12-23）。

    与同族端点一致：入参是 `mgr_code` 而非姓名（库内重名，姓名不是唯一键）。

    与 `manager-score` 的差别**不在入参而在数据来源**：那个走用户自己的华泰/天天基金
    通道（有额度成本）；本端点只算本地库（净值 + 指数 + 持仓），零边际成本，
    但**付费门禁**——深度结论属于定价分层里的「独特价值」类（`pricing-tier.md` 准则 2）。

    ``refresh=true`` 忽略指纹缓存重算一次：指纹里含各数据源最新日期，正常情况下
    新数据到位会自动 miss，`refresh` 只用于「我刚同步完，想立刻看到」。
    """

    mgr_code: str = Field(
        ...,
        min_length=1,
        max_length=30,
        description='经理编码 mgr_code（12 位哈希；非姓名——库内存在重名）',
    )
    refresh: bool = Field(
        False,
        description='是否忽略指纹缓存强制重算（默认 false：指纹命中直接返回）',
    )
    legs: str = Field(
        'default',
        max_length=32,
        description=(
            '因子腿预设（#4042）：default / gem_style / csi500_size / gem_csi500。'
            '未知值回落 default 并在响应的 legs.key 里如实体现；该参数进缓存指纹，'
            '切换口径不会串用上一次的缓存'
        ),
    )


class ManagerNarrativeRequest(BaseModel):
    """`POST /api/products/manager-narrative/` 的入参（判断层真实生成，#4148）。

    与 `manager-deep-analysis` 同档付费门禁；`audience` 不进生成缓存键，只影响
    渲染裁剪（契约 §2/§6）。`private` 由数据库层独立授权决定（#4157）。
    """

    mgr_code: str = Field(..., min_length=1, max_length=30, description='经理编码 mgr_code')
    legs: str = Field('default', max_length=32, description='因子腿预设 key，与事实层一致')
    audience: str = Field('public', max_length=16, description='渲染档位：public / private（后者须数据库授权）')
    refresh: bool = Field(False, description='是否忽略叙事缓存重新生成（不重算事实层、不重复扣事实额度）')


class ManagerReportTaskRequest(BaseModel):
    """`POST /api/products/manager-report-tasks/` 的入参（#4150 异步任务）。"""

    mgr_code: str = Field(..., min_length=1, max_length=30, description='经理编码 mgr_code')
    legs: str = Field('default', max_length=32, description='因子腿预设 key，与事实层一致')
    audience: str = Field('public', max_length=16, description='渲染档位：public / private（后者须数据库授权）')


class ManagerReportTaskQuery(BaseModel):
    """`GET /api/products/manager-report-tasks/` 的轮询参数（按 task_id 优先）。"""

    task_id: Optional[int] = Field(None, gt=0, description='任务 id；给定时精确查该任务')
    mgr_code: Optional[str] = Field(None, max_length=30, description='经理编码；查该经理最近一次任务')
    legs: Optional[str] = Field(None, max_length=32, description='因子腿预设 key（可选过滤）')


class ManagerReportHtmlQuery(BaseModel):
    """`GET /api/products/manager-report-html/` 的导出参数（#4154）。"""

    mgr_code: str = Field(..., min_length=1, max_length=30, description='经理编码')
    legs: str = Field('default', max_length=32, description='因子腿预设 key')
    audience: str = Field('public', max_length=16, description='渲染口径；private 须数据库层授权（#4157）')
    inline: bool = Field(False, description='True=浏览器内预览/打印，False=附件下载')


class ManagerReportSnapshotQuery(BaseModel):
    """`GET /api/products/manager-report-snapshots/` 的历史查询参数（#4168）。"""

    mgr_code: Optional[str] = Field(None, max_length=30, description='经理编码')
    legs: Optional[str] = Field(None, max_length=32, description='因子腿预设 key')
    audience: Optional[str] = Field(None, max_length=16, description='public / private')
    prompt_version: Optional[str] = Field(None, max_length=16, description='判断层提示词版本')


class ManagerReportSnapshotHtmlQuery(BaseModel):
    """`GET /api/products/manager-report-snapshots/<id>/html/` 的回看参数（#4168）。"""

    inline: bool = Field(False, description='True=浏览器内预览/打印，False=附件下载')


class ManagerReportCompareQuery(BaseModel):
    """`GET /api/products/manager-report-snapshots/compare/` 的双版本对照参数（#4168）。"""

    left_id: int = Field(..., gt=0, description='左侧快照 id')
    right_id: int = Field(..., gt=0, description='右侧快照 id')


class ManagerReportArchiveImaRequest(BaseModel):
    """`POST /api/products/manager-report-snapshots/<id>/archive-ima/` 的显式归档入参（#4168）。"""

    model_config = ConfigDict(extra='forbid')

    sync_opt_in: bool = Field(False, description='必须显式勾选才允许向用户自选 IMA 目标库写入')


class ManagerDecisionCardAccessRequest(BaseModel):
    """`POST /api/products/manager-decision-card/access/` 的申请入参（#4157）。"""

    basis: str = Field(
        'manual_review',
        max_length=40,
        description='申请依据：risk_assessment / professional_whitelist / high_weight_review / manual_review',
    )
    note: Optional[str] = Field(None, max_length=500, description='申请说明')


class ManagerDecisionCardReviewRequest(BaseModel):
    """`POST /api/products/manager-decision-card/review/` 的审核入参（#4157）。"""

    user_id: int = Field(..., gt=0, description='被审核用户 ID')
    decision: str = Field(..., max_length=16, description='approve / reject / revoke')
    basis: str = Field('manual_review', max_length=40, description='授予依据')
    note: Optional[str] = Field(None, max_length=500, description='审核意见')
    expires_at: Optional[dt.datetime] = Field(None, description='授权到期时间（ISO 8601，仅 approve 生效）')


class ManagerSayDoRequest(BaseModel):
    """`GET /api/products/manager-say-do/` 的查询参数（P2 说与做一致性，#4037）。

    与 `ManagerDeepAnalysisRequest` 同族入参（`mgr_code`，库内重名故不用姓名），
    但**数据来源完全不同**：那个只读本地库、零外部请求；本端点读上游季报对账明细。

    因此本端点自带一层与 `manager-profile` 相同的成本护栏：快照 TTL（季报频）+ 负缓存
    + 单飞锁 + 一键关停。``refresh=true`` 绕过 TTL 重拉一次——只在季报刚更新时手动用，
    默认 false 不额外产生外部请求。
    """

    mgr_code: str = Field(
        ...,
        min_length=1,
        max_length=30,
        description='经理编码 mgr_code（12 位哈希；非姓名——库内存在重名）',
    )
    refresh: bool = Field(
        False,
        description='是否忽略快照 TTL 重拉一次（默认 false：新鲜快照直接返回）',
    )


class AdvisorProfileRequest(BaseModel):
    """`GET /api/products/advisor-profile/` 的查询参数（#1975 · 详情页投顾组合区块）。

    入参是 **``code`` 而非组合名**：``code`` 是 ``advisor_portfolios`` 的表级唯一键
    （本机实测 105/105 唯一），而 ``name`` 没有唯一约束 —— 当前 105 个组合恰好不重名，
    但那不是约束保证的（多平台接入后「稳健」「进取」这类通用名很容易撞）。
    详情页路由 ``/portfolio/<symbol>`` 传下来的就是它。

    与 ``ManagerProfileRequest`` 同族：档案类入参一律用**业务唯一键**，不用展示名 ——
    展示名是给用户看的，不该同时承担寻址职责。
    """

    code: str = Field(
        ...,
        min_length=1,
        max_length=30,
        description='平台组合码（如 ZH012926 / XCOVSEX / LONG_WIN）',
    )


class RelatedSymbolsRequest(BaseModel):
    """`GET /api/products/related-symbols/` 的查询参数（#1976 · 详情页关联标的区块）。

    只需 symbol：关系表 ``channel_links`` 统一存**裸代码**，入参带不带市场前缀都能命中
    （service 内抽取数字部分），故不需要 `market` / `venue` 消歧——这与
    `StockProfileRequest` 不同，后者要按市场过滤证券记录。
    """

    symbol: str = Field(
        ...,
        min_length=1,
        max_length=50,
        description='产品代码（带前缀形态如 SH510300 或裸代码 510300 均可）',
    )
    asset_type: Optional[str] = Field(
        None,
        max_length=20,
        description='本标的品类（fund / etf / index / stock）；缺省退回旧口径（仅 index_etf / etf_feeder）',
    )


class IndexEtfCompareRequest(BaseModel):
    """`GET /api/products/index-etf-compare/` 的查询参数（#2275 · 关联 ETF 对比表）。

    与 `RelatedSymbolsRequest` 同理只需 symbol：指数代码在 ``index_catalog`` 是
    全局唯一的裸 6 位码，关联 ETF 由 ``channel_links`` 按裸代码查出，无需消歧。
    """

    symbol: str = Field(
        ...,
        min_length=1,
        max_length=50,
        description='指数代码（裸 6 位码如 931151 或带前缀形态均可，后端归一）',
    )


class FundRiskTypesRequest(BaseModel):
    """`GET /api/products/fund-risk-types/` 的查询参数（#167 · 榜单页类型选择器）。

    只声明可选的口径版本，其余无参——本端点回答的是「哪些类型现在有榜可看」，
    不由客户端决定范围（客户端能改范围的话，选择器与榜单就会对不上）。
    """

    caliber_version: Optional[int] = Field(None, ge=1, description='口径版本；不给用当前版本')


class FundRiskRankingRequest(BaseModel):
    """`GET /api/products/fund-risk-ranking/` 的查询参数（#167 · 按风险指标筛同类）。

    ``fund_type_id`` **必填**：风险比跨类别不可比（债基波动天生小 ⇒ 夏普系统性偏高），
    所以榜单必须限定在同一类内。**不提供「不传就全市场」的默认**——那种默认一定会被
    误用成跨类榜，而那正是用户担心的事。
    """

    fund_type_id: int = Field(..., ge=1, description='基金类型 ID（同类分组键，必填）')
    metric: str = Field(..., min_length=1, max_length=40, description='排序指标（白名单见后端 SORTABLE_METRICS）')
    limit: Optional[int] = Field(None, ge=1, description='条数上限（默认 20，硬上限 200）')
    order: Optional[str] = Field(None, description='asc / desc；不给则用指标默认方向')
    include_distorted: bool = Field(False, description='是否纳入口径可疑（净值跳变/样本不足）的行')


class ProAllocationRequest(BaseModel):
    """`GET /api/products/pro-allocation/` 的查询参数（#994 Phase 2 · 模块三资产配置与相关性）。

    「当前标的 vs 家庭其余持仓」的相关系数：基线序列经
    ``fetch_product_trend('1Y')``，peer 取家庭 active 持仓（按 ``symbol_norm`` 去重），
    计算全在 ``analytics/correlation.py``。``asset_type`` 是**取数参数**
    （决定序列走场外净值还是场内前复权），同 ``ProRiskRequest``。
    """

    symbol: str = Field(..., min_length=1, max_length=50, description='基准产品代码（大小写不敏感）')
    asset_type: Optional[str] = Field(None, max_length=20, description='品类；决定净值/价格序列口径')


class ProStatusRequest(BaseModel):
    """`GET /api/products/pro/` 的查询参数（#2272 · #994 Phase 1 接口骨架）。

    ``asset_type`` 语义同 `ProductResolveRequest`：入口提示、可由调用方省略。
    一期不做任何查库与身份判定（骨架只回状态位），故此处**不强制**与后端判定一致；
    待 Phase 2 模块内容上线、需要按品类过滤可用模块时，再改为与 resolve 同源的权威判定。
    """

    symbol: str = Field(..., min_length=1, max_length=50, description='产品代码（大小写不敏感）')
    asset_type: Optional[str] = Field(None, max_length=20, description='入口提示品类；一期仅回显，不参与判定')


class ProInsightRequest(BaseModel):
    """`GET /api/products/pro-insight/` 的查询参数（#994 Phase 2 · 模块一账户级指标）。

    聚合 ``calculate_symbol_xirr``（#1972）+ ``build_symbol_behavior``（Phase 0 FIFO
    口径 v2），全部按 ``family_id``（登录态注入）+ symbol 收敛口径取数。
    ``asset_type`` 仅回显（与 `ProStatusRequest` 同约定）。
    """

    symbol: str = Field(..., min_length=1, max_length=50, description='产品代码（大小写不敏感）')
    asset_type: Optional[str] = Field(None, max_length=20, description='入口提示品类；仅回显')


class ProRiskRequest(BaseModel):
    """`GET /api/products/pro-risk/` 的查询参数（#994 Phase 2 · 模块二偏离与风险控制）。

    聚合 BIAS（既有 bias 引擎单品种）+ 波动率/VaR 95%（``analytics/var.py``，
    序列经 ``fetch_product_trend('1Y')``）+ 账户级 VaR¥（``calculate_symbol_xirr``
    持仓市值 × VaR%）。``asset_type`` 参与取数路径分派（bias 品种类型 / 序列口径），
    与 ``ProInsightRequest`` 的「仅回显」不同——它是**取数参数**，不是提示。
    """

    symbol: str = Field(..., min_length=1, max_length=50, description='产品代码（大小写不敏感）')
    asset_type: Optional[str] = Field(None, max_length=20, description='品类；决定乖离率品种类型与净值/价格序列口径')


class IndustryProfileRequest(BaseModel):
    """`GET /api/products/industry-profile/` 的查询参数（详情页「市场背景」卡）。

    只要 symbol + asset_type：行业归属按**裸码**查，指数经成分股聚合；品类由详情页
    resolver 判定后回传，前端不重复推断——与同族 `StockProfileRequest` /
    `IndexProfileRequest` 的分工一致。`asset_type='index'` 以外一律按证券直查 sw1。
    """

    symbol: str = Field(..., min_length=1, max_length=50, description='产品代码（带前缀形态或裸码均可）')
    asset_type: Optional[str] = Field(
        None,
        max_length=20,
        description='品类；index 走成分股聚合，其余按证券直查申万一级映射',
    )


class ManagerCapTierOverrideRequest(BaseModel):
    """`POST /api/products/manager-cap-tier-override/` 的请求体（S3.5）。

    有限度地把「这位经理属于哪个市值档」交给用户：算法的判据只有**前十大**口径
    （季报），累计占比常年 55~60%，实测有经理差 0.52 个点够不到 60% 门槛。
    用户若看过半年报全量持仓，他的判断比我们这份残缺样本准。

    **只接受 `tier` 与 `note`，不接受 `suggested_tier`**：后者是「保存时算法给出的
    建议档」，由服务端从当前分析结果里取，客户端传的话就失去了留痕的意义。
    """

    mgr_code: str = Field(
        ...,
        min_length=1,
        max_length=30,
        description='经理编码 mgr_code（12 位哈希；非姓名——库内存在重名）',
    )
    tier: str = Field(
        ...,
        min_length=1,
        max_length=10,
        description='市值档：large 大盘 / mid 中盘 / small 小盘 / micro 微盘',
    )
    note: Optional[str] = Field(
        None,
        max_length=200,
        description='用户填的依据（如「看过 2026 中报全量持仓」），可空',
    )


class ProductNarrativeRequest(BaseModel):
    """`POST /api/products/narrative/` 的请求体（#1356 页内解读）。

    只接受本页已有的标的身份，不接受自由提问（自由追问走「问这个」跳 Agent）。
    """

    model_config = ConfigDict(extra='forbid')

    symbol: str = Field(..., min_length=1, max_length=40, description='标的符号')
    asset_type: str = Field(..., description='品类：fund / stock / index / etf')

    @field_validator('asset_type')
    @classmethod
    def _check_asset_type(cls, v: str) -> str:
        at = (v or '').strip().lower()
        if at not in ('fund', 'stock', 'index', 'etf'):
            raise ValueError('页内解读仅支持基金 / 股票 / 指数 / ETF')
        return at


class ManagerCareerDecisionRequest(BaseModel):
    """同名经理身份候选的人工裁决请求体（#4197 PR-2）。

    候选组用 `candidate_id` 或 `group_key` 二选一定位；确认/否决的操作人与留痕
    由服务端从登录态注入，不接受客户端伪造。
    """

    model_config = ConfigDict(extra='forbid')

    candidate_id: Optional[int] = Field(None, description='候选组 id')
    group_key: Optional[str] = Field(None, max_length=300, description='候选组幂等签名')
    note: Optional[str] = Field(None, max_length=500, description='人工裁决依据')

    @field_validator('group_key')
    @classmethod
    def _check_target(cls, v: Optional[str], info) -> Optional[str]:
        if info.data.get('candidate_id') is None and not v:
            raise ValueError('请提供 candidate_id 或 group_key')
        return v
