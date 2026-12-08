#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""守卫：状态推进后，反向入口不能被条件藏掉（2026-12-04 导入链路走查）。

WHY
---
同一天里连续三次修同一形状的问题：

- #3442 ``OcrImportModal``：底栏 ``v-if="candidates.length === 0"`` 显示「开始识别」，
  ``v-else`` 只剩「导入选中」——识别成功后输入区还在、还能改，但清结果只能切 tab
  走副作用；
- 对照当时的识别弹窗 ``RecognizerImportModal``（已于 2026-12-08 退役，见
  ``docs/working-notes/ai-import-unification-plan-2026-12-08.md``）结果态显式有
  「重新识别」，说明这是漏接而非语义差异；
- 更早的 #3438 / #3440 是同一原则的另外两面：解锁入口的动作不能把入口移走。

判据（刻意窄：只认同一按钮组里的 v-if ↔ v-else 配对，宁可漏报不可错判）
------------------------------------------------------------------------
一个**同一 template 块内**的按钮对命中，当且仅当四条同时成立：

1. 按钮 A 带 ``v-if``，文案是启动动作（开始 / 识别 / 上传 / 解析 / 提取 / 生成 …）；
2. 紧随其后（中间无别的分支按钮）的按钮 B 带 ``v-else``，文案是结果动作
   （导入 / 确认 / 保存 / 完成 / 下一步 / 提交 / 进草稿 …）；
3. 同一块内 B 之后**没有**反向按钮——文案含「重新 / 返回 / 重置 / 更换 / 上一步 /
   撤销 / 重选 …」，或 ``@click`` 绑到含 reset / retry / clear / back / undo 的函数；
4. 该处没有行内 ``reverse-entry-guard-allow`` 豁免。

⇒ 修好的 ``OcrImportModal`` 结果态有「重新识别」→ 不命中；把它删掉 → 命中。

已知不覆盖（写下来免得下一个人以为是漏判）
------------------------------------------
- **反向入口不在同一按钮组**：放在步骤条、顶部工具条、抽屉里的「返回」静态判不出来，
  一律按「没有」处理。这是本判据最大的假红面，缓解方式是只抓「启动 ↔ 结果」这种
  强配对，而不扫所有 v-if/v-else 按钮（向导的 上一步/下一步 不命中启动词）。
- **v-else 落在包裹元素上**：``<div v-else><el-button>导入</el-button></div>`` 不命中
  （本仓两个识别弹窗都是按钮上直接挂条件）。判据放宽到元素级会带进大量容器误报。
- **跨文件 / 动态文案**：文案由 i18n / 计算属性给出时静态读不到，按不命中处理。
- **属性里的 ``>``**：按钮开标签用正则取到第一个 ``>``，``v-if="a > b"`` 会截断。
  本仓判据形态（``xxx.length === 0``）不受影响；遇到新形态请改解析器而不是放宽白名单。

用法
----
    python scripts/guard_reverse_entry.py                  # 扫 frontend/src 全量（CI）
    python scripts/guard_reverse_entry.py a.vue b.vue      # 只扫指定文件
    python scripts/guard_reverse_entry.py --report         # 打印命中清单

退出码：0 = 通过；1 = 命中；2 = 拿不到输入（结论不可信，**不得**当成通过）。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"

_TEMPLATE_TAG_RE = re.compile(r"<template\b([^>]*)>|</template>", re.IGNORECASE)
_BUTTON_RE = re.compile(r"<(el-button|button)\b(?P<attrs>[^>]*?)(?P<self>/?)>", re.S)
_V_IF_RE = re.compile(r'\bv-if\s*=\s*"([^"]*)"')
_V_ELSE_IF_RE = re.compile(r"\bv-else-if\s*=")
_V_ELSE_RE = re.compile(r"\bv-else(?:\s|=|>)")
_CLICK_RE = re.compile(r'@(?:v-on:)?click(?:\.[\w.]+)?="([^"]*)"')

# 启动态 / 结果态 / 反向入口。正则宁可少认几个词，也不要把「下一步」误当启动动作。
START_RE = re.compile(r"开始|识别|上传|解析|提取|生成|扫描|选择文件|选择图片")
RESULT_RE = re.compile(r"导入|确认|保存|完成|下一步|提交|确定|进草稿|入库|应用")
REVERSE_RE = re.compile(r"重新|返回|重置|更换|上一步|撤销|修改|重选|再来|重做|回退|再识别|重开")
REVERSE_FN_RE = re.compile(
    r"reset|retry|clear|back|undo|reselect|restart|revert|reRecognize", re.IGNORECASE
)

_INLINE_ALLOW = "reverse-entry-guard-allow"


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return path.as_posix()


def _template_blocks(text: str) -> list[tuple[str, str, int]]:
    """返回 [(template 属性, 块内文本, 块首行号)]，用栈配对以兼容嵌套 <template #footer>。

    顶层 template 的块文本包含子块文本，因此同一按钮可能被扫两次；调用方按行号去重。
    """
    stack: list[tuple[re.Match[str], list[str]]] = []
    blocks: list[tuple[str, str, int]] = []
    pos = 0
    for m in _TEMPLATE_TAG_RE.finditer(text):
        if stack:
            stack[-1][1].append(text[pos : m.start()])
        if m.group(0).startswith("</"):
            if stack:
                opening, parts = stack.pop()
                blocks.append(
                    (opening.group(1), "".join(parts), text.count("\n", 0, opening.end()) + 1)
                )
        else:
            stack.append((m, []))
        pos = m.end()
    return blocks


def _button_text(tag: str, inner: str) -> str:
    no_comment = re.sub(r"<!--.*?-->", " ", inner, flags=re.S)
    return re.sub(r"<[^>]*>", " ", no_comment).strip() if tag == "el-button" else no_comment.strip()


class Button:
    __slots__ = ("click", "line", "text", "v_else", "v_if")

    def __init__(self, text: str, v_if: bool, v_else: bool, click: str, line: int) -> None:
        self.text = text
        self.v_if = v_if
        self.v_else = v_else
        self.click = click
        self.line = line


def _buttons(block: str, base_line: int) -> list[Button]:
    out: list[Button] = []
    for m in _BUTTON_RE.finditer(block):
        if m.group("self") == "/":
            continue
        tag, attrs = m.group(1), m.group("attrs")
        if _V_ELSE_IF_RE.search(attrs):
            continue  # else-if 是独立分支，不参与「一对」判定
        end = block.find(f"</{tag}>", m.end())
        if end < 0:
            continue
        if "<template" in block[m.end() : end]:
            continue  # 插槽内容由调用方决定，静态判不了
        click_m = _CLICK_RE.search(attrs)
        out.append(
            Button(
                text=_button_text(tag, block[m.end() : end]),
                v_if=bool(_V_IF_RE.search(attrs)),
                v_else=bool(_V_ELSE_RE.search(attrs)),
                click=click_m.group(1) if click_m else "",
                line=base_line + block.count("\n", 0, m.start()),
            )
        )
    return out


def _exempt(lines: list[str], lineno: int) -> bool:
    return any(_INLINE_ALLOW in ln for ln in lines[max(0, lineno - 3) : lineno + 2])


def check_block(block: str, base_line: int, lines: list[str]) -> list[tuple[int, str]]:
    buttons = _buttons(block, base_line)
    hits: list[tuple[int, str]] = []
    for i, a in enumerate(buttons):
        if not a.v_if or not START_RE.search(a.text):
            continue
        b = None
        for candidate in buttons[i + 1 :]:
            if candidate.v_if:
                break  # 另一个 v-if 打断了配对
            if candidate.v_else:
                b = candidate
                break
        if not b or not RESULT_RE.search(b.text):
            continue
        # 反向入口在结果按钮之后（同一按钮组）。文案或 @click 任一命中即算有。
        reverse = any(
            REVERSE_RE.search(c.text) or REVERSE_FN_RE.search(c.click)
            for c in buttons[i + 1 :]
        )
        if reverse or _exempt(lines, b.line) or _exempt(lines, a.line):
            continue
        # 行号与消息分开返回：仓外样本路径含 Windows 盘符冒号（D:/…），
        # 事后用 `hit.split(":")` 猜行号会切到盘符上，抛 ValueError——
        # 在本地 Windows 红、Linux CI 绿的假象，绝不能靠再 split 一次糊过去。
        hits.append(
            (
                a.line,
                f"「{a.text}」→「{b.text}」结果态无反向入口（重新 / 返回 / 重置…）",
            )
        )
    return hits


def scan_file(path: Path) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise RuntimeError(f"{_rel(path)}: 读取失败（{exc}）") from exc
    rel, lines = _rel(path), text.splitlines()
    seen: set[int] = set()
    hits: list[str] = []
    for _attrs, block, base_line in _template_blocks(text):
        for line, msg in check_block(block, base_line, lines):
            # 顶层与嵌套块会重复扫到同一按钮，用行号去重后再拼路径前缀
            if line not in seen:
                seen.add(line)
                hits.append(f"{rel}:{line}  {msg}")
    return hits


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    report = "--report" in argv
    explicit = [a for a in argv if not a.startswith("-")]
    if explicit:
        targets = [Path(a) if Path(a).is_absolute() else ROOT / a for a in explicit]
    else:
        targets = sorted(SRC.rglob("*.vue"))
    if not targets:
        print("未找到可扫描文件（结论不可信）", file=sys.stderr)
        return 2

    hits: list[str] = []
    try:
        for p in targets:
            hits.extend(scan_file(p))
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if report:
        print(f"扫描 {len(targets)} 个 .vue 文件；命中 {len(hits)} 处")
        for h in hits:
            print("  " + h)
        if not hits:
            print("  （无命中）")

    if hits:
        print(
            f"\n命中「状态推进后反向入口被藏掉」{len(hits)} 处：", file=sys.stderr
        )
        for h in hits:
            print("  " + h, file=sys.stderr)
        print(
            "\n修法：在结果态按钮组里补「重新 / 返回 / 重置」入口；"
            "\n确需豁免：本行或相邻行写 reverse-entry-guard-allow 并注明理由。",
            file=sys.stderr,
        )
        return 1
    if not report:
        print(f"OK: 扫描 {len(targets)} 个 .vue 文件，未命中「结果态无反向入口」模式。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
