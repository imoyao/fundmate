#!/usr/bin/env python3
"""守卫：``backend/app/services/`` 顶层只允许冻结白名单中的跨模块共享件。

WHY（缺口是真实发生的，不是假想）
------------------------------------
``services/`` 顶层长期与模块子包混处：196 个 ``.py`` 直接躺在 ``services/`` 下，
与 58 个业务子包并列。增量交付时新服务按「阻力最小路径」落在顶层，一年就铺回
两百多个平铺文件——`guard_layer_direction.py` 只管依赖方向、
`guard_service_size.py` 只管单文件体量，没有任何一条判据管「文件归哪个模块」，
于是结构持续退化，读代码的人只能靠文件名前缀猜归属。

2026-12-30 模块层收束把 153 个业务前缀文件 ``git mv`` 进 32 个模块包，顶层只保留
跨家族共享 / 调度 / 聚合入口等历史共享件（38 个，含 ``__init__.py``）。本守卫把这份
清单冻结成机器判据：**只允许收敛，不允许再次平铺**。

判据（全部静态可判，纯标准库）
----------------------------------
R1 **顶层文件白名单**：``services/*.py`` 集合必须是 ``WHITELIST`` 的子集；
   新增任何顶层 ``.py``（业务模块也好、临时工具也好）即红，必须落进模块包。
R2 **白名单不许陈旧**：``WHITELIST`` 里每条都必须对应真实存在的顶层文件；
   共享件下沉进模块包后「收敛一个删一个」，与其余冻结基线与白名单守卫同规。
R3 **子目录必须是规范包**：除 ``__pycache__`` 外，每个顶层子目录都必须有
   ``__init__.py`` 且至少含一个 ``.py``，杜绝「建个空壳目录绕开平铺判据」。
R4 **输入可信**：``services`` 目录缺失 / 不可读 ⇒ 退出码 2，绝不退化成「通过」。

刻意不覆盖
----------
- 不判白名单内共享件的职责是否纯（由 ``guard_layer_direction.py`` R5 管「共享件必须是叶子」）；
- 不判模块包内部的命名与体量（由 ``guard_service_size.py`` 与代码评审管）；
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

# 冻结基线（2026-12-30 模块层收束后的顶层共享件；只减不增）
#
# 分组只为阅读方便，判据只看集合本身。这里收的都是「跨多个模块包复用、或进程级
# 基础设施」的历史共享件；业务前缀模块（position_* / fund_* / index_* 等）已全部
# 迁至对应 ``services/<模块>/``，不得再回到顶层。
#
# 2026-12-31：再下沉 6 个单调用方共享件（38 个，含 ``__init__.py``）——
# enums_service → common/、login_identifier / user_profile → account/、
# financial_plan_service → financial_plan/、convertible_bond_ytm → bond/、
# adj_close_lookup → price/。
WHITELIST: frozenset[str] = frozenset(
    {
        # 包初始化 / R5 登记的跨家族共享基类与数据模型
        '__init__.py',
        'job_base.py',
        'import_records.py',
        'cross_domain.py',
        'scope.py',
        'daily_scheduler.py',
        # 跨模块聚合 / 展示 / 口径单一出口
        'summary_service.py',
        'display_names.py',
        'allocation_breakdown.py',
        'sankey_service.py',
        'nav_service.py',
        'penetration.py',
        'trading.py',
        'entitlement_check.py',
        'entitlements_flask.py',
        'feedlog.py',
        'ocr_service.py',
        'channel_link_types.py',
        'related_symbols.py',
        'institution_resolver.py',
        'qdii_classifier.py',
        'tenure_display.py',
        'matrix_members.py',
        # 跨域巡检 / 回填 / 挂回等进程级工具
        'cold_set_check.py',
        'hot_codes.py',
        'local_checks.py',
        'async_backfill.py',
        'reattach_recompute.py',
        'unowned_reattach_service.py',
        # 外部数据源 / 品种元数据共享件
        'hk_security_basics.py',
        'jsl_session.py',
        'lof_transfer_todo.py',
        'recurring_service.py',
        'security_industry_map_service.py',
        'similar_fund_service.py',
        'blackhorse_candidate_service.py',
        'transfer_group_service.py',
        'venue_transfer_service.py',
    }
)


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

    # R1：禁止新增顶层平铺模块
    extra = sorted(top_files - WHITELIST)
    if extra:
        errors.append(
            'R1 services 顶层出现未登记的业务/平铺模块——请 git mv 到 services/<模块>/，'
            f'不要继续堆在顶层：{", ".join(extra)}'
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
    parser = argparse.ArgumentParser(description='守卫：services 顶层只允许冻结白名单共享件')
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)

    rc, errors = check(args.root)
    if errors:
        print('ERROR: services 顶层平铺回潮 / 白名单漂移——请把业务模块收束到模块层', file=sys.stderr)
        print('       判据：顶层 .py 集合必须等于冻结白名单；子目录必须是规范包', file=sys.stderr)
        for err in errors:
            print(f'  {err}', file=sys.stderr)
    else:
        print(f'OK: services 顶层白名单无漂移（{len(WHITELIST)} 个共享件）')
    return rc


if __name__ == '__main__':
    sys.exit(main())
