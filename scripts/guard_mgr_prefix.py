#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""守卫：经理 `MGR_` 命名空间前缀的字面量只允许出现在**唯一归一处**。

WHY
---
经理在 `watchlist.symbol` / 搜索 code 里统一表示为 `MGR_<12 位小写哈希>`（#1286 命名空间
约定，防与数字码空间碰撞）。它**不是**要清理掉的存储脏数据（不加进存储层清理），但历史
上「判断 / 剥除这个前缀」的写法散落多处：后端搜索、缓存清理、报告热点集、AI 参数槽位、
前端比较卡/自选/黑马展示各写一份 `startswith('MGR_')` / `LIKE 'MGR%'` / `/^MGR_/`。

同一形态被 N 处手写，就是「有时有时没有」的机制成因（同 `OF.` 前缀那一轮 #1864 的结论）：
某处新口径改了、别处没跟上，症状只会在某个入口出现。故本项目**不把 `MGR_` 收进存储层
清理**，而是把它**收口到唯一归一处**，并禁止字面量扩散：

后端：
  * `backend/app/core/constants.py` —— `MANAGER_SYMBOL_PREFIX = 'MGR_'`（定义处）；
  * `backend/app/services/common/manager_symbol.py` —— 是否带前缀 / 归一成 `MGR_<小写>` 的
    权威判断；
  * `backend/app/services/manager/manager_code.py` —— 经理码比较用归一（剥前缀 + 小写）。
前端：
  * `frontend/src/utils/productIdentity.ts` —— 前端唯一归一 / 路由构造实现。

判据
----
扫描范围（**生产代码**，排除测试）：
  * `backend/app/**/*.py`
  * `frontend/src/**` 下的 `.ts` / `.tsx` / `.js` / `.vue`；跳过路径含 `__tests__`
    以及文件名形如 `*.spec.*` / `*.test.*` 的文件
  * 跳过 `node_modules` / `__pycache__` / `.venv` / `dist` 等无关目录
  * `backend/tests/` 本就不在 `backend/app` 里，天然不在扫描范围

除 `_ALLOW_FILES` 那 4 个文件外，扫描范围内的**代码**（注释 / docstring 不算）中只要出现
子串 `MGR_`（大小写敏感）或 `MGR%`，即报命中、逐条打印 `file:line: 命中内容`，退出码 1。

为什么同时认 `MGR%`：SQL 的 `LIKE 'MGR%'`（不带下划线）是同一语义的另一种写法——它同样
在「按前缀挑出经理 symbol」，只是在 SQL 里 `_` 是单字符通配符，有人会避开它写 `MGR%`。
两者都是把前缀字面量分散到调用点，故一并拦。

怎么区分注释与代码
------------------
* **Python**：用 `ast` 解析，跳过模块 / 类 / 函数（含 async）的**首条 Expr 字符串**
  （即 docstring），只看剩余的字符串常量与 f-string 的字面片段（`JoinedStr` 里的
  `Constant`）；行号取节点 `lineno`。
* **前端 TS / Vue**：先用正则剥离三样注释再判断——Vue 模板 `<!-- ... -->`、`/* ... */`
  块注释、`//` 行注释（`//` 前一个字符是 `:` 时**不**当注释，避免把 `https://` 吃掉）；
  剥离时保留换行，故行号与原文件一致。

为什么仓库里大量注释提 `MGR_` 却不误伤：见上——注释 / docstring 在判定前已被剥掉。

边界与已知假阴性（写清楚，别指望它万能）
----------------------------------------
* **只拦字面量扩散，不判断聚合逻辑是否等价**：调用 `bare_manager_code()` / 前端归一函数
  的各处是不是真等价，由 backend / 前端测试覆盖，本守卫判不出。
* **不覆盖测试文件 / 提交信息 / 文档 / PR 正文**：`backend/tests/**`、前端
  `__tests__` / `*.spec.*` / `*.test.*` 里的 `MGR_` 字面量是合法的（测试夹具本就要造它）。
* **Python 侧只认字符串常量**：标识符名里的 `MGR_`（例如有人把常量命名为 `MGR_PREFIX`）
  不报——它的值一旦是 `'MGR_'` 就被抓住；反过来「靠常量名传语义」的写法判不出。
* **前端是文本级判据**：剥离注释后按行找子串，故标识符 / 模板串 / 正则 / SQL 字面量里的
  `MGR_` 都会命中（与 Python 侧的字符串级判据略有不对称，是刻意的：前端没有 ast 可依赖）。
* **前端注释剥离是正则实现**：字符串内部含 `//`（如 `'a // b'`）会被当成注释吃掉后半行
  ⇒ 假阴性（少报）；字符串内部的 `/*` 同理。已知取舍，不为此引入完整 TS 解析器。
* **不认拼出来的前缀**：`'MGR' + '_'`、`chr(77)+'GR_'` 这类动态构造判不出（也不该有人写）。
* **`MGR` 裸写（不带 `_` / `%`）不判**：如 `startswith('MGR')` —— 与别的词根碰撞概率高，
  宁可不抓，由 review 看。

用法
----
    python scripts/guard_mgr_prefix.py                 # 校验（CI，默认 root = 本脚本所在仓库根）
    python scripts/guard_mgr_prefix.py --report        # 只打印命中，便于人工排查
    python scripts/guard_mgr_prefix.py --root <dir>    # 回归网在临时脚手架里跑（注入仓库根）

`--report` **不改变退出码**（与 `guard_of_prefix.py` 一致）：命中仍是 1、拿不到输入仍是 2，
它只决定要不要打印那句 `OK:` 总结，别把它当成「只报告不拦」的模式。

行内豁免：该行写 `mgr-prefix-allow` 即跳过（**仅限讲机制本身 / 反例清单**，同
`guard_of_prefix.py` 的 `of-prefix-allow`、`guard_inline_formula_copy.py` 的
`formula-copy-allow`）。回归网里有一条探针钉着这条豁免真的生效。

豁免名单本身也被守卫
--------------------
`_ALLOW_FILES` 里的 4 个文件**在真实仓库必须存在**（豁免名单不能指向不存在的路径，否则
下一次把字面量挪进一个「看起来被豁免」的空壳路径就会静默通过）。缺失时按「输入缺失」处理、
退出码 2。

与 `--root` 临时脚手架解耦的做法：
* 默认 `--root` 指向本脚本所在仓库根（真实仓库）⇒ 校验 allowlist 文件存在；
* `--root <其它目录>`（回归网临时脚手架）⇒ **不**校验 allowlist 文件存在（脚手架只造
  需要的几个文件），除非显式加 `--check-allowlist` 强制校验（回归网用它测第 7 条；
  `.github/workflows/ci.yml` 里跑的是默认形态，即真实仓库校验始终生效）。

退出码：0 = 通过；1 = 命中；2 = 拿不到输入（缺 `backend/app` / `frontend/src`、豁免名单
文件不存在、Python 文件解析失败——**结论不可信，不得当成通过**）。
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

#: 唯一允许出现 `MGR_` 字面量的文件（路径相对仓库根，**只有这 4 个**）：
#: - `core/constants.py`：`MANAGER_SYMBOL_PREFIX = 'MGR_'` 定义处；
#: - `services/common/manager_symbol.py`：后端权威「是否带前缀 / 归一」实现；
#: - `services/manager/manager_code.py`：后端经理码比较用归一（剥前缀 + 小写）；
#: - `utils/productIdentity.ts`：前端唯一归一 / 路由构造实现。
_ALLOW_FILES = {
    "backend/app/core/constants.py",
    "backend/app/services/common/manager_symbol.py",
    "backend/app/services/manager/manager_code.py",
    "frontend/src/utils/productIdentity.ts",
}

#: 前缀字面量的两种形态：`MGR_`（Python / TS 字符串、正则、f-string）与 `MGR%`（SQL LIKE）。
_MARKERS = ("MGR_", "MGR%")

#: 行内豁免标记（仅限讲机制本身 / 反例清单）。
_ALLOW_MARKER = "mgr-prefix-allow"

#: 扫描范围（只扫生产代码）。
_BACKEND_DIR = "backend/app"
_FRONTEND_DIR = "frontend/src"
_FRONTEND_SUFFIXES = {".ts", ".tsx", ".js", ".vue"}

#: 跳过的目录 / 文件形态（无关生成物与前端测试）。
_SKIP_PARTS = {"node_modules", "__pycache__", ".venv", "dist", "__tests__"}
_FRONTEND_TEST_NAME_RE = re.compile(r"\.(?:spec|test)\.(?:ts|tsx|js|vue)$")

#: 前端注释剥离（正则；边界见模块 docstring）。
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
# `//` 前一个字符是 `:` ⇒ 是 `https://` 这类 URL，不是注释
_LINE_COMMENT_RE = re.compile(r"(?<!:)//[^\n]*")


class _InputError(Exception):
    """拿不到完整输入（判不了就不能当成通过）。"""


def _has_marker(text: str) -> bool:
    return any(marker in text for marker in _MARKERS)


def _snippet(lines: list[str], lineno: int) -> str:
    if 1 <= lineno <= len(lines):
        return lines[lineno - 1].strip()[:120]
    return ""


def _iter_files(root: Path):
    """产出扫描范围内的生产代码文件（已排除 allowlist、测试与无关目录）。"""
    backend = root / _BACKEND_DIR
    for path in sorted(backend.rglob("*.py")):
        if not path.is_file() or any(part in _SKIP_PARTS for part in path.parts):
            continue
        rel = path.relative_to(root).as_posix()
        if rel in _ALLOW_FILES:
            continue
        yield rel, path

    frontend = root / _FRONTEND_DIR
    for path in sorted(frontend.rglob("*")):
        if not path.is_file() or path.suffix not in _FRONTEND_SUFFIXES:
            continue
        if any(part in _SKIP_PARTS for part in path.parts):
            continue
        if _FRONTEND_TEST_NAME_RE.search(path.name):
            continue
        rel = path.relative_to(root).as_posix()
        if rel in _ALLOW_FILES:
            continue
        yield rel, path


def _python_docstring_nodes(tree: ast.AST) -> set[int]:
    """模块 / 类 / 函数（含 async）首条 Expr 字符串 = docstring，其 Constant 节点的 id。"""
    skip: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None) or []
            if not body:
                continue
            first = body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                skip.add(id(first.value))
    return skip


def _scan_python(rel: str, path: Path) -> list[tuple[str, int, str]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        raise _InputError(f"{rel}: 语法解析失败（{exc}）—— 判不出等于没判") from exc
    docstrings = _python_docstring_nodes(tree)
    lines = text.splitlines()
    hits: list[tuple[str, int, str]] = []
    seen: set[int] = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        if id(node) in docstrings or not _has_marker(node.value):
            continue
        lineno = getattr(node, "lineno", 0)
        if lineno in seen:
            continue
        if 1 <= lineno <= len(lines) and _ALLOW_MARKER in lines[lineno - 1]:
            continue  # 行内豁免：讲机制本身 / 反例清单
        seen.add(lineno)
        hits.append((rel, lineno, _snippet(lines, lineno)))
    return hits


def _blank_keep_newlines(match: re.Match[str]) -> str:
    return re.sub(r"[^\n]", " ", match.group(0))


def _strip_frontend_comments(text: str) -> str:
    out = _HTML_COMMENT_RE.sub(_blank_keep_newlines, text)
    out = _BLOCK_COMMENT_RE.sub(_blank_keep_newlines, out)
    return _LINE_COMMENT_RE.sub(_blank_keep_newlines, out)


def _scan_frontend(rel: str, path: Path) -> list[tuple[str, int, str]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    stripped_lines = _strip_frontend_comments(text).splitlines()
    orig_lines = text.splitlines()
    hits: list[tuple[str, int, str]] = []
    for lineno, code_line in enumerate(stripped_lines, 1):
        if not _has_marker(code_line):
            continue
        orig_line = orig_lines[lineno - 1] if lineno <= len(orig_lines) else ""
        if _ALLOW_MARKER in orig_line:
            continue  # 行内豁免
        hits.append((rel, lineno, orig_line.strip()[:120]))
    return hits


def scan(root: Path) -> list[tuple[str, int, str]]:
    hits: list[tuple[str, int, str]] = []
    for rel, path in _iter_files(root):
        if path.suffix == ".py":
            hits.extend(_scan_python(rel, path))
        else:
            hits.extend(_scan_frontend(rel, path))
    return hits


def check_allow_files(root: Path) -> list[str]:
    return [rel for rel in sorted(_ALLOW_FILES) if not (root / rel).is_file()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="经理 MGR_ 前缀字面量只允许出现在唯一归一处")
    parser.add_argument(
        "--report",
        action="store_true",
        help="只打印命中（退出码与校验模式相同：0 通过 / 1 命中 / 2 输入缺失）",
    )
    parser.add_argument(
        "--root",
        default=str(REPO_ROOT),
        help="仓库根（回归网注入临时脚手架用；指向非本仓库时不校验豁免文件存在）",
    )
    parser.add_argument(
        "--check-allowlist",
        action="store_true",
        help="强制校验豁免名单里的文件存在（即使 --root 是临时脚手架；回归网第 7 条用）",
    )
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()

    missing_dirs = [d for d in (_BACKEND_DIR, _FRONTEND_DIR) if not (root / d).is_dir()]
    if missing_dirs:
        print(
            "输入缺失，结论不可信：找不到 " + ", ".join(missing_dirs),
            file=sys.stderr,
        )
        return 2

    if args.check_allowlist or root == REPO_ROOT:
        missing_allow = check_allow_files(root)
        if missing_allow:
            print(
                "输入缺失，结论不可信：豁免名单指向的文件不存在：" + ", ".join(missing_allow),
                file=sys.stderr,
            )
            return 2

    try:
        hits = scan(root)
    except _InputError as exc:
        print(f"输入缺失，结论不可信：{exc}", file=sys.stderr)
        return 2

    if hits:
        print(
            f"MGR_ 前缀字面量出现在 {len(hits)} 处"
            "（只允许在 constants.py / manager_symbol.py / manager_code.py / productIdentity.ts）："
        )
        for rel, lineno, line in hits:
            print(f"  {rel}:{lineno}: {line}")
        return 1

    if args.report:
        print("--report: 无命中（MGR_ 前缀字面量未出现在归一处之外）")
    else:
        print("OK: 经理 `MGR_` 前缀字面量只在唯一归一处出现")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
