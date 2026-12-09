# -*- coding: utf-8 -*-
"""`positions.symbol_norm` 回填前的**期望身份**重复预检（#1662 后续 / #3506）。

## 为什么需要单独一层

身份判据会随口径演进而变（2026-12-08 起「带前缀 + ETF/LOF 段」自证场内）。判据一变，
某两行就可能**折叠到同一身份**——旧口径下 `SZ159915`+`fund` 记 `OTC:159915`，与
`159915`+`stock` 的 `EXCHANGE:SZ159915` 互不冲突、能共存；新口径下前者自证场内，两者折叠。

库若已带 `uq_positions_ledger_symbol_norm`（上一次启动就建好了），此时**直接 UPDATE 会撞索引**，
用户看到的是一条裸 `IntegrityError`：既没有修复命令，而且同一事务里已有行被改写、成为半成品。
故预检必须用**期望值**、且在 UPDATE 之前做。

`symbol_identity` 是 Python 函数，SQL 侧算不出期望值，这个预检只能在 Python 里做；
而 `migrations.py` 是冻结体量文件（`scripts/guard_service_size.py` 只减不增），实现放这里。

## 两份检测共用同一份措辞

UPDATE **之后**还有一条 SQL 聚合检测（覆盖首次迁移无索引、以及 SQLite/PG 的方言差异）。
两处的报错文案必须一致——同一类数据缺陷给出两条不同的修复指引，运维只会照其中一条做。
"""

from typing import Any, Iterable, List, Sequence, Tuple

from app.core.symbol_utils import symbol_identity

#: 折叠分组：`((ledger_id, 期望身份), [symbol, ...])`
FoldedGroup = Tuple[Tuple[int, str], List[str]]


def identity_duplicate_error(groups: Sequence[FoldedGroup], *, phase: str) -> RuntimeError:
    """统一的「同账户同归一身份」报错（含修复命令），两份检测共用。"""
    detail = '\n'.join(
        f'  - ledger_id={k[0]} symbol_norm={k[1]!r} 共 {len(v)} 行（symbol: {",".join(v)}）' for k, v in groups
    )
    return RuntimeError(
        f'positions 存在 {len(groups)} 组「同账户同归一身份」的重复行，{phase}：\n{detail}\n'
        '修复路径（会先自动备份）：\n'
        '  python scripts/audit_symbol_venue_conformance.py --apply --merge\n'
        '合并口径：份额相加、成交均价按份额加权重算，跨账户同码**不合并**（那是正常业务）。'
    )


def planned_identity_updates(rows: Iterable[Any]) -> List[Tuple[int, str, str]]:
    """回填计划：返回需要按**期望身份**改写的 `(id, symbol, asset_type)`。

    兼做折叠预检——**必撞唯一索引时直接抛**，而不是把 UPDATE 留给调用方去撞。两者共用
    同一份期望值不是巧合：「要改哪些行」和「改完会不会折叠」必须是同一个判据算出来的，
    拆成两次遍历就会各自演化（这正是本模块要收的那类缺陷）。

    `rows` 是迁移 SQL 的原始形态 `(id, symbol, asset_type, symbol_norm, ledger_id)`；
    `symbol_norm`（当前库内值）只用来判「要不要改写」，**不参与分组**——要判的正是
    「回填之后会不会撞」，拿旧值分组永远看不出折叠。

    `ledger_id IS NULL` 的行不参与折叠判定：与唯一索引同语义（SQLite / PG 都视 NULL 互不相等）。
    """
    expected = {r[0]: symbol_identity(r[1], r[2]) for r in rows}
    groups: dict[tuple, list[str]] = {}
    for rid, symbol, _asset_type, _norm, ledger_id in rows:
        if ledger_id is not None:
            groups.setdefault((ledger_id, expected[rid]), []).append(symbol)
    folded = [(k, v) for k, v in groups.items() if len(v) > 1]
    if folded:
        raise identity_duplicate_error(folded, phase='按当前判据回填后会撞唯一索引')
    return [(r[0], r[1], r[2]) for r in rows if (r[3] or '') != expected[r[0]]]
