"""`scripts/guard_reconcile_noop_pr.py` 的回归网（源 PR #3988，2026-12-23）。

判据的价值在于「改坏了会红」。这里除了喂变异后的 YAML dict，还留一条**真实文件回退探针**：
把仓库里那份工作流的条件改成「无条件开 PR」，再看守卫是否真的退 1——
只在内存 dict 上验，等于验了个和仓库无关的东西。

失败态也要验：工作流缺失必须退 2（「拿不到输入」不得读成「没有差」）。
"""

from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.guard_reconcile_noop_pr import (
    CLEANUP_ID,
    DIFFGATE_ID,
    WORKFLOW,
    InputError,
    judge,
    load_workflow,
    main,
)

BASE = load_workflow(WORKFLOW)


def _steps(doc: dict) -> list:
    for job in doc["jobs"].values():
        if isinstance(job, dict) and isinstance(job.get("steps"), list):
            return job["steps"]
    raise AssertionError("夹具里没有 steps")


def _clone() -> dict:
    return copy.deepcopy(BASE)


def _find_step(doc: dict, pred) -> dict:
    for step in _steps(doc):
        if isinstance(step, dict) and pred(step):
            return step
    raise AssertionError("找不到目标 step")


def _open_pr_step(doc: dict) -> dict:
    return _find_step(
        doc,
        lambda s: (
            "'/pulls'" in str(s.get("run") or "")
            and "'POST'" in str(s.get("run") or "")
        ),
    )


def _push_step(doc: dict) -> dict:
    return _find_step(
        doc, lambda s: "git push origin bridge/github-dev" in str(s.get("run") or "")
    )


class RealWorkflowTest(unittest.TestCase):
    def test_real_workflow_passes(self):
        self.assertEqual(judge(BASE), [])

    def test_report_mode_exits_zero(self):
        self.assertEqual(main(["--report"]), 0)


class MutationProbes(unittest.TestCase):
    """每条探针都必须在**真实工作流副本**上生效（改坏 → 红）。"""

    def test_missing_diffgate_step_is_red(self):
        doc = _clone()
        steps = _steps(doc)
        steps.remove(_find_step(doc, lambda s: s.get("id") == DIFFGATE_ID))
        problems = judge(doc)
        self.assertTrue(any("R1" in p for p in problems), problems)

    def test_commit_count_judge_instead_of_tree_is_red(self):
        doc = _clone()
        gate = _find_step(doc, lambda s: s.get("id") == DIFFGATE_ID)
        gate["run"] = str(gate["run"]).replace(
            "git diff --quiet", "git merge-base --is-ancestor"
        )
        problems = judge(doc)
        self.assertTrue(any("git diff --quiet" in p for p in problems), problems)

    def test_missing_empty_zero_fallback_is_red(self):
        doc = _clone()
        gate = _find_step(doc, lambda s: s.get("id") == DIFFGATE_ID)
        gate["run"] = "\n".join(
            line for line in str(gate["run"]).splitlines() if "EMPTY=0" not in line
        )
        problems = judge(doc)
        self.assertTrue(any("EMPTY=0" in p for p in problems), problems)

    def test_push_not_gated_is_red(self):
        doc = _clone()
        _push_step(doc)["if"] = "${{ steps.gate.outputs.ALREADY_CONVERGED != '1' }}"
        problems = judge(doc)
        self.assertTrue(any(p.startswith("R2") for p in problems), problems)

    def test_open_pr_not_gated_is_red(self):
        doc = _clone()
        _open_pr_step(doc).pop("if", None)
        problems = judge(doc)
        self.assertTrue(any(p.startswith("R3") for p in problems), problems)

    def test_missing_cleanup_is_red(self):
        doc = _clone()
        _steps(doc).remove(_find_step(doc, lambda s: s.get("id") == CLEANUP_ID))
        problems = judge(doc)
        self.assertTrue(any("R4" in p for p in problems), problems)

    def test_cleanup_without_delete_ref_is_red(self):
        doc = _clone()
        cleanup = _find_step(doc, lambda s: s.get("id") == CLEANUP_ID)
        cleanup["run"] = str(cleanup["run"]).replace("/git/refs/heads/", "/git/nope/")
        problems = judge(doc)
        self.assertTrue(any("/git/refs/heads/" in p for p in problems), problems)

    def test_cleanup_unconditional_is_red(self):
        """清理步若不再限定 EMPTY == '1'，会误关**真有内容**的 PR。"""
        doc = _clone()
        cleanup = _find_step(doc, lambda s: s.get("id") == CLEANUP_ID)
        cleanup["if"] = "${{ always() }}"
        problems = judge(doc)
        self.assertTrue(any(p.startswith("R4") for p in problems), problems)

    def test_cleanup_inverted_condition_is_red(self):
        """反向（`!= '1'`）比不清理更贵：那会在有内容时去关真 PR、删真分支。"""
        doc = _clone()
        cleanup = _find_step(doc, lambda s: s.get("id") == CLEANUP_ID)
        cleanup["if"] = f"${{{{ steps.{DIFFGATE_ID}.outputs.EMPTY != '1' }}}}"
        problems = judge(doc)
        self.assertTrue(any(p.startswith("R4") for p in problems), problems)


class FailureStateTest(unittest.TestCase):
    def test_missing_workflow_exits_two(self):
        with self.assertRaises(InputError):
            load_workflow(Path(ROOT) / ".github/workflows/__no_such_file__.yml")
        self.assertEqual(
            main(["--path", str(ROOT / ".github/workflows/__no_such_file__.yml")]), 2
        )

    def test_unparsable_workflow_exits_two(self):
        import tempfile

        with tempfile.NamedTemporaryFile(
            "w", suffix=".yml", delete=False, encoding="utf-8"
        ) as fh:
            fh.write("jobs: [oops\n")
            path = fh.name
        try:
            self.assertEqual(main(["--path", path]), 2)
        finally:
            Path(path).unlink(missing_ok=True)

    def test_real_file_revert_probe_is_red(self):
        """真实文件回退探针：把「开 PR 受 EMPTY 约束」从文件里删掉，守卫必须退 1。"""
        import tempfile

        text = WORKFLOW.read_text(encoding="utf-8")
        target = "        if: ${{ steps.diffgate.outputs.EMPTY != '1' }}\n"
        self.assertIn(
            target, text, "工作流里找不到开 PR 的约束条件——本探针需要跟着结构更新"
        )
        mutated = text.replace(target, "", 1)
        with tempfile.NamedTemporaryFile(
            "w", suffix=".yml", delete=False, encoding="utf-8", newline=""
        ) as fh:
            fh.write(mutated)
            path = fh.name
        try:
            self.assertEqual(main(["--path", path]), 1)
        finally:
            Path(path).unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
