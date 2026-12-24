# -*- coding: utf-8 -*-
"""portfolios 表结构迁移（组合风险偏好，#1943 穿透股债暴露目标区间）.

为什么单独成模块：``core/migrations.py`` 已冻结在基线行数上，新增迁移函数会顶破
``scripts/guard_service_size.py`` 的闸门；本文件只服务 ``portfolios`` 一张表的一列。

为什么加列**不带 DEFAULT + 不回填**：风险偏好是**用户自述**的配置项，库里只能由人
在表单里选（保守 / 平衡 / 进取），系统没有可推断的依据。存量行留 NULL ⇒ 闸门判
「数据不足」（而不是偷偷给所有人一个「平衡」当默认）。

加列一律走 ``migrations._add_columns_if_missing``（PG 用 ``ADD COLUMN IF NOT EXISTS``），
不重写方言分支——本仓没有 Alembic、``create_all()`` 又不给存量表加列。
"""

from loguru import logger

from app.core.migrations import _add_columns_if_missing, _table_exists

#: 列宽与 app/domains/portfolios/models.py 的 String(16) 对齐
RISK_PROFILE_DDL = 'VARCHAR(16)'
_COLUMNS = [('risk_profile', RISK_PROFILE_DDL)]


def migrate_portfolio_risk_profile(engine) -> str:
    """``portfolios`` 补 ``risk_profile`` 列（#1943 穿透股债暴露目标区间）."""
    if not _table_exists(engine, 'portfolios'):
        return '[SKIP] portfolios 表不存在（空库，init_db 将按新模型建表）'

    added = _add_columns_if_missing(engine, 'portfolios', _COLUMNS)
    if added:
        logger.info(f'[OK] portfolios 增加列 {added}（存量行留 NULL，由用户在表单里选）')
        return f'[OK] portfolios 增加列 {added}'
    return '[SKIP] portfolios.risk_profile 列已存在'
