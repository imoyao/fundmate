"""``guard_import_ui.py`` 的回归网。

钉三件事：
1. **GROW**：任何一类计数超出基线必红（用临时文件 + 独立基线目录做真实扫描，
   不 mock 内部函数——mock 过的守卫测不出正则写错）。
2. **SHRINK**：计数下降放行并提示（只减不增语义的另一半）。
3. **基线漂移**：基线里的文件被删除 / 新文件带违规计数，都要给出可读的错。
"""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "guard_import_ui.py"
_spec = importlib.util.spec_from_file_location("guard_import_ui", _SCRIPT)
guard = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("guard_import_ui", guard)
_spec.loader.exec_module(guard)  # type: ignore[union-attr]


@pytest.fixture()
def sandbox(monkeypatch: pytest.MonkeyPatch) -> Path:
    """临时目录伪装成 REPO_ROOT：SCAN_DIRS 指向 views 下的两套导入页结构。"""
    root = Path(tempfile.mkdtemp())
    (root / "frontend" / "src" / "views" / "asset" / "investment" / "import").mkdir(
        parents=True
    )
    (root / "frontend" / "src" / "views" / "asset" / "investment" / "mcp-import").mkdir(
        parents=True
    )
    (root / "scripts").mkdir()
    monkeypatch.setattr(guard, "REPO_ROOT", root)
    monkeypatch.setattr(
        guard,
        "SCAN_DIRS",
        [
            root / "frontend" / "src" / "views" / "asset" / "investment" / "import",
            root / "frontend" / "src" / "views" / "asset" / "investment" / "mcp-import",
        ],
    )
    monkeypatch.setattr(
        guard, "BASELINE_PATH", root / "scripts" / "import-ui-baseline.json"
    )
    return root


def _write_vue(root: Path, name: str, body: str) -> Path:
    p = root / "frontend" / "src" / "views" / "asset" / "investment" / "import" / name
    p.write_text(body, encoding="utf-8")
    return p


def _run(args: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = guard.main(args)
    return code, buf.getvalue()


def _seed_baseline(root: Path, files: dict) -> None:
    (root / "scripts" / "import-ui-baseline.json").write_text(
        json.dumps({"version": 1, "files": files}, ensure_ascii=False),
        encoding="utf-8",
    )


def test_grow_small_size_fails(sandbox: Path) -> None:
    """R1 GROW：基线 0 的文件新增一个 size="small" 必红。"""
    p = _write_vue(sandbox, "a.vue", '<el-button size="small">x</el-button>')
    _seed_baseline(
        sandbox,
        {
            p.relative_to(sandbox).as_posix(): {
                "small": 0,
                "em_font": 0,
                "btn_height": 0,
            }
        },
    )

    code, out = _run([])
    assert code == 1
    assert "small: 1 > 基线 0" in out


def test_non_button_small_not_counted(sandbox: Path) -> None:
    """R1 收窄（二期）：el-tag / el-table / el-input 的 size="small" 是行内
    密度语义，不是按钮档位债——不计数、不进基线（修正早期字符串正则误伤）。"""
    body = (
        '<el-tag size="small">重复</el-tag>\n'
        '<el-table size="small" />\n'
        '<el-input size="small" />\n'
        '<el-button-group><el-button>a</el-button></el-button-group>\n'
    )
    p = _write_vue(sandbox, "tags.vue", body)
    _seed_baseline(
        sandbox,
        {
            p.relative_to(sandbox).as_posix(): {
                "small": 0,
                "em_font": 0,
                "btn_height": 0,
            }
        },
    )

    code, out = _run([])
    assert code == 0
    assert "small" not in out  # 无计数漂移提示


def test_multiline_el_button_small_counted(sandbox: Path) -> None:
    """多行属性的 el-button 开标签也能命中（扫描器跨行匹配）。"""
    p = _write_vue(
        sandbox,
        "multi.vue",
        '<el-button\n  link\n  size="small"\n  @click="x">补全</el-button>',
    )
    _seed_baseline(
        sandbox,
        {
            p.relative_to(sandbox).as_posix(): {
                "small": 0,
                "em_font": 0,
                "btn_height": 0,
            }
        },
    )

    code, out = _run([])
    assert code == 1
    assert "small: 1 > 基线 0" in out


def test_button_tag_with_gt_in_attr_value_counted(sandbox: Path) -> None:
    """开标签属性值内含 ``>``（v-if 比较）不截断：裸 ``[^>]*>`` 会在
    ``rows.length > 1`` 处提前收口、把 size 漏在匹配段外（二期修掉的盲区）。"""
    p = _write_vue(
        sandbox,
        "gt.vue",
        '<el-button\n  v-if="rows.length > 1"\n  size="small"\n  @click="x"\n>\n  批量\n</el-button>',
    )
    _seed_baseline(
        sandbox,
        {
            p.relative_to(sandbox).as_posix(): {
                "small": 0,
                "em_font": 0,
                "btn_height": 0,
            }
        },
    )

    code, out = _run([])
    assert code == 1
    assert "small: 1 > 基线 0" in out


def test_grow_em_font_fails(sandbox: Path) -> None:
    """R2 GROW：新增 font-size em 必红；px/rem/% 不在判据内（stylelint 分工）。"""
    p = _write_vue(
        sandbox,
        "b.vue",
        ".x { font-size: 0.7em; } .y { font-size: 13px; } .z { font-size: 1.2rem; }",
    )
    _seed_baseline(
        sandbox,
        {
            p.relative_to(sandbox).as_posix(): {
                "small": 0,
                "em_font": 0,
                "btn_height": 0,
            }
        },
    )

    code, out = _run([])
    assert code == 1
    assert "em_font: 1 > 基线 0" in out


def test_percent_font_not_counted(sandbox: Path) -> None:
    """R2 口径：% 与 rem 是本仓放行惯用法（em 的等价替代走 %）——
    相对缩放的符号/标点用 70% == 0.7em，视觉零变化而 R2 基线可清零。"""
    p = _write_vue(
        sandbox,
        "pct.vue",
        ".a { font-size: 70%; } .b { font-size: 0.8rem; }",
    )
    _seed_baseline(
        sandbox,
        {
            p.relative_to(sandbox).as_posix(): {
                "small": 0,
                "em_font": 0,
                "btn_height": 0,
            }
        },
    )

    code, _out = _run([])
    assert code == 0


def test_btn_height_inside_el_button_rule_counts(sandbox: Path) -> None:
    """R3：高度声明只在 ``.el-button`` 选择器规则块内计数，普通规则不误伤。"""
    body = (
        ".row-actions :deep(.el-button) {\n"
        "  min-height: 24px;\n"
        "}\n"
        ".plain {\n"
        "  height: 40px;\n"
        "}\n"
    )
    p = _write_vue(sandbox, "c.vue", body)
    _seed_baseline(
        sandbox,
        {
            p.relative_to(sandbox).as_posix(): {
                "small": 0,
                "em_font": 0,
                "btn_height": 1,
            }
        },
    )

    code, _ = _run([])
    assert code == 0  # 基线贴合（1 处刻意设计）放行

    # GROW：再叠一处 height 覆盖即红
    p.write_text(
        body + ".more :deep(.el-button) {\n  height: 32px;\n}\n", encoding="utf-8"
    )
    code, out = _run([])
    assert code == 1
    assert "btn_height: 2 > 基线 1" in out


def test_shrink_passes_with_hint(sandbox: Path) -> None:
    """SHRINK：清理后计数下降放行，并提示可收紧基线。"""
    p = _write_vue(sandbox, "a.vue", '<el-button size="default">x</el-button>')
    _seed_baseline(
        sandbox,
        {
            p.relative_to(sandbox).as_posix(): {
                "small": 3,
                "em_font": 0,
                "btn_height": 0,
            }
        },
    )

    code, out = _run([])
    assert code == 0
    assert "[hint]" in out and "small: 3 → 0" in out


def test_baseline_file_removed_fails(sandbox: Path) -> None:
    """基线里的文件被删掉必红：基线是契约，不是随手可弃的清单。"""
    _seed_baseline(
        sandbox,
        {
            "frontend/src/views/asset/investment/import/gone.vue": {
                "small": 0,
                "em_font": 0,
                "btn_height": 0,
            }
        },
    )

    code, out = _run([])
    assert code == 1
    assert "已不存在" in out


def test_new_file_with_violation_and_no_baseline_entry_fails(sandbox: Path) -> None:
    """新文件带违规且基线无条目：直接红，不静默放行。"""
    _write_vue(sandbox, "new.vue", '<el-button size="small">x</el-button>')
    _seed_baseline(sandbox, {})

    code, out = _run([])
    assert code == 1
    assert "基线无此文件" in out


def test_report_rewrites_baseline_to_current(sandbox: Path) -> None:
    """--report 把基线回写为当前计数（首次采集与收紧共用同一入口）。"""
    _write_vue(sandbox, "a.vue", '<el-button size="small">x</el-button>')

    code, _out = _run(["--report"])
    assert code == 0
    data = json.loads(guard.BASELINE_PATH.read_text(encoding="utf-8"))
    assert data["version"] == 1
    rel = "frontend/src/views/asset/investment/import/a.vue"
    assert data["files"][rel]["small"] == 1
