#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨仓 `dev` 冲突 → 建卡 + 召唤 NPC 智能体逐处解（源 CNB #1774，2026-12-20）。  <!-- cross-repo-ref-allow -->

WHY 有这样一条通道
-----------------
两侧 `dev` 撞了同一批文件时，`machine_branch.py --merge-sync` 按设计**一个字节都不推**、
退 1。此前这里停住等人。中途试过「整份取一侧自动解」（`--resolve-conflicts ours`，
PR imoyao/fundmate#3810），用户 2026-12-20 明确否掉：

> 「不能说以谁的为准，这样肯定会出问题的……得有一个智能体去把这个任务完成了之后再去合并。」

⇒ 正确形态是**派活**：建一张卡 + `@` NPC（工作模式），由智能体逐个冲突块看两侧内容，
判断该留哪边、或把两份合起来，然后开 PR 合并。

本脚本就是那一脚：

1. 拿 `machine_branch.py` 打出的 `CONFLICTS=` 清单 + 两侧 sha，**建卡**（`work_mode: true`）；
2. 卡面顶部写 `> 📍 **CNB 本地卡**`（AGENTS.md：本地卡开卡即声明，且不过 GitHub）；
3. 卡面里的 `@` 提及**单独成段、顶格**——列表 / 代码块里的 `@` 不触发 NPC 事件；
4. 幂等键 = 冲突文件清单 + 两侧 sha；同键已有未关闭卡 ⇒ 直接跳过（再 push 一次会重复召唤）。

边界
----
- **只写 CNB**：不碰 GitHub（本仓 GitHub 侧只读镜像，写 GitHub 走别的通道）。
- **不自动解冲突**：脚本不碰 git 工作区，也不判断该留哪边——那是 NPC 的活。
- **拿不到输入就退 2**：冲突清单为空 / `CNB_TOKEN` 缺失 ⇒ 不建卡也不假装建了（#171 纪律）。
- **建卡失败退 1**：调用方（`.cnb.yml` 的 merge-sync stage）照样退 1，冲突这件事不会因此变好。

用法
----
    # 由 .cnb.yml 的 merge-sync stage 在 rc=1 时调用
    python scripts/bridge/ai_resolve_conflicts.py --apply \
        --conflicts "a.py,b.py" --build-url "$CNB_BUILD_WEB_URL"

    # 演练（不调 API，只打印将发送的卡面）
    python scripts/bridge/ai_resolve_conflicts.py --conflicts "a.py"
"""

from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from github_cnb_issues import _cnb_repo, cnb_api  # noqa: E402

# 卡的标题固定（幂等键 = 标题 + 正文里的 `conflict-key` 标记）。
TITLE = '[跨仓冲突] CNB dev ↔ GitHub dev 有合并冲突，待智能体逐处解'

# 默认召唤对象：用户 2026-12-20 点名「你自己，你这个模型」。
DEFAULT_NPC = '@npc/WorkBuddyCode(deepseek-v4.1-flash)'

# 幂等键写在正文/评论的 HTML 注释里（读者看不见、脚本看得见）。
KEY_LINE = '<!-- conflict-key: {} -->'
KEY_RE = '<!-- conflict-key: ([0-9a-f]{12}) -->'

# 两侧 ref 的候选（machine_branch 依次写过这些；推到 PUSH_* 的是 merge-sync 重抓过的）。
CNB_REF_CANDIDATES = (
    'refs/cross-bridge/push-cnb',
    'refs/cross-bridge/cnb-dev',
)
GH_REF_CANDIDATES = (
    'refs/cross-bridge/push-gh',
    'refs/cross-bridge/gh-dev',
)

# 卡面正文的骨架 —— 与回归网共享，改这里等于改契约。
BODY_TEMPLATE = """{local_marker}

## 发生了什么

CNB 流水线在把两侧 `dev` 合并时撞了冲突，`machine_branch.py` 按设计**一个字节都没推**、退 1。

**刻意不自动解**：不能「以谁的为准」整份取一侧（那会悄悄丢掉另一侧的改动）。要由智能体逐处看
两侧内容，判断该留哪边、或把两份合起来，再开 PR 合并（源 CNB #1774 用户 2026-12-20 拍板）。

## 现场

- CNB `dev`：`{cnb_sha}`
- GitHub `dev`：`{github_sha}`
- 冲突文件（{n} 个）：

{files}

- 构建日志：{build_url}

## 请负责的智能体做的事

1. **取两侧内容**：`git fetch https://cnb.cool/duoduobei/fundmate.git dev` 与
   `git fetch https://github.com/imoyao/fundmate.git dev`；对每个冲突文件分别看
   两侧版本与 merge-base（`git show <sha>:<path>`），**逐个冲突块**判断：
   该留 A、留 B、还是两份都要（合起来）。
2. **动手**：基于 CNB `dev` 建分支（`rescue/conflict-<日期>`），合入 GitHub `dev`，解完冲突
   后跑相关测试 / 守卫（`scripts/tests`、`backend` 相关用例）。
3. **交付**：推分支并在 GitHub 开 PR 到 `dev`，正文写清**每处冲突怎么解的、依据是什么**
   （四问写全）；等门禁绿、人 review 后合入。
4. **拿不准就别猜**：治理文件（`.cnb.yml` / `AGENTS.md` / `docs/spec/*`）分歧点写在本卡评论里，
   等 owner 拍板。
5. **收口**：解完在本卡评论写明结论并关闭本卡。

{mention}

上面这段提及是**召唤**：请按「请负责的智能体做的事」处理这张卡 —— 逐个冲突文件判断该留哪边 /
把两份合起来，解完冲突后开 PR 到 GitHub `dev`。

{key}
"""

COMMENT_TEMPLATE = """两侧 `dev` 又撞出新的冲突组合（{n} 个文件），请按卡面「请负责的智能体做的事」处理。

- CNB `dev`：`{cnb_sha}`
- GitHub `dev`：`{github_sha}`
- 冲突文件：

{files}

- 构建日志：{build_url}

{mention}

{key}
"""


def sha12(*parts: str) -> str:
    """幂等键：冲突文件清单 + 两侧 sha 的 sha1 前 12 位。"""
    h = hashlib.sha1('\n'.join(parts).encode('utf-8')).hexdigest()
    return h[:12]


def conflict_key(files: list[str], cnb_sha: str, github_sha: str) -> str:
    return sha12('|'.join(sorted(files)), cnb_sha or '?', github_sha or '?')


def _files_block(files: list[str]) -> str:
    return '\n'.join(f'- `{f}`' for f in files)


def build_body(
    *,
    files: list[str],
    cnb_sha: str,
    github_sha: str,
    build_url: str,
    npc: str = DEFAULT_NPC,
) -> str:
    """卡面正文。`@` 提及必须**单独成段、顶格**（列表 / 代码块里的 `@` 不触发 NPC 事件）。"""
    return BODY_TEMPLATE.format(
        local_marker='> 📍 **CNB 本地卡**（CNB 侧流水线自建，不镜像到 GitHub）',
        n=len(files),
        files=_files_block(files),
        cnb_sha=cnb_sha or '（未取到）',
        github_sha=github_sha or '（未取到）',
        build_url=build_url or '（未取到）',
        mention=npc,
        key=KEY_LINE.format(conflict_key(files, cnb_sha, github_sha)),
    )


def build_comment(
    *,
    files: list[str],
    cnb_sha: str,
    github_sha: str,
    build_url: str,
    npc: str = DEFAULT_NPC,
) -> str:
    return COMMENT_TEMPLATE.format(
        mention=npc,
        n=len(files),
        files=_files_block(files),
        cnb_sha=cnb_sha or '（未取到）',
        github_sha=github_sha or '（未取到）',
        build_url=build_url or '（未取到）',
        key=KEY_LINE.format(conflict_key(files, cnb_sha, github_sha)),
    )


def parse_conflicts(raw: str | None) -> list[str]:
    """把 `a.py,b.py`（或含换行的）解成去重、排序好的文件清单。"""
    if not raw:
        return []
    parts = [p.strip() for p in raw.replace('\n', ',').split(',')]
    return sorted({p for p in parts if p})


def _git(argv: list[str], cwd: str) -> str:
    r = subprocess.run(
        ['git', *argv], cwd=cwd, capture_output=True, text=True, encoding='utf-8', errors='replace'
    )
    return (r.stdout or '').strip() if r.returncode == 0 else ''


def resolve_sha(candidates: tuple[str, ...], cwd: str) -> str:
    """按候选顺序取第一个能 rev-parse 出来的 sha（取不到返回空串，卡面写「未取到」）。"""
    for ref in candidates:
        sha = _git(['rev-parse', '--verify', '--quiet', ref], cwd)
        if sha:
            return sha
    return ''


def list_open_titled() -> list[dict]:
    """列出未关闭、标题等于 `TITLE` 的卡（分页拉全）。"""
    repo = _cnb_repo()
    out: list[dict] = []
    page = 1
    while True:
        qs = f'page={page}&page_size=100&state=open'
        batch = cnb_api(f'/{repo}/-/issues?{qs}') or []
        if not isinstance(batch, list):
            break
        for it in batch:
            if isinstance(it, dict) and it.get('title') == TITLE:
                out.append(it)
        if len(batch) < 100:
            break
        page += 1
    return out


def _issue_has_key(number: int, key: str) -> bool:
    """这张卡的正文或任一评论里有没有同一个幂等键。"""
    repo = _cnb_repo()
    detail = cnb_api(f'/{repo}/-/issues/{number}') or {}
    if f'conflict-key: {key}' in str(detail.get('body') or ''):
        return True
    comments = cnb_api(f'/{repo}/-/issues/{number}/comments?page=1&page_size=100') or []
    for c in comments if isinstance(comments, list) else []:
        if f'conflict-key: {key}' in str((c or {}).get('body') or ''):
            return True
    return False


def dispatch(
    *,
    files: list[str],
    cnb_sha: str,
    github_sha: str,
    build_url: str,
    npc: str,
    apply: bool,
) -> int:
    key = conflict_key(files, cnb_sha, github_sha)
    body = build_body(
        files=files, cnb_sha=cnb_sha, github_sha=github_sha, build_url=build_url, npc=npc
    )
    if not apply:
        print(body)
        return 0

    existing = list_open_titled()
    if existing:
        number = int(existing[0].get('number') or 0)
        if number and _issue_has_key(number, key):
            print(f'ℹ️ 同一冲突组合已在卡 #{number} 里派过（conflict-key={key}）—— 不重复建卡/召唤')
            return 0
        comment = build_comment(
            files=files, cnb_sha=cnb_sha, github_sha=github_sha, build_url=build_url, npc=npc
        )
        cnb_api(
            f'/{_cnb_repo()}/-/issues/{number}/comments',
            method='POST',
            payload={'body': comment, 'work_mode': True},
        )
        print(f'✅ 已在卡 #{number} 追加评论并再次 @ 智能体（conflict-key={key}）')
        return 0

    created = cnb_api(
        f'/{_cnb_repo()}/-/issues',
        method='POST',
        payload={'title': TITLE, 'body': body, 'work_mode': True},
    )
    number = (created or {}).get('number', '?')
    print(f'✅ 已建冲突卡 #{number} 并 @ 智能体（conflict-key={key}）')
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description='跨仓 dev 冲突 → 建卡 + 召唤 NPC 智能体',  # cross-repo-ref-allow
    )
    ap.add_argument('--conflicts', required=True, help='冲突文件清单（逗号或换行分隔）')
    ap.add_argument('--apply', action='store_true', help='真正建卡/评论（默认只打印卡面）')
    ap.add_argument('--cwd', default='.', help='git 仓库路径（取两侧 sha 用）')
    ap.add_argument('--cnb-sha', default='', help='显式给 CNB dev 的 sha（默认从临时 ref 取）')
    ap.add_argument('--github-sha', default='', help='显式给 GitHub dev 的 sha')
    ap.add_argument('--build-url', default='', help='本次构建日志链接')
    ap.add_argument('--npc', default=DEFAULT_NPC, help=f'要 @ 的 NPC（默认 {DEFAULT_NPC}）')
    args = ap.parse_args(argv)

    files = parse_conflicts(args.conflicts)
    if not files:
        print('❌ 没拿到冲突文件清单 —— 结论不可信，不建卡', file=sys.stderr)
        return 2

    if args.apply and not os.environ.get('CNB_TOKEN'):
        print('❌ 缺少 CNB_TOKEN —— 无法建卡/评论（不假装建了）', file=sys.stderr)
        return 2

    cnb_sha = args.cnb_sha or resolve_sha(CNB_REF_CANDIDATES, args.cwd)
    github_sha = args.github_sha or resolve_sha(GH_REF_CANDIDATES, args.cwd)
    try:
        return dispatch(
            files=files,
            cnb_sha=cnb_sha,
            github_sha=github_sha,
            build_url=args.build_url,
            npc=args.npc,
            apply=args.apply,
        )
    except Exception as exc:  # noqa: BLE001 - 建卡失败要退回调用方，不能静默
        print(f'❌ 建卡/评论失败：{exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
