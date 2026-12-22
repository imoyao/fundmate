#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""守卫：页面上不许常驻「公式式解释文字」（源 #1864，owner 2026-12-21 原话）。

WHY
---
owner 原文（自选页收尾时说的，但这条对**全站**成立）：

> 我不喜欢页面那么多解释性文字。比如 A=B+C，这种解释性的文字，我们现在页面上
> 已经有很多了。……除非是特别重要的一些信息，有一些信息我们首先要自解释，然后
> 放一个问号图标，说悬停上去之后给用户一个简单的解释就可以了，不要污染我们的页面。

这类文字是 AI 写代码时**自动长出来**的：每加一个派生数字，就顺手在下面补一句
「X = Y + Z」。它看起来是在「说清口径」，实际是把实现解释铺到用户眼前；单看每一句
都不刺眼，攒起来就是页面上那一层灰字。写进 AGENTS.md / design.md 也拦不住——
下一轮 AI 照样写。故把它做成判据。

判据（AST 无关、纯文本，只扫 `<template>` 的**可见文本节点**）
--------------------------------------------------------------
命中：可见文本里出现 **等式形态的中文公式** —— 同一段文本内同时有
1. `=` 或 `＝`，且
2. 等式另一侧带运算符 `+ ＋ − ÷ ×`（如 `累计已实现 = 分红 + 落袋 − 释放成本`），
且该段文本**不是** `title` / `placeholder` / `aria-label` / `content`（那些本来就是
悬停 / 读屏文案，不是常驻文字）。

为什么用「等式 + 运算符」而不是「含 `=`」：
- 纯等号太宽：`A=B` 这种短标签（如「金额 = ¥1,200」）是**数据**，不是解释；
- 公式的形态特征就是**一侧 > 2 项且带运算符**——那正是「解释性文字」的最小可辨形态。

豁免（**三种，且都要留痕**）
- 行内 `formula-copy-allow` 注释：讲机制本身 / 反例清单 / 测试数据；
- 该文本位于 `el-tooltip` / `BasisTip` 的**插槽内容**里（那是悬停才展开，不算常驻）；
- 文件路径命中 `_ALLOW_FILES`（基线存量：这些文件已在同一轮收口计划里登记）。

实测基线（2026-12-21）：全站 11 处命中，收口本轮后为 0；再长出即报红。

用法
----
    python scripts/guard_inline_formula_copy.py            # 校验（CI / pre-commit）
    python scripts/guard_inline_formula_copy.py --report    # 只打印命中
    python scripts/guard_inline_formula_copy.py a.vue       # 只扫指定文件

退出码：0 = 通过；1 = 命中；2 = 拿不到输入（结论不可信，不得当成通过）。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "frontend" / "src"

#: 等式（`=` / `＝`）——中文语境里两种写法都在用。
#: **先剥比较 / 箭头运算符**（`===` / `!==` / `<=` / `>=` / `=>`）：模板里的三元表达式
#: 同时含 `===` 与 `+`，不剥会把 `{{ x === null ? "未设" : y + "%" }}` 判成公式。
_CMP_RE = re.compile(r'===|!==|==|!=|<=|>=|=>|->')
_EQ_RE = re.compile(r'[=＝]')
#: 等式另一侧要有运算符，才构成「公式式解释」（`A = B` 这种是数据映射，不命中）
_OP_RE = re.compile(r'[+＋−÷×]')
#: 至少几个汉字才当成「文字」而不是纯符号
_CJK_RE = re.compile(r'[\u4e00-\u9fff]')
#: 注释形式的豁免标记（与仓库其余守卫同一惯用法）
_ALLOW_MARK = 'formula-copy-allow'

#: 悬停 / 读屏属性的承载标签：这些**不算常驻文字**（本来就是悬停才出现的）
_TIP_TAGS_RE = re.compile(
    r'<(el-tooltip|BasisTip|el-popover)\b[^>]*>.*?</\1\s*>', re.S | re.I
)
#: 会被当作常驻可见文字、但其实是属性（title / placeholder / aria-label / content）
_ATTR_LINE_RE = re.compile(
    r'^\s*(?:title|placeholder|aria-label|:title|:aria-label|content|:content)=', re.I
)

#: 基线存量文件（清收完成前登记的；只减不增）
_ALLOW_FILES = {
    'frontend/src/components/CashFlowPanel/index.vue',
    'frontend/src/views/asset/investment/manual/conversion/components/ConversionInLeg.vue',
}

_TEMPLATE_RE = re.compile(r'<template>(.*)</template>', re.S)
_TAG_RE = re.compile(r'<[^>]*>')


def _strip_tags_and_comments(template: str) -> str:
    """剥注释、剥悬停插槽、剥一切标签（连带其属性），只留可见文本。

    顺序有讲究：
    1. **先剥注释** —— 讲机制本身的注释里就有 `A = B + C`（本守卫的 docstring 也是），
       不剥会把说明文字当命中；
    2. 再剥 `el-tooltip` / `BasisTip` / `el-popover` **整块**（悬停才出现的文案不算
       常驻文字，插槽里的 `<p>口径：…</p>` 也在这一块里）；
    3. 最后剥标签把属性一起去掉 —— `title="占比 = 市值 ÷ 总市值"` 这类属性是悬停 /
       读屏文案，不是页面上的字。**逐行剥不够**：模板里一个标签常跨十几行。
    """
    text = re.sub(r'<!--.*?-->', '', template, flags=re.S)
    text = _TIP_TAGS_RE.sub(' ', text)
    return _TAG_RE.sub(' ', text)


def find_hits(source: str) -> list[tuple[int, str]]:
    """返回 ``[(行号, 命中片段)]``；空列表 = 通过。

    行号按「剥完之后还有多少行 vs 原模板」估算不可靠，故改用**片段定位**：
    用命中片段在原始模板里找第一次出现的行号（同一片段重复出现时用 offset 顺延）。
    """
    match = _TEMPLATE_RE.search(source)
    if not match:
        return []
    if _ALLOW_MARK in source:
        return []
    template = match.group(1)
    base_line = source[: match.start(1)].count('\n')
    text = _strip_tags_and_comments(template)

    hits: list[tuple[int, str]] = []
    for chunk in re.split(r'\s{2,}|\n', text):
        snippet = ' '.join(chunk.split())
        if not snippet or not _CJK_RE.search(snippet):
            continue
        plain = _CMP_RE.sub(' ', snippet)
        if not _EQ_RE.search(plain) or not _OP_RE.search(plain):
            continue
        # 片段在原文里的位置：找不到（被剥掉的属性拼出来的）就不给行号，只报片段
        pos = template.find(snippet.split(' ')[0])
        line_no = base_line + template[:pos].count('\n') if pos >= 0 else base_line
        hits.append((line_no, snippet[:120]))
    return hits


def _iter_vue_files(paths: list[str]) -> list[Path]:
    if paths:
        return [Path(p) for p in paths]
    return sorted(SRC_DIR.rglob('*.vue'))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='守卫生：页面上不许常驻「公式式解释文字」')
    parser.add_argument('files', nargs='*', help='只扫指定 .vue 文件（默认全站）')
    parser.add_argument('--report', action='store_true', help='只打印命中，不判红')
    args = parser.parse_args(argv)

    files = _iter_vue_files(args.files)
    if not files:
        print('❌ 拿不到输入：frontend/src 下没有 .vue 文件 —— 结论不可信，不得当成通过')
        return 2

    failures: list[str] = []
    for path in files:
        try:
            source = path.read_text(encoding='utf-8')
        except OSError as exc:
            print(f'❌ 读不到 {path}：{exc}')
            return 2
        rel = None
        try:
            rel = path.resolve().relative_to(REPO_ROOT).as_posix()
        except ValueError:
            rel = path.as_posix()
        if rel in _ALLOW_FILES:
            continue
        for line_no, snippet in find_hits(source):
            failures.append(f'{rel}:{line_no}  {snippet}')

    if args.report:
        for line in failures:
            print(line)
        print(f'命中 {len(failures)} 处')
        return 0

    if failures:
        print('❌ 页面上还常驻着「公式式解释文字」（A = B + C 这类）：把它移进 hover 提示')
        print('   （`BasisTip` / `SectionHeader` 的 `info` / `el-tooltip`），页面只留数字与标签；')
        print('   确需保留的，在文件里写 `formula-copy-allow` 并说明理由。')
        for line in failures:
            print(f'  - {line}')
        return 1

    print('OK: 页面上无常驻的公式式解释文字')
    return 0


if __name__ == '__main__':
    sys.exit(main())
