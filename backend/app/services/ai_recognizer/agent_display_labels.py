# -*- coding: utf-8 -*-
"""Agent 表格/指标的**展示标签**单一真源（面向用户读得懂）。

为什么不散在各工具里
--------------------
工具出参是「给模型消费的口径数据」，字段名/枚举值保持机器契约（评估集
``tests/agent_eval/cases.yaml`` 用 ``items.*.pnl`` 等原始 key 断言，不能改名）。
但同一份数据被 ``narrative_blocks`` 渲染成表格、被前端渲染成指标 chips 时，
用户看到的是**英文 key 和英文枚举值**（asset_type=stock、status=HOLDING…），
读不懂。本模块把「机器字段 → 人话」的映射收口到一处：

- **列头**（``COLUMN_LABELS``）：表格表头中文，含契约外字段（asset_type /
  ledger_id / positions_count / contribution_pct …）。
- **枚举值**（``VALUE_LABELS``）：单元格里的英文枚举转中文，复用各域权威映射，
  不在此手抄第二份——``asset_type`` 走 ``core.asset_types``，``type``（交易）
  走 ``core.constants.OP_TYPE_LABEL``，``status``（自选）走本域权威集合。

单一真源纪律：新增/修改标签只改这里（或改它引用的权威来源），不要在
``narrative_blocks.py`` / 工具 / 前端各写一份。

只读、无副作用、不查库；未知 key/值原样返回（宁可显示英文原值，不臆造中文）。
"""

from __future__ import annotations

from app.core.asset_types import get_asset_type_label
from app.core.constants import OP_TYPE_LABEL

# 账户状态（自选/持仓域权威集在 domains/watchlist/views.py 与 models.py，
# 此处按其注释 {HOLDING: 持仓中, WATCHING: 观察中} 收敛；新增状态同步两处）。
# 同时覆盖交易流水 status（success/failed/pending）——与自选状态不冲突，合并一表。
_STATUS_LABELS: dict[str, str] = {
    'HOLDING': '持仓中',
    'WATCHING': '观察中',
    'success': '成功',
    'failed': '失败',
    'pending': '处理中',
}

# 收益归因维度（tools.py 的 dimension 枚举）。
_DIMENSION_LABELS: dict[str, str] = {
    'instrument': '按标的',
    'account': '按账户',
}

# 任期覆盖度（fund_tenure_returns.py 的 coverage 枚举）。
_COVERAGE_LABELS: dict[str, str] = {
    'full': '完整',
    'partial': '部分',
    'missing': '缺失',
}

# 持仓/重仓口径（季报前十大 vs 全量）。fund_holdings 已下发 basis_label，
# 此处给 narrative_blocks 单元格兜底（旧数据行可能只有 basis 原值）。
_BASIS_LABELS: dict[str, str] = {
    'full': '全量',
    'top10': '前十大',
}

# 列头：覆盖 COLUMN_CONTRACT 全部 key + 会进表格的契约外 key。
# 值即表头文案；未登记的 key 由 column_label() 原样返回（旧行为兜底）。
COLUMN_LABELS: dict[str, str] = {
    # 名称+代码合并后的单列（narrative_blocks 合成，避免两列占满屏宽）
    'asset': '标的',
    'symbol': '代码',
    'name': '名称',
    'quantity': '数量',
    'avg_price': '成本价',
    'current_price': '现价',
    'market_value': '市值',
    'pnl': '盈亏',
    'pnl_rate': '盈亏率(%)',
    'cost': '成本',
    'type': '类型',
    'account_name': '账户',
    # 契约外（此前裸奔英文表头）
    'asset_type': '资产类型',
    'ledger_id': '账户ID',
    'positions_count': '持仓数',
    'contribution_pct': '贡献占比(%)',
    'position_name': '名称',
    'trade_date': '交易日',
    'confirm_date': '确认日',
    'price': '成交价',
    'amount': '金额',
    'status': '状态',
    'display_name': '名称',
    'is_pinned': '置顶',
    'change_pct': '涨跌幅(%)',
    'price_as_of': '行情日期',
    'position_market_value': '持仓市值',
    'holding_quantity': '持有份额',
    'holding_cost_price': '持仓成本',
    'holding_pnl': '持仓盈亏',
    'holding_pnl_percent': '持仓盈亏率(%)',
    'venue': '场所',
    'dimension': '维度',
    'coverage': '数据覆盖',
    'basis': '口径',
}

# 按列 key 分派的枚举值映射。列 → {原值: 中文}；不复用的域映射在此显式登记。
_VALUE_LABELS_BY_COLUMN: dict[str, dict[str, str]] = {
    'asset_type': {},  # 走 get_asset_type_label（权威）
    'type': dict(OP_TYPE_LABEL),  # 交易类型 buy/sell/dividend…（权威）
    'status': dict(_STATUS_LABELS),
    'dimension': dict(_DIMENSION_LABELS),
    'coverage': dict(_COVERAGE_LABELS),
    'basis': dict(_BASIS_LABELS),
}


def column_label(key: str) -> str:
    """列 key → 中文表头；未登记原样返回。"""
    return COLUMN_LABELS.get(key, key)


def value_label(column: str, value):
    """单元格枚举值 → 中文；非映射列 / 未登记值原样返回（含数值）。

    资产类型列特殊：走 ``core.asset_types.get_asset_type_label``（覆盖全部合法
    枚举，避免在此抄一份）。其余列查 ``_VALUE_LABELS_BY_COLUMN``。
    """
    if not isinstance(value, str):
        return value
    if column == 'asset_type':
        return get_asset_type_label(value) or value
    mapping = _VALUE_LABELS_BY_COLUMN.get(column)
    return mapping.get(value, value) if mapping else value


# ── 表格行展示变换 ──────────────────────────────────────────────────────────
# 放在本模块（新文件无体量基线）而非 narrative_blocks.py（冻结基线、只减不增）：
# 解析器只负责「提取扁平行 + 调本函数」，展示逻辑全部下沉到这里。

# 行级列契约：key -> 语义 kind。顺序即优先级，超出列上限时从尾部丢弃。
# 标的 / 核心盈亏优先，补充信息靠后；ledger_id 排末尾且被账户名替换。
COLUMN_CONTRACT: tuple[tuple[str, str], ...] = (
    ('name', 'plain'),
    ('symbol', 'plain'),
    ('pnl', 'pnl'),
    ('pnl_rate', 'pnl'),
    ('contribution_pct', 'pnl'),
    ('market_value', 'plain'),
    ('quantity', 'plain'),
    ('avg_price', 'plain'),
    ('current_price', 'plain'),
    ('cost', 'plain'),
    ('account_name', 'plain'),
    ('asset_type', 'plain'),
    ('type', 'plain'),
    ('positions_count', 'plain'),
    ('trade_date', 'plain'),
    ('confirm_date', 'plain'),
    ('price', 'plain'),
    ('amount', 'plain'),
    ('status', 'plain'),
    ('display_name', 'plain'),
    ('position_name', 'plain'),
    ('change_pct', 'pnl'),
    ('price_as_of', 'plain'),
    ('position_market_value', 'plain'),
    ('holding_quantity', 'plain'),
    ('holding_cost_price', 'plain'),
    ('holding_pnl', 'pnl'),
    ('holding_pnl_percent', 'pnl'),
    ('venue', 'plain'),
    ('dimension', 'plain'),
    ('coverage', 'plain'),
    ('basis', 'plain'),
    ('ledger_id', 'plain'),
)
_CONTRACT_KEYS = {k for k, _ in COLUMN_CONTRACT}
_KIND_BY_KEY = dict(COLUMN_CONTRACT)
_ASSET_COL = 'asset'  # 名称+代码合成的单列


def _merge_display_columns(flat_rows: list[dict]) -> None:
    """就地做两条展示变换：名称+代码合成「标的」列；有账户名则隐藏账户 ID。"""
    for r in flat_rows:
        name, symbol = r.get('name'), r.get('symbol')
        if name and symbol:
            r[_ASSET_COL] = f'{name}（{symbol}）'
            r.pop('name', None)
            r.pop('symbol', None)
        if r.get('account_name') and 'ledger_id' in r:
            r.pop('ledger_id', None)


def _order_columns(flat_rows: list[dict], max_cols: int) -> list[str]:
    """列序：合成列置顶 → 契约优先 → 其余按首现顺序；硬上限截断。"""
    seen = dict.fromkeys(k for r in flat_rows for k in r)
    ordered = [k for k, _ in COLUMN_CONTRACT if k in seen]
    ordered += [k for k in seen if k not in _CONTRACT_KEYS]
    if _ASSET_COL in seen:
        ordered = [_ASSET_COL] + [k for k in ordered if k != _ASSET_COL]
    return ordered[:max_cols]


def build_table_columns_and_rows(flat_rows: list[dict], max_cols: int, strip_emoji) -> tuple[list[dict], list[dict]]:
    """把扁平标量行变成 {columns, rows}：展示变换 + 中文表头 + 枚举值翻译。

    ``strip_emoji`` 由调用方传入（解析器的正则，避免本模块重复定义 Emoji 区间）。
    """
    _merge_display_columns(flat_rows)
    cols = _order_columns(flat_rows, max_cols)
    columns = [{'key': k, 'label': column_label(k), 'kind': _KIND_BY_KEY.get(k, 'plain')} for k in cols]
    rows_out = []
    for r in flat_rows:
        row = {}
        for k in cols:
            v = value_label(k, r.get(k))
            row[k] = strip_emoji(v) if isinstance(v, str) else v
        rows_out.append(row)
    return columns, rows_out


__all__ = ['COLUMN_LABELS', 'build_table_columns_and_rows', 'column_label', 'value_label']
