"""`scripts/guard_env_key_consistency.py` 的回归网。

守门治的是「A 文件有、模板没有的键」——它自己漏判就等于没装。本文件既钉判据，
也钉灵敏度（变异探针需手工最小回退后实测转红，见下方 test 注释）。

判据边界：只查「文件里的键 ⊆ 对应 .env.example」，不查模板键是否有人用、
不查代码读取集——那两件事各有别的归属，重叠会让下次改动不知道该改哪一条。
"""

import importlib.util
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_GUARD_PATH = _REPO_ROOT / 'scripts' / 'guard_env_key_consistency.py'


def _load_guard():
    spec = importlib.util.spec_from_file_location('guard_env_key_consistency', _GUARD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestParseEnvKeys(unittest.TestCase):
    def test_plain_commented_export_and_spaces(self):
        guard = _load_guard()
        keys = guard.parse_env_keys(
            '# A=1\n'
            '\n'
            'B = 2\n'
            'export C=3\n'
            '#   ---- 分组 ----\n'
            '# D=4\n'
            'not-a-key=5\n'
        )
        self.assertEqual([key for _, key in keys], ['A', 'B', 'C', 'D'])
        self.assertEqual([line for line, _ in keys], [1, 3, 4, 6])


class TestCheckFile(unittest.TestCase):
    def test_registered_keys_pass(self):
        guard = _load_guard()
        self.assertEqual(
            guard.check_file('.env.local', 'A=1\n# B=2\n', {'A', 'B', 'C'}), []
        )

    def test_unregistered_key_reports_line_and_key(self):
        guard = _load_guard()
        problems = guard.check_file('.env.local', 'A=1\nNEW_KEY=2\n', {'A'})
        self.assertEqual(len(problems), 1)
        self.assertIn('.env.local:2', problems[0])
        self.assertIn('NEW_KEY', problems[0])

    def test_commented_key_is_checked_too(self):
        """变异探针 M1：把 parse_env_keys 的注释匹配去掉，本例必须转红。"""
        guard = _load_guard()
        problems = guard.check_file('.env.production', '# GHOST=1\n', {'A'})
        self.assertTrue(any('GHOST' in problem for problem in problems))

    def test_templates_are_group_scoped(self):
        """后端模板的键不得替前端文件背书。"""
        guard = _load_guard()
        backend_keys = {key for _, key in guard.parse_env_keys(
            (_REPO_ROOT / 'backend/.env.example').read_text(encoding='utf-8')
        )}
        problems = guard.check_file('.env.production', 'VITE_DEMO_MODE=1\n', backend_keys)
        self.assertTrue(any('VITE_DEMO_MODE' in problem for problem in problems))


class TestMain(unittest.TestCase):
    def test_real_repo_is_clean(self):
        guard = _load_guard()
        self.assertEqual(guard.main(['--quiet', '--root', str(_REPO_ROOT)]), 0)

    def test_missing_template_returns_2(self):
        """拿不到输入 ≠ 输入为空：模板缺失必须报红，不许静默通过。"""
        guard = _load_guard()
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(guard.main(['--quiet', '--root', tmp]), 2)

    def test_empty_template_returns_2(self):
        """空模板会让「所有键都未登记」变成常态，必须当成拿不到输入。"""
        guard = _load_guard()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('backend', 'frontend'):
                (root / name).mkdir()
                (root / name / '.env.example').write_text('# 只有注释\n', encoding='utf-8')
            self.assertEqual(guard.main(['--quiet', '--root', str(root)]), 2)

    def test_new_key_in_env_file_fails_end_to_end(self):
        """变异探针 M2：在真实前端入库文件里插一个未登记键，必须转红。"""
        guard = _load_guard()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'backend').mkdir()
            (root / 'frontend').mkdir()
            (root / 'backend/.env.example').write_text('A=1\n', encoding='utf-8')
            (root / 'frontend/.env.example').write_text('B=1\n', encoding='utf-8')
            (root / 'frontend/.env.production').write_text('B=1\nC=2\n', encoding='utf-8')
            self.assertEqual(guard.main(['--quiet', '--root', str(root)]), 1)


if __name__ == '__main__':
    unittest.main()
