# -*- coding: utf-8 -*-
"""策略实现注册入口。

新增一个策略 = ① 在本包下写实现类 ② 在下面 `registry.register(...)` 一次。
核心框架、接口、诊断服务**均无需改动**——这是「加全天候不用从头再来」的落点。
"""

from app.services.strategy_engine.registry import registry
from app.services.strategy_engine.strategies.long_term_hold import LongTermHoldStrategy
from app.services.strategy_engine.strategies.swing_trading import SwingTradingStrategy
from app.services.strategy_engine.strategies.trend import TrendFollowingStrategy
from app.services.strategy_engine.strategies.value_investing import ValueInvestingStrategy

registry.register(TrendFollowingStrategy())
registry.register(LongTermHoldStrategy())
registry.register(SwingTradingStrategy())
registry.register(ValueInvestingStrategy())

__all__ = [
    'registry',
    'LongTermHoldStrategy',
    'SwingTradingStrategy',
    'TrendFollowingStrategy',
    'ValueInvestingStrategy',
]
