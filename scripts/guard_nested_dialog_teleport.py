#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""守卫：抽屉内渲染的 ``<el-dialog>`` 必须 ``append-to-body``。

WHY（源事故：2026-12-02 用户截图「补记这笔税」弹窗半透明）
---------------------------------------------------------
抽屉为了让二级弹窗「只剩一层遮罩」，在打开二级弹窗时给 ``.recon-detail__body``
挂 ``.recon-detail--dimmed``（``opacity: .3``）。**``opacity`` 不是继承属性，
但沿祖先链相乘**——于是留在该容器里的弹窗，**连同它自己的遮罩**被整体合成到
30%：面板半透明，底下的待办队列与抽屉文字直接透上来。

``RecordTaxDialog.vue`` 就这么漏了：它是抽屉里唯一没写 ``append-to-body`` 的
``el-dialog``（同期 6 个兄弟组件都写了）。代码审查看不出来——``getComputedStyle(弹窗).opacity``
恒为 1，属性「都对」，只有沿祖先链相乘或真机截图才见 0.3。这类缺陷靠人记不住，
故把判据钉进 CI（同 ``guard_recon_symbol_display`` 的由来：约定拦不住「下一个组件
又漏一次」）。

判据（为什么不是「本目录所有 ``<el-dialog>``」）
----------------------------------------------
第一版就是这么写的，立刻误报：``ReconBatchDialog.vue`` 缺 ``append-to-body``，但它
挂在 ``index.vue``（页面层），不在抽屉身体里——判红它等于逼人加一个与缺陷无关的属性。
**判据必须落在机制上：是否 DOM 在 ``.recon-detail__body`` 里面。** 静态能算的近似是
组件可达性：

- 起点 ``components/ReconQueueDetail.vue``（抽屉本体）；
- 边：A 模板里渲染了 B ⇒ A → B（按 ``import … from "./X.vue"`` 的标识符匹配标签，
  同时认 PascalCase 与 kebab-case）；
- 只判**闭包内**文件的 ``<el-dialog``：必须有 ``append-to-body``，否则判红 ``file:line``。

闭包外（页面层）的弹窗不判，但**计数照打**——覆盖面缩水要当场看得见，不然「扫了 3 个
通过」和「只扫了 3 个」长得一样。

`append-to-body` 的写法
-----------------------
- ``append-to-body`` 裸属性，或 ``:append-to-body="true"`` / ``v-bind:append-to-body="true"``；
- **``:append-to-body="false"`` 不算**：那是显式选择留在容器里，正是本守卫要拦的形态；
- 判定范围是**整个开标签**（按引号状态找闭合 ``>``）——属性写在后续行、或值里含 ``>``
  （``:close-on-click-modal="n > 0"``）都不能影响结论。只看首行 / 粗暴 ``split('>')``
  会把「属性在下一行」误判成缺属性。

模板段与逃生口
--------------
- 只判模板段：``<script>`` / ``<style>`` 置空（脚本里的字符串不产生弹窗），HTML 注释也
  置空（注释里举例反例不该判红）。
- 逃生口 ``dialog-append-allow`` 写在标签正上方一行或标签内部任意行，只放行**这一个**
  标签；放行清单与计数随输出打印（豁免必须可见，不许悄悄堆积）。

失败态（AGENTS.md 三之二）
--------------------------
- 扫描根不存在 / 一个 ``.vue`` 都扫不到 / 文件读不了 ⇒ 退出 2 并声明「结论不可信」；
- 抽屉组件本身不在（改名 / 搬家）⇒ 退出 2：闭包起点丢了，判据等于没跑；
- **闭包内一个 ``<el-dialog`` 都没扫到 ⇒ 退出 2**：抽屉里现在有 7 个弹窗，零命中只可能
  是渲染方式改了（``<component :is>``）或标签改名，不是「合规得干净」——退化成 0 就是假绿。

刻意不覆盖（宁可漏报也不误报）
------------------------------
- ``el-drawer`` / ``el-popover`` / ``el-message-box``：本目录唯一的 drawer 是页面级容器
  （自己带 ``append-to-body``），其余浮层不是「抽屉里的二级弹窗」这一形态；要扩另起判据。
- 运行时 ``<component :is>`` 与 ``v-bind="attrs"`` 展开的属性：静态判不出。
- 闭包只走「本目录内的 .vue import」：全局注册的组件、跨目录的中间层（A → 外部 B → 本目录 C）
  静态不断言；这类形态出现时闭包会缩水，零命中那条失败态会兜住。
- 其它目录：``.recon-detail--dimmed`` 是本目录特有的收口手法，全仓扫会造一片假红。

用法
----
    python scripts/guard_nested_dialog_teleport.py            # 判红即退出 1（CI 用）
    python scripts/guard_nested_dialog_teleport.py --report   # 另打印每个弹窗与跳过清单

退出码：0 = 通过；1 = 命中缺 ``append-to-body``；2 = 拿不到输入（结论不可信，不得当成通过）。
"""

from __future__ import annotations

import argparse
import bisect
import os
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
# 正常跑扫仓库内的对账工作台；`GUARD_DIALOG_SRC` 只服务于回归用例（造临时目录喂样本）。
DEFAULT_SRC = REPO_ROOT / 'frontend' / 'src' / 'views' / 'asset' / 'investment' / 'reconcile-workbench'
# 组件可达性的起点：抽屉本体。它给 `.recon-detail__body` 挂淡化层，是伤害发生的地方。
DRAWER_COMPONENT = 'ReconQueueDetail.vue'

# 弹窗开标签：`<el-dialog` 后面必须是空白 / `/` / `>`，避免 `el-dialog-group` 这类更长的名字。
RE_DIALOG_START = re.compile(r'<(?:el-dialog|ElDialog)(?=[\s/>])')
RE_SCRIPT = re.compile(r'<script\b[^>]*>.*?</script>', re.S | re.I)
RE_STYLE = re.compile(r'<style\b[^>]*>.*?</style>', re.S | re.I)
RE_COMMENT = re.compile(r'<!--.*?-->', re.S)
# 本目录内的组件引用：`import X from "./Y.vue"` / `import X from "../a/Y.vue"`。
RE_IMPORT_VUE = re.compile(r'''import\s+([A-Za-z_$][\w$]*)\s+from\s+["'](\.{1,2}/[^"']+\.vue)["']''')

# 裸属性：前面不能是 `:` / `v-bind:`（那是绑定写法，值可能是 false）或标识符字符。
RE_APPEND_BARE = re.compile(r'(?<![\w:-])append-to-body\b')
RE_APPEND_BOUND_TRUE = re.compile(r'(?::|v-bind:)append-to-body\s*=\s*(["\'])\s*true\s*\1')

# 逃生口标记（写在标签正上方一行或标签内部），见文件头「模板段与逃生口」。
ALLOW_MARKER = 'dialog-append-allow'


def mask(text: str, pattern: re.Pattern[str]) -> str:
    """把命中片段替换成**等长空白**（换行保留），偏移与行号因此不变。"""

    def _blank(m: re.Match[str]) -> str:
        return re.sub(r'[^\n]', ' ', m.group(0))

    return pattern.sub(_blank, text)


def template_view(text: str) -> tuple[str, str]:
    """返回两份**等长**视图：``(剔 script/style, 再剔 HTML 注释)``。

    标记本身写在注释里，故放行判定用第一份；标签判定用第二份（注释里的反例不算数）。
    """
    no_code = mask(mask(text, RE_SCRIPT), RE_STYLE)
    return no_code, mask(no_code, RE_COMMENT)


def line_starts(text: str) -> list[int]:
    starts = [0]
    for m in re.finditer('\n', text):
        starts.append(m.end())
    return starts


def line_of(starts: list[int], pos: int) -> int:
    """1 起的行号（`bisect_right` 让「行首位置」落在自己那行）。"""
    return bisect.bisect_right(starts, pos)


def find_tag_end(text: str, start: int) -> int:
    """从 ``start`` 往后找标签的闭合 ``>`` 下标；引号内的 ``>`` 跳过。找不到返回 -1。"""
    quote = ''
    for i in range(start, len(text)):
        ch = text[i]
        if quote:
            if ch == quote:
                quote = ''
        elif ch in '"\'':
            quote = ch
        elif ch == '>':
            return i
    return -1


def has_append_to_body(tag_text: str) -> bool:
    return bool(RE_APPEND_BARE.search(tag_text) or RE_APPEND_BOUND_TRUE.search(tag_text))


def scan_dialogs(text: str) -> tuple[list[tuple[int, str]], list[tuple[int, str]], int]:
    """返回 (命中 [(行号, 原文)], 放行 [(行号, 原文)], 弹窗数)。"""
    no_code, bare = template_view(text)
    starts = line_starts(text)
    raw_lines = text.splitlines()

    hits: list[tuple[int, str]] = []
    exempt: list[tuple[int, str]] = []
    total = 0
    pos = 0
    while True:
        m = RE_DIALOG_START.search(bare, pos)
        if not m:
            break
        total += 1
        tag_start = m.start()
        tag_end = find_tag_end(bare, tag_start + len(m.group(0)))
        lineno = line_of(starts, tag_start)
        raw = raw_lines[lineno - 1].strip() if lineno - 1 < len(raw_lines) else ''

        if tag_end == -1:
            hits.append((lineno, f'{raw}  ← 标签没有闭合的 `>`，无法判定'))
            break

        # 逃生口作用域：标签起始行的**上一行**到标签闭合处（一个标记只放行这一个标签）。
        scope_start = starts[lineno - 2] if lineno >= 2 else 0
        if ALLOW_MARKER in no_code[scope_start : tag_end + 1]:
            exempt.append((lineno, raw))
        elif not has_append_to_body(bare[tag_start : tag_end + 1]):
            hits.append((lineno, raw))
        pos = tag_end + 1
    return hits, exempt, total


def kebab(name: str) -> str:
    """``ReconQueueDetail`` → ``recon-queue-detail``（模板里两种写法都合法）。"""
    return re.sub(r'(?<!^)(?=[A-Z])', '-', name).lower()


def local_imports(path: Path, text: str) -> dict[str, Path]:
    """该文件 import 的**本目录 .vue**：标识符（含 kebab 别名）→ 目标文件。"""
    mapping: dict[str, Path] = {}
    for ident, rel in RE_IMPORT_VUE.findall(text):
        target = (path.parent / rel).resolve()
        mapping[ident] = target
        mapping[kebab(ident)] = target
    return mapping


def renders(text: str, name: str) -> bool:
    return bool(re.search(r'<' + re.escape(name) + r'[\s/>]', text))


def drawer_closure(src_dir: Path, texts: dict[Path, str]) -> set[Path] | None:
    """从抽屉组件按「模板里渲染了谁」做 BFS；起点缺失返回 None（结论不可信）。"""
    root = next((p for p in texts if p.name == DRAWER_COMPONENT), None)
    if root is None:
        return None
    seen = {root}
    queue = [root]
    while queue:
        cur = queue.pop()
        _, bare = template_view(texts[cur])
        for name, target in local_imports(cur, texts[cur]).items():
            # 只跟本目录内的（`texts` 就是本目录 .vue；越界 import 交给别的判据，别在这里猜）。
            # 用 bare 找标签：script 段里的字符串、注释掉的旧写法都不算「渲染了」。
            if target in seen or target not in texts:
                continue
            if renders(bare, name):
                seen.add(target)
                queue.append(target)
    return seen


def collect_vue_files(root: Path) -> list[Path]:
    return sorted(p.resolve() for p in root.rglob('*.vue'))


def run(src_dir: Path, report: bool = False) -> int:
    if not src_dir.is_dir():
        print(f'❌ 拿不到输入：扫描根目录不存在：{src_dir} —— 本轮结论不可信，不得当成通过')
        return 2
    files = collect_vue_files(src_dir)
    if not files:
        print(f'❌ 拿不到输入：{src_dir} 下扫不到任何 .vue 文件 —— 本轮结论不可信，不得当成通过')
        return 2

    texts: dict[Path, str] = {}
    unreadable: list[str] = []
    for path in files:
        try:
            texts[path] = path.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            unreadable.append(str(path.relative_to(REPO_ROOT) if REPO_ROOT in path.parents else path))
    if unreadable:
        print('❌ 拿不到输入：以下文件读不了，无法判定 —— 本轮结论不可信，不得当成通过：')
        for name in unreadable:
            print(f'  {name}')
        return 2

    inside = drawer_closure(src_dir.resolve(), texts)
    if inside is None:
        print(f'❌ 拿不到输入：{src_dir} 里找不到抽屉组件 {DRAWER_COMPONENT} —— 闭包起点丢了，不得当成通过')
        return 2

    def rel(p: Path) -> str:
        return str(p.relative_to(REPO_ROOT)) if REPO_ROOT in p.parents else str(p)

    hits: list[tuple[str, int, str]] = []
    exempt: list[tuple[str, int, str]] = []
    # (相对路径, 弹窗数, 命中数)：覆盖面清单要能区分「判过且合规」与「判过且红了」，
    # 一律打 ✅ 会让失败那一行看起来像通过（变异探针时真踩过）。
    checked: list[tuple[str, int, int]] = []
    skipped: list[tuple[str, int]] = []
    for path in sorted(inside):
        file_hits, file_exempt, count = scan_dialogs(texts[path])
        if count:
            checked.append((rel(path), count, len(file_hits)))
            hits.extend((rel(path), ln, raw) for ln, raw in file_hits)
            exempt.extend((rel(path), ln, raw) for ln, raw in file_exempt)
    for path in files:
        if path in inside:
            continue
        _, _, count = scan_dialogs(texts[path])
        if count:
            skipped.append((rel(path), count))

    total_checked = sum(n for _, n, _ in checked)
    total_skipped = sum(n for _, n in skipped)

    if total_checked == 0:
        print(
            f'❌ 拿不到输入：抽屉闭包内（{len(inside)} 个 .vue）扫不到任何 <el-dialog> ——'
            ' 抽屉里现在有 7 个弹窗，零命中只可能是渲染方式或标签名变了，不得当成通过'
        )
        return 2

    for name, ln, raw in hits:
        print(f'❌ {name}:{ln}: {raw}')
    if hits:
        print(
            f'共 {len(hits)} 个抽屉内弹窗缺少 append-to-body —— 留在 .recon-detail__body 里会被'
            ' `.recon-detail--dimmed`（opacity: .3）连遮罩一起压成半透明（opacity 沿祖先链相乘）'
        )

    if exempt:
        print(f'\n🟡 {ALLOW_MARKER} 放行 {len(exempt)} 个弹窗：')
        for name, ln, raw in exempt:
            print(f'  {name}:{ln}: {raw}')
    else:
        print(f'🟡 {ALLOW_MARKER} 放行 0 个')

    # 覆盖面必须可见：判了几个、跳了哪些（页面层弹窗不判是设计，不是漏判）。
    print(f'\n抽屉闭包 {len(inside)} 个 .vue / 判 {total_checked} 个弹窗：')
    for name, count, hit_count in checked:
        mark = '❌' if hit_count else '✅'
        print(f'  {mark} {name}（{count} 个）')
    if total_skipped:
        print(f'页面层弹窗 {total_skipped} 个（不在抽屉身体里，不判）：')
        for name, count in skipped:
            print(f'  · {name}（{count} 个）')

    if report:
        print(f'\n--report：扫描根 {src_dir}，共 {len(files)} 个 .vue')

    if hits:
        return 1
    print(f'✅ 抽屉内 {total_checked} 个 <el-dialog> 全部挂到 body')
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='抽屉内弹窗必须 append-to-body（防止被淡化层压成半透明）')
    parser.add_argument('--report', action='store_true', help='额外打印扫描面（退出码语义不变）')
    args = parser.parse_args(argv)
    override = os.environ.get('GUARD_DIALOG_SRC')
    src = Path(override) if override else DEFAULT_SRC
    return run(src, report=args.report)


if __name__ == '__main__':
    sys.exit(main())
