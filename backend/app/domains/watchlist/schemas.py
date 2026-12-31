# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/5/13 21:58
# File : schemas.py
# 自选模块 Schema
from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.asset_types import normalize_asset_type


# ── 自选资产 ──
class WatchlistItemCreate(BaseModel):
    symbol: str = Field(..., max_length=50, description='标准化代码')
    market: Optional[str] = Field(None, max_length=10, description='市场代码')
    asset_type: Optional[str] = Field(None, max_length=20, description='资产类型')

    @field_validator('asset_type')
    @classmethod
    def _check_asset_type(cls, v: Optional[str]) -> Optional[str]:
        # API 入口第一道关卡（#1527）：空值放行，非空规范化为小写并校验，否则 422 拒绝。
        return normalize_asset_type(v)

    venue: Optional[str] = Field(None, max_length=10, description='交易场所')
    # 名称快照（#1508）：**修复前** `watchlist` 表没有 name 列，而搜索接口
    # `GET /api/search/assets/` 本就回显 name、前端却丢弃 → 展示名只能读时跨 6 张
    # 重叠码空间的表反查重猜（#1497 / #1499 的根因）。本字段即落库的快照，对应列由
    # `core/migrations_watchlist.py::migrate_watchlist_name_snapshot` 在启动期为存量库补齐。
    # 可空：老客户端不传 / 无名称来源时，读取端仍走既有反查链兜底（行为不倒退）。
    name: Optional[str] = Field(None, max_length=100, description='产品名称快照（可选）')
    add_reason: Optional[str] = Field(None, max_length=500, description='关注理由')
    is_pinned: Optional[bool] = Field(False, description='置顶自选')
    cost_price: Optional[float] = Field(None, description='观察参考成本价（探市迁移透传）')
    quantity: Optional[float] = Field(None, description='观察参考份额（探市迁移透传）')
    # 创建即归组（#2106，AI 批量导入等场景）：**可选**，不传 / 空数组 = 维持现状（只落「全部」）。
    # 「全部」等系统分组是虚拟口径，没有关联关系，不接受 id；只接受本家庭的自定义分组，
    # 非法 id 由服务层校验后 400，且不落库（见 watchlist_service.resolve_create_group_ids）。
    group_ids: Optional[List[int]] = Field(None, description='创建时一并加入的自定义分组 id（可选，多对多）')


class WatchlistItemUpdate(BaseModel):
    is_pinned: Optional[bool] = Field(None, description='是否置顶')
    status: Optional[str] = Field(None, max_length=20, description='持仓状态')
    venue: Optional[str] = Field(None, max_length=10, description='交易场所')
    favorite: Optional[bool] = Field(None, description='特别关注标记')
    notes: Optional[str] = Field(None, max_length=2000, description='投资笔记')
    add_reason: Optional[str] = Field(None, max_length=500, description='关注理由')
    next_review_date: Optional[date] = Field(None, description='下次复盘提醒日期')


class WatchlistItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    symbol: str
    market: Optional[str] = None
    asset_type: Optional[str] = None
    venue: Optional[str] = None
    status: Optional[str] = None
    favorite: Optional[bool] = None  # 新增
    favorite_at: Optional[date] = None  # 新增
    next_review_date: Optional[date] = None  # 新增：复盘提醒（未竟之蹊卡片底部）
    is_pinned: Optional[bool] = None
    pinned_at: Optional[datetime] = None
    add_reason: Optional[str] = None
    notes: Optional[str] = None
    cost_price: Optional[float] = None  # 观察参考成本价（探市迁移透传）
    quantity: Optional[float] = None  # 观察参考份额（探市迁移透传）
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    # 前端展示用字段（非数据库列）
    display_name: Optional[str] = None
    group_ids: list[int] = []
    tag_ids: list[int] = []
    # 真实持仓统计（services.watchlist_display.enrich_item 动态补充；
    # 区别于上方迁移透传的 cost_price/quantity）
    holding_quantity: Optional[float] = None  # 真实持仓数量（份/股，positions 汇总）
    holding_cost_price: Optional[float] = None  # 加权成本均价（元）
    holding_pnl: Optional[float] = None  # 持仓收益（元）
    holding_pnl_percent: Optional[float] = None  # 持仓收益率（%）
    price_at_added: Optional[float] = None  # 添加自选日最近交易日收盘价（元，price_history 有回填时）
    # 投顾组合补充信息（#1167，仅 AdvisorPortfolio 命中时有值；非投顾一律 None，
    # 前端据此决定是否在产品列渲染第二行元信息，避免与代码/类型/标签挤一行）
    advisor_platform: Optional[str] = None  # QIEMAN/DANJUAN/QIANGUNGUN/TIANTIAN/YINGMI
    advisor_host: Optional[str] = None  # 主理人
    advisor_strategy_type: Optional[str] = None  # 策略类型（均衡/进取/稳健）
    advisor_org_name: Optional[str] = None  # 主理人所属机构/平台方
    # 投顾品类差异化指标（#1392，仅 asset_type=portfolio 且 AdvisorPortfolio 命中时有值；
    # 其余恒 null，前端「投顾组合」品类专属列据此渲染，未落库显示 `—`）。
    # 区间收益来自天天 SYL_* 实测映射；回撤/超额 API 不直接提供时为空。
    return_1w: Optional[float] = None  # 近1周收益(%)
    return_1m: Optional[float] = None  # 近1月收益(%)
    return_1y: Optional[float] = None  # 近1年收益(%)
    return_ytd: Optional[float] = None  # 今年以来收益(%)
    return_since_incep: Optional[float] = None  # 成立以来收益(%)
    max_drawdown: Optional[float] = None  # 最大回撤(%)
    excess_return: Optional[float] = None  # 相对基准超额收益(%)
    advisor_benchmark: Optional[str] = None  # 业绩比较基准
    advisor_holding_count: Optional[int] = None  # 持仓基金数
    advisor_concentration: Optional[float] = None  # 持仓集中度 HHI = Σ(占比%²)
    # 且慢组合补充指标（#1468，GetStrategyDetails 实时抓取；仅投顾命中时有值，其余恒 null）
    return_1d: Optional[float] = None  # 近1日收益(%)
    return_1q: Optional[float] = None  # 近1季度收益(%)
    return_6m: Optional[float] = None  # 近半年收益(%)
    volatility: Optional[float] = None  # 年化波动率(%)
    sharpe_ratio: Optional[float] = None  # 夏普比率
    # 且慢组合策展元数据（#1468，来源 advisor_catalog 注册表 + 概览抓取）
    advisor_allocation: Optional[str] = None  # 配置目标 key（liquid/stable/longterm/...）
    advisor_allocation_label: Optional[str] = None  # 配置目标中文标签（活钱/稳健底仓/长期增值/...）
    advisor_product_type: Optional[str] = None  # 产品类型（货币/货币+/纯债/固收+/平衡/权益(偏股)）
    advisor_strategy_summary: Optional[str] = None  # 策略简介（短）
    advisor_nav: Optional[float] = None  # 组合最新净值
    advisor_nav_date: Optional[str] = None  # 组合净值日期（YYYY-MM-DD）
    advisor_source_url: Optional[str] = None  # 组合官方页面链接
    # 基金经理补充信息（#1286）：经理行没有对外有意义的交易代码，第二行元信息由公司承担
    # （2026-09-10 用户反馈：只显示「基金经理」标签时信息量为零）。
    manager_company: Optional[str] = Field(
        None, description='基金经理所属基金公司名（仅 asset_type=manager 有值，其余恒 null）'
    )
    # 基金经理代表作 / 从业年限 / 任职年化（#1864）：经理抽屉要看有决策价值的信息，
    # 而不是只有公司名（头部已展示）。同为「展示专用」字段，可延后到分页后补算。
    manager_tenure_display: Optional[str] = Field(
        None, description='经理从业年限展示文本（如「14 年又 15 天」）；仅 manager 有值'
    )
    manager_best_return_display: Optional[str] = Field(
        None, description='经理现任基金最佳回报展示文本（带符号，如「+43.59%」）；仅 manager 有值'
    )
    manager_representative_funds: list[str] = Field(
        default_factory=list, description='经理代表作基金名（is_classic 优先，最多 5 只）；仅 manager 有值'
    )
    # ── 品类视图统一表 · 经理核心指标（#4022，只读本地 manager_score 快照）──
    # 综合评分 = 华泰 htbr payload.dimensions[key=overall] 的百分位（上游独立记录，
    # 非前端加权总分）；任职年化 / 在管基金数来自天天 ttfund payload；缺失保持 None。
    manager_score_percent: Optional[float] = Field(
        None, description='经理综合评分百分位（0-100，华泰 htbr overall）；仅 manager 有值'
    )
    manager_score_rank: Optional[int] = Field(None, description='综合评分同类排名（华泰 htbr overall）')
    manager_score_peer_count: Optional[int] = Field(None, description='综合评分同类样本数（华泰 htbr overall）')
    manager_score_as_of: Optional[str] = Field(None, description='综合评分数据截止日（YYYY-MM-DD）')
    manager_annualized_return: Optional[float] = Field(
        None, description='经理任职年化（%，天天基金 ttfund performance.annualized_return）'
    )
    manager_scale: Optional[float] = Field(None, description='经理在管规模（亿元，managers.sum_scale）')
    manager_fund_count: Optional[int] = Field(None, description='经理当前在管基金数（天天基金 profile）')
    manager_max_drawdown_3y: Optional[float] = Field(
        None, description='近3年最大回撤幅度（%，天天基金 ttfund risk_metrics.max_drawdown.year_3.value）'
    )
    manager_sharpe_3y: Optional[float] = Field(
        None, description='近3年夏普比率（天天基金 ttfund risk_metrics.sharpe.year_3.value）'
    )
    manager_volatility_3y: Optional[float] = Field(
        None, description='近3年波动率（%，天天基金 ttfund risk_metrics.volatility.year_3.value）'
    )
    manager_representative: Optional[dict] = Field(
        None,
        description=(
            '经理权威代表作（build_manager_representative）：fund_code / fund_name / fund_type / '
            'start_date / tenure_days / annualized_return / is_co_managed / is_classic / basis'
        ),
    )
    manager_style_labels: list[dict] = Field(
        default_factory=list,
        description=(
            '代表作投资风格标签（#2044 纯函数判据，[{dim, key, label, basis}]，'
            'concentration/industry/size 三维度数据不足缺席）；仅 manager 有值，列设置默认隐藏可选（#4024）'
        ),
    )
    # 基金小类（股票型 / 混合型 / 指数型…，源 CNB #1864）：此前只有 type_label 大类「基金」，
    # 抽屉里看不出是什么类型。缺失（名录未收录 / 未同步）时保持 None，前端回退 type_label。
    fund_type: Optional[str] = Field(None, description='基金小类名（funds → fund_types）；仅 asset_type=fund 有值')
    # ── 品类视图统一表 · 基金核心指标（#4022）──
    fund_managers: list[dict] = Field(
        default_factory=list,
        description='基金关联经理（[{code, name, is_current}]，在任优先）；仅 fund 有值',
    )
    fund_return_1m: Optional[float] = Field(None, description='基金近1月收益（%，累计净值口径）')
    fund_return_1y: Optional[float] = Field(None, description='基金近1年收益（%，累计净值口径）')
    fund_return_3y: Optional[float] = Field(None, description='基金近3年收益（%，累计净值口径）')
    fund_return_ytd: Optional[float] = Field(None, description='基金今年以来收益（%，累计净值口径）')
    fund_annualized_3y: Optional[float] = Field(
        None, description='基金近3年年化（%，最长近3年窗口；覆盖不足365天不出值）'
    )
    fund_sharpe_peer_percentile: Optional[float] = Field(
        None, description='同类夏普分位（0-100，越大越好；同类样本不足5或无当前口径快照为 None）'
    )
    fund_manager_tenure_return: Optional[float] = Field(
        None,
        description='现任经理任期年化（%，两点净值口径；共管取最早任期起点，覆盖不足365天为 None）；列设置默认隐藏可选（#4024）',
    )
    # 个股估值（#4035）：Wind 股票域每日落库，仅 stock 行命中 stock_valuations 最新交易日时有值；
    # PE/PB 为当前值，percentile 为近 5 年历史分位（0-100，越大越贵）；亏损股负 PE 等超界值由适配器丢弃为 None。
    stock_pe: Optional[float] = Field(None, description='PE(TTM) 当前值（Wind 股票域，#4035）')
    stock_pb: Optional[float] = Field(None, description='PB(LF) 当前值（Wind 股票域，#4035）')
    stock_pe_percentile: Optional[float] = Field(None, description='PE 近 5 年历史分位（0-100，越大越贵；#4035）')
    stock_pb_percentile: Optional[float] = Field(None, description='PB 近 5 年历史分位（0-100，越大越贵；#4035）')
    stock_valuation_date: Optional[str] = Field(None, description='个股估值交易日 YYYY-MM-DD（最新一行；#4035）')
    fund_scale: Optional[float] = Field(None, description='基金规模（亿元，funds.scale）')
    fund_company: Optional[str] = Field(None, description='基金公司简称（funds → fund_companies.name）')
    fund_morningstar_rating: Optional[int] = Field(
        None, description='晨星星级评级 1-5（funds.morningstar_rating，本地库可能未覆盖）'
    )
    fund_dominant_style: Optional[str] = Field(None, description='当前主导风格（funds.dominant_style）')
    fund_equity_position: Optional[float] = Field(None, description='近似股票仓位（%，funds.equity_position）')
    # 可转债条款补充信息（#1285 消费侧 / #1393）：仅 asset_type=bond 且命中
    # convertible_bond_terms 时有值，其余恒 null；前端「可转债」品类专属列据此渲染，
    # 未落库时列内显示 `—`（不用 0 兜底，避免与真实 0 溢价率混淆）。
    bond_convert_price: Optional[float] = None  # 转股价（元）
    bond_convert_value: Optional[float] = None  # 转股价值（元）
    bond_price: Optional[float] = None  # 转债价格（元，convertible_bond_terms.price）
    bond_double_low: Optional[float] = None  # 双低 = 转债价格 + 转股溢价率（百分数）；任一缺失为 None
    bond_premium_rate: Optional[float] = None  # 转股溢价率（%）
    bond_force_redeem_price: Optional[float] = None  # 强赎触发价（元）
    bond_redeem_count: Optional[int] = None  # 强赎天计数（已达天数）
    bond_redeem_required: Optional[int] = None  # 强赎触发所需天数（通常 15）
    bond_redeem_status: Optional[str] = None  # 强赎状态（已公告强赎/公告不强赎/…）
    bond_rating: Optional[str] = None  # 信用评级（AA+/AA/…）
    bond_maturity_date: Optional[date] = None  # 到期日（前端据此算「剩余年限」）
    bond_remain_size: Optional[float] = None  # 剩余规模（亿元）
    bond_issue_size: Optional[float] = None  # 发行规模（亿元）
    bond_stock_name: Optional[str] = None  # 正股名称
    # 条款增强两列（#1400 / #2575）：正股 PB / YTM。
    # 口径见 `services/bond/convertible_bond_ytm.py`：
    # - `bond_ytm` 是**单利年化持有到期总回报**（与集思录同口径，非 IRR），
    #   **深度价内债不出此值**（持有到期不成立，算出来是 -500% 这类无意义数）；
    # 未落库 / 本期无意义时保持 None，前端显 `—`（不用 0 兜底，避免与真实 0 混淆）。
    bond_stock_pb: Optional[float] = None  # 正股市净率 PB
    bond_ytm: Optional[float] = None  # 到期税前收益 YTM（%）
    # 下修历史三列（#2585 PR2）：仅 asset_type=bond 且 convertible_bond_adjust_logs
    # 命中该 symbol 时有值（即 job 已抓过该券且确有下修记录），其余恒 null；
    # 前端「可转债」品类专属列据此渲染，未落库时列内显示 `—`。
    # 「次数 / 日期 / 底价」取自**最近一次**下修记录——下修底价随每股净资产逐次变化，
    # 只随最新事件下发（历史明细留在落库表，供后续下修详情浮层消费）。
    bond_adjust_count: Optional[int] = None  # 下修次数（落库记录条数）
    # 日期 / 底价随行 dict 手工填入（enrich 层直接写 out），date 对象若不过
    # pydantic 重校验会被 Flask 序列化成 RFC 1123（「Tue, 23 Feb ...」），展示难读，
    # 故此处按 ISO 字符串（YYYY-MM-DD）下发，前端原样渲染。
    bond_last_adjust_date: Optional[str] = None  # 最近下修日（YYYY-MM-DD）
    bond_adjust_floor_price: Optional[float] = None  # 最近一次下修的底价（元）
    # 指数估值补充信息（#1285 消费侧「指数」品类 / #1394）：仅 asset_type=index 且
    # index_valuations 存在该指数记录时下发；口径见后端 IndexValuation 模型注释。
    index_pe: Optional[float] = None  # 市盈率（中证官方列「市盈率1」）
    index_pe_2: Optional[float] = None  # 市盈率2（官方列名，口径以官方为准）
    index_dividend_yield: Optional[float] = None  # 股息率(%)（官方列「股息率1」）
    index_valuation_date: Optional[date] = None  # 估值日期（口径透明：前端可标「截至 X」）
    # 基金最大回撤（#1285 消费侧「基金」品类 / 设计 §3.10）。**不只给数字，同时给口径
    # 元数据**——§3.10 明确要求「存口径元数据，不只存数字」，前端按 basis 决定色与 tooltip。
    # 本期仅产出 fixed_3y（固定窗口近 3 年）；current_tenure / prev_tenure 依赖经理任期
    # 与历任业绩数据（未接入），数据不足时 basis=insufficient 且值保持 None。
    fund_max_drawdown: Optional[float] = None  # 最大回撤(%)，负值
    fund_max_drawdown_basis: Optional[str] = None  # current_tenure|prev_tenure|fixed_3y|insufficient
    fund_max_drawdown_window: Optional[str] = None  # 窗口描述（如「近3年」）
    fund_max_drawdown_as_of: Optional[date] = None  # 序列最后净值日（「截至」）
    # 跨渠道关联（#1285 设计 §3.8）：数量角标 + 浮层明细。
    # links 元素形状：[{code, name, link_type}]；link_type 现有两类：
    #   index_etf —— 指数 ↔ 场内 ETF（第一层）
    #   etf_feeder —— 场内 ETF ↔ 场外联接基金（第二层）
    # 靠名称匹配（实测 akshare 无「跟踪标的」字段），落库口径覆盖率约 66.4%；
    # 跨境/商品 ETF 的跟踪标的不在 index_catalog 内，缺口见 #1419。
    link_count: Optional[int] = None
    links: list[dict] = []


# ── 分组 ──
class WatchlistGroupCreate(BaseModel):
    name: str = Field(..., max_length=50, description='分组名称')
    color: Optional[str] = Field(None, max_length=7, description='颜色')
    entity_type: Optional[str] = Field('ASSET', max_length=20, description='实体类型')


class WatchlistGroupUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=50, description='分组名称')
    color: Optional[str] = Field(None, max_length=7, description='颜色')
    sort_order: Optional[int] = Field(None, description='排序')
    is_visible: Optional[bool] = Field(None, description='是否显示')


class WatchlistGroupReorder(BaseModel):
    ordered_ids: list[int] = Field(..., description='自定义分组完整有序 id 列表（拖拽/键盘重排后前端整表下发）')


class WatchlistGroupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    color: Optional[str] = None
    sort_order: Optional[int] = None
    is_system: Optional[bool] = None
    is_visible: Optional[bool] = None
    entity_type: Optional[str] = None


# ── 标签定义 ──
class WatchlistTagDefCreate(BaseModel):
    name: str = Field(..., max_length=50, description='标签名称')
    color: Optional[str] = Field(None, max_length=7, description='颜色')


class WatchlistTagDefOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    color: Optional[str] = None


class WatchlistTagDefUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=50)
    color: Optional[str] = Field(None, max_length=7)
