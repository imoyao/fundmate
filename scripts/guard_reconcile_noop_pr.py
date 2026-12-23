#!/usr/bin/env python3
"""空桥不开 PR：`dev-reconcile.yml` 的「无内容差」判据（源 PR #3988，2026-12-23）。

## 为什么需要它

`.github/workflows/dev-reconcile.yml` 每天把 CNB `dev` 合进 `bridge/github-dev` 再开 PR。
它的语义是「把 CNB 有、GitHub 没有的东西搬过来」——**差集为 0 时，PR 存在的理由也为零**。

实测（2026-12-23，PR #3988）：`dev` 领先桥分支 11 个提交，桥分支只多自己那个
`Merge remote-tracking branch 'cnb/dev'`；两者试算合并的唯一冲突是
`docs/spec/api.md` 的 `AUTO-ENDPOINTS` 自动段（「共 364 条」vs「共 366 条」），
而那段由 `scripts/check_api_conventions.py --write` 生成、文件里明写勿手改。
⇒ 那张 PR 没有任何可评审内容，却开着等人手工关。**没有判据 ⇒ 明天还会长一张。**

判据必须落在**树**上而不是提交数上：空合并提交会让 `rev-list` 有差、内容却没有，
那正是要拦的形态（`git diff --quiet` 而非 `merge-base --is-ancestor`）。

## 判据（四条，任一不满足即红）

- **R1 内容差判定真的存在**：有一步（`id: diffgate`）跑 `git diff --quiet origin/dev <桥分支 ref>`
  并把结果写进 `$GITHUB_OUTPUT` 的 `EMPTY`；拿不到 ref 时必须显式写 `EMPTY=0`
  （「读不到」不得退化成「没有差」——本仓 #171 / #450 的假绿纪律）。
- **R2 推送受它约束**：「推送 bridge/github-dev」步的 `if` 必须引用 `steps.diffgate.outputs.EMPTY`，
  否则空桥仍会被推上去（改写分支、刷新 PR 头）。
- **R3 开 PR 受它约束**：「确保 PR 存在并挂 automerge」步的 `if` 同样必须引用它，
  这一条是**主判据**：没有它，前面三步全白做。
- **R4 空桥要打扫**：存在一步（`id: empty-bridge-cleanup`）在 `EMPTY == '1'` 时
  关掉旧 PR（`PATCH /pulls/<n>` 带 `state: closed`）并删掉桥分支
  （`DELETE /git/refs/heads/<branch>`）——只「不新开」不「关旧的」，看板照样脏。

## 边界（不判什么）

- 不判 GitHub 侧行为是否真的生效（跑没跑、关没关），只看工作流定义；
  「工作流改了但没人跑」这类由 `guard_schedule_checkout_ref` / 运行记录去管。
- 不判桥分支该不该存在、也不判冲突怎么解：有冲突仍交人工/智能体逐块判（仓规）。
- 注释里的同名字样不算数：判据只读 YAML 的 `run:` / `if:` 值，不 grep 全文。

失败态：工作流文件读不到 / 解析失败 / 找不到 `reconcile` job 的 steps ⇒ 退出码 2
（「拿不到输入」不得读成「没有差」）。

用法：
    python scripts/guard_reconcile_noop_pr.py            # 判定仓库里的工作流
    python scripts/guard_reconcile_noop_pr.py --report    # 打印各条命中情况
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "dev-reconcile.yml"

DIFFGATE_ID = "diffgate"
CLEANUP_ID = "empty-bridge-cleanup"
BRIDGE_BRANCH = "bridge/github-dev"

#: 「推送」步的识别特征（只认命令，不认步骤名——步骤名会被改）
PUSH_MARKER = "git push origin " + BRIDGE_BRANCH
#: 「开 PR」步的识别特征
OPEN_PR_MARKER = "'/pulls'"
POST_MARKER = "'POST'"


class InputError(RuntimeError):
    """拿不到输入（文件缺失 / 结构不认识）——必须退 2，不得当成通过。"""


def load_workflow(path: Path = WORKFLOW) -> dict[str, Any]:
    import yaml

    if not path.exists():
        raise InputError(f"工作流不存在：{path}")
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise InputError(f"工作流解析失败：{exc}") from exc
    if not isinstance(doc, dict):
        raise InputError("工作流不是 YAML 映射")
    return doc


def _steps(doc: dict[str, Any]) -> list[dict[str, Any]]:
    jobs = doc.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        raise InputError("工作流没有 jobs")
    for job in jobs.values():
        if isinstance(job, dict) and isinstance(job.get("steps"), list):
            steps = [s for s in job["steps"] if isinstance(s, dict)]
            if steps:
                return steps
    raise InputError("工作流里没有任何 step")


def _run(step: dict[str, Any]) -> str:
    return str(step.get("run") or "")


def _cond(step: dict[str, Any]) -> str:
    return str(step.get("if") or "")


def _by_id(steps: list[dict[str, Any]], step_id: str) -> dict[str, Any] | None:
    for step in steps:
        if str(step.get("id") or "") == step_id:
            return step
    return None


def _find(steps: list[dict[str, Any]], *markers: str) -> dict[str, Any] | None:
    for step in steps:
        run = _run(step)
        if all(marker in run for marker in markers):
            return step
    return None


def judge(doc: dict[str, Any]) -> list[str]:
    """返回问题清单；空表示通过。纯函数，测试可直接喂变异后的 dict。"""
    steps = _steps(doc)
    problems: list[str] = []

    # ── R1 内容差判定 ──
    gate = _by_id(steps, DIFFGATE_ID)
    if gate is None:
        problems.append(f"R1 缺少内容差判定步（`id: {DIFFGATE_ID}`）：空桥会照样开 PR")
    else:
        run = _run(gate)
        if "git diff --quiet" not in run:
            problems.append(
                "R1 判定步没有 `git diff --quiet`：按提交数判会放过空合并提交"
            )
        if "origin/dev" not in run:
            problems.append("R1 判定步没有与 `origin/dev` 比：基线不明，结论不可信")
        if "EMPTY" not in run:
            problems.append(
                "R1 判定步没有把结论写进 `$GITHUB_OUTPUT` 的 `EMPTY`：下游接不上"
            )
        if "EMPTY=0" not in run.replace(" ", ""):
            problems.append(
                "R1 拿不到桥分支 ref 时没有显式写 `EMPTY=0`：读不到被当成「没有差」"
            )

    # ── R2 推送受约束 ──
    push = _find(steps, PUSH_MARKER)
    if push is None:
        problems.append(f"R2 找不到推送步（`{PUSH_MARKER}`）：工作流结构变了，判据失效")
    elif DIFFGATE_ID not in _cond(push):
        problems.append(
            f"R2 推送步的 `if` 没有引用 `steps.{DIFFGATE_ID}.outputs.EMPTY`：空桥仍会被推"
        )

    # ── R3 开 PR 受约束（主判据）──
    open_pr = _find(steps, OPEN_PR_MARKER, POST_MARKER)
    if open_pr is None:
        problems.append("R3 找不到开 PR 步：工作流结构变了，判据失效")
    elif DIFFGATE_ID not in _cond(open_pr):
        problems.append(
            f"R3 开 PR 步的 `if` 没有引用 `steps.{DIFFGATE_ID}.outputs.EMPTY`：空 PR 照样会长出来"
        )

    # ── R4 空桥打扫 ──
    cleanup = _by_id(steps, CLEANUP_ID)
    if cleanup is None:
        problems.append(
            f"R4 缺少空桥清理步（`id: {CLEANUP_ID}`）：只「不新开」不「关旧的」，看板照样脏"
        )
    else:
        cond = " ".join(_cond(cleanup).split())
        # 必须**恰好**是「空桥才清理」。写成 `!= '1'` 是最危险的反向：
        # 那会在**有内容**时去关真 PR、删真分支（比不清理贵得多）。
        if f"steps.{DIFFGATE_ID}.outputs.EMPTY == '1'" not in cond:
            problems.append(
                f"R4 清理步的 `if` 必须写明 `steps.{DIFFGATE_ID}.outputs.EMPTY == '1'`"
                "（写成 != / 无条件都会误关有内容的 PR）"
            )
        run = _run(cleanup)
        if "/pulls/" not in run or "closed" not in run:
            problems.append("R4 清理步没有关旧 PR（`/pulls/<n>` + `state: closed`）")
        if "/git/refs/heads/" not in run:
            problems.append(
                "R4 清理步没有删桥分支（`DELETE /git/refs/heads/<branch>`）"
            )
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="空桥不开 PR 判据（源 PR #3988）")
    ap.add_argument("--report", action="store_true", help="打印各条判据的命中情况")
    ap.add_argument("--path", default=str(WORKFLOW), help="工作流路径（默认真实文件）")
    args = ap.parse_args(argv)

    try:
        doc = load_workflow(Path(args.path))
        problems = judge(doc)
    except InputError as exc:
        print(f"✗ {exc}")
        print("结论不可信（拿不到输入 ≠ 没有差），本次不判定。")
        return 2

    if problems:
        print(f"✗ 空桥判据未通过（{len(problems)} 项）：")
        for item in problems:
            print(f"  · {item}")
        return 1

    if args.report:
        print("R1 内容差判定：有（树比较 + 显式 EMPTY=0 兜底）")
        print("R2 推送受约束：有")
        print("R3 开 PR 受约束：有")
        print("R4 空桥打扫：有（关旧 PR + 删桥分支）")
    print("OK: 桥分支与 dev 无内容差时，不推送、不开 PR，并清理旧 PR 与桥分支")
    return 0


if __name__ == "__main__":
    sys.exit(main())
