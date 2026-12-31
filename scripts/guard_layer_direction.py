#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""守卫：后端分层依赖方向（#1607，批次 1 引入 core 专用版、批次 2 泛化为全层）。

依赖方向（`docs/spec/decisions.md` 2026-09-19 决策行 D24 + `architecture.md` §6）
--------------------------------------------------------------------------------
    core  ←  domains.<域>.models / schemas  ←  services  ←  domains.<域>.views

本守卫把下面九条**非法边**变成红灯（AST 静态可判、零误报面）：

| 规则 | 非法边 | 为什么 |
|---|---|---|
| R1 | `app.core.*` → `app.domains.*` / `app.models.*` | 基础设施层反向依赖领域层（批次 1 已归零） |
| R1 | `app.core.*` → `app.services.*`（**仅导入期**，2026-11-21 增补） | 基础设施层反向依赖服务层：`core` 的定位是框架无关的基础设施，服务层的业务能力应上移而非下灌。**函数体内的延迟 import 不在判据内**——它不参与模块导入链、不制造启动期耦合与环，属已登记的安全写法（见 `app/core/migrations.py:1452,2047` 的注释） |
| R2 | `app.services.*` → `app.domains.<域>.views` | 服务层碰 HTTP 编排层 |
| R3 | `app.domains.<域>.{models,schemas}` → `app.services.*` | 叶子层反向依赖服务层 |
| R4 | `app.domains.A.views` → `app.domains.B.views`（A≠B） | 跨域引用对方视图（HTTP 细节外溢到另一域） |
| R5 | `app.services.adapters.*` / `job_base` / `import_records` → `app.services.{sync,importer,thermometer,bias,ai_recognizer}.*` | services 顶层**共享件**反向依赖家族包（共享件必须是叶子，否则又长回「寄生」） |
| R6 | **领域服务**（模块名 `*_service` / `service`）→ `app.services.{sync.orchestrator, thermometer.jobs, importer.orchestrator*, daily_scheduler}` | services 内部方向：**编排 / 注册类**（orchestrator / jobs / scheduler）可依赖其它领域的服务与 job，**领域服务不得反向依赖编排层**（批次 5 机器化，见 `decisions.md` D25 定调 / D32 落地） |
| R7 | `app.services.mcp.*` → `app.services.{adapters,sync,importer,thermometer,bias,ai_recognizer}.*` | **MCP 接入层是共享件**（#2488）：家族包与 `adapters` 依赖它，它不得认识任何一家业务适配器 —— 否则「接第二家 MCP 服务时复用传输层」会退化成「MCP 层认识且慢」 |
| R8 | `app.services.common.*` → 非平台包 `app.services.<pkg>.*`（`common` / `adapters` / `mcp` 之外）且不在 `R8_ALLOWLIST` | **common 是跨域共享底座**（#4278）：不得依赖单域服务包；2026-12-31 存量 20 条精确登记（只减不增） |
| R9 | `app.services.<A>.*` → `app.services.<B>.<内部模块>`（A≠B；绕过 `__init__.py` 重导出 / `api.py`）且不在 `guard_cross_package_imports.baseline.json` | **跨包只走 public 出口**（#4278）：`from app.services.B import 公开名` 或 `from app.services.B.api import ...`；直连内部模块的存量冻结、只减不增（陈旧条目亦红） |

**不判的（刻意）**：`views → services`、`services → domains.models/schemas`、
`domains.A.models ↔ domains.B.models`、`家族包 → 共享件` 等**合法边**；
以及「包级双向依赖对」——它多数由 `views→services` 与 `services→models` 两条合法边叠加而成
（如 `domains.positions` ↔ `services.position_service`），不构成违规。
`services` 内部方向（编排层 vs 领域服务）由 **R6** 机器化（#1607 批次 5，`decisions.md` D25 定调 / D32 落地）。
MCP 接入层（`app.services.mcp`）与业务适配器的方向由 **R7** 机器化（#2488，MCP S1）。
服务层分包后的两条包级规则由 **R8 / R9** 机器化（M28 步骤 6，#4278）；同一条 import 只报第一条命中的规则
（R1~R8 优先，R9 仅在该节点未被 R1~R8 命中时判定）。

检测策略（AST，纯标准库）：import 语句 + 动态 import 字面量
（`importlib.import_module('app.domains...')` / `__import__('app.models...')`）。
相对导入按文件所在包解析后同样纳入判定（`from ..other.internal import x` 也算跨包内部导入）。
注释与 docstring 里的提及**不算违规**（决策原文即「除注释外零引用」；
`decisions.md`、本守卫、迁移说明都需要在文字里引用这些路径）。

"views 层"的识别用**命名约定**：域包下第一段以 `views` 结尾者（`views` / `e_account_views`
等）；`models` / `schemas` 取同位置的精确名。域包下的其它模块（如 `constants`、`advisor_catalog`）
不受 R3/R4 约束。

用法
----
    python scripts/guard_layer_direction.py [--app-dir backend/app] [--baseline <json>] [--freeze]
退出码：0 = 干净；1 = 发现违规（并打印修复方向）；2 = 参数错误 / 输入不可信（app 目录或 R9 基线缺失）。
`--freeze` 按当前代码重写 R9 基线 JSON（仅基线维护用，PR 需说明）。
"""

import argparse
import ast
import json
import sys
from pathlib import Path

# 动态 import 的入口函数名（其首个字符串字面量实参按模块路径审查）
DYNAMIC_IMPORT_FUNCS = {'import_module', '__import__'}
# R3 约束的叶子层目录名
LEAF_LAYER_NAMES = ('models', 'schemas')
# R5：services 顶层共享件（跨家族共用，必须是叶子）
SHARED_SERVICE_MODULES = ('app.services.common.job_base', 'app.services.common.import_records')
SHARED_SERVICE_PACKAGES = ('app.services.adapters',)
# R5：services 下的家族包（各自拥有实现，可依赖共享件，但共享件不得反过来依赖它们）
SERVICE_FAMILY_PACKAGES = (
    'app.services.sync',
    'app.services.importer',
    'app.services.thermometer',
    'app.services.bias',
    'app.services.ai_recognizer',
)
# R6：services 内的**编排 / 注册类**模块（`decisions.md` D25 定调、D32 机器化）。
# 它们可依赖其它领域的服务与 job（job 模块同属编排侧：由 orchestrator 注册与调用）；
# 反之，**领域服务**不得反向依赖编排层。
#
# 「领域服务」按命名约定识别（同 R2/R4 的 views 识别方式）：模块名末段为 `*_service`
# 或恰为 `service`（如 `services/thermometer/service.py`）——即 `decisions.md` D25 列举的
# `fund_service` / `position_service` / `pnl_service` / `watchlist_service` 那一类。
ORCHESTRATION_MODULES = (
    'app.services.sync.orchestrator',
    'app.services.thermometer.jobs',
    'app.services.importer.orchestrator',
    'app.services.importer.orchestrator_parse',
    'app.services.importer.orchestrator_commit',
    'app.services.importer.orchestrator_holdings',
    'app.services.scheduler',
)
# R7：MCP 接入层（共享件，与 adapters 同层）。它要能被家族包与 adapters 依赖，
# 因此**不得**反过来依赖 adapters（业务适配器）或家族包 —— 否则「Wind 复用传输层」
# 会退化成「MCP 层认识且慢」，接第二家服务时必然分叉。
MCP_SERVICE_PACKAGE = 'app.services.mcp'
#: R7 禁止的目标：业务适配器 + 家族包
MCP_FORBIDDEN_TARGETS = SERVICE_FAMILY_PACKAGES + ('app.services.adapters',)

# R8：services/common 是跨域共享底座，只允许依赖平台包（common / adapters / mcp）；
# 依赖单域服务包的存量边必须逐条登记在 R8_ALLOWLIST（精确到「源模块 → 目标模块」，只减不增）。
COMMON_SERVICE_PACKAGE = 'app.services.common'
COMMON_PLATFORM_PACKAGES = (
    'app.services.common',
    'app.services.adapters',
    'app.services.mcp',
)
# 2026-12-31 M28 步骤6 冻结的 20 条存量边（common → 单域服务包）。收敛一条删一条。
R8_ALLOWLIST: frozenset[tuple[str, str]] = frozenset(
    {
        ('app.services.common.async_backfill', 'app.services.fund.fund_fee_backfill'),
        ('app.services.common.async_backfill', 'app.services.fund.fund_scale_history_store'),
        ('app.services.common.async_backfill', 'app.services.money_fund.money_fund_yield'),
        ('app.services.common.async_backfill', 'app.services.price.price_depth'),
        ('app.services.common.async_backfill', 'app.services.securities.hk_security_basics'),
        ('app.services.common.cash_flow_scope', 'app.services.performance.twr'),
        ('app.services.common.cash_flow_scope', 'app.services.pnl.pnl_calendar'),
        ('app.services.common.cold_set_guard', 'app.services.scheduler.hot_codes'),
        ('app.services.common.cold_set_write_scope', 'app.services.scheduler.hot_codes'),
        ('app.services.common.display_names', 'app.services.securities.hk_security_basics'),
        ('app.services.common.display_names', 'app.services.watchlist.watchlist_service'),
        ('app.services.common.institution_resolver', 'app.services.sync.company_resolver'),
        ('app.services.common.position_presenter', 'app.services.fund.fund_utils'),
        ('app.services.common.position_presenter', 'app.services.pnl.pnl_settle'),
        ('app.services.common.position_presenter', 'app.services.position.position_valuation'),
        ('app.services.common.qdii_classifier', 'app.services.fund.fund_utils'),
        ('app.services.common.sell_gap_guard', 'app.services.position.lof_transfer_todo'),
        ('app.services.common.snapshot_scope', 'app.services.nav'),
        ('app.services.common.snapshot_scope', 'app.services.position.position_valuation'),
        ('app.services.common.summary_scope', 'app.services.family.family_member_service'),
    }
)

# R9：跨包 import 只允许走目标包 public 出口（`__init__.py` 绑定的名字 / `api.py`），
# 直连内部模块的存量冻结在同目录 JSON 基线里（只减不增；陈旧条目同样报红）。
R9_BASELINE_PATH = Path(__file__).resolve().parent / 'guard_cross_package_imports.baseline.json'


def _matches(module: str, packages: tuple[str, ...]) -> bool:
    """模块是否等于某包或位于其下（按包边界匹配，避免 `app.services.sync_x` 误判）。"""
    return any(module == pkg or module.startswith(pkg + '.') for pkg in packages)


# R5 冻结基线（只拦新增，与 `check_css_vars.mjs` / `guard_breakpoints.py` 同款手法）：
# 既有且**已登记**的反向边，逐条说明理由与去向；新增任何其它反向边一律红灯。
# 当前为空——批次 4 已消除唯一一条（`adapters → thermometer`）。
R5_ALLOWLIST: dict = {}
# 空：#1607 批次 4 已把且慢取数（QiemanFetcher + 归一化助手 + 基类 + QIEMAN_* 常量）
# 上提到 adapters（`adapters/qieman_fetcher.py` / `adapters/fetcher_base.py`），
# `adapters → thermometer` 这条既有反向边已**消除**，冻结基线随之清空。


def _is_core_module(module: str) -> bool:
    return module == 'app.core' or module.startswith('app.core.')


def _is_services_module(module: str) -> bool:
    return module == 'app.services' or module.startswith('app.services.')


def _is_domain_service_module(module: str) -> bool:
    """目标是否是**领域服务**（R6 的约束对象）——按命名约定：末段为 `*_service` 或恰为 `service`。"""
    tail = module.rsplit('.', 1)[-1]
    return tail == 'service' or tail.endswith('_service')


def _is_top_level_models(module: str) -> bool:
    """`app.models` / `app.models.sync_log`：顶层模型包（历史双轨，见 decisions.md 模型位置条款）。"""
    return module == 'app.models' or module.startswith('app.models.')


def _split_domain(module: str) -> tuple[str | None, str]:
    """`app.domains.<域>.<其余...>` → (域, 其余首段)；非 domains 模块返回 (None, '')。"""
    parts = module.split('.')
    if parts[:2] != ['app', 'domains'] or len(parts) < 3:
        return None, ''
    return parts[2], parts[3] if len(parts) > 3 else ''


def _is_views_module(module: str) -> bool:
    """目标是否是某域的视图层（按命名约定：域包下首段以 views 结尾）。"""
    _, tail = _split_domain(module)
    return tail.endswith('views')


def _violation(module_name: str, target_module: str, *, import_time: bool = True) -> str | None:
    """按 R1~R7 判定一条 import 边；命中返回规则号 + 说明，否则 None。

    ``import_time``：该 import 是否位于**导入期**代码路径（模块级 / 类体 / 条件块），
    而不是函数体内的延迟导入。只有 R1 的 `core → services` 区分这一点——
    延迟导入不参与模块导入链，是已登记的安全写法。
    """
    if not module_name.startswith('app.'):
        return None

    if _is_core_module(module_name):
        if _split_domain(target_module)[0] or _is_top_level_models(target_module):
            return 'R1 core 不得依赖领域层（app.domains.* / app.models.*），需要的领域能力应由组合根注入'
        if import_time and _is_services_module(target_module):
            return (
                'R1 core 不得在导入期依赖 services（基础设施层 → 服务层反向依赖；'
                '放错层的模块应移到 services/，需要的业务能力由调用方注入。'
                '函数体内的延迟 import 不在此判据内）'
            )
        return None

    if _is_services_module(module_name):
        if _is_views_module(target_module):
            return 'R2 services 不得依赖 domains.*.views（视图是 HTTP 编排层，应在 domains 侧调用服务）'
        if _matches(module_name, SHARED_SERVICE_MODULES + SHARED_SERVICE_PACKAGES) and _matches(
            target_module, SERVICE_FAMILY_PACKAGES
        ):
            if (module_name, target_module) in R5_ALLOWLIST:
                return None
            return (
                'R5 services 顶层共享件不得反向依赖家族包（共享件必须是叶子：家族实现依赖共享件，'
                '不能反过来；否则又长成「寄生」）'
            )
        if _matches(module_name, (MCP_SERVICE_PACKAGE,)) and _matches(target_module, MCP_FORBIDDEN_TARGETS):
            return (
                'R7 MCP 接入层不得依赖业务适配器 / 家族包（MCP 层是共享件：家族包与 adapters 依赖它，'
                '它不得认识任何一家业务适配器，否则接第二家服务时必然分叉）'
            )
        if (
            _matches(module_name, (COMMON_SERVICE_PACKAGE,))
            and _is_services_module(target_module)
            and not _matches(target_module, COMMON_PLATFORM_PACKAGES)
            and (module_name, target_module) not in R8_ALLOWLIST
        ):
            return (
                'R8 services/common 不得依赖单域服务包（common 是跨域共享底座，只允许依赖 common / '
                'adapters / mcp 平台包；存量边须在 R8_ALLOWLIST 中精确登记且只减不增）'
            )
        if (
            _is_domain_service_module(module_name)
            and not _matches(module_name, ORCHESTRATION_MODULES)
            and _matches(target_module, ORCHESTRATION_MODULES)
        ):
            return (
                'R6 领域服务不得反向依赖编排 / 注册层（编排层可依赖其它领域的服务与 job，'
                '反之不行；见 decisions.md D25 / D32）'
            )
        return None

    source_domain, source_tail = _split_domain(module_name)
    if source_domain and source_tail in LEAF_LAYER_NAMES and _is_services_module(target_module):
        return f'R3 domains.{source_domain}.{source_tail} 不得依赖 services（叶子层只依赖 core）'

    if source_domain and source_tail.endswith('views'):
        target_domain, _ = _split_domain(target_module)
        if target_domain and target_domain != source_domain and _is_views_module(target_module):
            return (
                f'R4 跨域不得引用对方 views（{source_domain} → {target_domain}）：'
                '共用逻辑下沉 services，或改引用对方的 models/schemas'
            )
    return None


_DEFERRED_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def _import_time_nodes(tree: ast.AST) -> set[int]:
    """收集「导入期必然执行」的节点 id（模块级 / 类体 / if·try·with 体）。

    函数体（含嵌套 def / lambda）内的节点不进集合——那里的 import 是**延迟导入**，
    调用时才执行，不参与模块导入链。收集的是**所有节点**而非只有 Import 节点，
    因为动态导入（`importlib.import_module('app.services.x')`）是一条 `ast.Call`。
    """
    found: set[int] = set()

    def walk(node: ast.AST) -> None:
        if isinstance(node, _DEFERRED_SCOPES):
            return
        found.add(id(node))
        for child in ast.iter_child_nodes(node):
            walk(child)

    walk(tree)
    return found


class _ServicesIndex:
    """`app/services/<pkg>/` 各包的对外出口索引（R9 判定依据）。

    - ``public_names``：包 ``__init__.py`` 模块级绑定的名字（重导出即对外出口）；
    - ``submodules``：包内子模块名（``*.py`` 的 stem + 非 ``__pycache__`` 子目录名）。
    """

    def __init__(self) -> None:
        self.public_names: dict[str, set[str]] = {}
        self.submodules: dict[str, set[str]] = {}

    def is_submodule(self, pkg: str, name: str) -> bool:
        return name in self.submodules.get(pkg, set())

    def is_public(self, pkg: str, name: str) -> bool:
        return name in self.public_names.get(pkg, set())


def _collect_target_names(target: ast.AST, names: set[str]) -> None:
    if isinstance(target, ast.Name):
        names.add(target.id)
    elif isinstance(target, (ast.Tuple, ast.List)):
        for elt in target.elts:
            _collect_target_names(elt, names)
    elif isinstance(target, ast.Starred):
        _collect_target_names(target.value, names)


def _init_bound_names(init_path: Path) -> set[str]:
    """收集包 ``__init__.py`` 在模块级绑定的名字（函数/类体内不展开）。"""
    if not init_path.is_file():
        return set()
    try:
        tree = ast.parse(init_path.read_text(encoding='utf-8'))
    except Exception:
        return set()
    names: set[str] = set()

    def walk(nodes: list[ast.stmt]) -> None:
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(node.name)
                continue
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    _collect_target_names(target, names)
            elif isinstance(node, ast.AnnAssign):
                _collect_target_names(node.target, names)
            elif isinstance(node, ast.ImportFrom):
                names.update(alias.asname or alias.name for alias in node.names if alias.name != '*')
            elif isinstance(node, ast.Import):
                names.update(alias.asname or alias.name.split('.')[0] for alias in node.names)
            for attr in ('body', 'orelse', 'finalbody'):
                child = getattr(node, attr, None)
                if isinstance(child, list):
                    walk(child)
            for handler in getattr(node, 'handlers', None) or []:
                walk(handler.body)

    walk(tree.body)
    return names


def _build_services_index(app_dir: Path) -> _ServicesIndex:
    index = _ServicesIndex()
    services_dir = app_dir / 'services'
    if not services_dir.is_dir():
        return index
    for pkg_dir in sorted(p for p in services_dir.iterdir() if p.is_dir()):
        if pkg_dir.name == '__pycache__':
            continue
        index.public_names[pkg_dir.name] = _init_bound_names(pkg_dir / '__init__.py')
        subs: set[str] = set()
        try:
            children = list(pkg_dir.iterdir())
        except OSError:
            children = []
        for child in children:
            if child.is_file() and child.suffix == '.py' and child.name != '__init__.py':
                subs.add(child.stem)
            elif child.is_dir() and child.name != '__pycache__':
                subs.add(child.name)
        index.submodules[pkg_dir.name] = subs
    return index


def _iter_internal_imports(
    tree: ast.AST, module_name: str, *, is_package: bool, index: _ServicesIndex
) -> list[tuple[ast.AST, str]]:
    """R9 对象：跨包直连内部模块的 import，返回 ``[(AST 节点, 目标内部模块)]``。

    放行形态：``from app.services.B import 公开名``（``__init__.py`` 绑定 / 非子模块名）、
    ``from app.services.B.api import ...``、``import app.services.B``、包内自引。
    """
    parts = module_name.split('.')
    if parts[:2] != ['app', 'services'] or len(parts) < 3:
        return []
    src_pkg = parts[2]
    base_parts = parts if is_package else parts[:-1]
    findings: list[tuple[ast.AST, str]] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level > 0:
                if not node.module:
                    continue
                drop = node.level - 1
                if drop > len(base_parts):
                    continue
                target = '.'.join(base_parts[: len(base_parts) - drop] + node.module.split('.'))
            else:
                target = node.module or ''
            if not target.startswith('app.services.'):
                continue
            tp = target.split('.')
            if len(tp) < 3 or tp[2] == src_pkg:
                continue
            if len(tp) >= 4:
                if tp[3] == 'api':
                    continue
                findings.append((node, target))
            else:
                for alias in node.names:
                    if alias.name in ('*', 'api'):
                        continue
                    if index.is_submodule(tp[2], alias.name) and not index.is_public(tp[2], alias.name):
                        findings.append((node, f'{target}.{alias.name}'))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if not alias.name.startswith('app.services.'):
                    continue
                tp = alias.name.split('.')
                if len(tp) < 3 or tp[2] == src_pkg:
                    continue
                if len(tp) >= 4 and tp[3] != 'api':
                    findings.append((node, alias.name))
        else:
            dyn = _dynamic_import_target(node)
            if dyn and dyn.startswith('app.services.'):
                tp = dyn.split('.')
                if len(tp) >= 4 and tp[2] != src_pkg and tp[3] != 'api':
                    findings.append((node, dyn))
    return findings


def _load_r9_baseline(path: Path = R9_BASELINE_PATH) -> frozenset[str]:
    """读取 R9 冻结基线（JSON 数组，条目形如 ``"源模块 -> 目标模块"``）。"""
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data, list) or not all(isinstance(item, str) and ' -> ' in item for item in data):
        raise ValueError('基线格式应为「源模块 -> 目标模块」字符串数组')
    return frozenset(data)


def scan_file(
    path: Path,
    app_dir: Path,
    violations: list[str],
    *,
    index: _ServicesIndex | None = None,
    r9_baseline: frozenset[str] | None = None,
    r9_seen: set[str] | None = None,
) -> None:
    """扫描单个文件，命中即追加违规描述（含规则号、行号与源码原文）。"""
    try:
        source = path.read_text(encoding='utf-8')
        tree = ast.parse(source)
    except SyntaxError as exc:  # pragma: no cover - 语法错误由 ruff/CI 先行拦截
        violations.append(f'{path}: 语法错误（{exc}）—— 请先过 ruff')
        return
    except Exception as exc:  # pragma: no cover
        violations.append(f'{path}: 无法读取（{exc}）')
        return

    module_name = _module_name_of(path, app_dir)
    lines = source.splitlines()
    import_time_ids = _import_time_nodes(tree)
    flagged: set[int] = set()

    def _report(lineno: int, target: str, node_id: int) -> None:
        why = _violation(module_name, target, import_time=node_id in import_time_ids)
        if why is None:
            return
        flagged.add(node_id)
        snippet = lines[lineno - 1].strip() if 0 < lineno <= len(lines) else ''
        violations.append(f'{path}:{lineno}  {why}\n         源码：{snippet}')

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                # `import app.domains.x` 与 `import app.domains.x as y` 都算这条边
                _report(node.lineno, alias.name, id(node))
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                _report(node.lineno, node.module, id(node))
                # `from app.domains import users` 形态：把子名也当成一条边
                for alias in node.names:
                    if node.module.count('.') <= 1:
                        _report(node.lineno, f'{node.module}.{alias.name}', id(node))
        else:
            target = _dynamic_import_target(node)
            if target is not None:
                _report(node.lineno, target, id(node))

    # R9：跨包直连内部模块（同节点已被 R1~R8 命中则不重复报）
    if index is None:
        index = _build_services_index(app_dir)
    if r9_baseline is None:
        r9_baseline = _load_r9_baseline()
    for node, target in _iter_internal_imports(
        tree, module_name, is_package=path.name == '__init__.py', index=index
    ):
        if id(node) in flagged:
            continue
        key = f'{module_name} -> {target}'
        if r9_seen is not None:
            r9_seen.add(key)
        if key in r9_baseline:
            continue
        lineno = getattr(node, 'lineno', 0)
        snippet = lines[lineno - 1].strip() if 0 < lineno <= len(lines) else ''
        violations.append(
            f'{path}:{lineno}  R9 跨包 import 不得直连内部模块（应走目标包 public 出口：'
            '`__init__.py` 重导出的公开名，或 `api.py`；存量须登记 '
            f'{R9_BASELINE_PATH.name} 且只减不增）\n         源码：{snippet}'
        )


def _dynamic_import_target(node: ast.AST) -> str | None:
    """若 node 是 `import_module('app.domains...')` 形态，返回其字面量模块名。"""
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    name = func.id if isinstance(func, ast.Name) else (func.attr if isinstance(func, ast.Attribute) else None)
    if name not in DYNAMIC_IMPORT_FUNCS or not node.args:
        return None
    first = node.args[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return first.value
    return None


def _module_name_of(path: Path, app_dir: Path) -> str:
    """文件路径 → 模块名（`app/domains/x/views.py` → `app.domains.x.views`）。"""
    rel = path.relative_to(app_dir.parent).with_suffix('')
    parts = list(rel.parts)
    if parts and parts[-1] == '__init__':
        parts.pop()
    return '.'.join(parts)


def scan_app(
    app_dir: Path,
    *,
    baseline: frozenset[str] | None = None,
    seen: set[str] | None = None,
) -> list[str]:
    """扫描整个 app 目录，返回违规清单（空列表 = 干净）。

    ``baseline`` 为 R9 冻结基线（默认读仓库 JSON）；``seen`` 收集实际出现的跨包内部
    import 键（供 ``check`` 判陈旧与 ``--freeze`` 重写）。
    """
    violations: list[str] = []
    index = _build_services_index(app_dir)
    r9_baseline = _load_r9_baseline() if baseline is None else baseline
    for py_file in sorted(app_dir.rglob('*.py')):
        scan_file(py_file, app_dir, violations, index=index, r9_baseline=r9_baseline, r9_seen=seen)
    return violations


def check(
    app_dir: Path,
    baseline_path: Path | None = None,
    *,
    freeze: bool = False,
) -> tuple[int, list[str]]:
    """返回 ``(退出码, 问题列表)``；退出码 2 表示输入不可信（目录 / 基线缺失）。"""
    if not app_dir.is_dir():
        return 2, [f'app 目录不存在：{app_dir}']
    path = Path(baseline_path) if baseline_path is not None else R9_BASELINE_PATH
    try:
        baseline = _load_r9_baseline(path)
    except (OSError, ValueError) as exc:
        return 2, [f'R9 基线无法读取：{path}（{exc}）']
    seen: set[str] = set()
    violations = scan_app(app_dir, baseline=baseline, seen=seen)
    if freeze:
        path.write_text(json.dumps(sorted(seen), indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        return 0, []
    for key in sorted(baseline - seen):
        violations.append(
            f'R9 基线陈旧（对应内部 import 已不存在，请从 {path.name} 删除，或运行 --freeze 重建）：{key}'
        )
    return (1 if violations else 0), violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='后端分层依赖方向守卫（#1607 / #4278）')
    parser.add_argument(
        '--app-dir',
        default=str(Path(__file__).resolve().parent.parent / 'backend' / 'app'),
        help='要扫描的 app 目录（默认仓库 backend/app）',
    )
    parser.add_argument(
        '--baseline',
        default=str(R9_BASELINE_PATH),
        help='R9 跨包基线 JSON（默认 scripts/guard_cross_package_imports.baseline.json）',
    )
    parser.add_argument(
        '--freeze',
        action='store_true',
        help='按当前代码重写 R9 基线（仅基线维护用，PR 需说明）',
    )
    args = parser.parse_args(argv)

    app_dir = Path(args.app_dir)
    rc, errors = check(app_dir, Path(args.baseline), freeze=args.freeze)
    if errors:
        if rc == 1:
            print(
                'ERROR: 发现违反分层依赖方向的 import（core ← domains ← services ← domains.views；R8/R9 见下）：',
                file=sys.stderr,
            )
        for violation in errors:
            print(f'  - {violation}', file=sys.stderr)
        if rc == 1:
            print(
                '\n规则与修复方向见 docs/spec/decisions.md 2026-09-19 行 / docs/spec/architecture.md §6。',
                file=sys.stderr,
            )
        return rc

    if args.freeze:
        print(f'OK: R9 基线已按当前代码重写（{Path(args.baseline).name}）')
        return 0
    print(f'OK: 分层依赖方向无违规（扫描 {len(list(app_dir.rglob("*.py")))} 个文件，R1~R9 全绿）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
