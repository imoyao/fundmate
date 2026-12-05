# -*- coding: utf-8 -*-
"""策略域的下线清理（持仓标签表删除），与配比迁移合成一个域级入口。

为什么另开文件而不是塞进 ``migrations_strategy.py``
----------------------------------------------------
后者已被 ``scripts/guard_service_size.py`` 冻结在基线（161 行，**只减不增**，
且 ``test_baseline_matches_current_metrics`` 要求与实测逐项相等）。删表逻辑
（含判据留痕）40 余行塞进去必然顶破闸门，处置方式与 ``migrations_agent.py`` /
``migrations_ledgers.py`` / ``migrations_mcp_*.py`` 一致：新开模块。

为什么同时提供 ``migrate_strategy_domain_schema``
--------------------------------------------------
``core/database.py`` 也是冻结文件（961 行 / 最长函数 183 行）。若在单库与双库两个
分支各多一次调用 + 一行 import，它会净增 3 行、直接顶破基线。故把「策略域结构」
收成**一个入口**：内部先跑配比迁移、再删标签表，``database.py`` 只是把原来那一行
调用换个函数名，行数零变化。

顺序说明
--------
配比迁移在前、删表在后：两者无数据依赖，但配比迁移会在 ``target_allocations``
上建索引/改唯一键，先让它跑完再动别的表，日志顺序与 ``docs/spec/data-model.md``
记录的演进次序一致，排查时不会看串。
"""

from loguru import logger
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.core.migrations import _table_exists
from app.core.migrations_strategy import migrate_target_allocation_portfolio_scope

# ── 持仓标签表下线（2026-12-01）────────────────────────────────────────────────
#
# `/asset/tags`（持仓标签）整页下线，两张表一并删除。删它的依据不是「不好看」，
# 而是准入四问在真库上答不出前三问：
#   1. 谁在用——真库 8 条绑定里 7 条指向已删持仓（position_id 3~9），有效覆盖 1/258；
#   2. 什么场景——`PositionStrategyTag` 在后端只被 `build_strategy_overview` 读、
#      只被标签接口写，两者都只服务这一页；打标签的唯一入口也在这页 ⇒ 闭环孤岛；
#   3. 缺了会怎样——零影响（L1 持仓 / L2 收益都在别处，分组看持仓由组合详情承接）；
#   4. 成本——1506 行代码 + 2 张表 + 8 个接口换 1 条有效绑定。
#
# 先删子表再删父表：**PG 侧必须如此**——`position_strategy_tags` 的外键依赖
# `strategy_tags`，先删父表会 `cannot drop table ... because other objects depend on it`。
# SQLite 侧实测不校验（`foreign_keys=ON` 下 DROP 父表也不报错，只留下指向缺失表的
# FK 定义），所以顺序这条判据在 SQLite 上**测不出来**——由
# `tests/core/test_migrations_drop_strategy_tags.py::test_删除顺序_子表在前`
# 用记录 DDL 序列的方式钉住，不依赖任何引擎的报错行为。
#
# 幂等判据是表是否存在，不用「已删标记」：`DROP TABLE IF EXISTS` 本身幂等，
# 重跑得到 `[SKIP]`，空库（create_all 已按新模型建表）同样是 `[SKIP]`。
_DROPPED_TAG_TABLES = ('position_strategy_tags', 'strategy_tags')


def migrate_drop_strategy_tag_tables(engine: Engine) -> str:
    """删除持仓标签两张表（`/asset/tags` 下线，2026-12-01）。

    **不可逆**：表内数据随 DROP 一起消失。真实库执行前的备份口径见 PR 说明
    （`.backup-tags-offline-2026-12-01/invest.db`，含删表前 6 标签 / 8 绑定）。
    存量孤儿绑定（7 条）在删表前已单独清理，本迁移不再区分有效/孤儿行。
    """
    dropped = []
    for table in _DROPPED_TAG_TABLES:
        if not _table_exists(engine, table):
            continue
        with engine.begin() as conn:
            conn.execute(text(f'DROP TABLE IF EXISTS {table}'))
        dropped.append(table)
    if not dropped:
        return '[SKIP] 持仓标签表已不存在'
    logger.info(f'[OK] 持仓标签表已删除：{", ".join(dropped)}（/asset/tags 下线）')
    return f'[OK] 已删除 {", ".join(dropped)}'


def migrate_strategy_domain_schema(engine: Engine) -> str:
    """策略域结构迁移的**唯一入口**：配比组合作用域 + 标签表下线。

    `database.py` 两个分支（单库 / 双库）都只调它一行——那两个文件体量冻结，
    多一次调用就是净增行数。拆开看每一步的返回值仍可从日志逐条定位。
    """
    parts = [
        migrate_target_allocation_portfolio_scope(engine),
        migrate_drop_strategy_tag_tables(engine),
    ]
    return ' / '.join(parts)
