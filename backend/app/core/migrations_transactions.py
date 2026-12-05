# -*- coding: utf-8 -*-
"""交易表 import_hash 幂等键唯一索引（存量库迁移 + 一次性清理共用）。

## 为什么单独成模块

``core/migrations.py`` 已 3000+ 行、被体量守卫冻结；``scripts/`` 下的独立脚本
（``migrate_txn_import_hash_nulls_distinct.py``）从未接进 ``init_db``，于是模型
``Index('uq_txn_import_hash', COALESCE(ledger_id,-1), import_hash)`` 只对**新库**
``create_all`` 生效——存量库（含本机真库）一直裸奔，重跑导入能写出重复流水。

## 冲突分类（缺一不可）

按 ``(COALESCE(ledger_id,-1), import_hash)`` 分组，``import_hash IS NOT NULL`` 且组内 >1 行：

- ``IDENTICAL``：所有业务字段逐字相等 ⇒ 同一笔被写两遍，**保留最小 id，删其余**；
- ``KIND_DIFF`` / ``AMOUNT_DIFF``：notes / 金额不同 ⇒ 不同业务被有缺陷的 hash 生成
  塞进同一个键（典型：``dividend_tax`` 的 hash 不含金额；``__CASH__`` 转账 hash
  不含 notes）。**一行都不删**，给 id 较大的行加 ``:dup<id>`` 后缀各自占一个键。

绝不按 symbol / 类型归一后合并——``transactions`` 同 symbol 多笔是正常业务。
改动只触及 ``import_hash`` 与重复行，金额/份额/持仓一律不碰。
"""

from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

INDEX_NAME = 'uq_txn_import_hash'
INDEX_SQL = f'CREATE UNIQUE INDEX {INDEX_NAME} ON transactions (COALESCE(ledger_id, -1), import_hash)'
DUP_SUFFIX = ':dup'

#: 判定「同一笔」的业务字段。刻意排除 created_at / updated_at / id / import_hash
#: 与 source（来源标记是幂等落库后补打的，同一批可能不一致）。
IDENTITY_FIELDS = (
    'ledger_id',
    'trade_date',
    'symbol',
    'type',
    'amount',
    'quantity',
    'price',
    'fee',
    'position_id',
    'notes',
    'family_id',
    'account_name',
    'status',
    'asset_type',
    'realized_pnl',
    'is_income',
    'extra',
)


def find_conflicts(conn: Any) -> list[dict]:
    """返回每组冲突的分类计划；只读。"""
    rows = (
        conn.execute(
            text(
                'SELECT * FROM transactions t WHERE t.import_hash IS NOT NULL '
                'AND EXISTS ('
                '  SELECT 1 FROM transactions d WHERE d.import_hash IS NOT NULL '
                '  AND COALESCE(d.ledger_id, -1) = COALESCE(t.ledger_id, -1) '
                '  AND d.import_hash = t.import_hash '
                '  GROUP BY COALESCE(d.ledger_id, -1), d.import_hash HAVING COUNT(*) > 1'
                ') ORDER BY t.id'
            )
        )
        .mappings()
        .all()
    )
    grouped: dict[tuple[int, str], list[dict]] = {}
    for row in rows:
        key = (row['ledger_id'] if row['ledger_id'] is not None else -1, row['import_hash'])
        grouped.setdefault(key, []).append(dict(row))

    plans = []
    for (ledger_key, import_hash), group in sorted(grouped.items()):
        signatures: dict[tuple, list[int]] = {}
        for row in group:
            sig = tuple(row.get(field) for field in IDENTITY_FIELDS)
            signatures.setdefault(sig, []).append(row['id'])
        all_ids = sorted(row['id'] for row in group)
        delete_ids: list[int] = []
        suffix_ids: list[int] = []
        if len(signatures) == 1:
            # 完全一致：同一笔被写两遍，保留最小 id，删其余
            delete_ids = all_ids[1:]
        else:
            # 不同业务共用 hash：一行不删，除首个外全部加确定性后缀，各自占一个键
            suffix_ids = all_ids[1:]
        plans.append(
            {
                'ledger_key': ledger_key,
                'import_hash': import_hash,
                'ids': [row['id'] for row in group],
                'signatures': len(signatures),
                'kind': 'IDENTICAL' if len(signatures) == 1 else 'DIFFERENT',
                'delete_ids': sorted(delete_ids),
                'suffix_ids': sorted(suffix_ids),
            }
        )
    return plans


def index_exists(conn: Any) -> bool:
    return (
        conn.execute(
            text("SELECT 1 FROM sqlite_master WHERE type='index' AND name=:n"),
            {'n': INDEX_NAME},
        ).first()
        is not None
        if _is_sqlite(conn)
        else bool(
            conn.execute(
                text('SELECT 1 FROM pg_indexes WHERE indexname=:n'),
                {'n': INDEX_NAME},
            ).first()
        )
    )


def _is_sqlite(conn: Any) -> bool:
    return conn.dialect.name == 'sqlite'


def ensure_index(engine: Engine) -> None:
    """启动时迁移：只补索引，**不在启动路径删任何流水**。

    为什么不放 ``cleanup_and_index``：init_db 每次启动都跑，把「删 13 行 / 改 21 行
    hash」这种破坏性动作挂在启动路径上，等于让任何一次部署 quietly 改账。有冲突时
    直接抛错（fail-closed）——宁可启动失败让运维跑一次性脚本，也不能让去重静默失效。
    库已清理干净时本函数就是一条幂等 DDL，新库由 create_all 建好同名索引后直接跳过。
    """
    with engine.begin() as conn:
        if index_exists(conn):
            return
        conflicts = find_conflicts(conn)
        if conflicts:
            raise RuntimeError(
                f'transactions 有 {len(conflicts)} 组 import_hash 冲突，无法建立 {INDEX_NAME}。'
                '请先备份并运行 scripts/fix_txn_import_hash_index.py --apply --confirm --backup 清理存量。'
            )
        conn.execute(text(INDEX_SQL))


def cleanup_and_index(engine: Engine) -> dict:
    """幂等：无冲突则只补索引；有冲突先消除再建索引。返回处置统计。"""
    result = {'deleted': 0, 'suffixed': 0, 'index_created': False}
    with engine.begin() as conn:
        if index_exists(conn):
            return result
        plans = find_conflicts(conn)
        for plan in plans:
            for txn_id in plan['delete_ids']:
                conn.execute(text('DELETE FROM transactions WHERE id=:i'), {'i': txn_id})
                result['deleted'] += 1
            for txn_id in plan['suffix_ids']:
                conn.execute(
                    text('UPDATE transactions SET import_hash = import_hash || :s WHERE id=:i'),
                    {'s': f'{DUP_SUFFIX}{txn_id}', 'i': txn_id},
                )
                result['suffixed'] += 1
        conn.execute(text(INDEX_SQL))
        result['index_created'] = True
        result['conflict_groups'] = len(plans)
    return result
