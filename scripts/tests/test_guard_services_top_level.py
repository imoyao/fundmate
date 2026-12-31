# -*- coding: utf-8 -*-
"""回归网：``scripts/guard_services_top_level.py``（services 顶层零模块守卫，M28 步骤6/#4278）。

覆盖（守卫绿 ≠ 守卫有效，故大多是变异探针）：
1. 真实仓库通过（顶层零模块，白名单恰为 ``{"__init__.py"}``）；
2. R1 新增顶层平铺业务模块 ⇒ 红；放进模块子包 ⇒ 绿；
3. R1 白名单被放宽（塞入任何顶层 `.py`）⇒ 红（变异探针：文件真实存在也不放行）；
4. R2 白名单陈旧 ⇒ 红；
5. R3 顶层子目录缺 ``__init__.py`` / 只有空壳无 ``.py`` ⇒ 红；
6. ``__pycache__`` 不误报；
7. R4 ``services`` 目录缺失 ⇒ 退出码 2（`check` 与 CLI 一致），不得退化成「通过」。

跑法：``python -m unittest discover -s scripts/tests -p "test_*.py"``
（scripts_test job 只收集 ``unittest.TestCase`` 子类）。
"""

from __future__ import annotations

import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[2]
_GUARD_PATH = _REPO_ROOT / 'scripts' / 'guard_services_top_level.py'


def _load_guard():
    spec = importlib.util.spec_from_file_location('guard_services_top_level', _GUARD_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class GuardServicesTopLevelTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix='svc-top-'))
        self.guard = _load_guard()
        self.services = self.tmp / self.guard.SERVICES_REL
        self.services.mkdir(parents=True)
        # 按冻结白名单造一份最小骨架，避免复制真实 44 个文件
        for name in self.guard.WHITELIST:
            (self.services / name).write_text('', encoding='utf-8')
        pkg = self.services / 'position'
        pkg.mkdir()
        (pkg / '__init__.py').write_text('', encoding='utf-8')
        (pkg / 'position_service.py').write_text('', encoding='utf-8')

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_guard_passes_on_current_repo(self) -> None:
        """真实仓库必须通过（白名单与真实顶层集合逐项一致）。"""
        rc, errors = self.guard.check(_REPO_ROOT)
        self.assertEqual(rc, 0, errors)
        self.assertEqual(errors, [])

    def test_clean_skeleton_passes(self) -> None:
        rc, errors = self.guard.check(self.tmp)
        self.assertEqual(rc, 0, errors)

    def test_new_flat_module_is_blocked(self) -> None:
        """R1：新增顶层业务模块必红；移进模块子包即绿。"""
        flat = self.services / 'brand_new_business_service.py'
        flat.write_text('', encoding='utf-8')
        rc, errors = self.guard.check(self.tmp)
        self.assertEqual(rc, 1)
        self.assertTrue(any('R1' in e and 'brand_new_business_service.py' in e for e in errors))

        moved = self.services / 'position' / 'brand_new_business_service.py'
        flat.rename(moved)
        rc, errors = self.guard.check(self.tmp)
        self.assertEqual(rc, 0, errors)

    def test_whitelist_is_zero_module_only(self) -> None:
        """顶层零模块：白名单恰为 {"__init__.py"}。"""
        self.assertEqual(self.guard.ZERO_MODULE_WHITELIST, frozenset({'__init__.py'}))
        self.assertEqual(self.guard.WHITELIST, frozenset({'__init__.py'}))

    def test_relaxed_whitelist_is_blocked(self) -> None:
        """R1 变异探针：往白名单塞顶层模块（文件真实存在）⇒ 「放宽规则」本身转红。"""
        flat = self.services / 'flat_module.py'
        flat.write_text('', encoding='utf-8')
        relaxed = frozenset({'__init__.py', 'flat_module.py'})
        with mock.patch.object(self.guard, 'WHITELIST', relaxed):
            rc, errors = self.guard.check(self.tmp)
        self.assertEqual(rc, 1)
        self.assertTrue(any('R1' in e and '放宽' in e and 'flat_module.py' in e for e in errors), errors)

    def test_stale_whitelist_entry_is_blocked(self) -> None:
        """R2：白名单不许陈旧（收敛一个删一个）。"""
        removed = next((n for n in sorted(self.guard.WHITELIST) if n != '__init__.py'), '__init__.py')
        (self.services / removed).unlink()
        rc, errors = self.guard.check(self.tmp)
        self.assertEqual(rc, 1)
        self.assertTrue(any('R2' in e and removed in e for e in errors))

    def test_package_dirs_must_have_init_and_code(self) -> None:
        """R3：顶层子目录缺 __init__.py 或为空壳均红。"""
        no_init = self.services / 'orphan_pkg'
        no_init.mkdir()
        (no_init / 'impl.py').write_text('', encoding='utf-8')
        rc, errors = self.guard.check(self.tmp)
        self.assertEqual(rc, 1)
        self.assertTrue(any('R3' in e and 'orphan_pkg' in e for e in errors))

        (no_init / '__init__.py').write_text('', encoding='utf-8')
        (no_init / 'impl.py').unlink()
        rc, errors = self.guard.check(self.tmp)
        self.assertEqual(rc, 1)
        self.assertTrue(any('R3' in e and 'orphan_pkg' in e for e in errors))

    def test_pycache_is_ignored(self) -> None:
        (self.services / '__pycache__').mkdir()
        (self.services / '__pycache__' / 'job_base.cpython-314.pyc').write_bytes(b'\x00')
        rc, errors = self.guard.check(self.tmp)
        self.assertEqual(rc, 0, errors)

    def test_missing_services_dir_returns_untrusted(self) -> None:
        """R4：输入不可信必须退出码 2，绝不静默全绿。"""
        shutil.rmtree(self.services)
        rc, errors = self.guard.check(self.tmp)
        self.assertEqual(rc, 2)
        self.assertTrue(errors)

    def test_cli_exit_code(self) -> None:
        """CLI 入口的退出码与 check() 一致（防 main 吞掉错误）。"""
        self.assertEqual(self.guard.main(['--root', str(self.tmp)]), 0)
        (self.services / 'flat_again.py').write_text('', encoding='utf-8')
        self.assertEqual(self.guard.main(['--root', str(self.tmp)]), 1)

    def test_cli_missing_services_dir_exits_2(self) -> None:
        """R4：CLI 在输入不可信时同样退出码 2。"""
        shutil.rmtree(self.services)
        self.assertEqual(self.guard.main(['--root', str(self.tmp)]), 2)


if __name__ == '__main__':
    unittest.main()
