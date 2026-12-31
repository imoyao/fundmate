# -*- coding: utf-8 -*-
"""summary 读模型 / 聚合：orphan（从 summary_service 拆出，M28 步骤3）。"""

# 本文件是「存量服务」，**只减不增**。新增的大函数（如桑基图 get_sankey_data 一族，
# 原 220+ 行 / 圈复杂度 53）必须下沉到子模块（如 sankey_service.py），否则会触发 CI 的回归拦截。
# 后端守卫单测 test_baseline_matches_current_metrics 强制要求基线 == 实测，改动后须同步回写。

from typing import Any

from app.core.constants import (
    TYPE_LABELS,
)
from app.core.database import Session
from app.core.money import Money
from app.core.txn_identity import transaction_identity
from app.domains.ledgers.models import Ledger
from app.domains.transactions.models import Transaction
from app.services.cash.cash_like_lots import build_lots, lots_payload

# 成员切片的账户集合唯一出口（#1173）
# #863 口径 A：现金等价物（货基/逆回购）持仓聚合分类单点工具
# 🔄 市值口径收口（#1174）：仪表盘市值统一委托唯一口径，override / balance / nav 一并覆盖
from .constants import _UNKNOWN_TYPE

# ---------------------------------------------------------------------------
_REVERSE_REPO_ASSET_TYPE = 'reverse_repo'
_ORPHAN_FLOW_ASSET_TYPES = ('money_fund', _REVERSE_REPO_ASSET_TYPE)
#: 对外只读别名：归置/对账等读侧复用同一份判据，禁止另抄一份资产类型清单。
ORPHAN_FLOW_ASSET_TYPES = _ORPHAN_FLOW_ASSET_TYPES
_ORPHAN_FLOW_POSITIVE_TYPES = ('buy', 'deposit')
_ORPHAN_FLOW_NEGATIVE_TYPES = ('sell', 'withdraw')
#: 收益发放 / 代扣税：进「收益桶」，**绝不进本金桶**（#2844）
_ORPHAN_FLOW_INCOME_TYPES = ('dividend', 'dividend_cash')
_ORPHAN_FLOW_TAX_TYPES = ('dividend_tax',)

ORPHAN_BUCKET_NET = 'net'
ORPHAN_BUCKET_INCOME = 'income'


def orphan_flow_delta(txn_type: str | None, amount: int | None, is_income: bool | None) -> tuple[str, int] | None:
    """单笔孤儿现金等价物流水 → ``(桶, 增量分)``；``None`` = 不进任何桶。

    这是「哪些流水算本金、哪些算收益」的**唯一判据**。三处消费方
    （`orphan_money_fund_totals_by_ledger` / `orphan_cash_like_breakdown` /
    `orphan_cash_like_breakdown_all`）都调它，别再各写一遍 elif 链——
    原先三份逐字复制，改一处必漏两处（同 #2839 的教训）。

    分桶口径：
    - buy / deposit / sell / withdraw → 本金桶（`is_income=True` 的进收益桶，
      #863 D1：渠道发放的收益不是本金，不能拿它再滚收益）；
    - **dividend / dividend_cash → 收益桶（正）**：这是「钱到账」，不是本金变动；
    - dividend_tax → 收益桶（负）：代扣税是收益的减项，让它从总资产里扣掉；
    - 其余（split / unknown）→ 不进桶。

    ⚠️ 分红进收益桶这条是 #2844 补的。此前它落在 `continue` 里被直接丢弃，
    而本金桶**照收**买入金额 ⇒ 单边排除：买入让总资产增加、收益却凭空消失，
    「累计收益 = 期末资产 − 净投入」被系统性压低（真库实证：12 笔货基分红 81.74 元
    一分钱没进过任何桶）。排除类现金可以，两边都排；只排收益一边是错账。
    """
    amount = amount or 0
    if txn_type in _ORPHAN_FLOW_INCOME_TYPES:
        return ORPHAN_BUCKET_INCOME, amount
    if txn_type in _ORPHAN_FLOW_TAX_TYPES:
        return ORPHAN_BUCKET_INCOME, -amount
    if txn_type in _ORPHAN_FLOW_POSITIVE_TYPES:
        delta = amount
    elif txn_type in _ORPHAN_FLOW_NEGATIVE_TYPES:
        delta = -amount
    else:
        return None
    return (ORPHAN_BUCKET_INCOME if is_income else ORPHAN_BUCKET_NET), delta


def _flow_date(trade_date, confirm_date) -> str | None:
    """单笔孤儿流水的「回购日期」：交易日优先、确认日兜底。

    交易导入普遍只填确认日（真库 `trade_date` 大面积为空），把它当日期展示
    比不展示强；两者都缺失时返回 None，由前端显式标「日期缺失」，不猜。
    """
    moment = trade_date or confirm_date
    return moment.strftime('%Y-%m-%d') if moment else None


def _append_flow(bucket: dict, txn_id: int, delta: int, trade_date, confirm_date, link_group_id: str | None) -> None:
    """把一笔本金流水挂到逆回购分组上，供「按笔」拆分与回款点名（见 `cash_like_lots`）。"""
    bucket.setdefault('flows', []).append(
        {
            'id': txn_id,
            'date': _flow_date(trade_date, confirm_date),
            'amount_cents': delta,
            # 回款行自带 `reverse_repo_lot:<买入 id>`：多笔结清时才能精确扣减目标 lot
            'link_group_id': link_group_id,
        }
    )


def orphan_money_fund_totals_by_ledger(db: Session, family_id: int) -> tuple[dict[int, int], dict[int, int]]:
    """一次查询同时产出「本金净额」与「渠道收益」两张表（分），按 ledger_id 归组。

    返回 `(net_map, income_map)`，两者**互补**，合起来正好是全部孤儿现金等价物流水：
    - `net_map`    本金净额：非收益行（is_income 为 NULL / False，见 #863 D1）
    - `income_map` 收益桶：`is_income=True` 的收益发放流水，**加上**孤儿货基的
      现金分红（dividend / dividend_cash）与其代扣税（dividend_tax，记负）。
      只并入总资产；**禁止**进入本金/孤儿净额口径（#2844：分红原先被 continue
      丢掉，而买入照进本金，等于单边排除，累计收益被系统性压低）

    WHY 合并（#1305 #16 / #18）：原来这两个是两个函数，而它们**只有 is_income 一处
    过滤不同**，却要打**两条 SQL**；调用方几乎总是成对取用（summary 里 5 处、
    ledger_service 1 处），等于每次汇总都付两倍查询。`is_income` 是三态
    （NULL / False / True），`bool(is_income)` 恰好把它切成「非收益 / 收益」两组，
    与原两条 SQL **完全等价** —— 这是能合并成一个查询、又不用在 SQL 里做条件聚合的关键。

    共同口径：asset_type IN ('money_fund','reverse_repo')、position_id IS NULL 且未被归置；
    逐笔分桶判据见 `orphan_flow_delta`（本金 / 收益 / 不进桶）。金额为分、全程整数运算，
    禁止裸 float 乘除。为 0 的组直接丢弃，避免产生空分组。
    两张表都把悬空 ledger（None/已删）归 0 键，由各调用方按「游离」处理。
    """
    rows = (
        db.query(
            Transaction.ledger_id,
            Transaction.txn_type,
            Transaction.amount,
            Transaction.is_income,
        )
        .filter(
            Transaction.family_id == family_id,
            Transaction.asset_type.in_(_ORPHAN_FLOW_ASSET_TYPES),
            Transaction.position_id.is_(None),
            Transaction.covered_position_id.is_(None),
        )
        .all()
    )
    net_map: dict[int, int] = {}
    income_map: dict[int, int] = {}
    for lid, txn_type, amount, is_income in rows:
        moved = orphan_flow_delta(txn_type, amount, is_income)
        if moved is None:
            continue  # split / unknown：不动钱
        bucket, delta = moved
        target = income_map if bucket == ORPHAN_BUCKET_INCOME else net_map
        key = lid or 0
        target[key] = target.get(key, 0) + delta
    return (
        {k: v for k, v in net_map.items() if v != 0},
        {k: v for k, v in income_map.items() if v != 0},
    )


def orphan_cash_like_breakdown(db: Session, family_id: int, ledger_id: int) -> tuple[list[dict], int, int]:
    """账外类现金的**逐产品**明细（#2155）：孤儿货基/逆回购流水按产品归组。

    返回 `(items, net_cents, income_cents)`：

    - `items` 逐产品明细，按合计绝对值降序；每项
      `{name, symbol, asset_type, asset_type_label, net_amount, income_amount,
      total_amount, txn_count}`（金额均元、已 round(2)）。
      逆回购项另带 `lots`：按买入流水拆出的逐笔合约 `{id, date, amount,
      outstanding_amount}`（元）。**同标的多笔买入不再并成一行**——逆回购逐合约
      到期，回款必须点名单笔（`services/cash/cash_like_lots.py`）。
    - `net_cents` / `income_cents` 该账户的**合计**（分），与
      `orphan_money_fund_totals_by_ledger` 的本金桶 / 收益桶**同源同值**。

    WHY 需要它（#2155 验收第 2 条）：账户详情页此前只能给出一个
    `cash_like_amount` 汇总数，用户问「这笔钱是什么、为什么不在持仓里」时
    没有任何可读的构成。只补一个汇总出口等于没答这个问题。

    ⚠️ 口径必须与本模块 `orphan_money_fund_totals_by_ledger` 完全一致
    （资产类型、`position_id IS NULL`、未被归置、buy/deposit 正 / sell/withdraw 负、
    dividend 记收益桶正 / dividend_tax 记收益桶负、`is_income` 三态切分），
    否则汇总与明细会对不上——
    所以本函数**刻意**不复用另一条 SQL 的聚合结果去反推明细，而是同处定义。
    """
    rows = (
        db.query(Transaction)
        .filter(
            Transaction.family_id == family_id,
            Transaction.ledger_id == ledger_id,
            Transaction.asset_type.in_(_ORPHAN_FLOW_ASSET_TYPES),
            Transaction.position_id.is_(None),
            Transaction.covered_position_id.is_(None),
        )
        .all()
    )

    grouped: dict[tuple, dict] = {}
    net_cents = 0
    income_cents = 0
    for txn in rows:
        moved = orphan_flow_delta(txn.txn_type, txn.amount, txn.is_income)
        if moved is None:
            continue
        bucket_name, delta = moved
        if bucket_name == ORPHAN_BUCKET_INCOME:
            income_cents += delta
        else:
            net_cents += delta

        key = (transaction_identity(txn), txn.position_name or '', txn.asset_type or '')
        bucket = grouped.setdefault(
            key,
            {
                'name': txn.position_name or '未命名',
                'symbol': txn.symbol,
                'asset_type': txn.asset_type,
                'asset_type_label': TYPE_LABELS.get(txn.asset_type, txn.asset_type or _UNKNOWN_TYPE),
                'net_amount_cents': 0,
                'income_amount_cents': 0,
                'txn_count': 0,
            },
        )
        if bucket_name == ORPHAN_BUCKET_INCOME:
            bucket['income_amount_cents'] += delta
        else:
            bucket['net_amount_cents'] += delta
            if txn.asset_type == _REVERSE_REPO_ASSET_TYPE:
                _append_flow(bucket, txn.id, delta, txn.trade_date, txn.confirm_date, txn.link_group_id)
        bucket['txn_count'] += 1

    items = []
    for bucket in grouped.values():
        if 'flows' in bucket:
            bucket['lots'] = lots_payload(build_lots(bucket.pop('flows')))
        net_yuan = Money.cents_to_yuan(bucket.pop('net_amount_cents'))
        income_yuan = Money.cents_to_yuan(bucket.pop('income_amount_cents'))
        bucket['net_amount'] = round(net_yuan, 2)
        bucket['income_amount'] = round(income_yuan, 2)
        # 「合计」是用户真正关心的那个数，且必须等于本金桶 + 收益桶在该产品上的和
        bucket['total_amount'] = round(net_yuan + income_yuan, 2)
        items.append(bucket)
    # 金额绝对值降序：用户第一眼要看到的是「大头是哪几个产品」
    items.sort(key=lambda x: abs(x['total_amount']), reverse=True)
    return items, net_cents, income_cents


def orphan_cash_like_breakdown_all(db: Session, family_id: int) -> tuple[list[dict], int, int]:
    """**家庭级**账外类现金逐产品明细（持仓页「类现金」分组用）。

    与 :func:`orphan_cash_like_breakdown` 同口径、同过滤条件，唯一区别是**不按
    ledger_id 收窄**，而是把 (账户, 产品) 作为归组键——持仓页是跨账户视图，
    用户要看到「这些不在持仓里的钱分别躺在哪个账户的哪个产品上」。

    返回 `(items, net_cents, income_cents)`；`items` 每项：
    `{ledger_id, ledger_name, name, symbol, asset_type, asset_type_label,
      net_amount, income_amount, total_amount, txn_count}`（金额为元、已 round(2)）。
    逆回购项另带 `lots`（逐笔买入合约，字段同 `orphan_cash_like_breakdown`）：
    回款要按**单笔**结清，而汇总行只有一个净额，看不出这笔钱是哪天借出去、还差多少。

    ⚠️ 口径红线（与 `orphan_money_fund_totals_by_ledger` 完全一致，改一处必改另一处）：
    `asset_type IN ('money_fund','reverse_repo')`、`position_id IS NULL`、未被归置、
    buy/deposit 记正 / sell/withdraw 记负、dividend 记收益桶正 / dividend_tax 记负、
    `is_income` 三态切分——判据本体在 `orphan_flow_delta`，此处不再重复。

    ⚠️ 调用方只做展示，**禁止**把这里的金额再加进总资产：孤儿货基净额已经由
    `orphan_money_fund_totals_by_ledger` 并入 `total_assets`（重复加 = 双计）。
    """
    rows = (
        db.query(Transaction)
        .filter(
            Transaction.family_id == family_id,
            Transaction.asset_type.in_(_ORPHAN_FLOW_ASSET_TYPES),
            Transaction.position_id.is_(None),
            Transaction.covered_position_id.is_(None),
        )
        .all()
    )

    # 账户名一次查完：持仓页要把「哪个账户」显示出来，逐行反查会变成 N+1
    ledger_names = dict(db.query(Ledger.id, Ledger.name).filter(Ledger.family_id == family_id).all())

    grouped: dict[tuple, dict] = {}
    net_cents = 0
    income_cents = 0
    for txn in rows:
        moved = orphan_flow_delta(txn.txn_type, txn.amount, txn.is_income)
        if moved is None:
            continue
        bucket_name, delta = moved

        if bucket_name == ORPHAN_BUCKET_INCOME:
            income_cents += delta
        else:
            net_cents += delta

        key = (txn.ledger_id or 0, transaction_identity(txn), txn.position_name or '', txn.asset_type or '')
        bucket = grouped.setdefault(
            key,
            {
                'ledger_id': txn.ledger_id,
                'ledger_name': ledger_names.get(txn.ledger_id) or '未归属账户',
                'name': txn.position_name or '未命名',
                'symbol': txn.symbol,
                'asset_type': txn.asset_type,
                'asset_type_label': TYPE_LABELS.get(txn.asset_type, txn.asset_type or _UNKNOWN_TYPE),
                'net_amount_cents': 0,
                'income_amount_cents': 0,
                'txn_count': 0,
            },
        )
        if bucket_name == ORPHAN_BUCKET_INCOME:
            bucket['income_amount_cents'] += delta
        else:
            bucket['net_amount_cents'] += delta
            if txn.asset_type == _REVERSE_REPO_ASSET_TYPE:
                _append_flow(bucket, txn.id, delta, txn.trade_date, txn.confirm_date, txn.link_group_id)
        bucket['txn_count'] += 1

    items = []
    for bucket in grouped.values():
        if 'flows' in bucket:
            bucket['lots'] = lots_payload(build_lots(bucket.pop('flows')))
        net_yuan = Money.cents_to_yuan(bucket.pop('net_amount_cents'))
        income_yuan = Money.cents_to_yuan(bucket.pop('income_amount_cents'))
        bucket['net_amount'] = round(net_yuan, 2)
        bucket['income_amount'] = round(income_yuan, 2)
        bucket['total_amount'] = round(net_yuan + income_yuan, 2)
        items.append(bucket)

    # 金额绝对值降序：先看大头；为 0 的组直接丢弃（已清仓的产品不该占一行）
    items = [it for it in items if it['total_amount'] != 0]
    items.sort(key=lambda x: abs(x['total_amount']), reverse=True)
    return items, net_cents, income_cents


def orphan_cash_like_payload(db: Session, family_id: int) -> dict[str, Any]:
    """持仓页「类现金」分组的响应体（金额元、已 round(2)）。

    视图只做「调服务 + 组信封」，换算与合计留在这里（#1606 视图层职责边界）。
    """
    items, net_cents, income_cents = orphan_cash_like_breakdown_all(db, family_id)
    return {
        'items': items,
        'total_net_amount': round(net_cents / 100, 2),
        'total_income_amount': round(income_cents / 100, 2),
        'total_amount': round((net_cents + income_cents) / 100, 2),
    }
