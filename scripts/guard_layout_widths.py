#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""守卫：禁止在前端容器 / 弹窗上写死布局宽度字面量。

管两件事
--------
1. **容器宽度**（1280px / 1400px）。内容列宽度一度以 ``max-width: 1280px`` 硬编码散落
   9 个文件（13 处），外壳另有一套 ``1400px`` 散落 4 处；两档并存且无单一来源，直接
   后果是「探市页页头（壳）与内容区（内容列）左右边缘错开 60px」，而这类漂移此前没有
   任何自动化拦截（issue #1506）。

   #1506 已把两档收口为 CSS 令牌 ``--layout-content-width`` / ``--layout-shell-width``
   （定义在 ``frontend/src/style/colors.css``，见 frontend/design.md §Viewport）；
   #1548 进一步把两档**收敛为一档 1400px**（内容列 1280 → 1400，60px 错位消失）。

2. **弹窗宽度**（``<el-dialog width="NNNpx">``）。2026-11-30 普查：45 个弹窗用了
   300/400/420/440/460/480/520/560/600/620/640/680/720/800 十四个互不相干的数字，
   同一个「短确认」（删除账户 400 / 删除持仓 420 / 移除自选 400）在三个页面是三种宽度。
   现收口为四档令牌 ``--dialog-width-confirm/compact/form/wide``（``colors.css``，
   规范 ``docs/design/account-dialog-form.md`` §3）。本守卫防止回潮：任何新的
   ``width="520px"`` 都会在 CI 变红。

   为什么必须**块级**扫描：``<el-dialog`` 的属性常常每行一个，逐行正则只能看到
   ``width="520px"`` 那一行、看不到自己属于哪个标签，就会把普通 div 的宽度也一起误伤。
   这里先切出整个开标签，再在标签内找 width —— 既不误伤，也不会漏掉跨行写法。

用法
----
    python scripts/guard_layout_widths.py                 # 扫描 frontend/src 全量
    python scripts/guard_layout_widths.py a.vue b.scss    # 只扫指定文件（CI/CD 场景）

退出码：0 = 通过；1 = 命中栅栏。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = REPO_ROOT / "frontend" / "src"
SCAN_SUFFIXES = {".vue", ".css", ".scss", ".sass", ".ts", ".tsx", ".js", ".jsx"}

# 令牌定义处允许出现字面量（否则守卫会拦住自己的来源）
TOKEN_DEFINITION_FILE = Path("frontend/src/style/colors.css")

# 受管的外观布局宽度：新增的值必须先在 colors.css 定义同名令牌再来这里登记，
# 否则这道守卫形同虚设（写死别的数字照样能绕过去）。
# 1280 自 #1548 起已不再是任何令牌的取值（两档收敛为 1400），但**保留在受管列表**中：
# 它是需要拦截的历史字面量，防止有人把内容列写回 1280px 而绕过令牌。
MANAGED_WIDTHS = ("1280", "1400")

CSS_WIDTH_RE = re.compile(
    r"(?<![-\w])(?:max-width|min-width|width)\s*:\s*(?:%s)px\b" % "|".join(MANAGED_WIDTHS)
)
TAILWIND_ARBITRARY_RE = re.compile(
    r"(?<![-\w])(?:max-w|min-w|w)-\[(?:%s)px\]" % "|".join(MANAGED_WIDTHS)
)

# 弹窗开标签（多行属性），属性值可能带任意引号嵌套：width="520px" / :width="'520px'"
DIALOG_TAG_RE = re.compile(r"<el-dialog\b[^>]*>", re.S)
DIALOG_WIDTH_ATTR_RE = re.compile(r"""(?:^|\s):?width\s*=\s*(?:"([^"]*)"|'([^']*)')""")
NUMERIC_WIDTH_RE = re.compile(r"\d+(?:px)?$")

SKIP_MARKER = "layout-width-allow"
# 弹窗专用豁免：写在开标签内（或 width 同行）。目前 0 处使用——两处非 px 宽度
# （40vw / 表达式）本来就不命中，标记只留给将来「宽度确实不由内容决定」的弹窗。
DIALOG_SKIP_MARKER = "dialog-width-allow"


def _iter_files(targets: list[str]) -> list[Path]:
    if targets:
        files: list[Path] = []
        for raw in targets:
            p = Path(raw)
            if not p.is_absolute():
                p = REPO_ROOT / p
            if p.suffix in SCAN_SUFFIXES and p.is_file():
                files.append(p)
        return files

    if not DEFAULT_ROOT.is_dir():
        return []
    return [
        p
        for p in DEFAULT_ROOT.rglob("*")
        if p.is_file() and p.suffix in SCAN_SUFFIXES and "node_modules" not in p.parts
    ]


def _scan(path: Path) -> list[tuple[int, str]]:
    hits: list[tuple[int, str]] = []
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return hits

    for lineno, line in enumerate(text.splitlines(), start=1):
        if SKIP_MARKER in line:
            continue
        for pattern in (CSS_WIDTH_RE, TAILWIND_ARBITRARY_RE):
            if pattern.search(line):
                hits.append((lineno, line.strip()))
                break

    hits.extend(_scan_dialog_widths(text))
    return hits


def _scan_dialog_widths(text: str) -> list[tuple[int, str]]:
    """块级扫描 ``<el-dialog>`` 的 width 字面量（属性常跨行，逐行扫描会漏）。"""
    hits: list[tuple[int, str]] = []
    for tag_match in DIALOG_TAG_RE.finditer(text):
        tag = tag_match.group(0)
        if DIALOG_SKIP_MARKER in tag or SKIP_MARKER in tag:
            continue
        for attr in DIALOG_WIDTH_ATTR_RE.finditer(tag):
            value = (attr.group(1) if attr.group(1) is not None else attr.group(2) or "").strip()
            # 剥掉 :width="'520px'" 这层内层引号
            value = value.strip("'\"").strip()
            if not NUMERIC_WIDTH_RE.fullmatch(value):
                continue  # var(--…) / 100% / 40vw / 表达式：合法
            offset = tag_match.start() + attr.start()
            lineno = text.count("\n", 0, offset) + 1
            line = text[text.rfind("\n", 0, offset) + 1 : text.find("\n", offset)]
            hits.append((lineno, line.strip()))
    return hits


def main(argv: list[str]) -> int:
    targets = [a for a in argv if not a.startswith("-")]
    files = _iter_files(targets)

    if not files:
        print("OK: 未发现待扫描的前端样式文件")
        return 0

    violations: dict[str, list[tuple[int, str]]] = {}
    for path in files:
        try:
            rel = path.relative_to(REPO_ROOT).as_posix()
        except ValueError:
            rel = str(path)
        if rel == TOKEN_DEFINITION_FILE.as_posix():
            continue  # 令牌定义处：允许出现字面量
        hits = _scan(path)
        if hits:
            violations[rel] = hits

    if not violations:
        print(
            "OK: 无写死的容器宽度字面量（受管宽度：%s px），"
            "弹窗宽度全部走 --dialog-width-* 令牌" % " / ".join(MANAGED_WIDTHS)
        )
        return 0

    print(
        "ERROR: 检测到写死的宽度字面量：\n"
        "  - 容器：改用布局令牌 --layout-content-width / --layout-shell-width\n"
        "  - 弹窗：改用 --dialog-width-confirm / compact / form / wide 四档\n"
        "    （判据见 docs/design/account-dialog-form.md §3.1，按内容选档，不新增数字）",
        file=sys.stderr,
    )
    for rel in sorted(violations):
        for lineno, line in violations[rel]:
            print("  %s:%d  %s" % (rel, lineno, line), file=sys.stderr)
    print(
        "\n      令牌定义：frontend/src/style/colors.css\n"
        "      规范：frontend/design.md §Viewport「容器宽度单一来源」、\n"
        "            docs/design/account-dialog-form.md §3「弹窗宽度档位」\n"
        "      确需例外：容器同行加注释 %s；弹窗在开标签内加 %s 并说明理由"
        % (SKIP_MARKER, DIALOG_SKIP_MARKER),
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
