#!/usr/bin/env python3
"""守卫：导入页 UI 档位基线（按钮 size / em 字号 / el-button 高度覆盖）。

背景（docs/design/import-ui-unification.md，P4 §2.4）
----------------------------------------------------
``import``（对账单导入）与 ``mcp-import``（连接器流水导入）两套页面各自演化：

1. **按钮档位**：设计只允许两档——行动区 40px（``size="large"``）/ 工具条 32px
   （``size="default"``）。``size="small"``（24px）是违规档，存量 70+ 处基线只减
   不增；新增一律挂 PR。
2. **em 字号**：``px`` 字号已被 stylelint 全局禁（#2323），``em`` 是放行口子。
   存量 3 处是「圆点符号 / 连接线 / 箭头」的相对缩放惯用法（非字阶债），同样
   基线零增长；清理时随组件改动自然消化。
3. **el-button 高度覆盖**：页面 CSS 直接写 ``height`` / ``min-height`` 覆盖
   ``.el-button`` 会让 size 语义失效（同排 24px 与 40px 并排的根因之一），基线
   只减不增。

为什么是「只减不增」而不是 service-size 那种逐项相等：这两类计数的清理发生在
无关 UI 改动里（随手把一个按钮升档），逐项相等会逼着每次顺手清理都同步改基线；
只增拦截已足够防回潮，变瘦时脚本会打印提示但不拦。

用法
----
    python scripts/guard_import_ui.py            # 全量扫描两套导入页
    python scripts/guard_import_ui.py --report   # 打印当前计数 + 回写基线 JSON
    python scripts/guard_import_ui.py file.vue   # 只扫指定文件

退出码：0 = 通过；1 = 命中栅栏（计数超出基线）。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCAN_DIRS = [
    REPO_ROOT / "frontend" / "src" / "views" / "asset" / "investment" / "import",
    REPO_ROOT / "frontend" / "src" / "views" / "asset" / "investment" / "mcp-import",
]
BASELINE_PATH = REPO_ROOT / "scripts" / "import-ui-baseline.json"
SCAN_SUFFIXES = {".vue", ".ts"}

# R1：违规按钮档（24px）。`large` / `default` 是合法两档，不在扫描范围。
# 只抓 el-button 开标签内的 size="small"（二期收窄）：el-tag / el-table /
# el-input / el-select / el-date-picker / SegmentedControl 的 small 是表格行
# 密度语义（20px 紧凑标签、单元格输入框等），不是按钮档位债——早期字符串
# 正则把它们误计入基线（84 处里按钮只占 48），口径修正后移出扫描。
SMALL_SIZE_RE = re.compile(r"size=[\"']small[\"']")


def _iter_button_open_tags(text: str):
    """逐个产出 ``<el-button …>`` 开标签全文。

    不用 ``<el-button\\b[^>]*>``：开标签属性值里可以出现 ``>``（如
    ``v-if=\"rows.length > 1\"``），裸 ``[^>]*`` 会在那里提前截断，把
    size 属性漏在匹配段之外（守卫盲区）。这里逐字符扫描、跳过引号内的
    ``>``，只认真正的标签收口。
    """
    for m in re.finditer(r"<el-button\b", text):
        i = m.end()
        quote = None
        while i < len(text):
            ch = text[i]
            if quote:
                if ch == quote:
                    quote = None
            elif ch in ("\"", "'"):
                quote = ch
            elif ch == ">":
                yield text[m.start() : i + 1]
                break
            i += 1

# R2：em 字号（px 已由 stylelint 全局禁，rem/% 是全仓放行惯用法不重复管）
EM_FONT_RE = re.compile(r"font-size\s*:\s*[0-9]+(?:\.[0-9]+)?em\b")

# R3：el-button 选择器规则块里的高度覆盖。CSS 规则块以 `}` 收口、嵌套场景
# （:deep 等）以第一个 `}` 结束也够用——我们只数出现与否，不做精确解析。
SELECTOR_BTN_RE = re.compile(r"^[^{}\n]*\.el-button[^{}\n]*\{")
HEIGHT_DECL_RE = re.compile(r"(?<![-\w])(?:min-height|max-height|height)\s*:")


def _scan_file(path: Path) -> dict[str, int]:
    text = path.read_text(encoding="utf-8", errors="replace")
    metrics = {
        "small": sum(
            1 for tag in _iter_button_open_tags(text) if SMALL_SIZE_RE.search(tag)
        ),
        "em_font": len(EM_FONT_RE.findall(text)),
        "btn_height": 0,
    }
    # R3 需要看「选择器 → 声明块」的归属，逐行配对：选择器行进入待判状态，
    # 在块收口（第一次遇到 `}`）前出现高度声明即计数。
    in_btn_rule = False
    for line in text.splitlines():
        stripped = line.strip()
        if in_btn_rule:
            if HEIGHT_DECL_RE.search(stripped):
                metrics["btn_height"] += 1
                in_btn_rule = False
                continue
            if "}" in stripped:
                in_btn_rule = False
            continue
        if SELECTOR_BTN_RE.match(stripped):
            in_btn_rule = True
    return metrics


def _scan_all(files: list[Path] | None) -> dict[str, dict[str, int]]:
    if files:
        paths = files
    else:
        paths = [
            p
            for d in SCAN_DIRS
            for p in sorted(d.rglob("*"))
            if p.suffix in SCAN_SUFFIXES
        ]
    # 键一律 posix 形态：基线 JSON 在 Windows 本地采集、CI（Linux）比对，
    # 反斜杠键会让两端永远对不上。
    return {p.relative_to(REPO_ROOT).as_posix(): _scan_file(p) for p in paths}


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:  # pragma: no cover - 老解释器无此方法
        pass

    parser = argparse.ArgumentParser(description="导入页 UI 档位基线守卫")
    parser.add_argument(
        "files",
        nargs="*",
        type=Path,
        help="只扫指定文件（相对或绝对路径均可）",
    )
    parser.add_argument(
        "--report",
        action="store_true",
        help="打印当前计数并把基线 JSON 回写为当前值",
    )
    args = parser.parse_args(argv)

    files = [f if f.is_absolute() else REPO_ROOT / f for f in args.files]
    current = _scan_all(files or None)

    if args.report:
        baseline = {"version": 1, "files": current}
        BASELINE_PATH.write_text(
            json.dumps(baseline, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        total = {
            k: sum(m[k] for m in current.values())
            for k in ("small", "em_font", "btn_height")
        }
        print(f"基线已回写 {BASELINE_PATH}；合计 {total}")
        return 0

    if not BASELINE_PATH.exists():
        print(f"[FAIL] 基线缺失：{BASELINE_PATH}（先跑 --report 采集）")
        return 1

    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))["files"]
    violations: list[str] = []
    shrunk: list[str] = []

    for rel, metrics in current.items():
        old = baseline.get(rel)
        if old is None:
            exceeded = {k: v for k, v in metrics.items() if v > 0}
            if exceeded:
                violations.append(f"{rel} 基线无此文件却已有违规计数 {exceeded}")
            continue
        for key in ("small", "em_font", "btn_height"):
            if metrics[key] > old.get(key, 0):
                violations.append(
                    f"{rel} {key}: {metrics[key]} > 基线 {old.get(key, 0)}（新增违规）"
                )
            elif metrics[key] < old.get(key, 0):
                shrunk.append(f"{rel} {key}: {old.get(key, 0)} → {metrics[key]}")

    for rel in baseline:
        if rel not in current:
            violations.append(f"基线中的文件已不存在：{rel}（用 --report 回写）")

    if shrunk:
        print("[hint] 计数已下降（不拦，建议 --report 收紧基线）：")
        for line in shrunk:
            print(f"  - {line}")

    if violations:
        print(f"[FAIL] 导入页 UI 档位基线命中 {len(violations)} 处：")
        for line in violations:
            print(f"  - {line}")
        return 1

    print(f"[OK] 导入页 UI 档位基线通过（{len(current)} 文件）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
