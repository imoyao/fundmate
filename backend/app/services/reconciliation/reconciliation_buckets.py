# -*- coding: utf-8 -*-
"""对账检测分桶：流水按**归一身份键**折进「同一只标的」（2026-12-02，源 020106 实踩）。

## 为什么不能按字面量 `(ledger_id, symbol)` 分桶

域 B/C 的检测单位过去是流水 `symbol` 的**字面量**。同一只标的可能以两种写法并存
（场外基金 `020106` 与 `OTC:020106`、历史误加前缀的 `SZ004369` 与 `004369`，#1662 /
#2782），字面量分桶把同一标的的买入与卖出拆进两个桶——每个桶的理论份额都只算到
半批流水，于是持仓桶恒报「数量差异」，且每录一笔新流水两桶差额各自跳动：
「每次新录入流水，对账总是不准」。#2782 给 `transactions` 补了 `symbol_norm`
（身份键，落库前自动填充），但只改了 11 处读侧，对账没接入；本模块把归一身份接进
对账分桶，身份计算与写入层同源（`core/symbol_utils.symbol_identity`）。

## 分桶规则（优先级从高到低）

1. `position_id` 命中持仓（**含已清仓行**）→ 挂该持仓的**字面量** `(ledger_id, symbol)`。
   `symbol` 为空但挂回了持仓的流水（写入侧漏带）旧口径整桶丢弃，这里按归属收进来。
   含清仓行是刻意的：流水外键指向谁都由它自己负责（挂错的由 `dangling_ref_mislink`
   修），若只看 active，已清仓持仓的搬回流水会退到候选匹配、再并进另一场所的 active 持仓
   （163208 的场内卖单正是这样被并进场外买入桶的）；
2. `symbol_norm` / 身份变体命中持仓身份 → 同上，卡片 symbol 落持仓字面量——
   下游（展示 / 裁决 / 补录）继续拿到用户认识的代码，**零改动**。
   **变体兜底只在同一场所内**（2026-12-31，163208 实踩）：LOF 同一代码的场外
   `OTC:163208` 与场内 `EXCHANGE:SZ163208` 是两行独立持仓（D152 / D165），
   `symbol_identity_candidates` 却同时枚举两个场所；拿跨场所候选兜底会让场内卖单
   命中另一场所的 active 持仓，一买一卖被轧成 0，报出「券商流水应剩 0 / 账本现记 871」
   的假差异（每轮对账复现，用户无从处置）。首选形态 venue 明确（OTC / EXCHANGE）时
   只保留同场所候选；首选是 `NO_VENUE:`（asset_type 缺失的存量降级行）时保留全部变体
   —— 那是 #1662 的兜底路径；
3. 都没命中 → 身份键剥前缀后的**原始字面量**自成桶（`OTC:004369` → `004369`、
   `EXCHANGE:SZ159915` → `SZ159915`、`NO_VENUE:SZ127033` → `SZ127033`），仍由
   `_find_existing_position` 兜底找持仓（含清仓行），找不到才报孤儿。刻意**不做**
   裸码归一：`SZ127033` 的无主流水保持 `SZ127033`——导入期域 C 孤儿卡与历史域 B 卡
   都按这个字面量建卡，反推成裸码会让刷新对不上卡，整批「清旧卡建新卡」抖动。
4. `ledger_id` 为空仍跳过（None 键会把不同账本的无关流水并成一个桶，旧口径一致）；
   无 symbol 且挂不回持仓的流水仍跳过（无法归属）。

## 为什么身份变体只作最后一步

asset_type 缺失的存量行经 `symbol_identity` 只能降级成 `NO_VENUE:`（#1662 不猜
venue 的底线），与持仓的 `OTC:` / `EXCHANGE:` 身份不等——不救它们，#1662 的
「同一标的两种写法」在存量数据上依旧分裂。故候选序列为
`symbol_norm → default 身份 → EXCHANGE 变体 → OTC 变体`：精确身份永远优先，
变体只救降级行。场内外同码（venues docstring：111 条重码）下变体有过并错标的的
理论风险，被「先精确后变体」的顺序压到只剩资产类型缺失这一种存量形态。
"""

from sqlalchemy.orm import Session

from app.core.symbol_candidates import symbol_identity_candidates
from app.core.venues import EXCHANGE, OTC
from app.domains.positions.identity import position_identity
from app.domains.positions.models import Position
from app.domains.transactions.models import Transaction

_IDENTITY_PREFIXES = ('OTC:', 'EXCHANGE:', 'NO_VENUE:')


def _plain_symbol(symbol: str) -> str:
    """剥掉误写进字面量的身份键前缀（`OTC:020106` → `020106`），供身份计算。"""
    for prefix in _IDENTITY_PREFIXES:
        if symbol.startswith(prefix):
            return symbol[len(prefix) :]
    return symbol


def _identity_venue(ident: str) -> str:
    """身份键的 venue 前缀（`OTC:` / `EXCHANGE:` / `NO_VENUE:`）；没有冒号返回空串。"""
    return ident.split(':', 1)[0] if ':' in ident else ''


def _same_venue_only(candidates: list[str]) -> list[str]:
    """候选身份只保留**同 venue** 形态；判不出场所（NO_VENUE）的降级行保留全部变体。

    见模块 docstring 规则 2：跨场所候选兜底会让 LOF 场内外两行持仓被并成一桶。
    """
    if not candidates:
        return candidates
    primary_venue = _identity_venue(candidates[0])
    if primary_venue not in (EXCHANGE, OTC):
        return candidates
    return [ident for ident in candidates if _identity_venue(ident) == primary_venue]


def _row_identities(symbol: str, symbol_norm: str, asset_type: str | None) -> list[str]:
    """流水行的候选身份，**精确在前、变体兜底**（与 `symbol_identity_candidates` 同源，顺序另有讲究，见模块 docstring）。"""
    symbol = _plain_symbol(symbol)
    candidates: list[str] = []
    if symbol_norm:
        candidates.append(symbol_norm)
    try:
        for ident in symbol_identity_candidates(symbol, asset_type):
            if ident and ident not in candidates:
                candidates.append(ident)
    except Exception:  # noqa: BLE001 — 同上：归一失败不拦对账
        pass
    return _same_venue_only(candidates)


def _key_symbol(identity: str) -> str:
    """身份键 → 卡片/兜底可直接用的字面量：剥掉身份前缀即返回，**不做**裸码归一（见模块 docstring 规则 3）。"""
    tail = identity.split(':', 1)[1] if ':' in identity else identity
    for _ in range(2):  # 身份键可能嵌套（`NO_VENUE:OTC:020106` 是误写 `OTC:020106` 的降级形态）
        if tail.startswith('OTC:'):
            tail = tail[len('OTC:') :]
        else:
            break
    return tail


def build_detection_buckets(db: Session, family_id: int) -> tuple[dict[tuple, list[dict]], dict[tuple, Position]]:
    """域 B/C 的检测分桶（`run_reconciliation` 原第 1/2 步，2026-12-02 下沉到此）。

    返回 `(txn_by_key, pos_by_key)`：

    - `txn_by_key`：`{(ledger_id, symbol): [{'txn_type','quantity','confirm_date','trade_date'}, ...]}`，
      形状与 `reconciliation_theory.group_by_business_key` 相同——理论口径
      （`theoretical_qty`）与其消费方不感知分桶方式的变化；
    - `pos_by_key`：**active** 持仓的字面量 map（与旧口径一致；清仓行继续由
      服务层循环里的 `_find_existing_position` 兜底接住，见 `position_write_support`）。
    """
    positions = (
        db.query(Position)
        .filter(Position.family_id == family_id, Position.ownership_status == 'active')
        .yield_per(1000)
        .all()
    )  # 分批拉取，缓解内存压力（同 run_reconciliation 原注释）
    pos_by_key: dict[tuple, Position] = {(p.ledger_id, p.symbol): p for p in positions}
    # 归属 map 含**已清仓行**（见模块 docstring 规则 1）：流水 `position_id` 指向谁就归谁，
    # 已清仓持仓的流水不得退到候选匹配、被并进另一场所的 active 持仓。
    owner_rows = (
        db.query(Position.id, Position.ledger_id, Position.symbol)
        .filter(Position.family_id == family_id)
        .yield_per(1000)
        .all()
    )
    pos_owner_by_id: dict[int, tuple] = {pid: (ledger_id, symbol) for pid, ledger_id, symbol in owner_rows if symbol}
    pos_by_identity: dict[tuple, Position] = {}
    for p in positions:
        ident = position_identity(p)
        if ident and (p.ledger_id, ident) not in pos_by_identity:
            pos_by_identity[(p.ledger_id, ident)] = p

    rows = (
        db.query(
            Transaction.ledger_id,
            Transaction.symbol,
            Transaction.symbol_norm,
            Transaction.asset_type,
            Transaction.position_id,
            Transaction.txn_type,
            Transaction.quantity,
            Transaction.confirm_date,
            Transaction.trade_date,
        )
        .filter(Transaction.family_id == family_id)
        .yield_per(1000)
        .all()
    )  # yield_per 分批拉取，避免家庭流水量大时一次性 .all() 撑爆内存（AI review #5 同款）

    grouped: dict[tuple, list[dict]] = {}
    for ledger_id, symbol, symbol_norm, asset_type, position_id, txn_type, quantity, confirm_date, trade_date in rows:
        # trade_date 一起带出来：锚点口径的日期归位（theoretical_qty.txn_date）要
        # confirm_date 缺失回退 trade_date（002340 清仓卖出只有 trade_date，#3451 同族）
        entry = {
            'txn_type': txn_type,
            'quantity': quantity or 0,
            'confirm_date': confirm_date,
            'trade_date': trade_date,
        }
        key = _resolve_row_bucket(
            (ledger_id, symbol or '', symbol_norm or '', asset_type, position_id),
            entry,
            pos_owner_by_id,
            pos_by_identity,
        )
        if key is not None:
            grouped.setdefault(key, []).append(entry)
    return grouped, pos_by_key


def _resolve_row_bucket(
    row: tuple, entry: dict, pos_owner_by_id: dict[int, tuple], pos_by_identity: dict[tuple, Position]
) -> tuple | None:
    """单行流水 → 桶键 `(ledger_id, symbol)`；无法归属返回 None（跳过，不进任何桶）。

    优先级见模块 docstring 规则 1-3：position_id 挂回（含已清仓行）> 同场所身份键命中持仓 > 无主自成桶。
    """
    ledger_id, symbol, symbol_norm, asset_type, position_id = row
    if ledger_id is None:
        # None 键会把不同账本的无关流水并成一个桶（旧口径一致，跳过）
        return None
    candidates = _row_identities(symbol, symbol_norm, asset_type)
    # 1) position_id 精确挂回：覆盖「symbol 漏带 / 写错但归属正确」的流水
    owner = pos_owner_by_id.get(position_id) if position_id is not None else None
    if owner is not None and owner[1]:
        return (owner[0], owner[1])
    # 2) 身份键命中 active 持仓 → 挂持仓字面量（卡片 symbol 保持用户认识的代码）
    for ident in candidates:
        hit = pos_by_identity.get((ledger_id, ident))
        if hit is not None and hit.symbol:
            return (hit.ledger_id, hit.symbol)
    # 3) 无主流水：身份键剥前缀自成桶；symbol 与 norm 全空则无法归属，跳过
    if not (symbol or symbol_norm):
        return None
    key_symbol = _key_symbol(candidates[0]) if candidates else _plain_symbol(symbol)
    return (ledger_id, key_symbol) if key_symbol else None
