# -*- coding: utf-8 -*-
"""持仓写路径是否**自动维护自选**（#3855：停用「持仓即自选」）。

## 为什么是开关而不是直接删调用

停用自动入自选是**行为变更**：买入 / 快照导入 / 重算 / 卖出 / 债券兑付五条路径都受它影响，
而这几条路径正是记账主链路。异常时要能**一行恢复旧行为**（不改代码、不走发版）：

    WATCHLIST_AUTO_FROM_POSITIONS=1   # 恢复「持仓即自选」

## 边界（别把这个开关读成「功能开关」）

- 关掉的是**写路径的静默副作用**，不是「加入自选」这个能力：
  `POST /api/watchlist/items/`（用户显式加入）**照常可用**——那是用户的动作，不是系统的。
  原 `POST /api/watchlist/reconcile/`（批量补齐 + 缺口横幅）已随提示条下线一并移除：
  解耦后「持仓不在自选」是合法状态，不是需要批量对齐的缺陷。
- 停用后，持仓的标签 / 备注 / 分组 / 特别关注改挂业务键元数据
  （`asset_metadata`），不再要求先有一条自选行（同卡的另一半）。
"""

from __future__ import annotations

import os

#: 环境变量名（.env / 调度器进程 / CI 都可覆盖）
AUTO_JOIN_ENV = 'WATCHLIST_AUTO_FROM_POSITIONS'


def auto_join_enabled() -> bool:
    """写路径是否自动创建 / 改写自选记录；**默认关闭**（#3855）。"""
    return (os.getenv(AUTO_JOIN_ENV) or '').strip().lower() in ('1', 'true', 'yes', 'on')
