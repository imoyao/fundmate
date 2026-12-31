# -*- coding: utf-8 -*-
"""回归网：`scripts/guard_layer_direction.py` 的包级规则 R8 / R9（M28 步骤6，#4278）。

覆盖（守卫绿 ≠ 守卫有效，故大多是变异探针）：
1. 真实仓库通过（R1~R9 全绿、R9 基线与代码精确一致、R8_ALLOWLIST 无陈旧条目）；
2. R9 合法出口放行：`__init__.py` 重导出名、`api.py`、同包内部 import；
3. R9 非法形态转红：深路径 from-import、伪装子模块 from-import、`import a.b.c`、
   相对跨包 from-import、`importlib.import_module` 字面量；
4. R9 冻结基线：命中基线放行、基线陈旧（代码已删）转红、`--freeze` 按当前代码重写；
5. R8：common → 单域服务包转红、common → 平台包放行、allowlist 按「源模块 → 目标模块」精确匹配；
6. R2 包级探针（`services/<ctx>` → `domains/*/views`）；
7. 输入不可信：app 目录缺失 / 基线缺失一律退出码 2，不得退化成「通过」；
8. CLI 入口退出码与 `check` 一致。

跑法：``python -m unittest discover -s scripts/tests -p "test_*.py"``
（scripts_test job 只收集 ``unittest.TestCase`` 子类）。
"""

from __future__ import annotations

import ast
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[2]
_GUARD_PATH = _REPO_ROOT / 'scripts' / 'guard_layer_direction.py'
_REAL_APP_DIR = _REPO_ROOT / 'backend' / 'app'


def _load_guard():
    spec = importlib.util.spec_from_file_location('guard_layer_direction', _GUARD_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


_SKELETON = {
    'services/__init__.py': '',
    'services/common/__init__.py': '',
    'services/common/helper.py': 'HELPER = 1\n',
    'services/common/probe.py': 'VALUE = 1\n',
    'services/alpha/__init__.py': (
        'from app.services.alpha.alpha_service import AlphaService\n__all__ = ["AlphaService"]\n'
    ),
    'services/alpha/alpha_service.py': 'class AlphaService:\n    pass\n',
    'services/alpha/internal.py': 'INTERNAL = 1\n',
    'services/alpha/api.py': 'def helper():\n    return 1\n',
    'services/beta/__init__.py': 'class BetaService:\n    pass\n',
    'services/beta/consumer.py': 'VALUE = 1\n',
    'services/adapters/__init__.py': '',
    'services/adapters/fetcher.py': 'class Fetcher:\n    pass\n',
    'domains/__init__.py': '',
    'domains/ledgers/__init__.py': '',
    'domains/ledgers/views.py': 'def enrich():\n    return None\n',
}


class GuardLayerDirectionPackagesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix='layer-pkg-'))
        self.guard = _load_guard()
        self.app = self.tmp / 'app'
        for rel, content in _SKELETON.items():
            path = self.app / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding='utf-8')
        self.baseline = self.tmp / 'baseline.json'

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _set_baseline(self, pairs: list[str]) -> None:
        self.baseline.write_text(json.dumps(pairs, ensure_ascii=False), encoding='utf-8')

    def _write(self, rel: str, source: str) -> None:
        path = self.app / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding='utf-8')

    def _check(self):
        return self.guard.check(self.app, self.baseline)

    # ── 真实仓库 ──
    def test_guard_passes_on_current_repo(self) -> None:
        rc, errors = self.guard.check(_REAL_APP_DIR)
        self.assertEqual(rc, 0, errors)
        self.assertEqual(errors, [])

    def test_r8_allowlist_matches_real_edges(self) -> None:
        """R8_ALLOWLIST 与真实 common 出边（非平台包）精确一致：陈旧或多漏都红。"""
        actual: set[tuple[str, str]] = set()
        common_dir = _REAL_APP_DIR / 'services' / 'common'
        for py_file in sorted(common_dir.rglob('*.py')):
            module = self.guard._module_name_of(py_file, _REAL_APP_DIR)
            tree = ast.parse(py_file.read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                targets: list[str] = []
                if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    targets.append(node.module)
                elif isinstance(node, ast.Import):
                    targets.extend(alias.name for alias in node.names)
                for target in targets:
                    if not target.startswith('app.services.'):
                        continue
                    pkg = target.split('.')[2]
                    if pkg not in ('common', 'adapters', 'mcp'):
                        actual.add((module, target))
        self.assertEqual(actual, set(self.guard.R8_ALLOWLIST))

    # ── R9 合法出口 ──
    def test_r9_public_exit_via_init_reexport_passes(self) -> None:
        self._set_baseline([])
        self._write('services/beta/consumer.py', 'from app.services.alpha import AlphaService\n')
        rc, errors = self._check()
        self.assertEqual(rc, 0, errors)

    def test_r9_api_module_exit_passes(self) -> None:
        self._set_baseline([])
        self._write(
            'services/beta/consumer.py',
            'from app.services.alpha.api import helper\nfrom app.services.alpha import api\n',
        )
        rc, errors = self._check()
        self.assertEqual(rc, 0, errors)

    def test_r9_same_package_internal_import_passes(self) -> None:
        self._set_baseline([])
        self._write('services/alpha/sibling.py', 'from app.services.alpha import internal\n')
        rc, errors = self._check()
        self.assertEqual(rc, 0, errors)

    # ── R9 非法形态 ──
    def test_r9_deep_from_import_is_blocked(self) -> None:
        self._set_baseline([])
        self._write('services/beta/consumer.py', 'from app.services.alpha.internal import INTERNAL\n')
        rc, errors = self._check()
        self.assertEqual(rc, 1)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn('R9', errors[0])
        self.assertIn('beta', errors[0])

    def test_r9_disguised_submodule_import_is_blocked(self) -> None:
        """`from app.services.alpha import internal`：名字是子模块且未在 __init__ 绑定 ⇒ 内部导入。"""
        self._set_baseline([])
        self._write('services/beta/consumer.py', 'from app.services.alpha import internal\n')
        rc, errors = self._check()
        self.assertEqual(rc, 1)
        self.assertIn('R9', errors[0])

    def test_r9_import_statement_deep_is_blocked(self) -> None:
        self._set_baseline([])
        self._write('services/beta/consumer.py', 'import app.services.alpha.internal\n')
        rc, errors = self._check()
        self.assertEqual(rc, 1)
        self.assertIn('R9', errors[0])

    def test_r9_relative_cross_package_import_is_blocked(self) -> None:
        self._set_baseline([])
        self._write('services/beta/consumer.py', 'from ..alpha.internal import INTERNAL\n')
        rc, errors = self._check()
        self.assertEqual(rc, 1)
        self.assertIn('R9', errors[0])

    def test_r9_dynamic_import_is_blocked(self) -> None:
        self._set_baseline([])
        self._write(
            'services/beta/consumer.py',
            'import importlib\nimportlib.import_module("app.services.alpha.internal")\n',
        )
        rc, errors = self._check()
        self.assertEqual(rc, 1)
        self.assertIn('R9', errors[0])

    # ── R9 冻结基线 ──
    def test_r9_baseline_allows_existing_pair(self) -> None:
        self._set_baseline(['app.services.beta.consumer -> app.services.alpha.internal'])
        self._write('services/beta/consumer.py', 'from app.services.alpha.internal import INTERNAL\n')
        rc, errors = self._check()
        self.assertEqual(rc, 0, errors)

    def test_r9_stale_baseline_entry_is_blocked(self) -> None:
        self._set_baseline(['app.services.beta.consumer -> app.services.alpha.internal'])
        rc, errors = self._check()
        self.assertEqual(rc, 1)
        self.assertTrue(any('陈旧' in err and 'app.services.beta.consumer' in err for err in errors), errors)

    def test_r9_freeze_rewrites_baseline(self) -> None:
        self._set_baseline([])
        self._write('services/beta/consumer.py', 'from app.services.alpha.internal import INTERNAL\n')
        rc, errors = self.guard.check(self.app, self.baseline, freeze=True)
        self.assertEqual((rc, errors), (0, []))
        self.assertEqual(
            json.loads(self.baseline.read_text(encoding='utf-8')),
            ['app.services.beta.consumer -> app.services.alpha.internal'],
        )
        rc, errors = self._check()
        self.assertEqual(rc, 0, errors)

    # ── R8 ──
    def test_r8_common_domain_dependency_is_blocked(self) -> None:
        self._set_baseline([])
        self._write('services/common/probe.py', 'from app.services.alpha.alpha_service import AlphaService\n')
        rc, errors = self._check()
        self.assertEqual(rc, 1)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn('R8', errors[0])

    def test_r8_common_platform_dependency_passes(self) -> None:
        self._set_baseline(['app.services.common.probe -> app.services.adapters.fetcher'])
        self._write('services/common/probe.py', 'from app.services.adapters.fetcher import Fetcher\n')
        rc, errors = self._check()
        self.assertEqual(rc, 0, errors)

    def test_r8_allowlist_is_exact_module_pair(self) -> None:
        self._write('services/common/probe.py', 'from app.services.alpha.alpha_service import AlphaService\n')
        self._set_baseline(['app.services.common.probe -> app.services.alpha.alpha_service'])
        allowed = frozenset({('app.services.common.probe', 'app.services.alpha.alpha_service')})
        with mock.patch.object(self.guard, 'R8_ALLOWLIST', allowed):
            rc, errors = self._check()
        self.assertEqual((rc, errors), (0, []))

        other_source = frozenset({('app.services.common.helper', 'app.services.alpha.alpha_service')})
        with mock.patch.object(self.guard, 'R8_ALLOWLIST', other_source):
            rc, errors = self._check()
        self.assertEqual(rc, 1)
        self.assertIn('R8', errors[0])

    # ── R2 包级探针 ──
    def test_services_package_cannot_import_domain_views(self) -> None:
        self._set_baseline([])
        self._write('services/beta/consumer.py', 'from app.domains.ledgers.views import enrich\n')
        rc, errors = self._check()
        self.assertEqual(rc, 1)
        self.assertIn('R2', errors[0])

    # ── 输入可信 / CLI ──
    def test_missing_app_dir_returns_untrusted(self) -> None:
        self._set_baseline([])
        rc, errors = self.guard.check(self.tmp / 'missing', self.baseline)
        self.assertEqual(rc, 2)
        self.assertTrue(errors)

    def test_missing_baseline_returns_untrusted(self) -> None:
        rc, errors = self.guard.check(self.app, self.tmp / 'no-such-baseline.json')
        self.assertEqual(rc, 2)
        self.assertTrue(errors)

    def test_cli_exit_codes(self) -> None:
        self._set_baseline([])
        args = ['--app-dir', str(self.app), '--baseline', str(self.baseline)]
        self.assertEqual(self.guard.main(args), 0)

        self._write('services/beta/consumer.py', 'from app.services.alpha.internal import INTERNAL\n')
        self.assertEqual(self.guard.main(args), 1)

        self.assertEqual(
            self.guard.main(['--app-dir', str(self.tmp / 'missing'), '--baseline', str(self.baseline)]),
            2,
        )


if __name__ == '__main__':
    unittest.main()
