# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/5/31 23:30
# File : import_records.py（原 services/importer/records.py，2026-09-19 上提，#1607 批次 3）
# -*- coding: utf-8 -*-
"""
导入系统的标准化数据模型。

为什么在 services 顶层，而不是 `services/importer/`（#1607 批次 3）：
`StandardTransactionRecord` / `compute_position_hash` 被**导入家族之外**的模块共用
（`services/position/position_service`、`domains/ocr/views`、`services/sync/jobs/dividend_split_job`），
原先放在 importer 包内，等于让这些调用方"反向依赖导入家族"（包级双向依赖的成因之一）。
约定：**跨家族共享件放 `services/` 顶层，家族包内只留该家族独有实现**
（决策见 `docs/spec/decisions.md` 2026-09-19 D26、`architecture.md` §6）。

StandardTransactionRecord 是所有解析器的输出格式，
ImportError 是标准化错误记录。
"""

import hashlib
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional


def compute_record_hash(source: str, record: 'StandardTransactionRecord') -> str:
    """为单条交易记录生成去重哈希（平台无关，供所有导入/识别路径共用）。

    规则（与原 BaseImportParser.compute_import_hash 一致）：
        - 有平台交易流水号时：f"{source}|{transaction_id}"
        - 无流水号时：f"{source}|{confirm_date}|{symbol}|{business_type}|{shares}|{nav}"

    注意：不包含 amount，因为不同平台对金额的四舍五入处理不同。
    AI 识别导入（source='ai_txn'）同样复用本函数，保证去重口径统一。
    """
    if record.transaction_id:
        raw = f'{source}|{record.transaction_id}'
    else:
        shares_str = f'{float(record.shares):.4f}' if record.shares else '0'
        nav_str = f'{float(record.nav):.4f}' if record.nav else '0'
        raw = (
            f'{source}|{record.confirm_date.isoformat()}|{record.symbol}|{record.business_type}|{shares_str}|{nav_str}'
        )
    return hashlib.md5(raw.encode()).hexdigest()


def compute_position_hash(
    source: str,
    ledger_id: int,
    symbol: str,
    snapshot_date: Optional[date] = None,
    source_broker: Optional[str] = None,
) -> str:
    """为单条持仓记录生成去重哈希（issue #928，与交易去重口径对齐）。

    规则（规范 §3.3）：
        f"{source}|{ledger_id}|{symbol}|{snapshot_date}"
    当传入 source_broker（影子记录专用，§12.3）时，追加渠道维度：
        f"{source}|{ledger_id}|{source_broker}|{symbol}|{snapshot_date}"

    - snapshot_date 优先取持仓快照日（confirm_date）；缺失时由调用方降级为
      created_at 的日期部分（或落库当日），保证「同一天、同一产品、同一来源」
      的持仓不会重复，即便手动录入未提供 snapshot_date。
    - 不含 quantity / avg_price：持仓是汇总结果，同一天同一产品只保留一条汇总
      记录（撞 key 时由 service 层转 upsert 更新数量/成本，而非拒绝）。
    - source_broker 是 E账户影子记录专用维度：同一基金经不同销售机构（多渠道）
      各自成记录，哈希不含渠道维度会互相撞 key（§12.1 预存 bug）。其余调用方
      不传该参数，哈希格式与旧版完全一致（向后兼容）。

    与交易侧区别：交易依赖 transaction_id 区分真实多笔；持仓无流水号概念，
    故以 source|ledger|symbol|日期 作为内容指纹即可满足去重需求。
    """
    snap = snapshot_date.isoformat() if snapshot_date else 'unknown'
    broker_part = f'|{source_broker}' if source_broker else ''
    raw = f'{source}|{ledger_id}{broker_part}|{symbol}|{snap}'
    return hashlib.md5(raw.encode()).hexdigest()


@dataclass
class StandardTransactionRecord:
    """所有导入解析器的统一输出格式"""

    # ── 必填字段 ──
    confirm_date: date  # 确认日期
    asset_type: str  # 'stock' 或 'fund'
    symbol: str  # 标准化代码
    name: str  # 标的名称
    business_type: str  # 标准化交易类型枚举
    amount: Decimal  # 确认金额
    account_name: str  # 资金账户名称
    ledger_id: Optional[int] = None  # 资金账户名称

    # ── 可选字段 ──
    trade_date: Optional[date] = None  # 交易申请日期（下单日，用于持有天数计算）
    shares: Optional[Decimal] = None  # 确认份额
    nav: Optional[Decimal] = None  # 确认净值
    fee: Decimal = Decimal('0')  # 手续费（聚合总额，元）
    # ── #2137 费用拆分（元）──
    # 交割单（同花顺）/ 标准模板带明细列时逐类透传；四列全 None = 未拆分
    # （解析器没给明细、或来源只有聚合手续费），落库时四列留 NULL。
    # 与 fee 的关系：四列之和必须等于 fee（不变量在 Transaction 模型层兜底），
    # 缺的类别由解析方显式给 0，不在此处猜。
    fee_commission: Optional[Decimal] = None  # 佣金
    fee_stamp_duty: Optional[Decimal] = None  # 印花税
    fee_transfer_fee: Optional[Decimal] = None  # 过户费等税费
    fee_other: Optional[Decimal] = None  # 其他费用
    transaction_id: Optional[str] = None  # 平台交易流水号（去重核心）

    # ── 金融口径（#1375 阶段二）：金额字段一律 Decimal，禁止 float 域中转 ──
    trade_amount: Decimal = Decimal('0')  # 原始成交金额（同花顺专用）
    net_amount: Decimal = Decimal('0')  # 净发生金额绝对值（同花顺专用）

    # ── 系统字段 ──
    import_hash: Optional[str] = None  # 交易级哈希（用于去重和幂等性）
    batch_id: Optional[str] = None  # 导入批次ID
    raw_text: Optional[str] = None  # 原始行文本，便于问题追溯
    source: str = ''  # 数据来源标识
    link_group_id: Optional[str] = None  # 关联交易组ID（同一笔现金流的多个侧面）
    link_warning: str = ''  # 配对的交叉校验提示（如税率不符），不阻断导入
    # 被哪条配对规则消费（见 importer/linking.py 的 ``consume`` 动作）。
    # 非空 = 该行不入账：其效果已被组内的主记录覆盖（例：兑付已扣份额，
    # 券商的「股份转出」再扣一次就是双重清仓）。
    consumed_by: str = ''
    display_type: str = ''  # 产品细分类型，如“混合型”、“货币型”，前端展示用
    venue: str = ''  # 交易场所（EXCHANGE/OTC，见 core/venues；#1662）。空串=解析器未能判定
    error: str = ''  # 解析失败时存放错误信息
    raw_op_type: str = ''  # 新增：原始中文操作类型，用于关联交易配对
    # M29/P2：canonical 操作码（原始操作名 + 资产类型经 asset_operations.resolve 得出），
    # 落库后由 importer/operation_code_annotate 回写到 transactions.operation_code。
    operation_code: str = ''
    is_calculated: bool = False  # 份额和净值是否为系统自动推算
    # 净值是怎么来的（见 importer/value_consistency）：'' = 源列原值，
    # 'implied' = 由「金额 ÷ 份额」反推并覆盖（源列精度不足时提精度）。
    # 只作溯源与前端展示，不参与任何计算。
    nav_basis: str = ''
    # 被覆盖前的源列净值（#3565）：容差提精度分支改 nav 前记录原值，用于溯源
    # （「确认净值」列普遍只 2 位，落库的是反推修正值，用户核对时需要看到源值）。
    # None = 未被覆盖（源列原值直接落库，或 nav 原本缺失由反推补上）。
    nav_source: Optional[Decimal] = None
    # 三值真矛盾的提示（金额 / 份额 / 净值互相对不上，超出精度可解释的范围）。
    # 非空 = 该行**未**改动任何数字，等用户核对；与 link_warning 语义不同，勿混用。
    nav_warning: str = ''
    # #1882（决策 (a)）：「疑似重复·勾选保留」行——真插入语义，commit 内以 :keep
    # 后缀绕开 (ledger_id, import_hash) 唯一约束；仅 is_duplicate 行有意义
    keep_duplicate: bool = False
    # #3643 后续 记忆链①：本行代码由名称记忆自动补上（预览页标「自动匹配」+
    # 汇总条报数；只是来源标记，不影响任何金融计算）
    alias_matched: bool = False


@dataclass
class StandardHoldingRecord:
    """持仓快照的统一输出格式（#1012，与交易流水解耦）。

    与 StandardTransactionRecord 的本质区别（持仓 vs 交易流水）：
    - 无 trade_date / transaction_id / fee / business_type —— 快照是"某日点位"，
      没有这些交易概念，硬塞会污染交易语义；
    - 有 shares / market_value / snapshot_date —— 快照的核心字段；
    - avg_cost 为成本均价（元）：E账户样本无成本字段，由服务层降级为 nav 近似
      （用户已确认：用当前净值近似成本）。

    溯源字段（fund_manager / share_class / fund_account / trade_account /
    dividend_preference / source_broker）落库时写入 position_import_meta 表，
    与 positions 主表 1:1 关联，保证样本信息不丢失。
    """

    # ── 必填字段 ──
    symbol: str  # 标准化代码（基金 6 位数字）
    name: str  # 标的名称
    shares: Decimal  # 持有份额（份）
    snapshot_date: date  # 持仓快照日期（份额日期）
    ledger_id: Optional[int] = None  # 目标账户ID（聚合账户，enrich 阶段回填）

    # ── 可选字段 ──
    asset_type: str = 'fund'  # 资产类型（E账户仅覆盖公募基金）
    nav: Optional[Decimal] = None  # 基金净值（快照日）
    avg_cost: Optional[Decimal] = None  # 成本均价（元）；缺失时服务层降级为 nav 近似
    market_value: Optional[Decimal] = None  # 资产市值（元）
    currency: str = 'CNY'  # 结算币种
    account_name: str = ''  # 账户名称（冗余展示）
    venue: str = ''  # 交易场所（EXCHANGE/OTC；#1662）：基金E账户等渠道天然场外

    # ── 溯源字段（落 position_import_meta）──
    source: str = ''  # 数据来源标识（e_account_holding / ai_holding）
    source_broker: Optional[str] = None  # 销售机构
    fund_manager: Optional[str] = None  # 基金管理人
    share_class: Optional[str] = None  # 份额类别（前收费/后收费）
    fund_account: Optional[str] = None  # 基金账户（平台侧账号）
    trade_account: Optional[str] = None  # 交易账户（资金账号）
    dividend_preference: Optional[str] = None  # 分红方式（现金分红/红利转投）

    # ── 系统字段 ──
    import_hash: Optional[str] = None  # 持仓去重哈希（source|ledger|symbol|snapshot_date）
    batch_id: Optional[str] = None  # 导入批次ID
    error: str = ''  # 解析失败时存放错误信息


@dataclass
class SBImportError:
    """解析过程中的错误记录"""

    line_number: int
    field_name: Optional[str]
    message: str
    raw_value: Optional[str] = None
