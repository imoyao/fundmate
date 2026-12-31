# backend/app/core/constants.py
"""项目级常量定义（汇率、标签映射、桑基图节点名称等）

注意：`CURRENT_USER_ID` 已随 v4.7 多用户化退役（见 docs/spec/decisions.md D1），
当前用户一律从 Flask `g` 上下文取（app/core/auth.py），禁止再引入硬编码常量。
"""

from enum import Enum

from app.core.asset_types import ASSET_CATEGORY_LABELS, ASSET_TYPE_LABELS

# 兼容历史 import：core/constants.TYPE_LABELS 曾为资产类型标签的别名，现统一指向 asset_types
TYPE_LABELS = ASSET_TYPE_LABELS

# ── 自选/搜索标的代码命名空间（#1286）──
# 基金经理在 watchlist.symbol（及搜索 code）中统一表示为 'MGR_' + managers.mgr_code，
# 与场内 SH/SZ 码、场外 6 位基金码、投顾组合平台原生码（ZHxxxx/CSIxxxx）隔离命名空间，
# 防不同实体空间的代码碰撞。**任何**按 code 回查 managers 表的入口都必须先归一
# （剥 `MGR_` 前缀 + 大小写不敏感）：服务端唯一实现见
# `services/manager/manager_code.bare_manager_code`，展示名解析见
# `services/watchlist/watchlist_service.lookup_manager / resolve_display_name`。
# 漏做这一步要么把 sha256 派生码直接甩给用户，要么让接口整片 404
# （2026-10-11 实测：manager-profile / manager-holdings 漏归一，经理详情页全空白）。
MANAGER_SYMBOL_PREFIX = 'MGR_'

# ── 汇率（MVP 阶段硬编码，后续可迁移到数据库）──
EXCHANGE_RATES = {
    'CNY': 1.0,
    'USD': 7.25,
    'HKD': 0.92,
}

# ── 货基万份收益写入来源版本标记（#863 P0-4）──
# fund_nav_job / async_backfill 共用，避免 'v2_recalc' 字符串在多处硬编码漂移。
SOURCE_VERSION_V2_RECALC = 'v2_recalc'

# ── 产品类型标签（交易性资产）──
# 单一权威定义已收口到 app/core/asset_types.ASSET_TYPE_LABELS（本文件顶部已从该处 import，别名 TYPE_LABELS）；
# bond 已澄清为「可转债」。新增 / 修改类型标签请改 asset_types.py，勿在此手写。

LEDGER_TYPE_LABELS = {
    'bank': '银行账户',
    'stock': '证券账户',
    'fund': '基金',
    'e_account': '基金E账户',
    'property': '实物资产',
}

# ── 市场标签 ──
# 兼容两套市场词表：securities 域的 CN_A/CN_HK/US/CRYPTO/COMMODITY 与
# 交易所维度的 SH/SZ/HK/US（自选/前端展示用）。'' 为无市场实体
# （基金经理/投顾组合，#1286）的约定取值。
MARKET_LABELS = {
    'CN_A': 'A股',
    'CN_HK': '港股',
    'US': '美股',
    'CRYPTO': '虚拟币',
    'SH': '沪市',
    'SZ': '深市',
    'BJ': '北交所',  # 源 CNB #1684：marketLabel 缺 BJ 会回显原键
    'HK': '港股',
    'COMMODITY': '大宗商品',
    # 指数名录三源合并（#1365）：中证/国证专属代码的命名空间前缀
    'CSI': '中证',
    'CNI': '国证',
    # 境外指数名录命名空间（#3851）：与 index_daily 的 `.JP/.UK/.DE/.FR` 后缀同口径
    'JP': '日本',
    'UK': '英国',
    'DE': '德国',
    'FR': '法国',
    '': '通用',
}

# ── 交易场所标签 ──
# 与 market 正交：venue 表示「场内 / 场外」，'' 为无场所实体（经理/投顾组合，#1286）
# 的约定取值。详情页此前把 EXCHANGE / OTC 原键直接排版给用户看（#1969 P0），
# 故与 MARKET_LABELS 一并收口于此、随 /api/utils/enums 下发。
VENUE_LABELS = {
    'EXCHANGE': '场内',
    'OTC': '场外',
    '': '',
}

# ── 五笔钱 / 配置目标标签 ──
ALLOCATION_LABELS = {
    'liquid': '活钱',
    'stable': '稳健底仓',
    'longterm': '长期增值',
    'speculative': '高风险博弈',
    'security': '保险保障',
}

# ── 且慢「四笔钱」→ 五笔钱（ALLOCATION_LABELS）映射（#1468）──
# 且慢组合自带的 活钱/稳钱/长钱 分类，映射到本系统 assets/positions 的 allocation 词表，
# 避免为投顾组合另立一套并行分类。注册表 advisor_catalog 的 bucket 字段经此归一。
QIEMAN_BUCKET_TO_ALLOCATION = {
    '活钱': 'liquid',
    '稳钱': 'stable',
    '长钱': 'longterm',
}

# ── 通用资产大类标签 ──
# 已收口到 app/core/asset_types.ASSET_CATEGORY_LABELS（本文件顶部 import），勿在此手写。

# ── 桑基图节点名称常量 ──
# D94（2026-11-09）：桑基图收敛为「资金来源 → 资产运用」单轴守恒图，
# 「未配置资产」（权益 E − 毛持仓 P 的错账塞子）与「长期增值」等五笔钱节点
# 已从图中整支删除，对应常量一并移除，避免有人再照着旧名拼回第二条分类轴。
# 五笔钱分布请走 /api/summary/distributions/ 的 allocation_distribution。
K_TOTAL = '总资产'
K_NET = '净资产'
K_LIABILITY = '总负债'

# ── 桑基图资产大类元组（名称，颜色键已废弃，保留兼容）──
# 标签与 ASSET_CATEGORY_LABELS 单一来源保持一致；liability 由 summary 单独处理，不进大类分布。
CATEGORY_META = {k: (v, None) for k, v in ASSET_CATEGORY_LABELS.items() if k != 'liability'}

# ⚠️ DEPRECATED / 已死的映射表（#2854）：**不是导入链路的真相源**。
# 真正被 ths_stock.py 消费的是 app/services/importer/mappings.py::THS_OP_MAP。
# 本表只被 domains/importers/parser.py 的 TransactionParser（全仓零实例化）引用；
# dividend_tax_service.is_tax_import_note 原先也读它，现已改读活表。
# 两表曾实测漂移（红利入账 / 基金红利拨入 / 利息归本 / 债券兑息：活表 dividend_cash、
# 本表 dividend），#2844 修「两个分红码并存」时踩的就是这个分叉。
# 判据：tests/services/importer/test_ths_op_map_consistency.py 锁定共同键不漂移。
# ❌ 不要在这里新增操作名——加了不会影响导入行为，只会让下一个人继续改错表。
# 同花顺操作类型 → 内部 op_type 映射
THS_OP_TYPE_MAP = {
    # ── 买入类 ──
    '证券买入': 'buy',  # 股票买入
    '基金申购拨出': 'buy',  # 场外基金申购（资金拨出）
    '上证LOF申购': 'buy',  # LOF基金申购
    '开放基金申购': 'buy',  # 开放式基金申购
    '通用回购逆回': 'buy',  # 逆回购买入（T日操作）
    '资管计划实时': 'buy',  # 资管产品申购
    '新股入账': 'buy',  # 新股中签缴款确认
    '配售缴款': 'buy',  # 配股缴款确认
    '股份转入': 'deposit',  # 股份转入账户（非交易，但产生持仓）
    # ── 卖出类 ──
    '证券卖出': 'sell',  # 股票卖出
    '基金赎回拨入': 'sell',  # 场外基金赎回（资金拨入）
    '资管T0取现拨': 'sell',  # 资管产品赎回
    '债券转股回售': 'sell',  # 可转债回售给发行人
    '股份转出': 'withdraw',  # 股份转出账户（持仓减少）
    # ── 分红/收益类 ──
    '基金红利拨入': 'dividend',  # 基金现金分红
    '债券兑息': 'dividend',  # 债券付息
    '红利入账': 'dividend',  # 股票现金分红
    '利息归本': 'dividend',  # 银行存款/理财利息入账
    '配股退款退息': 'dividend',  # 配股退款或利息退还
    '转股零款': 'dividend',  # 转股后零头退款
    # ── 债券兑付（一次性还本付息）──
    '债券兑付': 'bond_redeem',
    # ── 扣税/支出类 ──
    '股息红利差异': 'tax',
    '股息红利差异扣税': 'tax',
    '债券兑息兑付': 'tax',
    # ── 拆分/转换类 ──
    '转股入账': 'split',
    # ── 需用户手动处理 ──
    '证券蓝补': 'other',  # 券商补录历史数据，数据可能不完整
    # ── 资金划转（解析器内部特殊处理，不在映射表中使用）──
    '银行转证券': None,
    '证券转银行': None,
    'OTC资金划出': None,
    'OTC资金划入': None,
    'OTC现金宝交': None,
    'OTC资管转让': None,
    # ── 非交易记录（过滤）──
    '指定交易': None,
    '指定登记': None,
}
# 新增other类型的标签
OP_TYPE_LABEL = {
    'buy': '买入',
    'sell': '卖出',
    'dividend': '分红',
    'dividend_reinvest': '红利再投资',
    'deposit': '存入',
    'withdraw': '取出',
    'split': '送股/拆分',
    'bond_redeem': '债券兑付',
    'tax': '扣税',
    'other': '其他',
    # 现金分红的历史码与新码并存（见下方 DIVIDEND_TXN_TYPES）：标签必须给齐，
    # 否则表格会把 `dividend_cash` 原样印出来（前端 `txnTypeLabel` 的兜底是原值）。
    'dividend_cash': '分红',
}

# 现金分红：**两个码在真机数据里并存**——历史导入写 `dividend`，新链路（AI 识别 /
# 部分券商模板）写 `dividend_cash`。实测开发库 family 1：`dividend` 69 笔、
# `dividend_cash` 33 笔（¥1,027.84），只认一个码会得到「分红少了一千块」这种
# 不报错、但对不上账的结果。
#
# 因此凡是「合计现金分红」的地方**一律按集合认**，不要写 `txn_type == 'dividend'`。
# `services/analytics/cleared_cycles.py` 的 `_DIVIDEND_TYPES` 早就是这么做的；
# 本常量是同一口径的单一来源（那边后续可改为引用本常量，避免两份定义各自漂移）。
DIVIDEND_TXN_TYPES = ('dividend', 'dividend_cash')

# ── 投顾组合调仓操作类型（#1167 / #1468）──
# 天天基金 adjustList 的 operationInt 与且慢「快照序列推导」共用同一词表，为单一真相源；
# 禁止在适配器 / job 内各自硬编码一份（历史上 adapter 与 scripts 各存过一份）。
#
# ⚠️ 且慢**官方**调仓（`/alfa/v1/graphql`，2026-11-03 接入）给的是另一套用词：
# 调入 / 调出 / 调增 / 调减。它比这张表细一档——「调入」是新建仓，「调增」是已有仓位加仓，
# 压成 code 2/4 会丢掉这个区别。故官方行**原样保留 op_name**，只按语义补 op_code
# （映射见 `qieman_advisor_adapter._MOVEMENT_TO_OP_CODE`）；本表仍是推导 / 天天基金的词表。
ADVISOR_ADJUST_OP_NAME = {1: '建仓', 2: '加仓', 3: '减仓', 4: '新增', 5: '持平'}


# 批量导入常量定义
CASH_SYMBOL = '__CASH__'
DEFAULT_THS_ACCOUNT = '默认证券账户'
DEFAULT_MARKET_CN = 'CN_A'
DEFAULT_TYPE_CASH = 'cash'
DEFAULT_TYPE_STOCK = 'stock'

# ── 网络请求通用 ──
USER_AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
DEFAULT_REQUEST_TIMEOUT = 15

# ── 来源标识（全系统，positions.source / transactions.source / PositionImportMeta.source 共用）──
# 维护入口（唯一真相源）：所有写入来源的代码都必须引用本枚举，禁止在各处硬编码字符串字面量。
# 取值语义见 POSITION_SOURCE_LABELS。前端通过 GET /api/utils/enums 获取 label，禁止前端手抄一份。
# 本枚举为「全系统来源标识」，positions 与 transactions 两表共用（#1232 决策 11），
# 避免「同一个 manual 在两表含义不同」的歧义。


class PositionSource(str, Enum):
    MANUAL = 'manual'  # 用户在持仓/账户页手动录入
    E_ACCOUNT = 'e_account_holding'  # 基金E账户持仓导入
    BROKER_TIANTIAN = 'tiantian_fund'  # 天天基金导出导入
    BROKER_THS = 'ths_stock'  # 同花顺导出导入
    BROKER_CMS = 'cms_stock'  # 招商证券历史交割单导入
    BROKER_STD_FUND = 'standard_fund'  # 标准模板-基金导入
    BROKER_STD_STOCK = 'standard_stock'  # 标准模板-股票导入
    BROKER_ALIPAY = 'alipay_fund'  # 支付宝基金导出导入
    BROKER_ALIPAY_PDF = 'alipay_pdf'  # 支付宝 PDF 导入
    BROKER_LICAITONG = 'licaitong_fund'  # 腾讯理财通交易明细导出导入
    BROKER_STD_TEMPLATE = 'standard_template'  # 通用标准模板导入
    AI_TXN = 'ai_txn'  # AI 交易流水识别（ocr，最终合并进持仓）
    AI_HOLDING = 'ai_holding'  # AI 持仓识别
    EXPLORE = 'explore'  # 探市页面用户录入
    RECONCILIATION_ADJUSTMENT = 'reconciliation_adjustment'  # 对账补录/调整（统一对账工作台，域 B/C）


# 单一真相源：PositionSource.value -> 中文 label，仅在此处维护
POSITION_SOURCE_LABELS: dict[str, str] = {
    PositionSource.MANUAL.value: '手动录入',
    PositionSource.E_ACCOUNT.value: '基金E账户导入',
    PositionSource.BROKER_TIANTIAN.value: '天天基金导入',
    PositionSource.BROKER_THS.value: '同花顺导入',
    PositionSource.BROKER_CMS.value: '招商证券导入',
    PositionSource.BROKER_STD_FUND.value: '标准模板-基金',
    PositionSource.BROKER_STD_STOCK.value: '标准模板-股票',
    PositionSource.BROKER_ALIPAY.value: '支付宝基金导入',
    PositionSource.BROKER_ALIPAY_PDF.value: '支付宝PDF导入',
    PositionSource.BROKER_LICAITONG.value: '腾讯理财通导入',
    PositionSource.BROKER_STD_TEMPLATE.value: '标准模板导入',
    PositionSource.AI_TXN.value: 'AI交易识别',
    PositionSource.AI_HOLDING.value: 'AI持仓识别',
    PositionSource.EXPLORE.value: '探市录入',
    PositionSource.RECONCILIATION_ADJUSTMENT.value: '对账补录',
}


class AnchorKind(str, Enum):
    """持仓快照锚点的来源（份额派生的基线，不是展示字段）。

    锚点解决的问题：`positions.quantity` 过去同时承担「快照绝对值（SET）」与
    「流水累加结果（INCR）」两种语义，两条写路径无时序约束 → 先导快照、后导
    历史流水时，快照份额被二次累加（实测 012708 精确 2 倍）。

    加入锚点后 quantity 降级为**派生值**：
        quantity = snapshot_quantity + Σ(confirm_date > snapshot_date 的流水净额)

    只分两种来源，不按业务线细分（E账户同属外部真实数据，记 external）：
    - EXTERNAL：外部导入的持仓快照（E账户 / 券商导出 / OCR 识别）；
    - MANUAL：用户在对账工作台显式设定的份额，视为「本地快照」。

    刻意**不**按业务线（E账户 / 天天基金 / 同花顺）拆值：那是 `positions.source`
    的职责。锚点只回答「这个基线是外部事实还是人工给定」——后者不可被同日外部
    数据无条件覆盖（见 position_service 的锚点冲突规则）。
    """

    EXTERNAL = 'external'
    MANUAL = 'manual'


ANCHOR_KIND_LABELS: dict[str, str] = {
    AnchorKind.EXTERNAL.value: '外部导入',
    AnchorKind.MANUAL.value: '人工校准',
}


class OwnershipStatus(str, Enum):
    """`positions.ownership_status` 的取值（持仓行的生命周期状态）。

    - ACTIVE：真实持有，参与持仓列表 / 总资产 / 收益日历；
    - SHADOW：E账户未归属的快照记录，只用于对账，不参与总资产（#1021）；
    - CLEARED：**已清仓，行保留**（份额归零，锚点与成本基线原样留存）。

    CLEARED 存在的唯一理由：清仓时删除持仓行会连带丢掉快照锚点四列
    （`snapshot_quantity` / `snapshot_avg_price` / `snapshot_date` / `anchor_kind`），
    此后删除该笔卖出流水触发重建，只能退回「全量流水」口径，份额会被二次累加
    （issue #2343）。行保留后锚点不灭，「历史曾持有」也可追溯。

    **不要**用在以下地方（否则会把历史抹掉）：交易流水查询、`position_import_meta`、
    对账比对、账户迁移、孤儿流水回填、按主键精确取单行。
    """

    ACTIVE = 'active'
    SHADOW = 'shadow'
    CLEARED = 'cleared'


OWNERSHIP_STATUS_LABELS: dict[str, str] = {
    OwnershipStatus.ACTIVE.value: '持有中',
    OwnershipStatus.SHADOW.value: '待归属',
    OwnershipStatus.CLEARED.value: '已清仓',
}


class ValuationMode(str, Enum):
    """持仓计价模式（#1174 / 决策 D1 方案 A）。

    决定一笔持仓的市值如何计算——有公开净值的走份额模型，无净值的走余额模型。
    禁止在各处硬编码 'nav' / 'balance' 字符串字面量。
    """

    NAV = 'nav'  # 份额×净值：基金/证券等有公开净值的标的
    BALANCE = 'balance'  # 直接余额：投顾/银行理财等无公开净值的标的，市值靠人工录入总价


# 单一真相源：ValuationMode.value -> 中文 label，仅在此处维护
VALUATION_MODE_LABELS: dict[str, str] = {
    ValuationMode.NAV.value: '份额×净值',
    ValuationMode.BALANCE.value: '直接余额',
}
