"""导入操作名别名必须归口到资产操作注册表（M29/P5，阻断）。

判据（任一不成立即退出码 1）：
1. 各导入平台的「中文操作名 → 业务类型」映射表中，每个别名都必须是
   ``backend/app/core/operation_specs.py`` 某个 OperationSpec 的 ``aliases`` 之一
   （不允许出现注册表没登记的孤儿别名）。
2. 同一别名可以跨操作共用，但候选操作的 ``asset_classes`` 必须两两不相交
   （否则 ``resolve_operation_code`` 无法按 asset_type 消歧，会悄悄猜错）。
3. 操作码唯一。

刻意不做的事：
- 不校验「映射到的 txn_type 是否与 spec.emits 一致」——现有映射表里 ``tax`` /
  ``dividend`` 等旧口径码与 spec.emits 的文案本就允许并存（见 working-notes），
  operation_code 由 resolve_operation_code 另行归一；这里只管别名归口。
- 不 import 后端 app 包（CI scripts_test job 没有后端依赖）：operation_specs.py 与
  mappings.py 仅用标准库，按文件路径 importlib 加载；mcp_flow.py 有 app 依赖，
  所以只做 AST 抽取。

回归网：scripts/tests/test_guard_operation_aliases.py（含变异探针）。
"""

from __future__ import annotations

import ast
import importlib.util
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPECS_FILE = ROOT / "backend" / "app" / "core" / "operation_specs.py"
MAPPINGS_FILE = ROOT / "backend" / "app" / "services" / "importer" / "mappings.py"
MCP_FLOW_FILE = ROOT / "backend" / "app" / "services" / "importer" / "mcp_flow.py"

#: 平台别名表（mappings.py 模块级 dict 名）
PLATFORM_MAP_NAMES = (
    "THS_OP_MAP",
    "FUND_OP_MAP",
    "STOCK_OP_MAP",
    "TIANTIAN_OP_MAP",
    "ALIPAY_OP_MAP",
    "ALIPAY_PDF_OP_MAP",
    "CMS_OP_MAP",
)
#: MCP 流水映射表（mcp_flow.py 模块级 dict 名）
MCP_MAP_NAMES = ("STOCK_OP_MAP", "FUND_OP_MAP")


def load_specs(specs_file: Path = SPECS_FILE):
    """按文件路径加载 operation_specs（纯标准库，不触发 app/__init__）。"""
    spec = importlib.util.spec_from_file_location("_op_specs_guard", specs_file)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module  # dataclass 需要能在 sys.modules 找到所属模块
    spec.loader.exec_module(module)
    return list(module.SPECS)


def extract_map_keys(py_file: Path, names: Iterable[str]) -> dict[str, list[str]]:
    """从 Python 源码 AST 中抽取模块级 dict 的字符串键（跳过非常量键）。"""
    tree = ast.parse(py_file.read_text(encoding="utf-8"))
    wanted = set(names)
    out: dict[str, list[str]] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            targets = [node.target.id]
        else:
            continue
        hit = [t for t in targets if t in wanted]
        if not hit or not isinstance(node.value, ast.Dict):
            continue
        keys = [
            k.value
            for k in node.value.keys
            if isinstance(k, ast.Constant) and isinstance(k.value, str)
        ]
        out[hit[0]] = keys
    return out


def collect_alias_maps() -> dict[str, list[str]]:
    maps = extract_map_keys(MAPPINGS_FILE, PLATFORM_MAP_NAMES)
    maps.update(
        {
            f"MCP_{k}": v
            for k, v in extract_map_keys(MCP_FLOW_FILE, MCP_MAP_NAMES).items()
        }
    )
    return maps


def check_aliases(specs: Sequence, maps: dict[str, Sequence[str]]) -> list[str]:
    """纯判据：返回问题列表（空 = 通过）。"""
    problems: list[str] = []
    codes = [spec.code for spec in specs]
    dup_codes = {c for c in codes if codes.count(c) > 1}
    if dup_codes:
        problems.append(f"操作码重复: {sorted(dup_codes)}")

    registered = {alias for spec in specs for alias in spec.aliases}
    for map_name, keys in sorted(maps.items()):
        for alias in keys:
            if alias not in registered:
                problems.append(
                    f"{map_name} 的别名「{alias}」未在 operation_specs 任何 OperationSpec.aliases 登记"
                )

    by_alias: dict[str, list] = {}
    for spec in specs:
        for alias in spec.aliases:
            by_alias.setdefault(alias, []).append(spec)
    for alias, group in sorted(by_alias.items()):
        for i, prev in enumerate(group):
            for cur in group[i + 1 :]:
                if prev.code == cur.code:
                    continue
                overlap = set(prev.asset_classes) & set(cur.asset_classes)
                if overlap:
                    problems.append(
                        f"别名「{alias}」在资产类别 {sorted(overlap)} 上同时映射到 "
                        f"{prev.code} 与 {cur.code}（无法按 asset_type 消歧）"
                    )
    return problems


def main() -> int:
    if not SPECS_FILE.exists():
        print(f"RED: 找不到 {SPECS_FILE}")
        return 1
    specs = load_specs()
    maps = collect_alias_maps()
    problems = check_aliases(specs, maps)
    if problems:
        print(f"[guard_operation_aliases] {len(problems)} 项不通过：")
        for p in problems:
            print(f"  RED: {p}")
        return 1
    n_aliases = len({a for spec in specs for a in spec.aliases})
    print(
        f"[guard_operation_aliases] OK：{len(maps)} 张映射表 / {n_aliases} 个别名全部归口到注册表"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
