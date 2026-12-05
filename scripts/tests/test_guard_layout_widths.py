# -*- coding: utf-8 -*-
"""回归网：``scripts/guard_layout_widths.py``（容器 / 弹窗宽度字面量栅栏）。

2026-11-30 给守卫加了「弹窗宽度」这一层（块级扫描 ``<el-dialog>``）。新增逻辑有三个
**会静默退化**的点，逐个钉死：

1. **跨行属性**：``<el-dialog`` 的属性常一行一个，``width`` 单独占一行。若有人把块级
   扫描改回逐行正则，单行用例照样绿、跨行用例才报红——这是本文件的**变异探针**。
2. **误伤 ``label-width``**：全站 31 处 ``<el-form label-width="96px">`` 与弹窗宽度无关，
   正则里的 ``(?:^|\\s)`` 前缀就是为它准备的；退化成 ``width\\s*=`` 会立刻把表单全判红。
3. **容器规则被顶掉**：``_scan`` 原先 ``return hits``，改成 ``hits.extend(...)`` 时若写成
   ``return _scan_dialog_widths(text)``，弹窗绿了、1280/1400 容器规则静默失效。

⚠️ 用 ``unittest.TestCase`` 写法：``scripts_test`` job 跑
``python -m unittest discover``，pytest 风格的裸函数不会被收集。
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_GUARD_PATH = _REPO_ROOT / "scripts" / "guard_layout_widths.py"


def _load_guard():
    spec = importlib.util.spec_from_file_location("guard_layout_widths", _GUARD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class GuardLayoutWidthsDialogTest(unittest.TestCase):
    def setUp(self) -> None:
        self._guard = _load_guard()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._dir = Path(self._tmp.name)

    def _scan(self, body: str) -> list[tuple[int, str]]:
        path = self._dir / "case.vue"
        path.write_text(body, encoding="utf-8")
        return self._guard._scan(path)

    def test_single_line_literal_is_caught(self) -> None:
        hits = self._scan('<template>\n  <el-dialog v-model="v" width="520px" title="x" />\n</template>\n')
        self.assertEqual(len(hits), 1, hits)

    def test_multiline_attr_is_caught(self) -> None:
        """变异探针：逐行正则会漏掉这种写法（width 与标签不在同一行）。"""
        body = '<template>\n  <el-dialog\n    v-model="v"\n    width="520px"\n    title="x"\n  >\n  </el-dialog>\n</template>\n'
        hits = self._scan(body)
        self.assertEqual(len(hits), 1, hits)
        self.assertEqual(hits[0][0], 4, f'行号应指向 width 所在行：{hits}')

    def test_bound_string_literal_is_caught(self) -> None:
        hits = self._scan("<el-dialog :width=\"'640px'\" />\n")
        self.assertEqual(len(hits), 1, hits)

    def test_token_value_passes(self) -> None:
        hits = self._scan("<el-dialog :width=\"'var(--dialog-width-form)'\" />\n")
        self.assertEqual(hits, [])

    def test_percent_and_vw_pass(self) -> None:
        body = '<el-dialog width="100%" />\n<el-dialog width="40vw" />\n'
        self.assertEqual(self._scan(body), [])

    def test_dialog_allow_marker_passes(self) -> None:
        body = '<el-dialog width="800px" /* dialog-width-allow 表格列宽由列定义决定 */ />\n'
        self.assertEqual(self._scan(body), [])

    def test_multiple_dialogs_all_caught(self) -> None:
        body = '<el-dialog width="300px" />\n<el-dialog width="800px" />\n'
        self.assertEqual(len(self._scan(body)), 2)

    def test_label_width_not_caught(self) -> None:
        """``label-width`` 是表单标签宽，与弹窗宽度无关，不能误伤。"""
        body = '<el-form label-width="96px">\n  <el-form-item />\n</el-form>\n'
        self.assertEqual(self._scan(body), [])

    def test_container_literal_still_caught(self) -> None:
        """容器规则不能被弹窗扫描顶掉（#1506 / #1548 的既有防线）。"""
        hits = self._scan('<div class="shell" style="max-width: 1400px" />\n')
        self.assertEqual(len(hits), 1, hits)

    def test_container_allow_marker_passes(self) -> None:
        body = '<div class="shell" /> <!-- layout-width-allow 验收页固定宽度 -->\n'
        self.assertEqual(self._scan(body), [])


class GuardLayoutWidthsCliTest(unittest.TestCase):
    """退出码是 CI 真正消费的信号，``_scan`` 绿不代表命令行绿。"""

    def _run(self, body: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "case.vue"
            path.write_text(body, encoding="utf-8")
            return subprocess.run(
                [sys.executable, str(_GUARD_PATH), str(path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )

    def test_literal_exits_nonzero(self) -> None:
        proc = self._run('<el-dialog width="520px" />\n')
        self.assertEqual(proc.returncode, 1, proc.stderr)

    def test_token_exits_zero(self) -> None:
        proc = self._run("<el-dialog :width=\"'var(--dialog-width-confirm)'\" />\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
