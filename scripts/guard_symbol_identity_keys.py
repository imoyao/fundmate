#!/usr/bin/env python
"""守卫：按 symbol 分组必须用**身份键**，不许读字面量（D193）。

## 这条规矩治的是什么

同一只标的在库里可以有多种写法（`001937` / `SZ001937` / `sz001937`）。凡「把流水按
标的归堆」的地方——FIFO 配对队列、账外净额分组、分红↔扣税配对、策略诊断、挂接检测——
按字面量分组就会把同一只劈成两堆：卖出找不到买入（记成「未配对」）、同一产品在列表里
出现两行、同一轮的盈亏被拆成两半。真库实测：461 个身份键里 **19 个存在多写法**。

判据只认一条：**身份键 = `core.symbol_utils.transaction_identity(txn)`**
（先读落库的 `symbol_norm`，缺失才现算 `symbol_identity`）。定义在那一处，
别处照抄一遍就会漂移——本守卫拦的就是「照抄」。

## 判据（结构，不是关键词）

一行同时满足三条即判红：

1. 取了**字面量** symbol：`.symbol`（属性）或 `getattr(..., 'symbol'`；
2. 处在**分组语境**：`key = (` / `setdefault(` / `grouped[` / `defaultdict(` / `.add(`；
3. 该行**没有**出现 `symbol_norm` / `transaction_identity` / `symbol_key`。

## 白名单只收「不是流水」或「拿不到身份」的站点，且必须写理由

- 对象是**持仓 / 自选 / 名录行**：写入侧已按 venue 落规范形态，字面量即身份；
- 对象是**持久化过的用户选择**（如红利税确认表）或**缺 `asset_type` 列的表**：
  切身份键要动数据或加列，属另一件事，已在 D193 记录。

理由为空或明显敷衍（少于 6 字）直接判红——白名单不是垃圾桶。

## 用法

    python scripts/guard_symbol_identity_keys.py            # 判据（阻断）
    python scripts/guard_symbol_identity_keys.py --report   # 只报告命中，不判红
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCAN_ROOT = REPO_ROOT / "backend" / "app" / "services"

_LITERAL = re.compile(r"(\.symbol\b|getattr\([^)]*'symbol')")
#: 分组语境。`key\s*=` 必须在内 —— 原始缺陷就是 `key = getattr(txn, 'symbol', ...)`
#: 这种**不带括号**的单行赋值；只认 `key = (` 会把它整条漏掉（实测探针 MISSED 过）。
_GROUPING = re.compile(r"(\bkey\s*=|setdefault\(|grouped\[|defaultdict\(|\.add\()")
_IDENTITY = re.compile(r"(symbol_norm|transaction_identity|symbol_key)")

#: 白名单：相对仓库根的路径 → 理由（≥6 字，说清为什么不切）。
#: 新增条目必须先回答「这个对象是流水吗？拿得到 asset_type 吗？」——答不上就别加。
ALLOW: dict[str, str] = {
    "backend/app/services/asset/asset_metadata.py": "对象是证券名录行（securities），symbol 已是规范形态，非流水",
    "backend/app/services/dividend/dividend_tax_scan.py": (
        "仅 ack_key 一行：用户「这笔无税」的确认已按字面量持久化在 dividend_tax_acks 表，"
        "切身份键需数据迁移（另立单）；分红↔扣税配对本身已用 transaction_identity"
    ),
    "backend/app/services/importer/nav_fill.py": "对象是待补净值的导入记录（写入前），symbol 尚未落库归一",
    "backend/app/services/importer/orchestrator_commit.py": "对象是待导入记录集合（写入前），用途是按代码批量取净值",
    "backend/app/services/notification/notification_context.py": "对象是自选提醒行（watchlist_alert），symbol 已是规范形态",
    "backend/app/services/reconciliation/reconciliation_service.py": (
        "对账差异行（reconciliation_discrepancies）表上没有 asset_type / venue 列，"
        "无法判身份；升级需加列（D193 已知边界）"
    ),
    "backend/app/services/watchlist_display/batch.py": "对象是持仓 / 自选行，symbol 已按 venue 落规范形态",
    "backend/app/services/watchlist/watchlist_service.py": "对象是持仓行，symbol 已按 venue 落规范形态",
}


def _strip_comment(line: str) -> str:
    """去掉行尾注释（避免文档里举例的写法被当成代码）。"""
    idx = line.find("#")
    return line if idx < 0 else line[:idx]


def scan() -> list[tuple[str, int, str]]:
    hits: list[tuple[str, int, str]] = []
    if not SCAN_ROOT.is_dir():
        raise SystemExit(
            f"✖ 拿不到输入：{SCAN_ROOT} 不存在 —— 本轮结论不可信，不得当成通过"
        )
    for path in sorted(SCAN_ROOT.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        try:
            rel = path.relative_to(REPO_ROOT).as_posix()
        except ValueError:  # 探针把 SCAN_ROOT 指到临时目录时，不要连报告都崩掉
            rel = path.as_posix()
        if rel in ALLOW:
            continue
        for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            line = _strip_comment(raw)
            if not _LITERAL.search(line):
                continue
            # `sort(key=...)` 是排序键不是分组键：同一标的的两种写法排在相邻位置无害，
            # 拦它会逼人给排序加白名单，最后白名单变成垃圾桶。
            if "sort(key=" in line or "sorted(key=" in line:
                continue
            if not _GROUPING.search(line):
                continue
            if _IDENTITY.search(line):
                continue
            hits.append((rel, lineno, raw.strip()))
    return hits


def check_allow_reasons() -> list[str]:
    """白名单自检：理由必须真的写了（不许空串、不许糊弄）。"""
    bad = []
    for rel, reason in ALLOW.items():
        if len(reason.strip()) < 6:
            bad.append(f"{rel}: 理由过短（{reason!r}）")
        if not (REPO_ROOT / rel).exists():
            bad.append(f"{rel}: 文件不存在（白名单是垃圾桶条目，请删）")
    return bad


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="按 symbol 分组必须用身份键（D193）")
    ap.add_argument("--report", action="store_true", help="只报告，不判红")
    args = ap.parse_args(argv)

    reason_problems = check_allow_reasons()
    hits = scan()

    if args.report:
        print(f"命中 {len(hits)} 处（报告模式，不影响退出码）：")
        for rel, lineno, text in hits:
            print(f"  {rel}:{lineno}  {text[:110]}")
        for p in reason_problems:
            print(f"  ⚠️ 白名单问题：{p}")
        return 0

    if reason_problems:
        print("✖ 白名单自检失败：")
        for p in reason_problems:
            print(f"  · {p}")
        return 1

    if hits:
        print(
            "✖ 这些地方按 symbol 字面量分组了 —— 必须改用 transaction_identity(txn)（D193）："
        )
        for rel, lineno, text in hits:
            print(f"  {rel}:{lineno}  {text[:110]}")
        print(
            "\n  判据：身份键 = core/symbol_utils.transaction_identity（先读 symbol_norm，缺失现算）。"
            "\n  同一只标的的写法变体（001937 / SZ001937）按字面量分组会被劈成两份："
            "\n  卖出配不到买入、同一产品出现两行、盈亏被拆两半。"
            "\n  确实不该切（对象不是流水 / 拿不到 asset_type）时，登记进本脚本 ALLOW 并写清理由。"
        )
        return 1

    print(
        f"OK: 按 symbol 的流水分组均走身份键（扫描 {SCAN_ROOT.relative_to(REPO_ROOT).as_posix()}，"
        f"白名单 {len(ALLOW)} 条）"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
