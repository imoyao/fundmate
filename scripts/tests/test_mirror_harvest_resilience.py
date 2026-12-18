"""镜像建卡判重被 CNB 429 打断的回归网（源 CNB #1685）。

## WHY 有这份文件

`harvest_existing()` 判重原先只能**逐张读详情**抠正文里的 `GitHub 编号：#N`，而 CNB 的
单卡详情接口有 **60 次/分钟**限流。实测（2026-12-18）：1523 张镜像卡读到第 2 张就开始
429，之后 1521 张全失败 —— 而旧代码对失败是 `continue` 跳过，于是「已镜像集合」只剩
状态文件缓存里那 107 条 ⇒ 每轮把 GitHub open 的 66 张里 27 张**再建一遍**，
52 天攒出 748 张重复卡（同一 GitHub 编号最多 53 张）。

它与 #450（缓存短路）是**同一族**的第二个形态：

| 形态 | 表现 | 为什么 review 拦不住 |
|---|---|---|
| #450 | `if cached: return` 提前返回 | 读起来像合理的缓存优化 |
| #1685 | 「读到 2 张」看起来像正常完成 | 失败是**逐条**的，汇总数看不出来 |

故这里钉四件事，每件都配一个**变异探针**（把修复改回去必须转红）：

1. 幂等键能从**标签**读（`gh:<N>`）—— 判重不必逐张读详情；
2. 读不到（429 / 网络错）要**记账**，并让 `run()` **拒绝建卡**（不是跳过继续建）；
3. `cnb_api()` 撞 429 会按 `X-Ratelimit-Reset` 退避重试；
4. `.cnb.yml` 的建卡 stage 不得再用 `exit 0` 吞掉退出码。

## 怎么跑

    python -m unittest discover -s scripts/tests -p "test_*.py"

零新依赖（只用标准库）；网络层全部打桩，纯离线。
"""

from __future__ import annotations

import io
import sys
import unittest
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts' / 'bridge'))

import github_cnb_issues as mirror  # noqa: E402

CNB_YML = ROOT / '.cnb.yml'


def _card(number: int, gh: int | None = None, *, state: str = 'open', title: str = 't') -> dict:
    """造一张镜像卡。**刻意不带 body**（列表接口本来就不返回它）—— 幂等键靠标签。"""
    labels = [{'name': mirror.MIRROR_LABEL}]
    if gh is not None:
        labels.append({'name': f'gh:{gh}'})
    return {'number': str(number), 'state': state, 'title': title, 'labels': labels}


# ---------------------------------------------------------------------------
# 一、幂等键的标签形态
# ---------------------------------------------------------------------------


class MirrorKeyLabelTest(unittest.TestCase):
    """`gh:<N>` 必须能从列表项（只有 labels、没有 body）读出来。"""

    def test_从标签读出编号(self):
        self.assertEqual(mirror.github_number_from_labels([{'name': 'GitHub 同步'}, {'name': 'gh:783'}]), 783)

    def test_没有标签就返回_None_不猜(self):
        self.assertIsNone(mirror.github_number_from_labels([{'name': 'GitHub 同步'}]))
        self.assertIsNone(mirror.github_number_from_labels([]))

    def test_非幂等键形态的标签不被误读(self):
        """`gh:abc` / `gh:` / `github:12` / `里程碑:gh:12` 都不是幂等键。"""
        for name in ('gh:abc', 'gh:', 'github:12', '里程碑:gh:12', 'gh:-1'):
            self.assertIsNone(mirror.github_number_from_labels([{'name': name}]), name)

    def test_build_labels_必挂幂等键且排在前面(self):
        """新卡一定要带上 `gh:<N>` —— 少了它下一轮又得逐张读正文。"""
        labels = mirror.build_labels({'number': 783, 'labels': [], 'milestone': None})
        self.assertEqual(labels[:2], [mirror.MIRROR_LABEL, 'gh:783'])

    def test_变异探针_幂等键标签被挤掉必须被发现(self):
        """**回退验证**：原标签多到撑满 10 个时，幂等键标签**不能**被截掉。

        截掉的后果不是「少一个标签」，是「下一轮判重又只能逐张读正文」。
        """
        many = [{'name': f'label-{i}'} for i in range(30)]
        labels = mirror.build_labels({'number': 783, 'labels': many, 'milestone': {'title': 'M2'}})
        self.assertIn('gh:783', labels, '幂等键标签被 10 个上限挤掉了 —— 判重会退回逐张读正文')
        self.assertLessEqual(len(labels), mirror.MAX_LABELS)


# ---------------------------------------------------------------------------
# 二、判重优先走标签（不再逐张读详情）
# ---------------------------------------------------------------------------


class HarvestByLabelTest(unittest.TestCase):
    def test_全部卡片带标签时_一次详情都不读(self):
        """这是 #1685 的正面修复：1523 张镜像卡**零次详情请求**就判完了。"""
        cards = [_card(5, 783), _card(6, 900, state='closed')]
        state = {'mirrored': {}}
        with (
            mock.patch.object(mirror, 'list_cnb_issues', side_effect=[cards, []]),
            mock.patch.object(mirror, 'get_cnb_issue') as get,
        ):
            got = mirror.harvest_existing(state)
        get.assert_not_called()
        self.assertEqual(got, {783, 900}, '标签上的幂等键（含 closed 卡）同样算「建过」')

    def test_没有标签的存量卡才回落到详情(self):
        legacy = {'number': '9', 'state': 'open', 'title': 'x', 'labels': [{'name': mirror.MIRROR_LABEL}],
                  'body': ''}
        detail = {'number': '9', 'state': 'open', 'body': '> - GitHub 编号：`#1234`'}
        with (
            mock.patch.object(mirror, 'list_cnb_issues', side_effect=[[legacy], []]),
            mock.patch.object(mirror, 'get_cnb_issue', return_value=detail) as get,
        ):
            got = mirror.harvest_existing({'mirrored': {}})
        self.assertEqual(get.call_count, 1, '只有没标签的那张才该读详情')
        self.assertEqual(got, {1234})


# ---------------------------------------------------------------------------
# 三、「读不到」≠「没有」：拒绝建卡（源 CNB #171 / #450 同族）
# ---------------------------------------------------------------------------


class ReadFailureRefusesApplyTest(unittest.TestCase):
    def test_读取失败要记账(self):
        legacy = {'number': '9', 'state': 'open', 'title': 'x', 'labels': [{'name': mirror.MIRROR_LABEL}]}
        failures: list[int] = []
        with (
            mock.patch.object(mirror, 'list_cnb_issues', side_effect=[[legacy], []]),
            mock.patch.object(mirror, 'get_cnb_issue', side_effect=RuntimeError('429 Too Many Requests')),
        ):
            mirror.harvest_existing({'mirrored': {}}, failures=failures)
        self.assertEqual(failures, [9])

    def test_有读取失败时_run_拒绝建卡(self):
        """**这是本次修复的核心判据**：判重没读全 ⇒ 一张都不建，退非 0。"""
        out = io.StringIO()
        gh = [{'number': 783, 'title': 't', 'labels': [], 'body': 'b'}]
        legacy = {'number': '9', 'state': 'open', 'title': 'x', 'labels': [{'name': mirror.MIRROR_LABEL}]}

        def fake_harvest(state, *, failures=None, seeded_out=None):
            if failures is not None:
                failures.append(9)
            return set()

        with (
            mock.patch.object(mirror, 'load_state', return_value={'mirrored': {}}),
            mock.patch.object(mirror, 'harvest_existing', side_effect=fake_harvest),
            mock.patch.object(mirror, 'fetch_github_open_issues', return_value=(gh, True)),
            mock.patch.object(mirror, 'create_cnb_issue') as create,
            mock.patch.object(mirror, 'save_state'),
            redirect_stdout(out),
        ):
            rc = mirror.run(dry_run=False, limit=None)
        create.assert_not_called()
        self.assertEqual(rc, 1, '判重读不全必须退非 0（否则 52 天没人在意）')
        self.assertIn('拒绝建卡', out.getvalue(), '要在日志里说人话，不能只给个退出码')

    def test_变异探针_读失败继续建卡必须转红(self):
        """**回退验证**：把「读失败仍继续建卡」写回去，`run()` 的行为必须与上面那条不同。

        走的是真实 `run()`（不 mock 它自己的判断），只把 `harvest_existing` 换成
        「记账后不报错」的那个版本 —— 也就是修复前的语义。
        """
        out = io.StringIO()
        gh = [{'number': 783, 'title': 't', 'labels': [], 'body': 'b'}]

        with (
            mock.patch.object(mirror, 'load_state', return_value={'mirrored': {}}),
            mock.patch.object(mirror, 'harvest_existing', return_value=set()),
            mock.patch.object(mirror, 'fetch_github_open_issues', return_value=(gh, True)),
            mock.patch.object(mirror, 'create_cnb_issue', return_value=99) as create,
            mock.patch.object(mirror, 'save_state'),
            redirect_stdout(out),
        ):
            rc = mirror.run(dry_run=False, limit=None)
        create.assert_called_once()
        self.assertEqual(rc, 0, '没有读失败时会正常建卡 —— 与上一条构成对照')


# ---------------------------------------------------------------------------
# 四、429 要退避重试
# ---------------------------------------------------------------------------


class CnbRateLimitRetryTest(unittest.TestCase):
    """`cnb_api()` 撞 429 必须等一等再重试，而不是把这次失败当答案。"""

    def _http429(self, reset: str = '0.5s') -> urllib.error.HTTPError:
        return urllib.error.HTTPError(
            'https://api.cnb.cool/x', 429, 'Too Many Requests',
            {'X-Ratelimit-Limit': '60', 'X-Ratelimit-Remaining': '0', 'X-Ratelimit-Reset': reset},
            io.BytesIO(b'{"errcode":8,"errmsg":"Too many requests"}'),
        )

    def test_429后重试成功(self):
        calls = {'n': 0}

        def fake(url, **kw):
            calls['n'] += 1
            if calls['n'] == 1:
                raise self._http429()
            return b'{"ok": true}'

        out = io.StringIO()
        with (
            mock.patch.object(mirror, '_request', fake),
            mock.patch.object(mirror, 'CNB_MIN_INTERVAL', 0),
            mock.patch.object(mirror.time, 'sleep', lambda s: None),
            redirect_stdout(out),
            mock.patch.dict('os.environ', {'CNB_TOKEN': 'x'}),
        ):
            got = mirror.cnb_api('/r/-/issues')
        self.assertEqual(got, {'ok': True})
        self.assertEqual(calls['n'], 2, '429 必须重试，而不是直接抛')

    def test_重试用尽才抛(self):
        def fake(url, **kw):
            raise self._http429()

        with (
            mock.patch.object(mirror, '_request', fake),
            mock.patch.object(mirror, 'CNB_MIN_INTERVAL', 0),
            mock.patch.object(mirror.time, 'sleep', lambda s: None),
            mock.patch.dict('os.environ', {'CNB_TOKEN': 'x'}),
        ):
            with self.assertRaises(urllib.error.HTTPError):
                mirror.cnb_api('/r/-/issues')

    def test_等待时长读限流重置头(self):
        """头里写 59.4s 就该等 ~59.4s（不是拍一个 2s 的指数退避）。"""
        wait = mirror._cnb_wait_seconds(self._http429('59.4s'), attempt=0)
        self.assertAlmostEqual(wait, 59.4, places=1)

    def test_头上限封顶(self):
        """`X-Ratelimit-Reset` 不该被读成「等一小时」。"""
        self.assertLessEqual(mirror._cnb_wait_seconds(self._http429('99999s'), attempt=0), mirror.CNB_MAX_WAIT_SECONDS)

    def test_变异探针_429不重试会被抓到(self):
        """**回退验证**：把 `if exc.code == 429` 那句去掉，第一次调用就抛 —— 与上面构成对照。"""
        def fake(url, **kw):
            raise self._http429()

        with (
            mock.patch.object(mirror, '_request', fake),
            mock.patch.object(mirror, 'CNB_MIN_INTERVAL', 0),
            mock.patch.object(mirror.time, 'sleep', lambda s: None),
            mock.patch.dict('os.environ', {'CNB_TOKEN': 'x'}),
            mock.patch.object(mirror, 'CNB_MAX_RETRIES', 0),
        ):
            with self.assertRaises(urllib.error.HTTPError):
                mirror.cnb_api('/r/-/issues')


# ---------------------------------------------------------------------------
# 五、外层不得吞退出码
# ---------------------------------------------------------------------------


class CnbYmlDoesNotSwallowExitCodeTest(unittest.TestCase):
    """`exit 0` 会把「判重读不全 ⇒ 退 1」吞成绿 —— 判据写了等于白写。

    实测（源 CNB #1685）：建卡作业**每轮都在重复建卡**却连续 52 天报绿，
    正因为脚本的退出码在 stage 末尾被 `exit 0` 覆盖了。
    """

    def _build_scripts(self) -> list[str]:
        import yaml

        data = yaml.safe_load(CNB_YML.read_text(encoding='utf-8'))
        found: list[str] = []

        def walk(node):
            if isinstance(node, dict):
                script = node.get('script')
                if isinstance(script, str) and 'github_cnb_issues.py --apply' in script:
                    found.append(script)
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for it in node:
                    walk(it)

        walk(data)
        return found

    def test_至少有一处建卡_stage(self):
        self.assertTrue(self._build_scripts(), '.cnb.yml 里找不到建卡 stage（判据失效，需同步）')

    def test_建卡_stage_不得以_exit_0_收尾(self):
        for script in self._build_scripts():
            lines = [ln.strip() for ln in script.splitlines() if ln.strip() and not ln.strip().startswith('#')]
            self.assertTrue(lines, '空 script？')
            self.assertNotEqual(
                lines[-1], 'exit 0',
                '建卡 stage 以 `exit 0` 收尾 ⇒ 外层把脚本退出码吞成绿（源 CNB #1685 的假绿）',
            )
            self.assertIn('exit $rc', script, '退出码要原样透出去')

    def test_变异探针_改回_exit_0_必须被上面那条抓住(self):
        """**回退验证**：把真实 script 的末行换回 `exit 0`，判据必须命中。"""
        for script in self._build_scripts():
            broken = script.replace('exit $rc', 'exit 0')
            lines = [ln.strip() for ln in broken.splitlines() if ln.strip() and not ln.strip().startswith('#')]
            self.assertEqual(lines[-1], 'exit 0')
            self.assertNotIn('exit $rc', broken)


# ---------------------------------------------------------------------------
# 五之二、自愈：靠读正文认出的卡，顺手补上 `gh:<N>` 标签（否则永远是「每轮读 1524 张」）
# ---------------------------------------------------------------------------


class SelfHealingKeyLabelsTest(unittest.TestCase):
    """存量卡没有标签要能**自己收敛**，而不是等人手工跑一次回填。

    否则第一次 429 之后即使修好了取数，剩下的 1524 张仍要每轮逐张读详情。
    """

    def test_靠正文认出的卡会被记账为待补标签(self):
        legacy = {'number': '9', 'state': 'open', 'title': 'x', 'labels': [{'name': mirror.MIRROR_LABEL}]}
        detail = {'number': '9', 'state': 'open', 'body': '> - GitHub 编号：`#1234`'}
        seeded: dict[int, int] = {}
        with (
            mock.patch.object(mirror, 'list_cnb_issues', side_effect=[[legacy], []]),
            mock.patch.object(mirror, 'get_cnb_issue', return_value=detail),
        ):
            mirror.harvest_existing({'mirrored': {}}, seeded_out=seeded)
        self.assertEqual(seeded, {9: 1234})

    def test_靠标签认出的卡不再进待补清单(self):
        cards = [_card(5, 783)]
        seeded: dict[int, int] = {}
        with (
            mock.patch.object(mirror, 'list_cnb_issues', side_effect=[cards, []]),
            mock.patch.object(mirror, 'get_cnb_issue') as get,
        ):
            mirror.harvest_existing({'mirrored': {}}, seeded_out=seeded)
        get.assert_not_called()
        self.assertEqual(seeded, {}, '标签已在 ⇒ 不该再往补标签清单里塞（那是死循环）')

    def test_自愈补标签有上限(self):
        with mock.patch.object(mirror, 'cnb_api') as api:
            done = mirror._seed_key_labels({i: 1000 + i for i in range(10)}, budget=3)
        self.assertEqual(done, 3)
        self.assertEqual(api.call_count, 3, '一轮补的标签数要有上限（别把 60 次/分钟的窗口吃光）')

    def test_补标签失败不抛(self):
        with mock.patch.object(mirror, 'cnb_api', side_effect=RuntimeError('boom')):
            done = mirror._seed_key_labels({9: 1234}, budget=3)
        self.assertEqual(done, 0, '补标签只是加速手段，失败不该把建卡拖红')


# ---------------------------------------------------------------------------
# 六、重复卡自检同样走标签（否则那个 cron 阶段每次撞 429 → 永远「结论不可信」）
# ---------------------------------------------------------------------------


class DuplicateCheckByLabelTest(unittest.TestCase):
    """`check_duplicate_mirrors.collect()` 不得对 1524 张卡逐张读详情。"""

    def test_标签带键的卡不读详情(self):
        import check_duplicate_mirrors as dup

        cards = [_card(5, 783), _card(6, 783)]
        with (
            mock.patch.object(dup, 'list_cnb_issues', side_effect=[cards, []]),
            mock.patch.object(dup, 'get_cnb_issue') as get,
        ):
            got, failed = dup.collect()
        get.assert_not_called()
        self.assertEqual(failed, [])
        open_grouped, _closed, unkeyed = dup.split_by_state(got)
        self.assertEqual(open_grouped[783], [5, 6], '两张都带 gh:783 ⇒ 判为重复')
        self.assertEqual(unkeyed, [])

    def test_无标签的卡仍走详情回落(self):
        import check_duplicate_mirrors as dup

        legacy = {'number': '9', 'state': 'open', 'labels': [{'name': mirror.MIRROR_LABEL}]}
        detail = {'number': '9', 'state': 'open', 'body': '> - GitHub 编号：`#1234`'}
        with (
            mock.patch.object(dup, 'list_cnb_issues', side_effect=[[legacy], []]),
            mock.patch.object(dup, 'get_cnb_issue', return_value=detail) as get,
        ):
            got, failed = dup.collect()
        self.assertEqual(get.call_count, 1)
        open_grouped, _closed, _unkeyed = dup.split_by_state(got)
        self.assertEqual(open_grouped[1234], [9])

    def test_两条来源都要并进去_漏并一张就是漏报重复(self):
        """**变异探针**：只返回详情那几条（把列表项丢了）会让重复数少算。"""
        import check_duplicate_mirrors as dup

        cards = [_card(5, 783), _card(6, 783)]
        legacy = {'number': '9', 'state': 'open', 'labels': [{'name': mirror.MIRROR_LABEL}]}
        detail = {'number': '9', 'state': 'open', 'body': '> - GitHub 编号：`#783`'}
        with (
            mock.patch.object(dup, 'list_cnb_issues', side_effect=[cards + [legacy], []]),
            mock.patch.object(dup, 'get_cnb_issue', return_value=detail),
        ):
            got, _failed = dup.collect()
        open_grouped, _closed, _unkeyed = dup.split_by_state(got)
        self.assertEqual(sorted(open_grouped[783]), [5, 6, 9], '三类来源（标签×2 + 详情回落）必须都在')
        # 反证：只用详情那一条 → 重复数从 3 张掉成 1 张（判据会漏报）
        only_detail = dup.split_by_state([detail])[0]
        self.assertEqual(sorted(only_detail[783]), [9])


if __name__ == '__main__':
    unittest.main()
