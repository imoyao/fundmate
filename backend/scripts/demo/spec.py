# -*- coding: utf-8 -*-
"""演示账户的**数据规格**（纯常量，不含逻辑）。

改动这里等于改演示剧本，请同步 docs/dev/demo-account.md §3 的表格。

两条硬约束（原因见文档 §2 与 #1982）：
1. 标的代码必须是**库里真有行情**的真实品种——名称一律从名录实读，禁止在本文件写中文名；
2. 目标市值合计必须等于 `TOTAL_TARGET_YUAN`（`verify` 会断言）。
"""

from dataclasses import dataclass, field
from typing import Optional, Tuple

# 演示家庭 / 账号的识别信息（reset 的守卫靠它认人，改名会拒绝删除）
DEMO_FAMILY_NAME = '演示账户·200万'
DEMO_USERNAME = 'demo'
DEMO_NICKNAME = '演示用户'
DEMO_EMAIL = 'demo@fundmate.local'

# 投资资产口径：当前市值合计（元）
TOTAL_TARGET_YUAN = 2_000_000


@dataclass(frozen=True)
class Account:
    """资金账户。`channel_category` 是用户可见的机构类别，`ledger_type` 是内部计算键。"""

    key: str
    name: str
    ledger_type: str
    channel_category: str
    portfolio: str
    # 股票账户的费率档（佣金万 2.5 免 5 / 印花税千 0.5 仅卖出 / 过户费十万分之一双边）
    fee_config: Optional[dict] = None
    is_active: bool = True


@dataclass(frozen=True)
class Portfolio:
    key: str
    name: str
    purpose: str
    target_return: float


@dataclass(frozen=True)
class Instrument:
    """一只标的 + 它的交易剧本。

    - `target_value`：**播种结束时**的市值目标（元）；
    - `buys`：若干 (日期, 权重)，权重之和 = 1，决定「份额怎么分摊到各期」；
    - `sell`：(日期, 卖出比例)，比例相对**卖出前**的持仓份额；
    - `dividend` / `reinvest`：(日期, 金额元)；
    - `mode`：`nav`（份额×净值）/ `balance`（人工余额，银行理财 / 投顾 / 活期）。
    """

    symbol: str
    asset_type: str
    venue: str
    account: str
    target_value: int
    mode: str = 'nav'
    buys: Tuple[Tuple[str, float], ...] = ()
    sell: Optional[Tuple[str, float]] = None
    dividend: Optional[Tuple[str, int]] = None
    reinvest: Optional[Tuple[str, int]] = None
    dividend_tax: Optional[Tuple[str, int]] = None
    maturity: Optional[str] = None
    conversion: Optional[dict] = field(default=None)
    notes: str = ''


ACCOUNTS = (
    Account(
        key='cmb_securities',
        name='招商证券',
        ledger_type='stock',
        channel_category='securities',
        portfolio='growth',
        fee_config={
            'commission': {'rate': 0.00025, 'min': 5, 'comment': '佣金万2.5，最低5元'},
            'stamp_duty': {'rate': 0.0005, 'scope': 'sell_only', 'comment': '印花税，仅卖出'},
            'transfer_fee': {'rate': 0.00001, 'scope': 'both', 'comment': '过户费，双边'},
            'bond_commission': {'rate': 0.0001, 'min': 1, 'comment': '可转债佣金'},
        },
    ),
    Account(
        key='ttjj',
        name='天天基金',
        ledger_type='fund',
        channel_category='fund_platform',
        portfolio='growth',
        fee_config={'subscription_discount': 0.1, 'comment': '申购费 1 折'},
    ),
    Account(
        key='alipay',
        name='支付宝',
        ledger_type='fund',
        channel_category='fund_platform',
        portfolio='growth',
        fee_config={'subscription_discount': 0.1, 'comment': '申购费 1 折'},
    ),
    Account(
        key='licaitong',
        name='腾讯理财通',
        ledger_type='fund',
        channel_category='fund_platform',
        portfolio='cash',
        fee_config={'subscription_discount': 0.0, 'comment': '货基免申购费'},
    ),
    Account(
        key='cmb_bank',
        name='招商银行',
        ledger_type='bank',
        channel_category='bank',
        portfolio='steady',
    ),
    Account(
        key='webank',
        name='微众银行',
        ledger_type='bank',
        channel_category='bank',
        portfolio='cash',
    ),
    Account(
        key='qieman',
        name='且慢',
        ledger_type='fund',
        channel_category='fund_platform',
        portfolio='steady',
        fee_config={'subscription_discount': 0.1, 'comment': '投顾组合走投顾费，申购费 0'},
    ),
)

PORTFOLIOS = (
    Portfolio('growth', '成长账户', '长期增值，能承受波动', 10.0),
    Portfolio('steady', '稳健账户', '跑赢通胀，波动可控', 4.5),
    Portfolio('cash', '现金账户', '随时可用，不求收益', 2.0),
)

# ── 持仓剧本（20 只 + 1 笔活期，合计 200 万）──────────────────────────────
# 日期一律选在交易日；净值/价格按「当日精确值，缺失则回退到之前最近一天」取，
# 所以偶尔落到非交易日也不会造出错价。
INSTRUMENTS = (
    # 场内：股票
    Instrument(
        symbol='SH600036',
        asset_type='stock',
        venue='EXCHANGE',
        account='cmb_securities',
        target_value=220_000,
        buys=(('2025-07-08', 0.55), ('2026-02-10', 0.45)),
        dividend=('2026-07-10', 8_600),
        # 2026-02 买入 → 2026-07 分红，持股不足一年，按 10% 补缴红利税
        dividend_tax=('2026-07-10', 860),
        notes='核心持仓，分批建仓 + 年度股息',
    ),
    Instrument(
        symbol='SH600519',
        asset_type='stock',
        venue='EXCHANGE',
        account='cmb_securities',
        # 1502 元/股 × 100 股一手 ⇒ 180,000 只能买 100 股（150,200），
        # 目标压到 151,000 仍是一手，多出的 29,000 挪给 601012（10.82 元/股，精度高得多）
        target_value=151_000,
        buys=(('2026-01-14', 1.0),),
        notes='一次性建仓（整手约束，实际持 1 手）',
    ),
    Instrument(
        symbol='SH601012',
        asset_type='stock',
        venue='EXCHANGE',
        account='cmb_securities',
        target_value=99_000,
        buys=(('2025-11-05', 0.5), ('2026-04-08', 0.5)),
        notes='左侧分批，演示浮亏场景',
    ),
    # 场内：ETF
    Instrument(
        symbol='SH513130',
        asset_type='etf',
        venue='EXCHANGE',
        account='cmb_securities',
        target_value=100_000,
        buys=(('2025-09-03', 0.6), ('2026-03-11', 0.4)),
        sell=('2026-08-12', 0.4),
        notes='部分卖出，演示已实现盈亏与费率拆分',
    ),
    Instrument(
        symbol='SH512400',
        asset_type='etf',
        venue='EXCHANGE',
        account='cmb_securities',
        target_value=80_000,
        buys=(('2026-05-13', 1.0),),
    ),
    Instrument(
        symbol='SH515120',
        asset_type='etf',
        venue='EXCHANGE',
        account='cmb_securities',
        target_value=50_000,
        buys=(('2025-12-03', 0.5), ('2026-06-03', 0.5)),
    ),
    # 场内：可转债
    Instrument(
        symbol='SH113048',
        asset_type='bond',
        venue='EXCHANGE',
        account='cmb_securities',
        target_value=50_000,
        buys=(('2026-07-15', 1.0),),
        notes='可转债，演示「债性 + 转股」品类归属',
    ),
    # 场外：主动权益
    Instrument(
        symbol='090013',
        asset_type='fund',
        venue='OTC',
        account='ttjj',
        target_value=180_000,
        buys=(('2025-06-05', 0.4), ('2025-12-04', 0.3), ('2026-06-04', 0.3)),
        sell=('2026-09-09', 0.2),
        reinvest=('2026-06-18', 2_400),
        notes='定投 + 部分赎回 + 红利再投',
    ),
    Instrument(
        symbol='377240',
        asset_type='fund',
        venue='OTC',
        account='ttjj',
        target_value=120_000,
        buys=(('2025-06-05', 0.5), ('2026-01-07', 0.5)),
    ),
    Instrument(
        symbol='000960',
        asset_type='fund',
        venue='OTC',
        account='ttjj',
        target_value=90_000,
        buys=(('2025-08-06', 0.4), ('2026-02-11', 0.3), ('2026-07-08', 0.3)),
        notes='行业主题基金，波动大',
    ),
    # 场外：债基（分红）
    Instrument(
        symbol='161115',
        asset_type='fund',
        venue='OTC',
        account='ttjj',
        target_value=200_000,
        buys=(('2025-10-15', 0.6), ('2026-04-15', 0.4)),
        dividend=('2026-09-16', 3_200),
        notes='债基分红（免税），演示现金分红链路',
    ),
    # 场外：指数 + 转换
    Instrument(
        symbol='161725',
        asset_type='fund',
        venue='OTC',
        account='ttjj',
        target_value=45_000,
        buys=(('2025-07-02', 0.5), ('2026-01-08', 0.5)),
        conversion={
            'to_symbol': '160222',
            'to_account': 'ttjj',
            'date': '2026-05-13',
            # 转出一半份额；转入腿按当日净值折份额
            'out_fraction': 0.5,
        },
        notes='基金转换：转出一半到食品饮料指数',
    ),
    Instrument(
        symbol='160222',
        asset_type='fund',
        venue='OTC',
        account='ttjj',
        target_value=45_000,
        notes='由 161725 转换转入（无独立买入）',
    ),
    # 场外：QDII
    Instrument(
        symbol='118001',
        asset_type='fund',
        venue='OTC',
        account='alipay',
        target_value=100_000,
        buys=(('2025-12-10', 0.5), ('2026-06-10', 0.5)),
        notes='QDII，演示净值 T+2 确认',
    ),
    # 货币基金：价格恒 1.0，份额 = 金额
    Instrument(
        symbol='003003',
        asset_type='money_fund',
        venue='OTC',
        account='licaitong',
        target_value=150_000,
        buys=(('2025-06-10', 0.8), ('2026-03-20', 0.2)),
        sell=('2026-10-14', 0.15),
        notes='货基申赎，某笔演示「确认中」状态',
    ),
    # 银行理财：人工余额，有到期日
    Instrument(
        symbol='80000247',
        asset_type='bank_wealth',
        venue='',
        account='cmb_bank',
        target_value=120_000,
        mode='balance',
        buys=(('2026-03-24', 1.0),),
        maturity='2027-06-30',
        notes='净值型理财，按人工余额估值',
    ),
    Instrument(
        symbol='80000248',
        asset_type='bank_wealth',
        venue='',
        account='webank',
        target_value=80_000,
        mode='balance',
        buys=(('2025-11-18', 0.6), ('2026-05-20', 0.4)),
        maturity='2027-03-31',
    ),
    # 投顾组合：平台原生码，人工余额
    Instrument(
        symbol='ZH012926',
        asset_type='portfolio',
        venue='',
        account='qieman',
        target_value=50_000,
        mode='balance',
        buys=(('2025-09-10', 0.6), ('2026-04-09', 0.4)),
        notes='投顾组合「远足」，演示组合归因',
    ),
    Instrument(
        symbol='XCOVSEX',
        asset_type='portfolio',
        venue='',
        account='qieman',
        target_value=30_000,
        mode='balance',
        buys=(('2026-02-25', 1.0),),
    ),
    # 银行存款（活期）：人工余额
    Instrument(
        symbol='活期',
        asset_type='bank',
        venue='',
        account='webank',
        target_value=40_000,
        mode='balance',
        buys=(('2025-06-09', 1.0),),
        notes='活期备用金，演示「非投资收益」品类',
    ),
)

# 定投计划（只写计划配置，不自动生成流水——真实产品也是「到点提醒/记一笔」）
RECURRING_PLANS = (
    {'account': 'ttjj', 'symbol': '090013', 'asset_type': 'fund', 'amount': 3_000, 'day': 5, 'start': '2025-06-05'},
    {'account': 'ttjj', 'symbol': '161725', 'asset_type': 'fund', 'amount': 2_000, 'day': 8, 'start': '2025-07-02'},
)

# 目标配比（百分点；不强制合计 100，这里给满 100 只为演示「偏离」计算）
TARGET_ALLOCATIONS = (
    ('090013', '18.00', '核心权益'),
    ('161115', '20.00', '压舱石'),
    ('SH600036', '11.00', '红利'),
    ('SH513130', '5.00', '港股科技'),
    ('003003', '8.00', '活钱'),
    ('80000247', '6.00', '稳健'),
    ('ZH012926', '2.50', '投顾'),
    ('SH113048', '2.50', '债性'),
)

# 自选：5 只，其中 2 只只观察不持有
WATCHLIST = (
    {'symbol': 'SH600519', 'asset_type': 'stock', 'venue': 'EXCHANGE', 'status': 'HOLDING', 'favorite': True},
    {'symbol': 'SH513130', 'asset_type': 'etf', 'venue': 'EXCHANGE', 'status': 'HOLDING'},
    {'symbol': '090013', 'asset_type': 'fund', 'venue': 'OTC', 'status': 'HOLDING'},
    {
        'symbol': 'SH512880',
        'asset_type': 'etf',
        'venue': 'EXCHANGE',
        'status': 'WATCHING',
        'reason': '券商行情还没起来，等突破',
    },
    {'symbol': '377240', 'asset_type': 'fund', 'venue': 'OTC', 'status': 'WATCHING', 'reason': '同门另一只，比较用'},
)

# 对账工作台样本：一条「买入流水尚未挂到任何持仓」的孤儿流水。
# 为什么不用卖出：对账的孤儿判据是「流水推演净额 > 0 且无持仓」，卖出净额为负会被直接跳过
# （run_reconciliation 里 `_find_holding` 早退），实测 pending 恒为 0——这条是踩出来的结论。
RECON_ORPHAN = {
    'account': 'cmb_securities',
    'symbol': 'SZ000002',
    'asset_type': 'stock',
    'quantity': 1_000,
    'price': 9.60,
    'date': '2026-05-10',
    'notes': '演示用：买入流水尚未挂到持仓，留作对账工作台的待处理差异',
}


def expected_total() -> int:
    return sum(item.target_value for item in INSTRUMENTS)
