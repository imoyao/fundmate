# -*- coding: utf-8 -*-
"""流水同步的**共享管道**（2026-12-15，P3 解析契约统一第一步）。

## 为什么抽这一层

``mcp_flow``（同花顺 MCP）与 ``connector_flow``（天天基金连接器）在三个环节逐行
同构、各写一份：

1. **行原语**：``_fingerprint`` / ``_row`` / ``_bad_row`` / ``_counts`` /
   日期原语（``yyyy-MM-dd`` 校验）——两份实现完全一致，修一处漏一处的经典温床
   （同形折叠口径 2026-12-15 就只改了 ``mcp_flow``，连接器侧靠导入才跟上）；
2. **预览收尾**：``filter_rows_after_opening`` → ``assign_hashes`` →
   ``mark_duplicates`` → ``counts``，两入口顺序与口径必须一致，否则「预览说
   能导、提交说重复」的口径漂移无法排查；
3. **提交闸门**：账本归属（防越权写入任意家庭账本）、批内同指纹、期初建仓
   空账本硬闸、建仓日之前的历史流水拒绝、最后一道 ``mark_already_recorded``。

抽出去的只有**契约同构**的部分。两家的差异刻意留在各自文件（见
``connector_flow`` docstring）：指纹**内容**策略不同——MCP 上游没有流水号，
靠内容字段；连接器有交易号，靠 ``provider + tradeId + 腿标识``；映射层更是
两套上游字段形态。把差异也塞进来的「万能参数化」会造出新的上帝模块。
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from app.core.constants import PositionSource
from app.domains.ledgers.models import Ledger
from app.services.importer.flow_dedup import mark_already_recorded, mark_duplicates
from app.services.importer.flow_errors import FlowPreviewError
from app.services.importer.mcp_opening_guard import (
    MODE_HISTORY,
    MODE_OPENING,
    filter_rows_after_opening,
    guard_history_commit,
)
from app.services.importer.near_duplicate import mark_duplicates as mark_duplicates_near
from app.services.mcp.sync_flow import ledger_is_empty

__all__ = [
    'assign_hashes',
    'bad_flow_row',
    'counts',
    'fingerprint',
    'finalize_preview',
    'flow_row',
    'iso_date',
    'prepare_commit',
]


# ── 行原语 ────────────────────────────────────────────────────────────
def fingerprint(*parts: Any) -> str:
    """内容指纹（32 位 md5 前缀）。字段拼接顺序由调用方负责——它是指纹契约的一部分。"""
    joined = '|'.join(str(p) for p in parts)
    return hashlib.md5(joined.encode('utf-8')).hexdigest()[:32]


def iso_date(raw: Any) -> Optional[str]:
    """``yyyy-MM-dd``（或带时刻，取前 10 位）→ ``yyyy-MM-dd``；非法返回 None 不猜。"""
    text = str(raw or '').strip()[:10]
    try:
        return datetime.strptime(text, '%Y-%m-%d').date().isoformat()
    except ValueError:
        return None


def flow_row(
    *,
    source: str,
    trade_date: Optional[str],
    asset_type: str,
    symbol: str,
    name: str,
    op_type: str,
    quantity: Decimal,
    price: Decimal,
    amount: Decimal,
    fee: Decimal,
    account_name: str,
    ledger_id: int,
    import_hash: str,
    confirm_date: Optional[str] = None,
    flow_mode: str = MODE_HISTORY,
    error: Optional[str] = None,
    raw: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """预览行（字段与 ``domains/importers`` 的预览行同构，可直接回传给 confirm）。

    ``source`` 由调用方声明（MCP ``ths_stock`` / 连接器 ``tiantian_fund``）：
    来源标记是「这条流水从哪来」的契约字段，不在共享层替调用方编造。
    """
    row = {
        'trade_date': trade_date or '',
        'confirm_date': confirm_date or '',
        'flow_mode': flow_mode,
        'type': asset_type,
        'symbol': symbol,
        'name': name,
        'op_type': op_type,
        'quantity': float(quantity),
        'price': float(price),
        'amount': float(amount),
        'fee': float(fee),
        'account_name': account_name,
        'ledger_id': ledger_id,
        'import_hash': import_hash,
        'source': source,
        'is_duplicate': False,
        'error': error,
    }
    # 错误行带出上游原始字段：既让用户看清「这条是什么数据」，也便于判断
    # 该手工补录还是本来就该忽略（正常行不带，避免预览载荷膨胀）。
    if raw:
        row['raw'] = raw
    return row


def bad_flow_row(
    *,
    source: str,
    symbol: str,
    name: str,
    trade_date: Optional[str],
    message: str,
    ledger_id: int,
    account_name: str,
    raw: Dict[str, Any],
) -> Dict[str, Any]:
    """无法映射的行也要出现在预览里：**数量**能对账，「这一行被吞了」对不了账。

    上游字段的提取（entryDate vs tradeTime 等）留在调用方——那是两家上游契约差异；
    这里只保证错误行的形态一致（零数量、空指纹、带 raw）。
    """
    return flow_row(
        source=source,
        trade_date=trade_date,
        asset_type='fund',
        symbol=symbol,
        name=name,
        op_type='',
        quantity=Decimal('0'),
        price=Decimal('0'),
        amount=Decimal('0'),
        fee=Decimal('0'),
        account_name=account_name,
        ledger_id=ledger_id,
        import_hash='',
        error=message,
        raw=raw,
    )


def counts(rows: List[Dict[str, Any]]) -> Dict[str, int]:
    """预览计数：错误 / 重复单列，其余算新增——前端卡片数字的唯一真相。"""
    errors = sum(1 for r in rows if r.get('error'))
    duplicates = sum(1 for r in rows if r.get('is_duplicate') and not r.get('error'))
    return {
        'total': len(rows),
        'new': len(rows) - errors - duplicates,
        'duplicate': duplicates,
        'error': errors,
    }


# ── 指纹折叠（同形行的标注语义，#3448 定调） ─────────────────────────
def assign_hashes(rows: List[Dict[str, Any]]) -> None:
    """同指纹行**标注折叠**（就地标记 ``is_duplicate``），默认不落库但预览可见。

    旧两版：先给同指纹第 2/3 条加 ``#2`` 后缀当分笔成交放行（2026-11-30 在账本 12
    验出 ``fp`` + ``fp#2`` 成对落库，5014/5015 等——指纹里没有字段能区分两行）；后改
    为静默删除只留日志——「这一行被吞了」对不了账，且与 #3448 定调（判据分不清
    真两笔 ⇒ 只标注不拦，用户可勾选保留）冲突。现在的口径：保留在预览里标注
    ``duplicate_reason``，默认不写库；用户确认是两笔可勾选保留，落库时 hash 加
    ``:keep`` 后缀绕开唯一索引（``_commit_one_record`` 对 ``:keep`` 再撞还幂等拦第三份）。
    """
    seen: set[str] = set()
    for row in rows:
        fp = row.get('import_hash') or ''
        if not fp or row.get('error'):
            continue
        if fp in seen:
            row['is_duplicate'] = True
            row['duplicate_reason'] = (
                '上游返回完全同形的流水（指纹相同，无法区分两笔），默认不导入；确认是两笔可勾选保留'
            )
            continue
        seen.add(fp)


# ── 预览收尾（两入口必须同序同口径） ─────────────────────────────────
def finalize_preview(
    rows: List[Dict[str, Any]],
    *,
    ledger_id: int,
    opening_date: Optional[str],
    family_id: Optional[int] = None,
) -> tuple[List[Dict[str, Any]], Dict[str, int]]:
    """建仓日过滤 → 指纹折叠 → 本地判重 → 计数；返回 ``(过滤后的行, counts)``。

    ## 两套判据取并集（2026-12-16「预览说新增、导入被拦」）

    预览此前只跑 :mod:`flow_dedup`（按 ``trade_date`` 精确同日），而提交阶段
    ``drop_confirmed_duplicates`` 用 :mod:`near_duplicate`（``confirm_date`` ±1 天、
    跨精度容差）。基金流水的申请日 T 与确认日 T+1 常年差 1~5 天，于是同一笔在预览
    被判「新增」、默认勾选，点导入却被提交闸拦掉——用户看到「导入 0 笔」。

    这里追加跑一次 :func:`near_duplicate.mark_duplicates`，与提交闸**同判据**，两套
    标记取并集（near 段跳过已标行、hash 段 ``setdefault``，不会冲掉旧标记）。
    ``family_id`` 缺省时（老调用方）退化为仅旧判据，保持向后兼容。
    """
    from app.core.database import user_session  # noqa: PLC0415

    rows = filter_rows_after_opening(rows, opening_date)
    assign_hashes(rows)
    with user_session() as db:
        mark_duplicates(db, ledger_id, rows)
        if family_id is not None:
            mark_duplicates_near(db, family_id, rows)
    return rows, counts(rows)


# ── 提交闸门（预览行是客户端回传的，全部要复核） ─────────────────────
def prepare_commit(
    rows: List[Dict[str, Any]],
    family_id: int,
    *,
    allow_opening: bool,
    force_source: Optional[str] = None,
) -> set:
    """共享提交闸门；返回目标账本集合，``rows`` 就地补齐 ``source``。

    - 账本归属按 ``family_id`` 复核：预览行可被客户端改，不校验等于「谁都能往
      任意家庭的账本里塞流水」——这是权限边界，不是数据校验；
    - 批内同指纹只统计**会以原始指纹写入**的行：重复行默认不落库（编排层
      skip），勾选保留的行走 ``:keep`` 后缀（``_commit_one_record``），都不构成
      同指纹双写；
    - ``allow_opening=False``（连接器一期）直接拒绝期初建仓行；``True``（MCP）
      按空账本硬闸拦截（``opening`` 行在非空账本上是 deposit，份额成本翻倍）；
    - ``force_source`` 就地覆盖行来源（连接器不信任客户端回传的 source）。
    """
    from app.core.database import user_session  # noqa: PLC0415

    targets = {int(row.get('ledger_id') or 0) for row in rows}
    if 0 in targets:
        raise FlowPreviewError('有流水行缺少目标账本（ledger_id）')
    if not allow_opening and any(row.get('flow_mode') == MODE_OPENING for row in rows):
        raise FlowPreviewError('该连接器仅支持历史流水，不接受期初建仓行')
    keys = [
        (int(row['ledger_id']), str(row['import_hash']))
        for row in rows
        if row.get('import_hash') and not row.get('is_duplicate')
    ]
    if len(keys) != len(set(keys)):
        raise FlowPreviewError('提交中出现重复指纹的流水，已拒绝写入（防止同一笔记两遍）')
    with user_session() as db:
        owned = {
            ledger_id
            for (ledger_id,) in db.query(Ledger.id).filter(Ledger.id.in_(targets), Ledger.family_id == family_id)
        }
    if targets - owned:
        raise FlowPreviewError('目标账本不属于当前账户，已拒绝写入')
    if allow_opening:
        _ensure_opening_targets_empty(rows)
    # 期初建仓账本不能再回放建仓日及以前的历史流水（同样会把份额/成本叠一倍）
    guard_history_commit(rows, targets)
    # 最后一道闸：库里已有的同一笔（含历史导入的无日期行）直接标重复，不再写第二遍
    mark_already_recorded(targets, rows)
    if force_source:
        for row in rows:
            row['source'] = force_source
    return targets


def _ensure_opening_targets_empty(rows: List[Dict[str, Any]]) -> None:
    """期初建仓只允许写进**空账本**（硬闸，从 ``mcp_flow`` 下沉）。

    非空账本上 ``opening`` 行是 ``deposit``，会叠加到现有持仓（份额/成本再记一遍）；
    且不能只靠前端隐藏入口——客户端可回传旧预览行，所以服务端按 ``ledger_is_empty``
    （既无持仓行也无流水行）拦。
    """
    opening_targets = {int(row['ledger_id']) for row in rows if row.get('flow_mode') == MODE_OPENING}
    if any(not ledger_is_empty(ledger_id) for ledger_id in opening_targets):
        raise FlowPreviewError('目标账本已有流水或持仓，不能按期初建仓写入；请改用历史流水，或换一个空账本')


def connector_source_default() -> str:
    """连接器行的默认来源（``PositionSource.BROKER_TIANTIAN``），避免调用方散写字符串。"""
    return PositionSource.BROKER_TIANTIAN.value
