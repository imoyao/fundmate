#!/usr/bin/env python3
"""守卫：全站按钮圆角只有一个来源 ``--radius-button``，禁止页面级覆写。

WHY
---
2026-12-25 owner 拍板「对账中心也不要例外，直接统一；没有理由的例外肯定就是有问题的」。
此前对账中心靠 ``reconButtons.scss`` 把作用域内 `.el-button` 覆写成胶囊，而全站
Button 规范仍是 6px——同一动作在不同页面两种形状，却没有 CI 栅栏：规范写在
design.md 里，下一次「这个页面特殊一下」仍然只改一行 CSS 就能绕过。

本守卫把设计决策钉成阻断判据，三条不变量：

- ``RULE el-override``：非全局基线文件（``style/theme.scss``）不得对 ``.el-button``
  及其尺寸变体声明 ``border-radius``（页面级局部覆写一律红，连写
  ``var(--radius-button)`` 也不许——基线已统一，重复声明只会让下一轮漂移）。
- ``RULE btn-radius``：按钮类选择器（``*-btn`` / ``*-button`` / ``.btn-*``）的
  ``border-radius`` 必须消费 ``var(--radius-button)``；字面量（6px / 9999px / 50%）
  或换用别的令牌（``--radius-xs`` / ``--radius-sm`` / ``--radius-pill``）一律红。
- ``RULE base-shadow``：非 ``style/design-tokens.css`` 与 ``style/theme.scss`` 不得
  重定义 ``--radius-button`` / ``--el-border-radius-base`` / ``--el-tag-border-radius``
  ——在页面容器上改基座变量同样能悄悄分叉，且不出现 ``border-radius`` 字样。

判据边界（写下来免得下一个人以为是漏判）：
- 复用 ``guard_control_clip`` 的正文配对解析器：``@media`` / SCSS 嵌套不会串选择器，
  ``_decls`` 只看当前规则层的声明，嵌套子块不误算到父选择器上；``.vue`` 只取
  ``<style>`` 段并保持行号对齐。
- 只管样式声明块，不扫 ``<template>`` 内联 ``:style``（内联样式另由
  ``guard_style_nesting`` 与静态审计覆盖）。
- 信息块 / 卡片 / 输入框 / tag 等非按钮元素不拦；消费 ``var(--radius-button)``
  的按钮类放行（形状仍由唯一令牌决定）。
- 行内豁免：在命中规则块内写 ``button-radius-allow: 理由``（无理由不算豁免）。
  豁免应配 design.md 决策记录，不能当默认值。

用法
----
    python scripts/guard_button_radius.py                 # 扫描 frontend/src 全量
    python scripts/guard_button_radius.py a.vue b.scss     # 只扫指定文件（合成样例）

退出码：0 = 通过；1 = 命中栅栏；>1 = 脚本自身崩溃。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from guard_control_clip import _decls, _extract_style_text, _strip_comments

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = REPO_ROOT / "frontend" / "src"
SCAN_SUFFIXES = {".vue", ".css", ".scss", ".sass"}
SKIP_MARKER = "button-radius-allow"
BASE_FILES = {
    "style/theme.scss",
    "style/design-tokens.css",
    "style/element-plus.scss",  # 输入/下拉读取者自带 --el-border-radius-base 覆盖，不随按钮改形
}

CLASS_TOKEN_RE = re.compile(r"\.([A-Za-z_][\w-]*)")
BTN_CLASS_RE = re.compile(
    r"^(?:btn|button)(?:[-_A-Z][A-Za-z0-9-]*)?$|.*(?:-btn|-button)$",
    re.IGNORECASE,
)
RADIUS_BUTTON_RE = re.compile(r"^var\(\s*--radius-button\s*\)$")
BASE_VAR_RE = re.compile(
    r"^--(?:radius-button|el-border-radius-base|el-tag-border-radius)$"
)

HINTS = {
    "el-override": "禁止页面/组件级覆写 .el-button 圆角：全站按钮形状唯一来源是 "
    "--radius-button（style/theme.scss 基线），删除局部 border-radius 声明",
    "btn-radius": "按钮圆角必须写 border-radius: var(--radius-button)，"
    "不得自造字面量或换用其它令牌",
    "base-shadow": "禁止在页面/组件内重定义按钮圆角基座变量；"
    "形状只在 style/design-tokens.css 与 style/theme.scss 定义",
}


def _button_kind(selector: str) -> tuple[bool, bool]:
    """返回 (是否命中 .el-button 家族, 是否命中其它按钮类名)。"""
    classes = [
        c
        for c in CLASS_TOKEN_RE.findall(selector)
        if not c.startswith(("webkit-", "moz-"))
    ]
    is_el = any(c == "el-button" or c.startswith("el-button-") for c in classes)
    is_btn = any(BTN_CLASS_RE.fullmatch(c) for c in classes)
    return is_el, is_btn


def _has_allow(raw_block: str) -> bool:
    """豁免须带理由：``button-radius-allow: 理由``；裸标记不算。"""
    return (
        re.search(rf"{re.escape(SKIP_MARKER)}\s*:\s*\S+", raw_block, re.IGNORECASE)
        is not None
    )


def _iter_rules(text: str):
    """递归产出 (完整选择器, 自身声明体, body 起始偏移, body 结束偏移)。

    ``guard_control_clip.iter_css_blocks`` 只产顶层块，SCSS 嵌套子块会被漏判；
    对账中心旧覆写 ``.recon-workbench-page { .el-button { ... } }`` 正是这种形态。
    这里对子块递归并拼出完整选择器（``&`` 替换为父选择器），位置按绝对偏移计算。
    """

    def walk(seg: str, base: int, parent: str):
        i, n, sel_start = 0, len(seg), None
        while i < n:
            ch = seg[i]
            if sel_start is None and not ch.isspace() and ch not in "{}":
                sel_start = i
            if ch == "{":
                selector = seg[sel_start:i].strip() if sel_start is not None else ""
                depth, j = 1, i + 1
                while j < n and depth:
                    if seg[j] == "{":
                        depth += 1
                    elif seg[j] == "}":
                        depth -= 1
                    j += 1
                body = seg[i + 1 : j - 1] if depth == 0 else seg[i + 1 :]
                body_start = base + i + 1
                if selector.startswith("@"):
                    yield from walk(body, body_start, parent)
                elif selector:
                    full = (
                        selector.replace("&", parent)
                        if "&" in selector and parent
                        else (f"{parent} {selector}" if parent else selector)
                    )
                    yield full, body, body_start, body_start + len(body)
                    yield from walk(body, body_start, full)
                i, sel_start = j, None
            else:
                i += 1

    yield from walk(text, 0, "")


def scan_file(path: Path, root: Path | None = None) -> list[str]:
    """扫描单个文件，返回人可读的违规行列表。"""
    raw = path.read_text(encoding="utf-8", errors="replace")
    try:
        rel = path.relative_to(root or REPO_ROOT).as_posix()
    except ValueError:
        rel = path.as_posix()
    is_base = rel in BASE_FILES
    text = _extract_style_text(raw)
    if "<style" not in raw and not text.strip():
        return []
    text = _strip_comments(text)
    # SCSS 的 // 行注释不在 _strip_comments 范围内，开头注释会被并进下一条选择器
    text = re.sub(r"(?m)^[ \t]*//.*$", "", text)
    raw_lines = raw.splitlines()
    violations: list[str] = []

    for selector, body, body_start, body_end in _iter_rules(text):
        start_line = text[:body_start].count("\n") + 1
        end_line = text[:body_end].count("\n") + 1
        # 豁免只看当前规则块对应的原文行，不能让文件别处的 allow 标记误放行整文件
        block_allow = _has_allow("\n".join(raw_lines[start_line - 1 : end_line]))
        is_el, is_btn = _button_kind(selector)
        cursor = body_start

        for prop, value in _decls(body):
            idx = text.find(prop, cursor, body_end)
            decl_pos = idx if idx >= 0 else cursor
            decl_line = text[:decl_pos].count("\n") + 1
            if idx >= 0:
                cursor = idx + len(prop)
            suffix = f" [{rel}:{decl_line}] `{selector} {{ {prop}: {value}; }}`"

            if not is_base and BASE_VAR_RE.fullmatch(prop):
                if not block_allow:
                    violations.append(f"[base-shadow]{suffix} → {HINTS['base-shadow']}")
                continue

            if prop != "border-radius":
                continue

            if is_el and rel != "style/theme.scss":
                if not block_allow:
                    violations.append(f"[el-override]{suffix} → {HINTS['el-override']}")
                continue

            if is_btn and not RADIUS_BUTTON_RE.fullmatch(value) and not block_allow:
                violations.append(f"[btn-radius]{suffix} → {HINTS['btn-radius']}")

    return sorted(set(violations))


def main(argv: list[str]) -> int:
    if len(argv) > 1:
        root = REPO_ROOT
        files = [
            Path(arg) if Path(arg).is_absolute() else REPO_ROOT / arg
            for arg in argv[1:]
        ]
        files = [f for f in files if f.is_file()]
    else:
        root = DEFAULT_ROOT
        files = sorted(
            p for p in root.rglob("*") if p.is_file() and p.suffix in SCAN_SUFFIXES
        )

    hits: list[str] = []
    for path in files:
        hits.extend(scan_file(path, root if path.is_relative_to(root) else REPO_ROOT))

    if hits:
        print(f"按钮圆角守卫命中 {len(hits)} 处（全站唯一来源：--radius-button）：")
        for hit in hits:
            print("  " + hit)
        return 1
    print(f"OK: 按钮圆角唯一来源（扫描 {len(files)} 个样式文件，零局部覆写）。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
