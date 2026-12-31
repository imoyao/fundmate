#!/usr/bin/env python3
"""守卫：``backend/app/services/`` 顶层零模块（只允许 ``__init__.py``，不得再平铺）。

WHY（缺口是真实发生的，不是假想）
------------------------------------
``services/`` 顶层长期与模块子包混处：196 个 ``.py`` 直接躺在 ``services/`` 下，
与 58 个业务子包并列。增量交付时新服务按「阻力最小路径」落在顶层，一年就铺回
两百多个平铺文件——`guard_layer_direction.py` 只管依赖方向、
`guard_service_size.py` 只管单文件体量，没有任何一条判据管「文件归哪个模块」，
于是结构持续退化，读代码的人只能靠文件名前缀猜归属。

2026-12-30 模块层收束把 153 个业务前缀文件 ``git mv`` 进 32 个模块包；2026-12-31
M28 步骤 1~5 又把剩余的顶层共享件逐个下沉（``common`` / ``account`` / ``bond`` /
``price`` / ``financial_plan`` / ``scheduler`` / ``summary`` / ``nav`` 等），顶层
``.py`` 最终只剩 ``__init__.py``。本守卫把「顶层零模块」钉成机器判据：
**只允许 ``__init__.py`` 留在顶层，任何业务/共享模块都必须落进模块包**。

判据（全部静态可判，纯标准库）
----------------------------------
R1 **顶层零模块 + 白名单不许放宽**：``WHITELIST`` 必须恰为 ``{"__init__.py"}``；
   白名单被加入任何其它 ``.py`` 即红（防止用「补一条白名单」绕回平铺）；
   ``services/*.py`` 集合必须是 ``WHITELIST`` 的子集，新增任何顶层 ``.py`` 即红。
R2 **白名单不许陈旧**：``WHITELIST`` 里每条都必须对应真实存在的顶层文件。
R3 **子目录必须是规范包**：除 ``__pycache__`` 外，每个顶层子目录都必须有
   ``__init__.py`` 且至少含一个 ``.py``，杜绝「建个空壳目录绕开平铺判据」。
R4 **输入可信**：``services`` 目录缺失 / 不可读 ⇒ 退出码 2，绝不退化成「通过」。

刻意不覆盖
----------
- 不判模块包内部的命名与体量（由 ``guard_service_size.py`` 与代码评审管）；
- 不判跨包依赖出口（由 ``guard_layer_direction.py`` R8/R9 管）；
- 不判运行时导入是否可用（由后端测试 job 管）。

退出码
------
- 0：通过；
- 1：有违规；
- 2：输入不可信（目录缺失 / 不可读）——不得退化成「通过」。

用法
----
    python scripts/guard_services_top_level.py             # CI（仓库根）
    python scripts/guard_services_top_level.py --root .    # 显式指定根目录
回归网：scripts/tests/test_guard_services_top_level.py
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SERVICES_REL = Path('backend') / 'app' / 'services'

# 顶层零模块：唯一允许留在 services/ 顶层的文件是包初始化。
ZERO_MODULE_WHITELIST: frozenset[str] = frozenset({'__init__.py'})

# 冻结白名单（M28 步骤 5 收束后顶层只剩 __init__.py；与 ZERO_MODULE_WHITELIST 一致，不得放宽）
WHITELIST: frozenset[str] = ZERO_MODULE_WHITELIST


def check(root: Path) -> tuple[int, list[str]]:
    """返回 ``(退出码, 问题列表)``；退出码 2 表示输入不可信。"""
    services = root / SERVICES_REL
    if not services.is_dir():
        return 2, [f'目录不存在：{services}']
    try:
        entries = sorted(services.iterdir(), key=lambda p: p.name)
    except OSError as exc:
        return 2, [f'无法读取目录 {services}：{exc}']

    top_files = {p.name for p in entries if p.is_file() and p.suffix == '.py'}
    errors: list[str] = []

    # R1a：顶层零模块，白名单本身不得被放宽（否则「补一条白名单」就能绕回平铺）
    relaxed = sorted(WHITELIST - ZERO_MODULE_WHITELIST)
    if relaxed:
        errors.append(
            'R1 顶层零模块规则被放宽：WHITELIST 只允许 {"__init__.py"}，不得加入顶层模块——'
            f'请把模块落进 services/<模块>/：{", ".join(relaxed)}'
        )

    # R1b：禁止新增顶层平铺模块
    extra = sorted(top_files - WHITELIST)
    if extra:
        errors.append(
            'R1 services 顶层出现未登记的平铺模块（顶层零模块：只允许 __init__.py）——'
            f'请 git mv 到 services/<模块>/：{", ".join(extra)}'
        )

    # R2：白名单陈旧（收敛一个删一个）
    stale = sorted(WHITELIST - top_files)
    if stale:
        errors.append(
            'R2 白名单里有已不存在的顶层文件（收敛后请同步删掉条目）：'
            f'{", ".join(stale)}'
        )

    # R3：顶层子目录必须是规范包
    for entry in entries:
        if not entry.is_dir() or entry.name == '__pycache__':
            continue
        if not (entry / '__init__.py').is_file():
            errors.append(f'R3 顶层子目录缺少 __init__.py：{SERVICES_REL.as_posix()}/{entry.name}/')
        if not any(p for p in entry.rglob('*.py') if p.name != '__init__.py'):
            errors.append(f'R3 顶层子目录没有任何 .py 实现：{SERVICES_REL.as_posix()}/{entry.name}/')

    return (1 if errors else 0), errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='守卫：services 顶层零模块（只允许 __init__.py）')
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)

    rc, errors = check(args.root)
    if errors:
        print('ERROR: services 顶层平铺回潮 / 白名单漂移——请把业务模块收束到模块层', file=sys.stderr)
        print('       判据：顶层零模块（WHITELIST 只允许 __init__.py）；子目录必须是规范包', file=sys.stderr)
        for err in errors:
            print(f'  {err}', file=sys.stderr)
    else:
        print(f'OK: services 顶层零模块（顶层仅 {len(WHITELIST)} 个 __init__.py）')
    return rc


if __name__ == '__main__':
    sys.exit(main())
