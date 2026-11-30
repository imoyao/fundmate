# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/6/13 19:57
# File : models.py
# -*- coding: utf-8 -*-
"""
策略标签模型 — 用于持仓风格分析（不影响 XIRR 计算）
"""

from sqlalchemy import Column, ForeignKey, Integer, Numeric, String, UniqueConstraint

from app.core.database import Base, FamilyScopedMixin, PrimaryKeyMixin, TimestampMixin

#: 「家庭级默认目标」在 `target_allocations.portfolio_id` 上的取值。
#:
#: 为什么用 0 而不是 NULL（2026-11-30）：
#: 唯一键是 `(family_id, portfolio_id, symbol)`，而 SQLite 与 PG（15 之前）都把 NULL
#: 视为互不相等——`(1, NULL, '110011')` 可以插两行。家庭档一旦重复，整体覆盖式保存
#: 会留下幽灵行，偏离按 symbol 取到哪一行不确定。0 是普通整数，两个引擎的唯一性语义
#: 因此完全一致。
#:
#: 代价：0 不是 `portfolios` 表的行，故本列**不建外键**（建了就插不进去）。
#: 「组合是否存在」由服务层经 `filter_positions_by_scope` 校验，不靠库约束。
FAMILY_DEFAULT_PORTFOLIO_ID = 0


class StrategyTag(Base, PrimaryKeyMixin, TimestampMixin, FamilyScopedMixin):
    __tablename__ = 'strategy_tags'

    name = Column(String(50), nullable=False, unique=True, comment='标签名称（如"成长"）')


class PositionStrategyTag(Base, PrimaryKeyMixin, FamilyScopedMixin):
    __tablename__ = 'position_strategy_tags'
    __table_args__ = (UniqueConstraint('position_id', 'strategy_tag_id', name='uq_position_strategy_tag'),)

    position_id = Column(Integer, ForeignKey('positions.id', ondelete='CASCADE'), nullable=False, comment='持仓ID')
    strategy_tag_id = Column(
        Integer, ForeignKey('strategy_tags.id', ondelete='CASCADE'), nullable=False, comment='策略标签ID'
    )


class TargetAllocation(Base, PrimaryKeyMixin, TimestampMixin, FamilyScopedMixin):
    """目标配比（#2237）：用户给某个标的设定的**目标占比**（百分点）。

    数据准入四问（AGENTS.md「数据策略」要求留痕）：
      1. 谁在用？—— `GET /api/strategy/allocation/` 的偏离结果（前端配比设置 UI），
         以及配比偏离提醒（走 #2236 通知底座，铃铛 + 首页可见）。
      2. 什么场景用？—— 用户设定「沪深300 目标 40%」后，占比漂移超过阈值时被告知
         「你偏离了自己定的规矩」。
      3. 缺了会怎样？—— 目标无处存、偏离无从算，再平衡提醒（#873 的核心诉求）无法落地。
      4. 成本多大？—— 每家庭每**作用域**每标的 1 行（作用域 = 家庭默认，或某个组合）；
         计算为本地聚合，零外部请求。

    为什么按 `symbol` 而不按持仓行（position_id）：配比描述的是「这个标的该占多少」，
    同一标的分散在多个账户是常态；按持仓行会让用户重复配置且口径随账户拆分漂移。

    不强制多条之和 = 100：允许用户只给部分标的设目标（其余为「未设目标」），
    强行要求配平会让「先给两只核心持仓定规矩」这件小事变得无法开始。

    为什么还要按组合分（2026-11-30）：**问责按组合分，配置就该按组合分**。
    组合是「为某个目的划出的一笔钱」（养老 / 教育 / 日常），三者的风险预算天然不同；
    只允许一套家庭级配比，等于三个目标共用一份投资政策声明。`portfolio_id = 0`
    即家庭默认档，供「还没拆分组合」的用户使用；建了组合的人在自己的组合里各定一套。
    """

    __tablename__ = 'target_allocations'

    symbol = Column(String(30), nullable=False, comment='标的代码（与 positions.symbol 同字面量）')
    target_weight = Column(Numeric(5, 2), nullable=False, comment='目标占比（百分点，0~100）')
    notes = Column(String(200), nullable=True, comment='备注（如「核心仓，长期不动」）')
    portfolio_id = Column(
        Integer,
        nullable=False,
        default=FAMILY_DEFAULT_PORTFOLIO_ID,
        server_default='0',
        comment='组合 id；0 = 家庭级默认目标（不是 portfolios 表的行，故不建外键）',
    )

    __table_args__ = (
        UniqueConstraint(
            'family_id',
            'portfolio_id',
            'symbol',
            name='uq_target_allocation_family_portfolio_symbol',
        ),
    )
