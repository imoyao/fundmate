#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""`scripts/bridge/ai_resolve_conflicts.py` 的回归网（源 CNB #1774）。  <!-- cross-repo-ref-allow -->

钉住四件事：

1. **不自动解冲突**：卡面写的是「请智能体逐处判断」，不是「整份取一侧」（用户明文否掉了
   「以谁的为准」）；脚本本身不碰 git 工作区、不含 `checkout --ours` 之类字样；
2. **`@` 提及必须单独成段、顶格**（列表 / 代码块 / 引用里的 `@` 不触发 NPC 事件）；
3. **幂等**：同一冲突组合（文件清单 + 两侧 sha）⇒ 已有未关闭卡就**不再建卡/不再召唤**；
   组合变了 ⇒ 只在**原卡**追加一条评论，不新建第二张卡；
4. **拿不到输入就退 2**：冲突清单为空、缺 `CNB_TOKEN` ⇒ 不建卡也不假装建了（#171 纪律）。
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys

import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_SCRIPT = _REPO_ROOT / "scripts" / "bridge" / "ai_resolve_conflicts.py"


def _load():
    sys.path.insert(0, str(_SCRIPT.parent))
    spec = importlib.util.spec_from_file_location("ai_resolve_conflicts", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules["ai_resolve_conflicts"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def mod():
    return _load()


def _body(mod, **kw):
    kw.setdefault("files", ["a.py", "docs/x.md"])
    kw.setdefault("cnb_sha", "aaa111")
    kw.setdefault("github_sha", "bbb222")
    kw.setdefault("build_url", "https://cnb.cool/x/-/build/logs/sn")
    return mod.build_body(**kw)


def test_body_declares_local_card_and_does_not_pick_a_side(mod):
    """卡面必须声明 CNB 本地卡，且**不许**出现「取 ours/theirs 一侧」的处置口径。"""
    body = _body(mod)
    assert "CNB 本地卡" in body
    assert "--resolve-conflicts" not in body
    assert "checkout --ours" not in body
    assert "逐" in body, "必须写清由智能体逐个冲突块判断（不是整份取一侧）"


def test_mention_is_standalone_paragraph(mod):
    """`@` 提及要能被平台识别：**行首顶格、独立成段**（列表 / 引用 / 代码块里的不算）。"""
    body = _body(mod)
    lines = body.splitlines()
    hits = [i for i, ln in enumerate(lines) if ln.startswith("@")]
    assert hits, f"卡面里找不到顶格起行的 @ 提及：\n{body}"
    for i in hits:
        assert i == 0 or lines[i - 1].strip() == "", "`@` 行的上一行必须空行（独立成段）"
        assert i == len(lines) - 1 or lines[i + 1].strip() == "", "`@` 行的下一行必须空行"


def test_conflict_files_are_listed_one_per_line(mod):
    body = _body(mod, files=["a.py", "b/c.md"])
    assert "- `a.py`" in body
    assert "- `b/c.md`" in body


def test_key_depends_on_files_and_both_shas(mod):
    """幂等键 = 冲突文件清单 + 两侧 sha：三者任一变了 ⇒ 键变（要再召唤一次）。"""
    base = mod.conflict_key(["a.py"], "aaa", "bbb")
    assert base == mod.conflict_key(["a.py"], "aaa", "bbb")
    assert base != mod.conflict_key(["a.py", "b.py"], "aaa", "bbb")
    assert base != mod.conflict_key(["a.py"], "aaa222", "bbb")
    assert base != mod.conflict_key(["a.py"], "aaa", "bbb222")


def test_parse_conflicts_dedupes_and_sorts(mod):
    assert mod.parse_conflicts("b.py,a.py,b.py") == ["a.py", "b.py"]
    assert mod.parse_conflicts("a.py\nb.py") == ["a.py", "b.py"]
    assert mod.parse_conflicts("") == []
    assert mod.parse_conflicts(None) == []


def test_same_key_is_idempotent(mod, monkeypatch):
    """同一冲突组合已有未关闭卡（正文含同 key）⇒ **不建卡、不评论**。"""
    posted: list[tuple[str, str]] = []

    def fake_cnb_api(path, *, method="GET", payload=None):  # noqa: ARG001
        if method == "GET" and "/issues?" in path:
            return [{"number": 9, "title": mod.TITLE}]
        if method == "GET" and path.endswith("/issues/9"):
            key = mod.conflict_key(["a.py"], "aaa", "bbb")
            return {"number": 9, "body": f"x\n<!-- conflict-key: {key} -->"}
        if method == "GET" and "/comments" in path:
            return []
        posted.append((method, path))
        raise AssertionError(f"同 key 时不得写：{method} {path}")

    monkeypatch.setattr(mod, "cnb_api", fake_cnb_api)
    rc = mod.dispatch(
        files=["a.py"], cnb_sha="aaa", github_sha="bbb", build_url="", npc=mod.DEFAULT_NPC, apply=True
    )
    assert rc == 0
    assert posted == []


def test_new_key_comments_on_existing_card_not_new_issue(mod, monkeypatch):
    """冲突组合变了 ⇒ 在**原卡**追加评论（不再新建第二张卡）。"""
    calls: list[tuple[str, str, dict | None]] = []

    def fake_cnb_api(path, *, method="GET", payload=None):
        calls.append((method, path, payload))
        if method == "GET" and "/issues?" in path:
            return [{"number": 9, "title": mod.TITLE}]
        if method == "GET" and path.endswith("/issues/9"):
            return {"number": 9, "body": "no key here"}
        if method == "GET" and "/comments" in path:
            return []
        if method == "POST":
            return {"number": 9}
        return []

    monkeypatch.setattr(mod, "cnb_api", fake_cnb_api)
    rc = mod.dispatch(
        files=["a.py", "b.py"], cnb_sha="aaa", github_sha="bbb", build_url="", npc=mod.DEFAULT_NPC, apply=True
    )
    assert rc == 0
    posts = [c for c in calls if c[0] == "POST"]
    assert len(posts) == 1 and posts[0][1].endswith("/issues/9/comments")
    assert not any(c[1].rstrip("/").endswith("/issues") for c in posts), "不得新建第二张卡"
    assert posts[0][2]["work_mode"] is True, "评论必须带 work_mode（替智能体打开写权限）"


def test_no_open_card_creates_one_with_work_mode(mod, monkeypatch):
    posts: list[tuple[str, dict]] = []

    def fake_cnb_api(path, *, method="GET", payload=None):
        if method == "GET":
            return []
        posts.append((path, payload or {}))
        return {"number": 3}

    monkeypatch.setattr(mod, "cnb_api", fake_cnb_api)
    rc = mod.dispatch(
        files=["a.py"], cnb_sha="aaa", github_sha="bbb", build_url="", npc=mod.DEFAULT_NPC, apply=True
    )
    assert rc == 0
    assert len(posts) == 1
    assert posts[0][0].rstrip("/").endswith("/-/issues")
    assert posts[0][1]["work_mode"] is True
    assert posts[0][1]["title"] == mod.TITLE


def test_dry_run_writes_nothing(mod, monkeypatch, capsys):
    monkeypatch.setattr(mod, "cnb_api", lambda *a, **k: (_ for _ in ()).throw(AssertionError("演练不得调 API")))
    rc = mod.dispatch(
        files=["a.py"], cnb_sha="aaa", github_sha="bbb", build_url="", npc=mod.DEFAULT_NPC, apply=False
    )
    assert rc == 0
    assert "@" in capsys.readouterr().out


def test_empty_conflict_list_exits_2(mod):
    """清单为空 ⇒ 退 2（拿不到输入 ≠ 没有冲突），绝不建一张空卡。"""
    assert mod.main(["--conflicts", ""]) == 2


def test_missing_token_exits_2(mod, monkeypatch):
    monkeypatch.delenv("CNB_TOKEN", raising=False)
    assert mod.main(["--conflicts", "a.py", "--apply"]) == 2


def test_comment_mention_is_standalone_too(mod):
    """追加评论里的 `@` 同样要独立成段（同一套召唤识别规则）。"""
    c = mod.build_comment(
        files=["a.py"], cnb_sha="aaa", github_sha="bbb", build_url="", npc=mod.DEFAULT_NPC
    )
    lines = c.splitlines()
    hits = [i for i, ln in enumerate(lines) if ln.startswith("@")]
    assert hits, f"评论里找不到顶格的 @：\n{c}"
    for i in hits:
        assert lines[i - 1].strip() == "" and (
            i == len(lines) - 1 or lines[i + 1].strip() == ""
        )


def test_script_never_touches_worktree_or_picks_a_side(mod):
    """脚本本身**不碰 git 工作区**、不判该留哪边：那是 NPC 的活（源 CNB #1774）。"""
    text = _SCRIPT.read_text(encoding="utf-8")
    for banned in ("checkout ", "merge --abort", "git rm", "--ours", "--theirs"):
        assert banned not in text, f"派活脚本里不该出现 {banned!r}（自动解冲突是已否掉的口径）"
