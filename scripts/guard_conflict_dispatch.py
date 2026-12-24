#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""守门：跨仓冲突**不能自动以一侧为准**，必须派给 NPC 智能体（源 CNB #1774）。  <!-- cross-repo-ref-allow -->

WHY 有这条守卫
--------------
两侧 `dev` 撞了同一批文件时，2026-12-20 曾上线过「整份取一侧自动解」（`--resolve-conflicts ours`
+ `.cnb.yml` 传 `ours`），用户当天否掉：

> 「不能说以谁的为准，这样肯定会出问题的……得有一个智能体去把这个任务完成了之后再去合并。」

于是口径改成**派活**：`machine_branch.py` 有冲突 ⇒ 打 `CONFLICTS=` 清单退 1 ⇒
`.cnb.yml` 的 merge-sync stage 调 `ai_resolve_conflicts.py` 建卡 + `@` NPC（工作模式）。

这条口径最容易在下一轮被「为了方便」改回去，故机械化（四条）：

1. **`.cnb.yml` 不得把冲突解成某一侧**：不许出现 `--resolve-conflicts` / `checkout --ours` /
   `checkout --theirs` / `-X ours` 这类「以谁为准」的一键合；
2. **`.cnb.yml` 的 merge-sync stage 必须真的调派活脚本**（顺 YAML 锚点看 `script`）——
   本仓反复踩过「代码在仓库里 + 单测全绿 + 从不执行」（#564）；
3. **`machine_branch.py` 有冲突时必须打 `CONFLICTS=` 清单**——派活器拿不到清单就没法建卡，
   而「没打」与「打了空的」在汇总里长得一样；
4. **派活脚本不得自己解冲突**（不 import git 子进程解冲突 / 不含 `--ours` 字样），
   并必须把 `@` 提及写成**行首顶格独立成段**（列表 / 代码块里的 `@` 不触发 NPC 事件）。

边界（有意不做）
----------------
- **不判 NPC 有没有干活**：那要联网看卡的状态，PR 门禁不该依赖外网；
- **不判分支名 / 措辞**：判据只认「有没有以谁为准」「会不会真的派活」这两件事；
- **不判卡片内容对不对**：那是回归网 `scripts/tests/test_ai_resolve_conflicts.py` 的事。

用法
----
    python scripts/guard_conflict_dispatch.py            # 检查仓库根
    python scripts/guard_conflict_dispatch.py --root x   # 指定仓库根
退出码 0 = 通过，1 = 发现问题，2 = 输入不可用（**不得**退化成「没问题」，#171）。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

ACTIVE_BRANCH = 'dev'
MACHINE_SCRIPT = 'scripts/bridge/machine_branch.py'
DISPATCH_SCRIPT = 'scripts/bridge/ai_resolve_conflicts.py'

# 「以谁为准」的一键合形态（在 `.cnb.yml` 里出现即报）。
_RESOLVE_PATTERNS = (
    r'--resolve-conflicts',
    r'checkout\s+--ours',
    r'checkout\s+--theirs',
    r'git\s+merge\b[^\n]*-X\s*ours',
    r'git\s+merge\b[^\n]*-X\s*theirs',
)

# `machine_branch.py` 有冲突时必须打这行（派活器读它）。
_CONFLICTS_LINE = 'CONFLICTS='


def _collect_scripts(node: object, seen: set[int] | None = None) -> list[str]:
    """把一个 job / stage 子树里的所有 `script` 文本收集出来（顺 `<<:` 锚点已由 yaml 展开）。"""
    out: list[str] = []
    seen = seen if seen is not None else set()
    if isinstance(node, dict):
        if id(node) in seen:
            return out
        seen.add(id(node))
        for k, v in node.items():
            if k == 'script' and isinstance(v, str):
                out.append(v)
            else:
                out.extend(_collect_scripts(v, seen))
    elif isinstance(node, list):
        for item in node:
            out.extend(_collect_scripts(item, seen))
    return out


def check_cnb_yml(text: str) -> list[str]:
    """判据 1、2：`.cnb.yml` 不自动以一侧为准，且 merge-sync stage 真的调派活脚本。"""
    problems: list[str] = []
    for pat in _RESOLVE_PATTERNS:
        for m in re.finditer(pat, text):
            line_no = text[: m.start()].count('\n') + 1
            problems.append(
                f'`.cnb.yml` 第 {line_no} 行出现「以谁为准」的一键合（`{m.group(0)}`）—— '
                '冲突必须派给 NPC 智能体逐个冲突块判断（源 CNB #1774 用户 2026-12-20 否掉了整份取一侧）。'
            )
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        return problems + [f'`.cnb.yml` 解析失败，判据 2 未能判定（结论不可信）：{exc}']
    if not isinstance(data, dict):
        return problems + ['`.cnb.yml` 顶层不是映射，判据 2 未能判定（结论不可信）。']
    branch = data.get(ACTIVE_BRANCH)
    if not isinstance(branch, dict):
        return problems + [
            f'`.cnb.yml` 顶层找不到 `{ACTIVE_BRANCH}:` 段 —— 认不出活跃分支，判据 2 结论不可信。'
        ]
    scripts = _collect_scripts(branch)
    dispatch_name = DISPATCH_SCRIPT.rsplit('/', 1)[-1]
    if not any(dispatch_name in s for s in scripts):
        problems.append(
            f'`.cnb.yml` 的 `{ACTIVE_BRANCH}:` 段里没有任何 stage 调 `{dispatch_name}` —— '
            '冲突会退 1 停住而无人派活（本仓 #564 踩过「写了、测了、从不执行」）。'
        )
    else:
        # 调它的那段 script 必须在 `machine_branch` 之后（否则拿不到 CONFLICTS=）。
        joined = '\n'.join(scripts)
        if MACHINE_SCRIPT.rsplit('/', 1)[-1] not in joined:
            problems.append(
                f'`{ACTIVE_BRANCH}:` 段里调了派活脚本，但找不到 `{MACHINE_SCRIPT}` 的调用 —— '
                '两者必须成对出现（没有冲突源就没有清单可派）。'
            )
    return problems


def check_machine_script(text: str) -> list[str]:
    """判据 3：`machine_branch.py` 有冲突时必须打 `CONFLICTS=` 机器可读清单。"""
    if _CONFLICTS_LINE not in text:
        return [
            f'`{MACHINE_SCRIPT}` 里找不到 `{_CONFLICTS_LINE}` —— 冲突清单没打出来，'
            '派活器拿不到文件清单（「没打」与「打了空的」在汇总里长得一样，源 CNB #1774）。'
        ]
    return []


def check_dispatch_script(text: str) -> list[str]:
    """判据 4：派活脚本自己不解冲突、`@` 提及写成顶格独立段。"""
    problems: list[str] = []
    for banned in ('--ours', '--theirs', 'merge --abort', 'git rm'):
        if banned in text:
            problems.append(
                f'`{DISPATCH_SCRIPT}` 里出现 `{banned}` —— 派活脚本不该自己解冲突（那是 NPC 的活）。'
            )
    if '@' not in text:
        problems.append(f'`{DISPATCH_SCRIPT}` 里找不到任何 `@` 提及 —— 不召唤智能体，卡建了也没人动。')
    # `@` 必须在**行首顶格**（模版里 `{mention}` 必须出现在行首）：找 `{mention}` 的出现位置。
    hits = [m.start() for m in re.finditer(r'^\{mention\}', text, re.M)]
    if not hits:
        problems.append(
            f'`{DISPATCH_SCRIPT}` 里的 `{{mention}}` 不在行首 —— 列表 / 引用 / 代码块里的 `@` '
            '不触发 NPC 事件，必须**行首顶格、独立成段**。'
        )
    return problems


def self_check() -> list[str]:
    """正反探针：判据写坏了会全绿（本仓反复踩过），故每次跑都自证一次。"""
    errors: list[str] = []
    good_yml = (
        'dev:\n'
        '  push:\n'
        '    - stages:\n'
        '        - name: sync\n'
        '          script: |\n'
        '            python scripts/bridge/machine_branch.py --apply --push --merge-sync\n'
        '            python scripts/bridge/ai_resolve_conflicts.py --conflicts "$c" --apply\n'
    )
    if check_cnb_yml(good_yml):
        errors.append(f'自检失败：合规的 .cnb.yml 被误报（{check_cnb_yml(good_yml)[0]}）。')
    bad_resolve = good_yml.replace(
        '--merge-sync', '--merge-sync --resolve-conflicts ours'
    )
    if not check_cnb_yml(bad_resolve):
        errors.append('自检失败：`--resolve-conflicts ours`（以 CNB 为准）没被拦。')
    bad_no_dispatch = good_yml.replace('ai_resolve_conflicts.py', 'something_else.py')
    if not check_cnb_yml(bad_no_dispatch):
        errors.append('自检失败：不派活的 .cnb.yml 没被拦（会退 1 停住而无人动）。')

    if check_machine_script('print("CONFLICTS=" + x)\n'):
        errors.append('自检失败：打了 CONFLICTS= 的脚本被误报。')
    if not check_machine_script('print("no line here")\n'):
        errors.append('自检失败：没打 CONFLICTS= 的脚本没被拦。')

    if check_dispatch_script('x = 1\n\n{mention}\n# @npc/WorkBuddyCode\n'):
        errors.append('自检失败：合规派活脚本被误报。')
    if not check_dispatch_script('x = 1\n- {mention}\n'):
        errors.append('自检失败：列表里的 @（不触发 NPC 事件）没被拦。')
    if not check_dispatch_script('\n{mention}\ncheckout --ours x\n'):
        errors.append('自检失败：派活脚本自己解冲突没被拦。')
    return errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description='冲突必须派给 NPC 智能体、不得以一侧为准（源 CNB #1774）')
    ap.add_argument('--root', default=None, help='仓库根（默认本文件上两级）')
    args = ap.parse_args(argv)

    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[1]

    errors = self_check()
    if errors:
        for e in errors:
            print(f'❌ {e}', file=sys.stderr)
        return 2

    cnb_yml = root / '.cnb.yml'
    machine = root / MACHINE_SCRIPT
    dispatch = root / DISPATCH_SCRIPT
    missing = [str(p) for p in (cnb_yml, machine, dispatch) if not p.is_file()]
    texts: dict[str, str] = {}
    for p in (cnb_yml, machine, dispatch):
        try:
            texts[p.name] = p.read_text(encoding='utf-8')
        except OSError:
            missing.append(str(p))
    if missing:
        print(f'❌ 输入不可用：读不到 {", ".join(sorted(set(missing)))} —— 本轮结论不可信', file=sys.stderr)
        return 2

    problems = (
        check_cnb_yml(texts['.cnb.yml'])
        + check_machine_script(texts[machine.name])
        + check_dispatch_script(texts[dispatch.name])
    )
    if problems:
        print('❌ 冲突派活检查未通过：', file=sys.stderr)
        for p in problems:
            print(f'  - {p}', file=sys.stderr)
        return 1
    print('✅ 跨仓冲突走「建卡 + @ NPC 智能体」派活，且没有以谁为准的一键合')
    return 0


if __name__ == '__main__':
    sys.exit(main())
