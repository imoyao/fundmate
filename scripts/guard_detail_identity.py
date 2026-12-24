#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""守卫：详情页正文不得复述页头已给出的「身份」（名称 / 品类）。

WHY
---
用户 2026-12-17 实测基金经理详情页：「杨宗昌」在页头大字 + 卡片身份行各出现一次；
推广到全品类后确认两处同类违规：指数资料卡的「指数名称 profile.name」（= 页头标题）、
场内行情卡的「品类 assetTypeLabel(asset_type)」（= 页头副标）。

判据（设计 §7.8，全品类统一，不是逐页补丁）
------------------------------------------------
身份三元组 = 显示名称 / 品类标签 / 代码：
- 显示名称只在 PageHeaderBar.headerTitle 出现；
- 品类标签只在 PageHeaderBar.headerSubtitle 出现；
- 代码只在 ProductIdentityCard 出现（组合/经理按 §2.6 隐藏）。

正文 CardBlock 里出现 `<dt>名称|品类|指数名称|基金名称|股票名称|组合名称</dt>`
且同一 `<div class="facts-grid__cell">` 内绑定 `profile.name` / `assetTypeLabel(...)` 即命中。
细粒度属性（基金类型 / 基金公司 / 机构 / 产品类型 / 市场 / 币种）**有意放行**——
它们与页头一级 asset_type 不同值、不同层级。

用法
----
    python scripts/guard_detail_identity.py              # 扫描（CI）
    python scripts/guard_detail_identity.py a.vue        # 只扫指定文件（回归样本）
退出码：0 通过；1 命中栅栏；2 拿不到输入（结论不可信，不得当通过）。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DETAIL_ROOT = REPO_ROOT / "frontend" / "src" / "views" / "product"
SKIP_MARKER = "identity-allow"

# dt 文案：身份标签（不含「基金类型/基金公司」等细粒度属性）
IDENTITY_DT_RE = re.compile(
    r"<dt[^>]*>\s*(?:指数名称|基金名称|股票名称|组合名称|名称|品类)\s*</dt>",
    re.IGNORECASE,
)
# 同一格里绑定页头同源值
SOURCE_VALUE_RE = re.compile(r"profile\.name|assetTypeLabel\s*\(")
# 只取每个 facts-grid cell 的块（dt 与 dd 必须同格才算，避免跨格误判）
CELL_RE = re.compile(r'<div\b[^>]*class="[^"]*facts-grid__cell[^"]*"[^>]*>(.*?)</div>', re.DOTALL)


def _is_detail_page(path: Path) -> bool:
    if DETAIL_ROOT.resolve() in path.resolve().parents:
        return True
    parts = path.parts
    return any(
        parts[i] == "views" and parts[i + 1] == "product"
        for i in range(len(parts) - 1)
    )


def _first_lineno(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def scan_file(path: Path) -> list[int]:
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return []
    if not _is_detail_page(path):
        return []

    hits: list[int] = []
    for cell in CELL_RE.finditer(text):
        block = cell.group(1)
        if not IDENTITY_DT_RE.search(block):
            continue
        if not SOURCE_VALUE_RE.search(block):
            continue
        line_start = cell.start()
        snippet = text[line_start : line_start + 400]
        if SKIP_MARKER in snippet:
            continue
        hits.append(_first_lineno(text, cell.start()))
    return hits


def main(argv: list[str]) -> int:
    args = argv[1:]
    if args:
        files: list[Path] = []
        for raw in args:
            p = Path(raw)
            if not p.is_absolute():
                p = REPO_ROOT / p
            if p.suffix == ".vue" and p.is_file():
                files.append(p)
            else:
                print(f"[身份去重守卫] 输入不是有效 .vue 文件：{raw}", file=sys.stderr)
                return 2
        if not files:
            print("[身份去重守卫] 未拿到任何输入文件，结论不可信", file=sys.stderr)
            return 2
    else:
        if not DETAIL_ROOT.is_dir():
            print(f"[身份去重守卫] 扫描目录不存在：{DETAIL_ROOT}", file=sys.stderr)
            return 2
        files = [p for p in DETAIL_ROOT.rglob("*.vue") if p.is_file()]

    hits: list[tuple[Path, int]] = []
    for path in files:
        for lineno in scan_file(path):
            hits.append((path, lineno))

    if hits:
        for path, lineno in hits:
            try:
                rel = path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
            except ValueError:
                rel = str(path)
            print(f"[身份去重守卫] {rel}:{lineno} 正文复述页头身份（名称/品类）")
        print("  身份只在页头给出（design.md §7.8）：删该格，或加 identity-allow 注释说明理由")
        return 1

    print(f"[身份去重守卫] 扫描 {len(files)} 个详情页组件，无身份复述。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
