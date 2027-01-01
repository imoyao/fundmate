# -*- coding: utf-8 -*-
"""资产操作类型注册表（M29 / P1）。

单一真相源：按资产类别声明「支持哪些操作、怎么推导、产出什么流水、识别判据是什么」。
导入别名、手动记账入口、自动识别与前端下发都消费本模块，禁止再维护并列的操作数组
（设计见 docs/working-notes/asset-operation-taxonomy-2026-12-31.md）。

本模块是纯声明 + 纯函数：不碰 DB、不依赖 ORM，便于被 core / services / domains 任意引用。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional, Tuple

#: 操作来源。导入/手动/自动识别三选一；NULL = 存量未标注。
ORIGINS: Tuple[str, ...] = ('manual', 'import', 'auto_detect')

#: 操作状态流：
#: 自动高置信入账 / 人工确认 / 待核对（未入账） / 判不是 / 已撤销。
STATUSES: Tuple[str, ...] = ('auto_applied', 'confirmed', 'pending_review', 'rejected', 'reversed')

#: 资产类别（与前端品类/持仓 type 对齐，后续可扩）。
ASSET_CLASSES: Tuple[str, ...] = (
    'bond',
    'stock',
    'fund',
    'money_fund',
    'reverse_repo',
    'portfolio',
    'bank_wealth',
    'cash',
)


@dataclass(frozen=True)
class OperationSpec:
    """一个 canonical 操作声明。"""

    code: str
    label: str
    asset_classes: Tuple[str, ...]
    group: str = 'primary'  # primary / secondary / event
    manual: bool = True
    inputs: Tuple[str, ...] = ()
    derives: Tuple[str, ...] = ()
    emits: Tuple[str, ...] = ()
    effects: str = ''
    aliases: Tuple[str, ...] = ()
    detect: Tuple[str, ...] = ()
    invariants: Tuple[str, ...] = ()


def _op(
    code: str,
    label: str,
    asset_classes: Tuple[str, ...],
    *,
    group: str = 'primary',
    manual: bool = True,
    inputs: Tuple[str, ...] = (),
    derives: Tuple[str, ...] = (),
    emits: Tuple[str, ...] = (),
    effects: str = '',
    aliases: Tuple[str, ...] = (),
    detect: Tuple[str, ...] = (),
    invariants: Tuple[str, ...] = (),
) -> OperationSpec:
    return OperationSpec(
        code=code,
        label=label,
        asset_classes=asset_classes,
        group=group,
        manual=manual,
        inputs=inputs,
        derives=derives,
        emits=emits,
        effects=effects,
        aliases=aliases,
        detect=detect,
        invariants=invariants,
    )


_SPECS: Tuple[OperationSpec, ...] = (
    # ── 通用 / 交易 ──
    _op(
        'buy',
        '买入',
        ('stock', 'bond', 'fund'),
        inputs=('symbol', 'quantity', 'price', 'fee'),
        emits=('buy',),
        aliases=('证券买入', '买入'),
        invariants=('数量 > 0；买入按手数规则校验',),
    ),
    _op(
        'sell',
        '卖出',
        ('stock', 'bond', 'fund'),
        inputs=('symbol', 'quantity', 'price', 'fee'),
        emits=('sell',),
        aliases=('证券卖出', '卖出'),
        invariants=('数量 > 0 且不超过持仓',),
    ),
    _op(
        'deposit',
        '存入 / 转入',
        ('stock', 'bond', 'fund', 'cash'),
        group='secondary',
        manual=False,
        inputs=('symbol', 'quantity', 'price'),
        emits=('deposit',),
        aliases=('转入',),
    ),
    _op(
        'withdraw',
        '取出 / 转出',
        ('stock', 'bond', 'fund', 'cash'),
        group='secondary',
        manual=False,
        inputs=('symbol', 'quantity', 'price'),
        emits=('withdraw',),
        aliases=('转出',),
    ),
    _op(
        'dividend',
        '分红（旧口径）',
        ('stock', 'bond', 'fund'),
        manual=False,
        inputs=('symbol', 'amount'),
        emits=('dividend',),
    ),
    _op(
        'dividend_cash',
        '现金分红',
        ('stock', 'bond', 'fund'),
        inputs=('symbol', 'amount'),
        emits=('dividend_cash',),
        aliases=('现金分红', '红利入账', '派息', '基金红利拨入'),
    ),
    _op(
        'dividend_reinvest',
        '红利再投资',
        ('fund',),
        inputs=('symbol', 'amount', 'confirm_date'),
        emits=('dividend_reinvest',),
        aliases=('红利再投资', '分红再投'),
        effects='份额增加、无现金流出',
    ),
    _op(
        'dividend_tax',
        '红利税补扣',
        ('stock',),
        group='secondary',
        inputs=('symbol', 'amount'),
        emits=('dividend_tax',),
        aliases=('股息红利差异', '股息红利差异扣税'),
    ),
    _op(
        'tax',
        '扣税（旧口径）',
        ('stock', 'bond', 'fund'),
        group='secondary',
        manual=False,
        inputs=('symbol', 'amount'),
        emits=('tax',),
        aliases=('扣税',),
    ),
    _op(
        'split',
        '送股 / 拆分 / 份额折算',
        ('stock', 'fund'),
        group='secondary',
        inputs=('symbol', 'quantity'),
        emits=('split',),
        aliases=('送股', '拆分'),
    ),
    _op(
        'other',
        '其他',
        ASSET_CLASSES,
        group='event',
        manual=False,
        aliases=('证券蓝补',),
    ),
    # ── 可转债 ──
    _op(
        'bond_ipo_apply',
        '新债申购',
        ('bond',),
        group='event',
        manual=False,
        emits=(),
        detect=('bond_ipo_apply.opname_v1',),
    ),
    _op(
        'bond_allot',
        '中签入账 / 配售缴款',
        ('bond',),
        group='secondary',
        inputs=('symbol', 'quantity'),
        derives=('amount = quantity * 100（面值）',),
        emits=('buy',),
        aliases=('入账', '新股入账', '配售缴款'),
        detect=('bond_allot.opname_v1',),
    ),
    _op(
        'bond_convert',
        '可转债转股',
        ('bond',),
        group='secondary',
        inputs=('bond_code', 'bond_quantity', 'stock_code', 'stock_quantity', 'convert_price'),
        derives=(
            'stock_quantity = floor(bond_quantity * 100 / convert_price)',
            'fractional_cash = 面值 - 股腿原金额',
        ),
        emits=('withdraw（债腿，extra.conversion.role=out）', 'deposit（股腿，extra.conversion.role=in）'),
        effects='book_value_carryover（转换日不确认损益）',
        aliases=('转股入账',),
        detect=(
            'bond_convert.pair_face_v1：同日同账本 withdraw/零价 sell + deposit',
            'bond_convert.pair_face_v1+shares_v1：stock_qty≈bond_qty×100/convert_price',
            'bond_convert.transfer_window_v1：日期落在转股期内（缺数据降级）',
        ),
        invariants=('面值守恒；两腿同组；高置信才自动入账，否则 pending_review',),
    ),
    _op(
        'bond_convert_fraction',
        '转股零款',
        ('bond',),
        group='secondary',
        manual=False,
        inputs=('symbol', 'amount'),
        emits=('dividend_cash',),
        aliases=('转股零款',),
    ),
    _op(
        'bond_redeem',
        '债券兑付（到期/强赎/回售）',
        ('bond',),
        group='secondary',
        inputs=('position_id', 'quantity', 'net_amount', 'redeem_kind'),
        derives=('price = net_amount / quantity（缺价时反算）',),
        emits=('bond_redeem（extra.redeem_kind ∈ maturity|force_redeem|put）',),
        effects='到账净额口径；份额注销，已实现按净额减成本',
        aliases=('债券兑付', '债券转股回售'),
        detect=(
            'bond_redeem.share_cash_pair_v1：零价份额腿 + 同日现金腿',
            'bond_redeem.kind_from_terms_v1：强赎公告/到期日/回售期（缺数据降级）',
        ),
        invariants=('兑付量不得超过持仓；kind 必填',),
    ),
    _op(
        'bond_interest',
        '债券兑息',
        ('bond',),
        group='secondary',
        inputs=('symbol', 'amount'),
        emits=('dividend_cash',),
        aliases=('债券兑息',),
        detect=('bond_interest.opname_v1',),
    ),
    _op(
        'bond_interest_tax',
        '兑息扣税',
        ('bond',),
        group='secondary',
        manual=False,
        inputs=('symbol', 'amount'),
        emits=('tax',),
        aliases=('债券兑息兑付',),
    ),
    _op(
        'bond_adjust',
        '下修转股价',
        ('bond',),
        group='event',
        manual=False,
        emits=(),
        effects='更新 convertible_bond_terms + convertible_bond_adjust_logs',
        detect=('bond_adjust.adjust_log_v1',),
    ),
    _op(
        'bond_redeem_notice',
        '强赎公告 / 最后转股日',
        ('bond',),
        group='event',
        manual=False,
        emits=(),
        effects='更新条款/提示（不造流水）',
    ),
    _op(
        'bond_put_notice',
        '回售申报 / 公告',
        ('bond',),
        group='event',
        manual=False,
        emits=(),
        effects='只提示（不造流水）',
    ),
    # ── 股票 / 场内 ──
    _op(
        'stock_ipo_apply',
        '新股申购',
        ('stock',),
        group='event',
        manual=False,
        emits=(),
    ),
    _op(
        'stock_ipo_allot',
        '新股中签缴款 / 入账',
        ('stock',),
        group='secondary',
        inputs=('symbol', 'quantity', 'price'),
        emits=('buy',),
        aliases=('新股入账',),
        detect=('stock_allot.opname_v1',),
    ),
    _op(
        'stock_rights',
        '配股缴款',
        ('stock',),
        group='secondary',
        inputs=('symbol', 'quantity', 'price'),
        emits=('buy',),
        aliases=('配售缴款',),
    ),
    _op(
        'other_income',
        '其他收入（配股退款退息等）',
        ('stock', 'cash'),
        group='secondary',
        inputs=('symbol', 'amount'),
        emits=('dividend_cash', 'deposit'),
        aliases=('配股退款退息', '利息归本'),
    ),
    _op(
        'transfer_in',
        '股份转入',
        ('stock', 'fund'),
        group='secondary',
        manual=False,
        inputs=('symbol', 'quantity'),
        emits=('deposit',),
        aliases=('股份转入',),
    ),
    _op(
        'transfer_out',
        '股份转出',
        ('stock', 'fund'),
        group='secondary',
        manual=False,
        inputs=('symbol', 'quantity'),
        emits=('withdraw',),
        aliases=('股份转出',),
    ),
    _op(
        'transfer',
        '转托管',
        ('stock', 'fund'),
        group='secondary',
        inputs=('symbol', 'peer_symbol', 'quantity', 'trade_date'),
        emits=('sell + buy 两腿（extra.transfer）',),
        effects='成本平移、零现金流',
        aliases=('转托管',),
        invariants=('两腿同组、份额一致',),
    ),
    # ── 场外基金 ──
    _op(
        'fund_subscribe',
        '基金申购 / 认购',
        ('fund',),
        inputs=('symbol', 'amount', 'confirm_date', 'phase'),
        derives=('shares = amount / confirm_nav',),
        emits=('buy',),
        aliases=('申购', '开放基金申购', '上证LOF申购', '基金申购拨出'),
        detect=('fund_subscribe.opname_v1',),
    ),
    _op(
        'fund_redeem',
        '基金赎回',
        ('fund',),
        inputs=('symbol', 'quantity', 'confirm_date'),
        derives=('amount = quantity * confirm_nav - fee',),
        emits=('sell',),
        aliases=('赎回', '基金赎回拨入'),
    ),
    _op(
        'fund_drip',
        '定投申购',
        ('fund',),
        group='secondary',
        inputs=('symbol', 'amount', 'plan_id'),
        emits=('buy（plan_id 非空）',),
        aliases=('定投',),
    ),
    _op(
        'fund_convert',
        '基金转换',
        ('fund',),
        group='secondary',
        inputs=('from_symbol', 'to_symbol', 'quantity', 'amount'),
        emits=('sell（转换出）+ buy（转换入）两腿',),
        effects='两腿同组；费用各计',
        aliases=('基金转换出', '基金转换入', '超级转换'),
    ),
    _op(
        'fund_refund',
        '基金退款',
        ('fund',),
        group='secondary',
        manual=False,
        inputs=('symbol', 'amount'),
        emits=('deposit',),
    ),
)

#: code → OperationSpec
OPERATIONS: Dict[str, OperationSpec] = {spec.code: spec for spec in _SPECS}


def get_operation(code: Optional[str]) -> Optional[OperationSpec]:
    return OPERATIONS.get(str(code or ''))


def list_operations(*, asset_class: Optional[str] = None) -> Tuple[OperationSpec, ...]:
    """按资产类别过滤；未知 asset_class 返回空（调用方自行决定 400 / 空表）。"""
    if not asset_class:
        return _SPECS
    return tuple(spec for spec in _SPECS if asset_class in spec.asset_classes)


def validate_operation_fields(
    code: Optional[str] = None,
    origin: Optional[str] = None,
    status: Optional[str] = None,
) -> None:
    """写库前的统一值域校验；None 合法（存量未标注行）。"""
    if code is not None and code not in OPERATIONS:
        raise ValueError(f'未知 operation_code={code!r}；必须来自 asset_operations.OPERATIONS')
    if origin is not None and origin not in ORIGINS:
        raise ValueError(f'非法 operation_origin={origin!r}，必须是 {ORIGINS}')
    if status is not None and status not in STATUSES:
        raise ValueError(f'非法 operation_status={status!r}，必须是 {STATUSES}')


def stamp_operation_defaults(kwargs: Dict[str, Any]) -> Dict[str, Any]:
    """为新建流水补齐最小操作标注（就地修改并返回）。

    P1 只管「普通 buy/sell 等有最小标注」，不猜特殊业务识别：
    - `operation_code` 默认取 `txn_type`（必须在注册表内，否则留空不编造）；
    - `operation_origin` 默认：`source == 'manual'` 或空 → manual；其余来源视为 import；
      自动识别路径必须显式传 `auto_detect`（P2 起）。
    - `operation_status` 默认 `confirmed`（用户确认过的导入/手动），自动入账显式传
      `auto_applied`，待核对/拒绝/撤销由对应流程显式写。
    """
    if not kwargs.get('operation_code'):
        txn_type = kwargs.get('txn_type')
        kwargs['operation_code'] = txn_type if txn_type in OPERATIONS else None
    if not kwargs.get('operation_origin'):
        source = kwargs.get('source')
        if source not in (None, '', 'manual'):
            kwargs['operation_origin'] = 'import'
        elif kwargs.get('import_hash'):
            kwargs['operation_origin'] = 'import'
        else:
            kwargs['operation_origin'] = 'manual'
    if not kwargs.get('operation_status'):
        kwargs['operation_status'] = 'confirmed'
    validate_operation_fields(
        kwargs.get('operation_code'),
        kwargs.get('operation_origin'),
        kwargs.get('operation_status'),
    )
    return kwargs


def build_payload(*, asset_class: Optional[str] = None) -> Dict[str, Any]:
    """只读下发 / 调试用的注册表载荷（结构稳定、可 JSON 序列化）。"""
    return {
        'origins': list(ORIGINS),
        'statuses': list(STATUSES),
        'asset_classes': list(ASSET_CLASSES),
        'operations': [asdict(spec) for spec in list_operations(asset_class=asset_class)],
    }


__all__ = [
    'ASSET_CLASSES',
    'OPERATIONS',
    'ORIGINS',
    'STATUSES',
    'OperationSpec',
    'build_payload',
    'get_operation',
    'list_operations',
    'stamp_operation_defaults',
    'validate_operation_fields',
]
