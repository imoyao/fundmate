"""guard_operation_aliases 回归网（M29/P5）：含变异探针（缺别名 / 类别重叠）。"""

import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
GUARD_FILE = ROOT / "scripts" / "guard_operation_aliases.py"


def _load_guard():
    spec = importlib.util.spec_from_file_location("_guard_op_aliases", GUARD_FILE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _spec(code, aliases=(), asset_classes=("stock",)):
    return SimpleNamespace(code=code, aliases=aliases, asset_classes=asset_classes)


class GuardOperationAliasesTest(unittest.TestCase):
    def setUp(self):
        self.guard = _load_guard()

    def test_valid_fixture_passes(self):
        specs = [
            _spec("buy", ("证券买入",)),
            _spec("bond_allot", ("配售缴款",), ("bond",)),
            _spec("stock_rights", ("配售缴款",), ("stock",)),
        ]
        maps = {"THS_OP_MAP": ["证券买入", "配售缴款"]}
        self.assertEqual(self.guard.check_aliases(specs, maps), [])

    def test_missing_alias_is_caught(self):
        """变异探针：平台映射出现注册表没登记的别名 → 必须报红。"""
        specs = [_spec("buy", ("证券买入",))]
        problems = self.guard.check_aliases(
            specs, {"THS_OP_MAP": ["证券买入", "新品种操作"]}
        )
        self.assertEqual(len(problems), 1)
        self.assertIn("新品种操作", problems[0])

    def test_overlapping_asset_class_conflict_is_caught(self):
        """变异探针：同别名在两个操作间共用且 asset_classes 重叠 → 无法消歧，报红。"""
        specs = [
            _spec("buy", ("配售缴款",), ("stock",)),
            _spec("bond_allot", ("配售缴款",), ("stock", "bond")),
        ]
        problems = self.guard.check_aliases(specs, {})
        self.assertTrue(any("配售缴款" in p for p in problems))

    def test_duplicate_code_is_caught(self):
        specs = [_spec("buy"), _spec("buy")]
        problems = self.guard.check_aliases(specs, {})
        self.assertTrue(any("操作码重复" in p for p in problems))

    def test_real_repo_passes(self):
        """真实仓库必须通过（别名归口 + 冲突判据）。"""
        specs = self.guard.load_specs()
        maps = self.guard.collect_alias_maps()
        self.assertTrue(maps, "至少应抽到平台映射表")
        self.assertEqual(self.guard.check_aliases(specs, maps), [])


if __name__ == "__main__":
    unittest.main()
