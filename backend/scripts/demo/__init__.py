# -*- coding: utf-8 -*-
"""演示账户生成器（docs/dev/demo-account.md 的可执行版本）。

为什么独立成包而不是一个巨型脚本：
- `spec.py` 只有数据（账户 / 标的 / 剧本），评审时不需要读逻辑；
- `reset.py` 与 `seed.py` 分离，`--reset-only` 不会顺手把数据种回去；
- `verify.py` 的每条判据单独可跑，失败时报出「哪一条」，而不是一个笼统的 False。

入口：`python backend/scripts/demo_account.py {seed,reset,verify}`
"""
