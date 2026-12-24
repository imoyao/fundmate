#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""`scripts/guard_conflict_dispatch.py` 的回归网（源 CNB #1774）。  <!-- cross-repo-ref-allow -->

钉住四件事（每条都带一个「改回去即转红」的探针）：

1. `.cnb.yml` 里出现「以谁为准」的一键合（`--resolve-conflicts` / `checkout --ours` …）⇒ 红
   —— 这是用户 2026-12-20 明文否掉的口径；
2. `.cnb.yml` 的活跃分支段不调派活脚本 ⇒ 红（#564：写了、测了、从不执行）；
3. `machine_branch.py` 不打 `CONFLICTS=` ⇒ 红（派活器拿不到清单）；
4. 派活脚本自己解冲突 / `@` 不在行首 ⇒ 红。
"""

from __future__ import annotations

import importlib.util
import pathlib
import unittest

REPO = pathlib.Path(__file__).resolve().parents[2]
GUARD = REPO / 'scripts' / 'guard_conflict_dispatch.py'

GOOD_YML = (
    'dev:\n'
    '  push:\n'
    '    - stages:\n'
    '        - name: sync\n'
    '          script: |\n'
    '            python scripts/bridge/machine_branch.py --apply --push --merge-sync\n'
    '            python scripts/bridge/ai_resolve_conflicts.py --conflicts "$c" --apply\n'
)

GOOD_MACHINE = 'print("CONFLICTS=" + x)\n'
GOOD_DISPATCH = 'x = 1\n\n{mention}\n# @npc/WorkBuddyCode\n'


def _load():
    spec = importlib.util.spec_from_file_location('guard_conflict_dispatch', GUARD)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


class TestCheckCnbYml(unittest.TestCase):
    def setUp(self):
        self.g = _load()

    def test_compliant_yml_is_green(self):
        self.assertEqual(self.g.check_cnb_yml(GOOD_YML), [])

    def test_resolve_conflicts_flag_is_red(self):
        """探针：把 `--resolve-conflicts ours` 加回去 ⇒ 转红（用户否掉的口径）。"""
        bad = GOOD_YML.replace('--merge-sync', '--merge-sync --resolve-conflicts ours')
        self.assertTrue(self.g.check_cnb_yml(bad))

    def test_checkout_theirs_is_red(self):
        bad = GOOD_YML + '            git checkout --theirs -- a.py\n'
        self.assertTrue(self.g.check_cnb_yml(bad))

    def test_merge_x_ours_is_red(self):
        bad = GOOD_YML + '            git merge -X ours other\n'
        self.assertTrue(self.g.check_cnb_yml(bad))

    def test_missing_dispatch_is_red(self):
        """探针：把派活调用删掉 ⇒ 转红（冲突会退 1 停住，无人动）。"""
        bad = GOOD_YML.replace('ai_resolve_conflicts.py', 'something_else.py')
        self.assertTrue(self.g.check_cnb_yml(bad))

    def test_unparsable_yml_is_red_not_green(self):
        """读不懂输入 ⇒ 必须报「结论不可信」，不得当成通过。"""
        self.assertTrue(self.g.check_cnb_yml('dev: [unclosed\n'))

    def test_missing_active_branch_is_red(self):
        self.assertTrue(self.g.check_cnb_yml('main:\n  push: []\n'))


class TestCheckScripts(unittest.TestCase):
    def setUp(self):
        self.g = _load()

    def test_machine_without_conflicts_line_is_red(self):
        self.assertTrue(self.g.check_machine_script('print("nothing")\n'))
        self.assertEqual(self.g.check_machine_script(GOOD_MACHINE), [])

    def test_dispatch_without_standalone_mention_is_red(self):
        """`- @npc` 这种列表形态不触发 NPC 事件。"""
        self.assertTrue(self.g.check_dispatch_script('x = 1\n- {mention}\n'))
        self.assertEqual(self.g.check_dispatch_script(GOOD_DISPATCH), [])

    def test_dispatch_that_resolves_itself_is_red(self):
        self.assertTrue(self.g.check_dispatch_script(GOOD_DISPATCH + 'checkout --ours a.py\n'))


class TestSelfCheck(unittest.TestCase):
    def test_self_check_is_empty(self):
        self.assertEqual(_load().self_check(), [])


class TestRepoIsGreen(unittest.TestCase):
    def test_repo_passes(self):
        mod = _load()
        yml = (REPO / '.cnb.yml').read_text(encoding='utf-8')
        machine = (REPO / 'scripts' / 'bridge' / 'machine_branch.py').read_text(encoding='utf-8')
        dispatch = (REPO / 'scripts' / 'bridge' / 'ai_resolve_conflicts.py').read_text(encoding='utf-8')
        problems = (
            mod.check_cnb_yml(yml)
            + mod.check_machine_script(machine)
            + mod.check_dispatch_script(dispatch)
        )
        self.assertEqual(problems, [], '\n'.join(problems))


if __name__ == '__main__':
    unittest.main()
