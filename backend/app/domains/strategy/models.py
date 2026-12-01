# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/6/13 19:57
# File : models.py
# -*- coding: utf-8 -*-
"""
策略域模型 — 目标配比（`target_allocations`）与「家庭默认档」哨兵常量。

2026-12-01 下线：原 `strategy_tags` / `position_strategy_tags`（持仓标签）两张表
已删除——唯一消费方只有 `/asset/tags` 一页，写入入口也只在那一页，形成闭环孤岛
（真库 8 条绑定里 7 条指向已删持仓、有效覆盖 1/258）。删表迁移见
`core/migrations_strategy.migrate_drop_strategy_tag_tables`。
"""

from sqlalchemy import (
    Column,
    Date,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)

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


class StrategySignalState(Base, PrimaryKeyMixin, TimestampMixin, FamilyScopedMixin):
    """策略状态快照：记住每只标的在每个策略下最后一次**可判定**的动作。

    数据准入四问（AGENTS.md「数据策略」要求留痕）：
      1. 谁在用？—— 状态跃迁预警 job（`services/strategy_engine/signal_alerts.py`），
         以及诊断页的「该状态自 X 日起」（`signal_state.attach_state_since`）。
      2. 什么场景用？—— 「减仓区间第 10 天」不该产生第 10 条提醒。没有「上次是什么
         状态」的记忆，任何按日生成的方案都只能天天重复或天天重算。
      3. 缺了会怎样？—— 只剩「按日重复通知」这一种形态，与「只在跃迁那天提醒」的
         产品口径直接冲突；诊断页也答不出「这个状态从哪天开始」。
      4. 成本多大？—— 每家庭每标的每策略 1 行；只读本地已落库净值，零外部请求。

    三条刻意设计（改之前先读 `docs/design/strategy-signal-alert-design.md` §3.1）：

    - **三列都是 `Date` 不是 `DateTime`**：它们都是「哪一天」，带时间会让
      `last_as_of` 的等值/大小比较引入时区噪声。
    - **`watch` 永不入表**：取值域由服务层 `LAST_ACTIONS`
      （`buy`/`hold`/`reduce`/`sell`）保证。不加 CHECK 约束是刻意的——
      加了会让「新库由 `create_all` 建」与「存量库补约束」出现两套 DDL，
      而本表根本没有存量库（纯新表）。
    - **标的离开持仓时不删行**：清仓本身不是状态跃迁事件，重新建仓也不算
      「新事件」（PRD 5.3-7 / §九-2 的拍板口径）。
    """

    __tablename__ = 'strategy_signal_states'

    symbol = Column(String(32), nullable=False, comment='标的代码（与 positions.symbol 同字面量）')
    strategy_code = Column(String(48), nullable=False, comment='策略 code（如 trend_following）')
    last_action = Column(String(16), nullable=False, comment='buy/hold/reduce/sell；watch 不入表')
    changed_on = Column(Date, nullable=False, comment='进入当前 action 的判定日（signal.as_of，缺失用运行日）')
    last_as_of = Column(Date, nullable=False, comment='最近一次判定所用净值日；相同则跳过本轮判定')

    __table_args__ = (
        # 唯一键的最左列就是 family_id ⇒ 本表**不需要**额外的 (family_id) 普通索引：
        # 跃迁扫描与页面注入都是 `WHERE family_id=? AND (symbol, strategy_code) IN (...)`，
        # 走的正是这条唯一索引。
        UniqueConstraint('family_id', 'symbol', 'strategy_code', name='uq_strategy_signal_state'),
    )
