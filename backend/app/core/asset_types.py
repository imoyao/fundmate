# -*- coding: utf-8 -*-
"""资产类型（asset_type）与资产大类（major_category）标签的单一权威定义。

收口此前散落在多处的资产标签映射，避免前后端 / 各模块不一致：
- core/constants.TYPE_LABELS（资产类型标签）
- core/constants.ASSET_CATEGORY_LABELS（资产大类标签）
- watchlist/views._ASSET_TYPE_LABELS（仅 4 类的局部副本，已废弃）
- performance/constants.EXCLUDED_ASSET_TYPES（收益计算排除项）

所有需要「资产类型 / 大类 → 中文标签」的地方统一从此处取，禁止在视图 / 服务里
重复硬编码标签表。前端通过 GET /api/utils/enums 拉取本模块下发的两张映射，
禁止前端手抄第二份（见 frontend/src/composables/useEnumLabels.ts）。

维度说明（关键，避免混用）：
- asset_type：交易性持仓的细类，取值如 stock/etf/fund/bond/index/crypto/...
- major_category：通用资产（assets 表）的大类，取值如 cash/fixed/investment/
  receivable/liability/insurance/real_estate/precious_metal/custom
两者是不同维度，标签表也不同。注意 bond 属于 asset_type 维度。

bond 澄清（#1171 枚举一致性收口）：本系统的 bond 即可转债（convertible bond，
可在券商账户交易的可转债），不是广义债券。故 label 固定为「可转债」。纯债券
（国债 / 企业债）不在持仓范围。此前 core/constants 误写为「债券」、watchlist 写为
「可转债」，本次统一为「可转债」，并在唯一来源处定调，禁止再改回「债券」。
"""

from __future__ import annotations

# ── 资产类型（asset_type）标签：唯一权威映射 ──
ASSET_TYPE_LABELS: dict[str, str] = {
    'stock': '股票',
    'etf': 'ETF',
    'fund': '基金',
    'bond': '可转债',
    'index': '指数',
    'crypto': '加密货币',
    # #1286 品种差异化维度：可自选观察的非交易实体。三者都无市场与交易场所属性，
    # watchlist 行的 market/venue 以空串 '' 存储（`core/venues._NO_VENUE_ASSET_TYPES`）。
    #
    # 是否进 positions **按品类分档**（D70，2026-10-29，推翻 #1286 时「一律不进」的表述）：
    # - manager / index：**不进 positions**——没有「我花了多少钱买它」的语义，
    #   进持仓只会造出一笔不存在的资产；
    # - portfolio：**进 positions，且必须 `valuation_mode='balance'`**——投顾组合是用户
    #   真实付钱买的一篮子产品，只是没有份额 / 净值，市值靠人工录入（D2 双态计价）。
    #   旧表述「不进 positions」从未被代码执行，副作用是落成 nav 模式后市值恒为 0
    #   （`services/position/position_service` 的写入约束现在会显式拒绝，见 D70）。
    'manager': '基金经理',
    'portfolio': '投顾组合',
    'money_fund': '货币基金',
    'reverse_repo': '逆回购',
    # bank_wealth：银行（及理财子公司）发行的理财产品。与 `bank`（银行存款）是**两个品类**，
    # 不可互替：存款保本、按约定利率计息、收益记利息；理财不保本、有净值波动与风险等级，
    # 收益属投资收益。`ASSET_CATEGORY_LABELS` 里早就有同名 `bank_wealth`（投资理财的
    # minor_category）——两处同名同义是刻意的：任何人看到这个词都该理解成「银行理财」。
    #
    # 为什么必须落 asset_type 而不是只靠 major_category：收益计算（XIRR / 分层）只认
    # positions + transactions 的 asset_type，从不读 major_category。银行理财若没有
    # asset_type，导入后会被归到 `static`，之后所有分层判据都认不出它。
    #
    # 估值必须 `valuation_mode='balance'`（同 portfolio / D70）：银行理财不在公开基金
    # 名录里，拿不到净值，落成 nav 模式会静默算成 0 元。写入侧已显式拒绝（见
    # `services/position/position_service`）。
    'bank_wealth': '银行理财',
    'cash': '现金',
    # bank：**银行存款**（活期 / 定期 / 大额存单 / 结构性存款），不是「银行机构」。
    # 机构维度是 `ledgers.ledger_type='bank'`（标签「银行账户」，见 core/constants），
    # 两者不是一回事。label 从「银行」改为「银行存款」是为了与 bank_wealth 消歧——
    # 只写「银行」时用户无法判断该填机构还是产品。本值改前零存量（实测 2026-11-03）。
    'bank': '银行存款',
    'real_estate': '房产',
    'insurance': '保险',
    'precious_metal': '贵金属',
    'static': '其他',
    'liability': '负债',
}

# asset_type 合法取值集合（权威校验源，与上方标签映射同源，禁止手抄第二份）。
# 用于写入校验（ORM @validates / pydantic）与前端共用（经 /api/utils/enums 下发）。
ASSET_TYPE_VALUES: tuple[str, ...] = tuple(ASSET_TYPE_LABELS.keys())

# ── 资产大类（major_category）标签：唯一权威映射 ──
ASSET_CATEGORY_LABELS: dict[str, str] = {
    'cash': '流动资金',
    'fixed': '固定资产',
    'investment': '投资理财',
    'receivable': '应收款',
    'liability': '负债',
    'insurance': '保险',
    'real_estate': '房产',
    'precious_metal': '贵金属',
    'custom': '自定义',
    'bank_wealth': '银行理财',
    'advisory': '投顾',
    'trust': '信托',
    'private_fund': '私募',
    'wealth_insurance': '理财型保险',
}

# ── 账户现金的大类取值：写入口径与读侧过滤的唯一来源 ──
# 历史读侧（ledger_service 的三处账户现金查询）曾用 'current'，但它既不在上面的
# 权威词表内，也不是任何写入路径会产出的值（前端录入表单写的是 'cash'）⇒
# 账户现金恒读成 0，活期余额与类现金合计静默漏算（#2136 裁决：以词表 'cash' 为准）。
MAJOR_CATEGORY_CASH: str = 'cash'

# 写入侧允许的大类取值集合（= 词表全量）。存量历史细分大类同样放行，避免旧客户端
# 写入被拒；#1354「新建禁止再写这五类」由写入入口收敛，不在本白名单里收紧。
MAJOR_CATEGORY_VALUES: frozenset[str] = frozenset(ASSET_CATEGORY_LABELS.keys())


def is_valid_major_category(major_category: str | None) -> bool:
    """大类取值是否在权威词表内（空值不放行，交由必填约束处理）。"""
    return bool(major_category) and major_category in MAJOR_CATEGORY_VALUES


# ── 投资理财的细分子类（#1354 大类收敛）──
# 历史背景：银行理财 / 投顾 / 信托 / 私募 / 理财型保险 曾被建成与「投资理财」平级的
# major_category，但它们本质同属投资理财，副作用有三：
#   1. 盘点页大类标签栏从 6 个膨胀到 11 个；
#   2. 这 5 类从未配置任何子类型入口，点进去「快捷操作」为空，是纯占位；
#   3. 资产分布 / 大类汇总里各成一档，把本该合并的投资理财拆得七零八落。
# 收敛口径（兼容存量，不做数据迁移）：
#   - 写入侧：新的细分走 minor_category，major_category 统一为 investment；
#   - 读取侧：normalize_major_category() 把历史 5 类归一为 investment，
#     聚合 / 展示自动合并，存量数据零迁移、零丢失。
# 注意：ASSET_CATEGORY_LABELS 仍保留这 5 个键，供存量明细的标签回退使用，
# 禁止在「大类」维度新增同类细分。
# 投资理财细分子类的标签直接复用 ASSET_CATEGORY_LABELS，避免两处标签漂移
# （历史上这 5 个键本就是 ASSET_CATEGORY_LABELS 的「投资理财」平级大类，收敛后
# 作为 minor_category 的键 + 标签来源）。
INVESTMENT_MINOR_CATEGORIES: dict[str, str] = {
    k: ASSET_CATEGORY_LABELS[k] for k in ('bank_wealth', 'advisory', 'trust', 'private_fund', 'wealth_insurance')
}

# 「投资理财」在盘点 / 汇总口径下包含的全部 major_category 取值（含历史细分类）。
# 用 .keys() 显式展开字典键，可读性优于 *dict 解包（#1355 AI review）。
INVESTMENT_CATEGORIES: frozenset[str] = frozenset(INVESTMENT_MINOR_CATEGORIES.keys()) | {'investment'}

# ── 固定资产的线下资产历史大类收敛（#3232）──
# real_estate / precious_metal 曾是「固定资产」的平级 major_category（#1798 残留），
# 现行链路已收敛为 fixed + minor_category（house/car/gold）。normalize 把它们归一为
# fixed，聚合 / 展示自动合并，存量零迁移；标签仍复用 ASSET_CATEGORY_LABELS 供明细回退。
FIXED_HISTORICAL_MAJOR_CATEGORIES: tuple[str, ...] = ('real_estate', 'precious_metal')

# 「固定资产」在盘点 / 汇总口径下包含的全部 major_category 取值（含历史线下资产大类）。
FIXED_CATEGORIES: frozenset[str] = frozenset(FIXED_HISTORICAL_MAJOR_CATEGORIES) | {'fixed'}

# ── 不参与投资收益 / 资产配置口径计算的资产类型 ──
EXCLUDED_ASSET_TYPES: tuple[str, ...] = ('money_fund', 'reverse_repo', 'cash')

# 兼容历史引用：core/constants.TYPE_LABELS 曾为资产类型标签的别名
TYPE_LABELS = ASSET_TYPE_LABELS


def get_asset_type_label(asset_type: str | None) -> str:
    """资产类型 → 中文标签；空值返回空串，未知类型原样返回（上游应保证类型合法）。"""
    if not asset_type:
        return ''
    return ASSET_TYPE_LABELS.get(asset_type, asset_type)


def get_asset_category_label(major_category: str | None) -> str:
    """资产大类 → 中文标签；空值返回空串，未知大类原样返回。"""
    if not major_category:
        return ''
    return ASSET_CATEGORY_LABELS.get(major_category, major_category)


def normalize_major_category(major_category: str | None) -> str | None:
    """把历史上的细分大类归一为其父大类，其余原样返回。

    - 投资理财的历史细分类（bank_wealth/advisory/trust/private_fund/wealth_insurance）
      → investment（#1354）；
    - 固定资产的历史线下资产大类（real_estate/precious_metal）→ fixed（#3232）。

    仅用于聚合 / 筛选口径（盘点页大类、资产分布、大类汇总）；明细展示仍用原始
    major_category，保证存量数据可追溯。
    """
    if major_category in INVESTMENT_MINOR_CATEGORIES:
        return 'investment'
    if major_category in FIXED_HISTORICAL_MAJOR_CATEGORIES:
        return 'fixed'
    return major_category


def get_investment_minor_label(minor_category: str | None) -> str:
    """投资理财细分子类 → 中文标签；空值返回空串，未知值原样返回。"""
    if not minor_category:
        return ''
    return INVESTMENT_MINOR_CATEGORIES.get(minor_category, minor_category)


def expand_major_category(major_list: list[str]) -> list[str]:
    """把父大类展开为含其历史细分类的完整键列表（盘点页大类筛选用，#1354/#3232）。"""
    if 'investment' in major_list:
        major_list = major_list + [k for k in INVESTMENT_MINOR_CATEGORIES if k not in major_list]
    if 'fixed' in major_list:
        major_list = major_list + [k for k in FIXED_HISTORICAL_MAJOR_CATEGORIES if k not in major_list]
    return major_list


def is_valid_asset_type(asset_type: str | None) -> bool:
    """asset_type 是否合法（大小写不敏感，命中 ASSET_TYPE_VALUES）。空值视为不合法。"""
    if not asset_type:
        return False
    return asset_type.lower() in ASSET_TYPE_LABELS


def normalize_asset_type(asset_type: str | None) -> str | None:
    """asset_type 规范化为小写（大小写不敏感）；空值原样返回；非空非法抛 ValueError。

    供 ORM @validates 与 pydantic field_validator 共用（#1527）。系统读取 / 过滤端已统一
    .lower()，此处写时归一可彻底消除大小写漂移，兼容历史大写存量行（#1171 归一前旧数据）。
    """
    if not asset_type:
        return asset_type
    lowered = asset_type.lower()
    if lowered not in ASSET_TYPE_LABELS:
        raise ValueError(f'非法 asset_type: {asset_type!r}，应为 core/asset_types.ASSET_TYPE_VALUES 之一')
    return lowered


# 兼容别名：校验即规范化（大小写不敏感）
validate_asset_type = normalize_asset_type
