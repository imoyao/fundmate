#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""守卫：场外基金 `OF.` 前缀只允许在**一个剥离入口**出现（源 #1864）。

WHY
---
owner 2026-12-21 问「别的软件都有 OF 前缀，我们要不要加」，同轮追问
「一会有一会没有的其实很消耗维护精力」。结论（已落 D35 / D36，不是新拍板）：
**库内永远是裸 6 位码，前缀只在「用户输入 / 外部源入参」这一个边界剥一次**。

但存量里这个前缀被**四处各剥一遍**（`product_trend`、`trade_timeline_values`、
前端 `externalLinks`），而唯一的归一入口 `strip_exchange_prefix` 反而**不认** `OF.`
——于是同一个 `OF.004369` 从别的入口进来会原样落库，只有审计脚本才抓得到。
这就是「有时有时没有」的机制成因：不是缺前缀，是**剥前缀的判据有 N 份**。

判据
----
1. `startswith('OF.')` / `startswith("OF.")` / `'OF.' +` 这类**字面量前缀判断**只允许
   出现在 `_ALLOW_FILES` 里的剥离入口（`core/symbol_utils.py` 与前端
   `utils/externalLinks.ts`——后者是展示层，不写库）；
2. **任一仓库文件都不许把 `OF.` 拼进存储值**（`'OF.' + code` / `` `OF.${code}` ``）
   ——那是把外部形态写回库里的写法；
3. 上述豁免文件本身必须在（文件不存在即红：豁免名单不能藏污纳垢）。

用法
----
    python scripts/guard_of_prefix.py            # 校验
    python scripts/guard_of_prefix.py --report    # 只打印命中

行内豁免：该行写 `of-prefix-allow` 即跳过（**仅限讲机制本身 / 反例清单**，同
`guard_inline_formula_copy.py` 的 `formula-copy-allow`；用于 docstring 里引用旧写法）。

退出码：0 = 通过；1 = 命中；2 = 拿不到输入（结论不可信，不得当成通过）。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

#: 允许出现 `OF.` 字面量前缀判断的文件（**只有这两个**）：
#: - `core/symbol_utils.py`：归一入口 `strip_exchange_prefix`（唯一剥离点）；
#: - `utils/externalLinks.ts`：前端展示层拼第三方外链（不写库，且它不拼 `OF.` 进 symbol）。
_ALLOW_FILES = {
    "backend/app/core/symbol_utils.py",
    "frontend/src/utils/externalLinks.ts",
}

#: 字面量前缀判断：`startswith('OF.')` / `startswith("OF.")` / `'OF.' +` / `` `OF.${x}` ``
_PREFIX_CHECK_RE = re.compile(r"""startswith\(\s*['"]OF\.['"]\s*\)|['"]OF\.['"]\s*\+""")
_TEMPLATE_CONCAT_RE = re.compile(r"`OF\.\$\{")

#: 扫描范围与后缀（只扫源码，不扫文档/测试/生成物）
_SCAN_DIRS = ("backend/app", "frontend/src", "scripts")
_SUFFIXES = (".py", ".ts", ".vue", ".tsx", ".mjs")
_SKIP_PARTS = ("node_modules", "__pycache__", ".venv", "dist")
#: 守卫自己讲机制、举反例，不算命中（同 `guard_inline_formula_copy` 的 `formula-copy-allow`）
_SELF = "scripts/guard_of_prefix.py"


def _iter_files(root: Path):
    for rel_dir in _SCAN_DIRS:
        base = root / rel_dir
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or path.suffix not in _SUFFIXES:
                continue
            if any(part in _SKIP_PARTS for part in path.parts):
                continue
            if "__tests__" in path.parts or path.name.endswith((".spec.ts", ".test.js")):
                continue
            if path.relative_to(root).as_posix() == _SELF:
                continue
            yield path


def scan(root: Path) -> list[tuple[str, int, str]]:
    hits: list[tuple[str, int, str]] = []
    for path in _iter_files(root):
        rel = path.relative_to(root).as_posix()
        allowed = rel in _ALLOW_FILES
        text = path.read_text(encoding="utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), 1):
            stripped = line.lstrip()
            if stripped.startswith("#") or stripped.startswith("*"):
                continue  # 注释里讲机制/举反例不算
            if "of-prefix-allow" in line:
                continue  # 行内豁免：讲机制本身 / 反例清单
            if _TEMPLATE_CONCAT_RE.search(line) or (
                not allowed and _PREFIX_CHECK_RE.search(line)
            ):
                hits.append((rel, lineno, line.strip()[:120]))
    return hits


def check_allow_files(root: Path) -> list[str]:
    return [rel for rel in sorted(_ALLOW_FILES) if not (root / rel).is_file()]


def main() -> int:
    parser = argparse.ArgumentParser(description="OF. 前缀只允许在唯一剥离入口出现")
    parser.add_argument("--report", action="store_true", help="只打印命中")
    parser.add_argument("--root", default=str(REPO_ROOT), help="仓库根（回归网注入临时目录用）")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    if not (root / "backend" / "app").is_dir():
        print("找不到 backend/app，结论不可信", file=sys.stderr)
        return 2

    missing = check_allow_files(root)
    hits = scan(root)
    if missing:
        print("豁免文件不存在（豁免名单必须指向真实剥离入口）：" + ", ".join(missing), file=sys.stderr)
        return 1

    if hits:
        print(f"OF. 前缀出现在 {len(hits)} 处（只允许在 core/symbol_utils.py 剥一次）：")
        for rel, lineno, line in hits:
            print(f"  {rel}:{lineno}: {line}")
        return 1
    print("OK: 场外 `OF.` 前缀只在唯一剥离入口出现")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
