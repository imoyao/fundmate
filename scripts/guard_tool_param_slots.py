"""守卫：**每个必填的工具参数都必须被分类**（槽位 / 自由文本 / 非目标）。

为什么需要它
------------
2026-12-20 的断链不是「某个工具写错了」，而是「没人知道还有多少个工具要标的」：
自有 34 个工具 + MCP 采样 114 个 schema、65 个不同的必填参数名，靠人肉逐个试
根本试不完（用户原话：「我也没办法一个一个去试」）。``param_slots.PARAM_SLOTS``
把「参数是什么东西」集中成一张表，本守卫负责**让这张表不会悄悄漏掉新参数**：
新增工具/新增必填参数若没人分类，CI 立刻报出来并列出名字，而不是等用户点开
卡片发现要求输「6 位基金代码」。

判据（只判「有没有人想过」，不判分类对不对）
-------------------------------------------
R1 每个工具 schema 里 **required** 的 ``string`` / ``array`` 参数，必须能落到以下任一去处：
   ``PARAM_SLOTS``（标的槽位）/ ``FREE_TEXT_PARAMS``（自由文本）/
   ``NON_TARGET_PARAMS``（日期、分页、数值、枚举、注入字段）/ ``OWNED_BY_INDEX_NORMALIZER``。
R2 未登记的必填参数 → 红，并逐条打印 ``工具名 + 参数名``（这就是「要补的那几行」）。
R3 分类表本身不可为空（表被清空时 R1 会「全绿」，那是假绿）。
R4 MCP 采样表（``--with-mcp``）：本地库能读时逐条比 R1；**读不到时退 2 且声明
   「本轮覆盖不含 MCP 采样表」**——不得把「拿不到输入」退化成「覆盖完整」
   （AGENTS 三之二「空 ≠ 没拿到」）。

边界（明确不做）
----------------
- 不判断某个参数被分类成 ``fund`` 还是 ``index`` 对不对——那要人看语义；
- 不扫描 **可选** 参数（只打印数量）：可选参数漏分类只影响「顺手更准一点」，
  必填参数漏分类才会把用户挡在门外；
- CI 只跑静态工具（``--with-mcp`` 需要本地库，CI 没有），覆盖缺口由 R4 显式声明。

回归网：``backend/tests/scripts/test_guard_tool_param_slots.py``（含变异探针：
新增未分类必填参数必须红、分类表被清空必须红）。
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / 'backend'
DEFAULT_DB = BACKEND_DIR / 'invest.db'
#: 参与分类判定的参数类型（缺类型的参数也判：上游 schema 常常不写 type）
CHECKED_TYPES = frozenset({'string', 'array', ''})


def _import_backend():
    """把 backend 放进 sys.path 再 import（本脚本从仓库根或 backend 下都能跑）。"""
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    from app.services.ai_recognizer import param_slots

    return param_slots


def classify(param_slots, param: str) -> str:
    """参数 → 分类标签；空串表示「没人分类」。"""
    kind = param_slots.slot_kind(param)
    if kind:
        return f'slot:{kind}'
    if param in param_slots.FREE_TEXT_PARAMS:
        return 'free_text'
    if param in param_slots.NON_TARGET_PARAMS:
        return 'non_target'
    if param in param_slots.OWNED_BY_INDEX_NORMALIZER:
        return 'index_normalizer'
    return ''


def _param_type(spec: dict) -> str:
    type_ = (spec or {}).get('type')
    if isinstance(type_, list):
        type_ = next((item for item in type_ if item != 'null'), '')
    return type_ if isinstance(type_, str) else ''


def audit(schemas: Iterable[tuple[str, dict]], classify_fn: Callable[[str], str]) -> dict:
    """对一批 ``(工具名, parameters)`` 执行 R1/R2，返回违规与统计。

    纯函数（classify 由调用方注入）：回归网用假 schema 喂它验证「真会红」，
    不需要真的注册工具，也不会因为某天工具改名而失效。
    """
    violations: list[dict] = []
    required_checked = 0
    optional_unclassified = 0
    for tool_name, params in schemas:
        params = params or {}
        props = params.get('properties') or {}
        required = params.get('required') or []
        for name in required:
            spec = props.get(name) or {}
            if _param_type(spec) not in CHECKED_TYPES:
                continue
            required_checked += 1
            if not classify_fn(name):
                violations.append({'tool': tool_name, 'param': name, 'type': _param_type(spec)})
        for name in props:
            if name in required:
                continue
            if _param_type(props[name]) in CHECKED_TYPES and not classify_fn(name):
                optional_unclassified += 1
    return {
        'violations': violations,
        'required_checked': required_checked,
        'optional_unclassified': optional_unclassified,
    }


def _load_static_schemas() -> list[tuple[str, dict]]:
    from app.services.ai_recognizer.tools import TOOLS_METADATA

    return [(meta['name'], meta.get('parameters') or {}) for meta in TOOLS_METADATA]


def _load_mcp_schemas(db_path: Path) -> list[tuple[str, dict]]:
    """读 MCP 采样表的上游 inputSchema；表/文件不可用时抛错（由调用方退 2）。"""
    if not db_path.exists():
        raise FileNotFoundError(str(db_path))
    con = sqlite3.connect(f'file:{db_path.as_posix()}?mode=ro', uri=True)
    try:
        rows = con.execute('SELECT tool_name, input_schema FROM mcp_provider_tools').fetchall()
    finally:
        con.close()
    schemas: list[tuple[str, dict]] = []
    for tool_name, raw in rows:
        try:
            schema = json.loads(raw or '{}')
        except ValueError:
            continue  # 不可解析的采样：不是本守卫的判据（tools_mcp 会拒绝暴露它）
        schemas.append((f'mcp:{tool_name}', schema))
    return schemas


def _report(result: dict, label: str) -> None:
    print(
        f'[{label}] 已分类必填参数 {result["required_checked"]} 个；可选未分类 {result["optional_unclassified"]} 个（不判）'
    )
    if result['violations']:
        print(f'[{label}] 未分类的必填参数 {len(result["violations"])} 个：')
        for item in result['violations']:
            print(f'  - {item["tool"]}.{item["param"]} ({item["type"] or "untyped"})')


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='必填工具参数分类守卫（槽位表覆盖）')
    parser.add_argument(
        '--with-mcp',
        action='store_true',
        help='额外读取本地 MCP 采样表（需要 backend/invest.db）',
    )
    parser.add_argument('--db', default=str(DEFAULT_DB), help='MCP 采样表所在 sqlite 路径')
    args = parser.parse_args(argv)

    param_slots = _import_backend()

    def classify_fn(name: str) -> str:
        """把 classify 收成单参数（audit 只关心「这个参数有没有归属」）。"""
        return classify(param_slots, name)

    # R3：分类表不可为空（表被清空时 R1 会「全绿」——那是假绿）
    if not param_slots.PARAM_SLOTS or not param_slots.FREE_TEXT_PARAMS:
        print('[FAIL] 分类表为空：PARAM_SLOTS / FREE_TEXT_PARAMS 被清空，R1 必然假绿')
        return 1

    static_result = audit(_load_static_schemas(), classify_fn)
    _report(static_result, '静态工具')
    failed = bool(static_result['violations'])

    if args.with_mcp:
        try:
            mcp_schemas = _load_mcp_schemas(Path(args.db))
        except Exception as exc:  # noqa: BLE001  读不到就是读不到，不得当成「没有违规」
            print(f'[警告] 本轮覆盖**不含** MCP 采样表（{exc}）：结论不完整，不可据此判定通过')
            return 2
        mcp_result = audit(mcp_schemas, classify_fn)
        _report(mcp_result, f'MCP 采样 {len(mcp_schemas)} 个 schema')
        failed = failed or bool(mcp_result['violations'])
    else:
        print('[提示] CI 模式：只判静态工具；MCP 采样表覆盖用 `--with-mcp`（需要本地库）')

    if failed:
        print('[FAIL] 有必填参数没有任何分类：请在 backend/app/services/ai_recognizer/param_slots.py 补一行')
        return 1
    print('[OK] 全部必填参数的分类都有人负责')
    return 0


if __name__ == '__main__':
    sys.exit(main())
