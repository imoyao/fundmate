#!/usr/bin/env python3
"""`branch_protection_pr.py` 的回归网（源 CNB #586，2026-10-19）。  <!-- cross-repo-ref-allow -->

这份脚本只在一种情况下被调用：**合并成功、但直推被分支保护拒绝**。它要钉住三件事：

1. **幂等**：同一 head 已有 open PR ⇒ 复用，不再开一张（否则每轮都能开一张，看板变垃圾）；
2. **拿不到输入不得读成「不需要开」**：列 PR 失败 ⇒ 退 2 且明说结论不可信（#171 假绿纪律）；
3. **没有 token ≠ 什么都没发生**：合并结果**已经**在分支上了，要说清「现在只能人工开 PR」，
   而不是含糊地报一句失败（那是 2026-10-16 来回试两轮的老坑）。
"""

from __future__ import annotations

import importlib.util
import pathlib
import subprocess
import sys

import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_SCRIPT = _REPO_ROOT / "scripts" / "bridge" / "branch_protection_pr.py"


def _load():
    spec = importlib.util.spec_from_file_location("branch_protection_pr", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules["branch_protection_pr"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def mod():
    return _load()


def test_reuses_existing_open_pr(mod, monkeypatch):
    """已有同 head 的 open PR ⇒ 复用，**不再 POST 开新卡**（幂等键 = head 分支）。

    正文已含四问时连 PATCH 也不发：幂等不该变成每轮覆盖（人工补的内容会被冲掉）。
    探针：把 `ensure_pr` 里的 `if existing:` 删掉 ⇒ 本用例转红（会去 POST 开第二张）。
    """
    calls: list[tuple[str, str]] = []
    good_body = mod.render_body(base="dev", head="fix/cnb-dev-merge", reason="GH006", sha="abc123")

    def fake_api(path, *, token, method="GET", payload=None):
        calls.append((method, path))
        if method == "GET":
            return [
                {
                    "number": 42,
                    "html_url": "https://github.com/o/r/pull/42",
                    "body": good_body,
                }
            ]
        raise AssertionError("已有 open PR 且正文合规时不得再 POST/PATCH")

    monkeypatch.setattr(mod, "api", fake_api)
    res = mod.ensure_pr(
        repo="o/r",
        head="fix/cnb-dev-merge",
        base="dev",
        reason="GH006",
        sha="abc123",
        token="t",
        apply=True,
    )
    assert res["ok"] and "42" in res["detail"], res
    assert [m for m, _ in calls] == ["GET"], calls


def test_reused_pr_without_four_questions_gets_body_refreshed(mod, monkeypatch, tmp_path):
    """旧模板开出的 PR（正文缺四问）复用时要 PATCH 刷新正文，不能只返回幂等。

    现场：#3781 由旧模板开出、作者是真人（PAT），四问守卫不豁免 ⇒ 每轮都红。
    探针：删掉 `missing_four_questions` 那一支 ⇒ 本用例转红（body 不补、CI 继续红）。
    """
    calls: list[tuple[str, str, dict | None]] = []

    def fake_api(path, *, token, method="GET", payload=None):
        calls.append((method, path, payload))
        if method == "GET":
            return [
                {
                    "number": 42,
                    "html_url": "https://github.com/o/r/pull/42",
                    "body": "旧模板正文，没有四问",
                }
            ]
        return {}

    monkeypatch.setattr(mod, "api", fake_api)
    res = mod.ensure_pr(
        repo="o/r",
        head="fix/cnb-dev-merge",
        base="dev",
        reason="GH006",
        sha="abc123",
        token="t",
        apply=True,
    )
    assert res["ok"], res
    assert "刷新" in res["detail"], res
    patches = [(p, pl) for m, p, pl in calls if m == "PATCH"]
    assert len(patches) == 1, calls
    path, payload = patches[0]
    assert path == "/repos/o/r/pulls/42", path
    body = payload["body"]
    body_file = tmp_path / "pr-body-refresh.md"
    body_file.write_text(body, encoding="utf-8")
    guard = _REPO_ROOT / "scripts" / "guard_pr_four_questions.mjs"
    r = subprocess.run(
        ["node", str(guard), "--body-file", str(body_file)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert r.returncode == 0, r.stdout + r.stderr


def test_reused_pr_body_refresh_skipped_on_dry_run(mod, monkeypatch):
    """演练（无 `--apply`）只报告，不得顺手 PATCH 别人 PR 的正文。"""
    methods: list[str] = []

    def fake_api(path, *, token, method="GET", payload=None):
        methods.append(method)
        if method == "GET":
            return [{"number": 42, "html_url": "u", "body": "旧模板"}]
        raise AssertionError("演练不得写")

    monkeypatch.setattr(mod, "api", fake_api)
    res = mod.ensure_pr(
        repo="o/r",
        head="h",
        base="dev",
        reason="",
        sha="",
        token="t",
        apply=False,
    )
    assert res["ok"], res
    assert methods == ["GET"], methods


def test_no_token_still_reports_where_the_result_is(mod, monkeypatch):
    """没 token 时：结论是「分支上已有结果、请人工开 PR」，不是含糊的失败。

    探针：把那条 detail 改成 `"失败"` ⇒ 本用例转红。
    """
    monkeypatch.setattr(mod, "api", lambda *a, **kw: [])
    res = mod.ensure_pr(
        repo="o/r",
        head="fix/cnb-dev-merge",
        base="dev",
        reason="",
        sha="",
        token="",
        apply=True,
    )
    assert res["ok"] is False
    assert "fix/cnb-dev-merge" in res["detail"], res["detail"]
    assert "手工开 PR" in res["detail"], res["detail"]


def test_list_failure_is_inconclusive_not_ok(mod, monkeypatch):
    """列 PR 失败 ⇒ `main()` 退 2（结论不可信），**不得**退化成「没 PR ⇒ 去开一张」。"""

    def boom(path, *, token, method="GET", payload=None):
        raise RuntimeError("503 Service Unavailable")

    monkeypatch.setattr(mod, "api", boom)
    rc = mod.main(["--repo", "o/r", "--head", "h", "--base", "dev", "--apply"])
    assert rc == 2


def test_opened_pr_body_passes_four_questions_guard(mod, tmp_path):
    """自动开出的 PR 正文必须自带四问：用 user PAT 开 PR 时作者不是机器人、不豁免。

    探针：删掉 BODY 里的「## 验收标准」⇒ node 四问守卫退 1 ⇒ 本用例转红。
    """
    body = mod.BODY.format(
        base="dev",
        head="fix/cnb-dev-merge",
        reason="GH006: Required status check ...",
        sha="abc123456789",
    )
    body_file = tmp_path / "pr-body.md"
    body_file.write_text(body, encoding="utf-8")
    guard = _REPO_ROOT / "scripts" / "guard_pr_four_questions.mjs"
    r = subprocess.run(
        ["node", str(guard), "--body-file", str(body_file)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert r.returncode == 0, r.stdout + r.stderr


def test_dry_run_never_posts(mod, monkeypatch):
    """默认只报告：没有 `--apply` 时一次 POST 都不发。"""
    calls: list[str] = []
    monkeypatch.setattr(
        mod,
        "api",
        lambda path, *, token, method="GET", payload=None: calls.append(method) or [],
    )
    res = mod.ensure_pr(
        repo="o/r",
        head="h",
        base="dev",
        reason="",
        sha="",
        token="t",
        apply=False,
    )
    assert res["ok"] and "演练" in res["detail"], res
    assert calls == ["GET"], calls
