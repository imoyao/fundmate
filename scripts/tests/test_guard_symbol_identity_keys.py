"""`guard_symbol_identity_keys.py` 的回归网（D193）。

四条判据各有一个证伪探针——**守卫绿 ≠ 守卫有效**：每条都得证明它在真的违规上会转红，
否则「扫了 0 处」与「什么都没扫」看起来一模一样（CNB #171 的教训）。
"""

import importlib
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))


@pytest.fixture()
def guard():
    return importlib.import_module("guard_symbol_identity_keys")


def _write_module(root: Path, body: str) -> None:
    svc = root / "backend" / "app" / "services" / "x"
    svc.mkdir(parents=True, exist_ok=True)
    (svc / "mod.py").write_text(body, encoding="utf-8")


def test_真实仓库是绿的(guard):
    """存量（切完之后）不该有任何命中。"""
    assert guard.scan() == []
    assert guard.check_allow_reasons() == []


def test_字面量分组转红(guard, tmp_path, monkeypatch):
    """探针 1：`key = (txn.symbol ...)` 这种写法必须被抓到。"""
    _write_module(
        tmp_path,
        "def f(txns):\n"
        "    grouped = {}\n"
        "    key = (txn.symbol or '', txn.asset_type)\n"
        "    grouped.setdefault(key, []).append(txn)\n",
    )
    monkeypatch.setattr(guard, "SCAN_ROOT", tmp_path / "backend" / "app" / "services")
    monkeypatch.setattr(guard, "ALLOW", {})
    hits = guard.scan()
    assert len(hits) == 1
    assert "key = (txn.symbol" in hits[0][2]


def test_身份键写法不报红(guard, tmp_path, monkeypatch):
    """探针 2（反方向）：改成 transaction_identity 后必须放行，否则守卫会逼人加白名单。"""
    _write_module(
        tmp_path,
        "def f(txns):\n"
        "    grouped = {}\n"
        "    grouped.setdefault(transaction_identity(txn), []).append(txn)\n",
    )
    monkeypatch.setattr(guard, "SCAN_ROOT", tmp_path / "backend" / "app" / "services")
    monkeypatch.setattr(guard, "ALLOW", {})
    assert guard.scan() == []


def test_白名单理由为空转红(guard, monkeypatch):
    """探针 3：白名单必须写理由——空理由等于「永久豁免」，是最容易变垃圾桶的形态。"""
    monkeypatch.setattr(
        guard, "ALLOW", {"backend/app/services/summary_service.py": "  "}
    )
    problems = guard.check_allow_reasons()
    assert any("理由过短" in p for p in problems)


def test_白名单指向不存在的文件转红(guard, monkeypatch):
    """探针 4：文件改名/删除后白名单条目必须报出来，否则它永远豁免一个不存在的路径。"""
    monkeypatch.setattr(
        guard,
        "ALLOW",
        {"backend/app/services/__not_exist__.py": "这个文件已经删了但条目还在"},
    )
    problems = guard.check_allow_reasons()
    assert any("文件不存在" in p for p in problems)


def test_报告模式不判红(guard):
    """`--report` 只给清单，不影响退出码（供人工巡检用）。"""
    assert guard.main(["--report"]) == 0


def test_真实文件回退探针(guard):
    """把一处真实改动回滚成字面量分组，确认守卫真的转红，再逐字节还原。

    为什么要在**真实文件**上做这一条：tmp 目录里的探针只证明正则活着，证明不了
    「真实仓库里那几处是被规则挡住的、而不是恰好不在扫描范围」。
    """
    target = (
        REPO_ROOT / "backend" / "app" / "services" / "analytics" / "behavior_events.py"
    )
    original = target.read_bytes()
    text = original.decode("utf-8")
    assert "key = transaction_identity(txn)" in text
    try:
        target.write_bytes(
            text.replace(
                "key = transaction_identity(txn)",
                "key = getattr(txn, 'symbol', None) or ''",
            ).encode("utf-8")
        )
        hits = guard.scan()
        assert any(
            rel.endswith("behavior_events.py") for rel, _lineno, _text in hits
        ), "守卫没咬住真实回退"
    finally:
        target.write_bytes(original)
    assert guard.scan() == []
