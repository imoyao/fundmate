# -*- coding: utf-8 -*-
"""演示账户入口（薄壳）：`python scripts/demo_account.py {seed,reset,verify}`。

为什么用薄壳：`scripts.demo.cli` 可被测试直接 import（不触发 argparse / 写库），
而命令行入口需要先把 `backend/` 塞进 sys.path（脚本被 `python scripts/xxx.py` 直接执行时
`sys.path[0]` 是 scripts 目录）。
"""

import os
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

from scripts.demo.cli import main  # noqa: E402

if __name__ == '__main__':
    raise SystemExit(main())
