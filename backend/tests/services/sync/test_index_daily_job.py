# -*- coding: utf-8 -*-
"""测试 IndexDailySyncJob + JiucaishuoAdapter 解析（#275/#1365）。

解析用例的 fixture 形态来自 2026-09-08 实测（见
docs/working-notes/index-catalog-sources-research-2026-09-08.md）。
"""

from datetime import date
from unittest.mock import MagicMock

import pytest

from app.core.db_factory import DATA_DOMAIN_REGISTRY
from app.domains.indices.models import IndexDaily
from app.services.adapters.jiucaishuo_adapter import JiucaishuoAdapter
from app.services.bias.constants import BENCHMARK_INDICES
from app.services.sync.jobs import index_daily_job as index_daily_job_module
from app.services.sync.jobs.index_daily_job import (
    CSINDEX_INDEX_TARGETS,
    DEFAULT_TARGETS,
    KNOWN_UNLISTED,
    OVERSEAS_INDEX_TARGETS,
    TENCENT_INDEX_TARGETS,
    WIND_INDEX_TARGETS,
    WIND_MCP_INDEX_CODES,
    IndexDailySyncJob,
)


def test_index_daily_registered_as_market():
    assert DATA_DOMAIN_REGISTRY.get('index_daily') == 'market'


BASIC_RESP = {
    'code': 0,
    'data': {
        'gu_name': '万得全A',
        'table': [
            {'name': '收盘价', 'new_value': '6457.3'},
            {'name': '市盈率', 'new_value': '21.52', 'new_percent_value': {'value': '77.49%'}},
            {'name': '市净率', 'new_value': '1.84'},
        ],
    },
}

DETAIL_RESP = {
    'code': 0,
    'data': {
        'tb_data': {
            'x_data': ['2025-12-31', '2026-01-04', '2026-09-07'],
            'series': [{'data': ['0', '1.5', '48.32']}],
        }
    },
}


class TestJiucaishuoParse:
    def test_parse_index_basic(self):
        out = JiucaishuoAdapter.parse_index_basic(BASIC_RESP)
        assert out['gu_name'] == '万得全A'
        assert out['close'] == 6457.3
        assert out['pe'] == 21.52
        assert out['pe_pct'] == '77.49%'
        assert out['pb'] == 1.84

    def test_parse_index_basic_missing_close_is_fund_index_shape(self):
        """基金指数（885 系）无估值表/收盘价属正常形态，解析不报错（#275 双模式）。"""
        out = JiucaishuoAdapter.parse_index_basic(
            {'code': 0, 'data': {'gu_name': '万得普通股票型基金指数', 'table': []}}
        )
        assert out['gu_name'] == '万得普通股票型基金指数'
        assert 'close' not in out

    def test_parse_return_series(self):
        xs, rets = JiucaishuoAdapter.parse_return_series(DETAIL_RESP)
        assert xs[-1] == '2026-09-07'
        assert rets[-1] == 48.32

    def test_parse_return_series_length_mismatch_raises(self):
        bad = {'code': 0, 'data': {'tb_data': {'x_data': ['a', 'b'], 'series': [{'data': [1]}]}}}
        with pytest.raises(ValueError):
            JiucaishuoAdapter.parse_return_series(bad)

    def test_reverse_derivation(self):
        """反推公式：P(t) = P_now × (1+r(t)) / (1+r_end)，锚定最新收盘。"""
        adapter = JiucaishuoAdapter()
        adapter._post = MagicMock(side_effect=[BASIC_RESP, DETAIL_RESP])
        result = adapter.fetch_index_daily('881001.WI', months=12)
        rows = result['rows']
        # 末端点位必须等于当前收盘（r=r_end）
        assert rows[-1]['close'] == pytest.approx(6457.3, abs=0.01)
        # 起点 ret=0 → base = 6457.3 / 1.4832
        assert rows[0]['close'] == pytest.approx(6457.3 / 1.4832, abs=0.01)
        assert result['gu_name'] == '万得全A'
        assert result['price_mode'] == 'anchored'

    def test_normalized_mode_for_fund_index(self):
        """基金指数（885 系）无估值锚 → 起点归一化 1000，price_mode='normalized'。"""
        adapter = JiucaishuoAdapter()
        basic_no_close = {'code': 0, 'data': {'gu_name': '万得普通股票型基金指数', 'table': []}}
        adapter._post = MagicMock(side_effect=[basic_no_close, DETAIL_RESP])
        result = adapter.fetch_index_daily('885000.WI', months=12)
        assert result['price_mode'] == 'normalized'
        rows = result['rows']
        # 起点 ret=0 → 归一化 1000
        assert rows[0]['close'] == pytest.approx(1000.0, abs=0.01)
        # 末端 = 1000 × 1.4832
        assert rows[-1]['close'] == pytest.approx(1483.2, abs=0.1)

    def test_full_history_all_mode_filters_placeholder(self):
        """date='all' 全量模式：1970-01-01 占位伪点被剔除（#1365 实测）。"""
        adapter = JiucaishuoAdapter()
        all_resp = {
            'code': 0,
            'data': {
                'tb_data': {
                    'x_data': ['1970-01-01', '2000-01-04', '2026-09-07'],
                    'series': [{'data': ['0', '3.1', '545.73']}],
                }
            },
        }
        adapter._post = MagicMock(side_effect=[BASIC_RESP, all_resp])
        result = adapter.fetch_index_daily('881001.WI', months='all')
        dates = [r['trade_date'].isoformat() for r in result['rows']]
        assert '1970-01-01' not in dates
        assert dates[0] == '2000-01-04'
        # payload 断言：date 原样传 'all'（字符串）
        detail_payload = adapter._post.call_args_list[1][0][1]
        assert detail_payload['date'] == 'all'


def test_known_unlisted_codes_are_in_default_targets():
    """KNOWN_UNLISTED 必须是清单内真实存在的码：打错一个字的后果是**静默失效**
    （该码照样每天记 error），而「每天 7 条 error」正是这次要消灭的形态（#2475）。"""
    assert KNOWN_UNLISTED <= set(DEFAULT_TARGETS)


def test_wind_mcp_codes_are_declared_and_not_double_counted():
    """走万得 MCP 的码：必须在跟踪清单内、必须是 `.WI`、且**不能**同时算「韭圈儿未收录」。

    三者任一不成立，失效形态都是静默的：不在清单里 ⇒ 永远不抓；同时留在 KNOWN_UNLISTED
    ⇒ 万得失败时被当成「源侧没有」而吞掉（#2476 就是这么把真故障读成业务事实的）。
    """
    assert WIND_MCP_INDEX_CODES <= set(DEFAULT_TARGETS)
    assert all(code.upper().endswith('.WI') for code in WIND_MCP_INDEX_CODES)
    assert WIND_MCP_INDEX_CODES & KNOWN_UNLISTED == frozenset()


class TestIndexDailySyncJob:
    @pytest.fixture
    def job(self, db):
        adapter = MagicMock()
        adapter.fetch_index_daily.return_value = {
            'gu_code': '888888.WI',
            'gu_name': '假想万得指数',
            'price_mode': 'anchored',
            'snapshot': {'close': 6457.3},
            'rows': [
                {'trade_date': date(2026, 9, 5), 'close': 6400.0, 'ret_pct': 47.0},
                {'trade_date': date(2026, 9, 8), 'close': 6457.3, 'ret_pct': 48.32},
            ],
        }
        return IndexDailySyncJob(adapter, db)

    def test_upsert_and_no_duplicate(self, job, db):
        """同 (index_code, trade_date) 重跑应更新而非重复插入。

        用 `888888.WI`（不在 `WIND_MCP_INDEX_CODES` 里）走**韭圈儿**路：2026-12-23 换源后
        全部真实 `.WI` 码都归万得，若仍用 `881001.WI`，这条用例测的其实是万得路——
        名字还在测 upsert，被测对象却换了，是最容易误导后人的那种「绿着的假覆盖」。
        """
        assert job.run(full_sync=True, targets=['888888.WI'])['status'] == 'success'
        assert job.run(full_sync=True, targets=['888888.WI'])['status'] == 'success'
        assert db.query(IndexDaily).count() == 2
        row = db.query(IndexDaily).filter_by(trade_date=date(2026, 9, 8)).one()
        assert row.index_code == '888888.WI'
        assert float(row.close) == 6457.3

    def test_overseas_target_uses_eastmoney(self, job, db, monkeypatch):
        """境外指数（#3851）：按 secid 走东财日线，落 `index_daily` 为 `.HK/.JP/…` 形态。"""
        import app.services.sync.jobs.index_daily_job as mod

        calls = []

        def fake_series(secid, days=800, **kwargs):
            calls.append((secid, days))
            return ['2026-12-17', '2026-12-18'], [22000.5, 22043.6]

        monkeypatch.setattr(mod, 'fetch_series_eastmoney', fake_series)

        result = job.run(full_sync=False, targets=['HSI.HK'])

        assert result['status'] == 'success'
        assert calls == [('100.HSI', 800)]  # 增量取 800 自然日，按显式 secid 映射
        rows = db.query(IndexDaily).filter(IndexDaily.index_code == 'HSI.HK').all()
        assert [(r.trade_date.isoformat(), float(r.close)) for r in rows] == [
            ('2026-12-17', 22000.5),
            ('2026-12-18', 22043.6),
        ]
        assert rows[0].source == 'eastmoney'
        assert rows[0].price_mode == 'raw'

    def test_overseas_failure_recorded_not_silent(self, job, db, monkeypatch):
        """东财失败（限流/断连）要进 errors，而不是悄悄当作「今天没数据」。"""
        import app.services.sync.jobs.index_daily_job as mod

        def boom(secid, days=800, **kwargs):
            raise ValueError('东财日线取数失败 100.HSI: ConnectionError')

        monkeypatch.setattr(mod, 'fetch_series_eastmoney', boom)
        result = job.run(full_sync=False, targets=['HSI.HK'])

        assert result['status'] == 'failed'  # 唯一目标失败 ⇒ 整体 FAILED（不得假绿）
        assert result['stats']['errors'][0]['gu_code'] == 'HSI.HK'

    def test_partial_failure_tolerated(self, job, db):
        """单目标失败不阻断其它目标（best-effort 数据源）。

        注意「不阻断」≠「报绿」：目标全挂时终态必须是 FAILED（见下一个用例），
        这里两个目标成功一个，属于正常的部分失败，日志明细靠 failed / errors 可见。
        """

        def fake_fetch(code, months=12):
            if code == '888888.WI':
                return {
                    'gu_code': '888888.WI',
                    'gu_name': '假想万得指数',
                    'price_mode': 'anchored',
                    'rows': [{'trade_date': date(2026, 10, 20), 'close': 6457.3, 'ret_pct': 48.32}],
                }
            raise RuntimeError('down')

        job.adapter.fetch_index_daily.side_effect = fake_fetch
        result = job.run(full_sync=True, targets=['888888.WI', '889999.WI'])
        assert result['status'] == 'success', '部分失败不该天天红（红灯常态化的代价是真故障被淹没）'
        assert result['stats']['success'] == 1
        assert result['stats']['failed'] == 1
        assert [e['gu_code'] for e in result['stats']['errors']] == ['889999.WI']
        # total 必须含失败目标：否则「2 个目标挂了 1 个」记成 total=1/success=1
        assert result['stats']['total'] == 2
        assert db.query(IndexDaily).count() == 1

    def test_all_targets_failed_marks_job_failed(self, job, db):
        """全部目标失败 ⇒ FAILED：那是数据源整体不可用，不能与「今天没数据」同形（#2475）。"""
        job.adapter.fetch_index_daily.side_effect = RuntimeError('down')
        result = job.run(full_sync=True, targets=['888888.WI'])
        assert result['status'] == 'failed'
        assert result['stats']['success'] == 0
        assert result['stats']['failed'] == 1
        assert db.query(IndexDaily).count() == 0

    def test_known_unlisted_is_quiet_not_error(self, job, db):
        """源侧确实未收录的 8 个码：不算失败、不进 errors，只记 info + 计数（#2475）。"""

        def fake_fetch(code, months=12):
            if code in KNOWN_UNLISTED:
                raise ValueError('fundindex/detail 响应无序列数据（接口形态可能已变更）')
            return {
                'gu_code': code,
                'gu_name': code,
                'price_mode': 'normalized',
                'rows': [{'trade_date': date(2026, 10, 20), 'close': 1000.0, 'ret_pct': 0.0}],
            }

        job.adapter.fetch_index_daily.side_effect = fake_fetch
        result = job.run(full_sync=False, targets=['881001.WI', '885005.WI', '885072.WI'])
        assert result['status'] == 'success'
        assert result['stats']['errors'] == [], '已知未收录不该污染 errors'
        assert result['stats']['failed'] == 0
        assert result['stats']['unlisted'] == 2
        assert result['stats']['total'] == 3

    def test_default_run_total_covers_all_targets(self, job, db, monkeypatch):
        """生产实际形态（targets=None，源侧 8 码未收录）的口径回归（#2475）。

        修复前：total=24 / success=24 / failed=0 / errors=8 条 ——
        分母被失败者吃掉，看板上是 100% 成功，而 errors 里躺着 8 条「故障」。
        修复后：分母是 32（真的试过 32 个），未收录的 8 个既不进 errors 也不算失败。
        """
        monkeypatch.setattr(index_daily_job_module, 'fetch_daily_tencent', lambda *a, **k: [('2026-10-20', 100.0)])
        monkeypatch.setattr(index_daily_job_module, 'fetch_daily_csindex', lambda *a, **k: [('2026-10-20', 100.0)])
        # 境外指数（#3851）走东财：同样必须替身，否则这条用例会真的联网
        monkeypatch.setattr(index_daily_job_module, 'fetch_series_eastmoney', lambda *a, **k: (['2026-10-20'], [100.0]))
        # 885002.WI 走万得 MCP：不替身的话这里会真的联网（#2476 的修复点）
        monkeypatch.setattr(index_daily_job_module.wind_index, 'is_available', lambda: True)
        monkeypatch.setattr(
            index_daily_job_module.wind_index,
            'fetch_index_daily_many',
            lambda codes, full_sync=False: {
                'rows': {c: [{'trade_date': date(2026, 10, 20), 'close': 7206.3199}] for c in codes},
                'errors': {},
            },
        )

        def fake_fetch(code, months=12):
            if code in KNOWN_UNLISTED:
                raise ValueError('fundindex/detail 响应无序列数据（接口形态可能已变更）')
            return {
                'gu_code': code,
                'gu_name': code,
                'price_mode': 'normalized',
                'rows': [{'trade_date': date(2026, 10, 20), 'close': 1000.0, 'ret_pct': 0.0}],
            }

        job.adapter.fetch_index_daily.side_effect = fake_fetch
        result = job.run(full_sync=False, targets=None)
        listed = len(DEFAULT_TARGETS) - len(KNOWN_UNLISTED)
        assert result['status'] == 'success'
        assert result['stats']['total'] == len(DEFAULT_TARGETS)
        assert result['stats']['success'] == listed
        assert result['stats']['failed'] == 0
        assert result['stats']['unlisted'] == len(KNOWN_UNLISTED)
        assert result['stats']['errors'] == []

    def test_full_placeholder_expands_to_default_targets(self, job, db, monkeypatch):
        """编排队列传 ['__full__']：total 必须展开成默认清单，否则记成 total=1/success=24（#2475）。"""
        monkeypatch.setattr(index_daily_job_module, 'fetch_daily_tencent', lambda *a, **k: [('2026-10-20', 100.0)])
        monkeypatch.setattr(index_daily_job_module, 'fetch_daily_csindex', lambda *a, **k: [('2026-10-20', 100.0)])
        # 境外指数（#3851）走东财：同样必须替身，否则这条用例会真的联网
        monkeypatch.setattr(index_daily_job_module, 'fetch_series_eastmoney', lambda *a, **k: (['2026-10-20'], [100.0]))
        monkeypatch.setattr(index_daily_job_module.wind_index, 'is_available', lambda: True)
        monkeypatch.setattr(
            index_daily_job_module.wind_index,
            'fetch_index_daily_many',
            lambda codes, full_sync=False: {
                'rows': {c: [{'trade_date': date(2026, 10, 20), 'close': 7206.3199}] for c in codes},
                'errors': {},
            },
        )
        job.adapter.fetch_index_daily.return_value = {
            'gu_code': '888888.WI',
            'gu_name': '假想万得指数',
            'price_mode': 'anchored',
            'rows': [{'trade_date': date(2026, 10, 20), 'close': 6457.3, 'ret_pct': 48.32}],
        }
        result = job.run(full_sync=False, targets=['__full__'])
        assert result['stats']['total'] == len(DEFAULT_TARGETS)
        assert result['stats']['success'] == len(DEFAULT_TARGETS)

    def test_default_targets_cover_wind_family(self):
        """默认目标 = #275 定稿的万得系全家桶（含万得全A）+ 韭圈儿已收录的宽基/风格指数。

        不硬编码条数：清单会随「源侧收录情况」增删（新增一行即可），
        断言只锁定「必须覆盖」的品种，避免每次补品种都要改数字。
        """
        for gu in ('881001.WI', '885000.WI', '885001.WI'):
            assert gu in DEFAULT_TARGETS
        # 2026-09-09 复核补齐：用户在韭圈儿可见、此前漏抓的 5 只（实测均可取）
        for gu in ('881003.WI', '881007.WI', '8841425.WI', '8841431.WI', '889033.WI'):
            assert gu in DEFAULT_TARGETS
        # 2026-10-01：默认清单 = 万得系（韭圈儿）+ 交易所指数（腾讯）
        # 2026-10-14（#167 基准补齐）：+ 中证专属码（腾讯源没有中证码，单开第三路）
        # 2026-12-21（#3851）：+ 境外指数（东财日线，`.HK/.JP/.UK/.DE/.FR/.US`）
        assert DEFAULT_TARGETS == (
            [c for c, _ in WIND_INDEX_TARGETS]
            + [c for c, _ in TENCENT_INDEX_TARGETS]
            + [c for c, _ in CSINDEX_INDEX_TARGETS]
            + [c for c, _ in OVERSEAS_INDEX_TARGETS]
        )

    def test_incremental_uses_12_months(self, job, db):
        """非全量跑 12 月增量；全量跑成立来（'all'）。"""
        job.run(full_sync=False, targets=['888888.WI'])
        assert job.adapter.fetch_index_daily.call_args[0][1] == 12


class TestWindMcpIndex:
    """`885002.WI` 走万得 MCP（S4 / #2476）：真实点位、`raw` 口径、显式降级。

    这一组的存在理由：`#2476` 曾把「我们没接这条源」误判成「万得没有这个指数」，
    差点把基准换成语义不符的 `H11022.CSI`。故除了「能取到」，还要钉住
    「未配置时**不装成正常**」与「配置了但失败**必须进 errors**」两种相反形态。
    """

    @pytest.fixture
    def job(self, db):
        return IndexDailySyncJob(MagicMock(), db)

    def test_writes_rows_with_wind_source_and_raw_price_mode(self, job, db, monkeypatch):
        monkeypatch.setattr(index_daily_job_module.wind_index, 'is_available', lambda: True)
        monkeypatch.setattr(
            index_daily_job_module.wind_index,
            'fetch_index_daily_many',
            lambda codes, full_sync=False: {
                'rows': {
                    code: [
                        {'trade_date': date(2026, 10, 21), 'close': 7201.5089},
                        {'trade_date': date(2026, 10, 22), 'close': 7206.3199},
                    ]
                    for code in codes
                },
                'errors': {},
            },
        )

        result = job.run(full_sync=True, targets=['885002.WI'])

        assert result['status'] == 'success'
        assert result['stats']['success'] == 1
        rows = db.query(IndexDaily).order_by(IndexDaily.trade_date).all()
        assert [r.index_code for r in rows] == ['885002.WI', '885002.WI']
        assert float(rows[-1].close) == pytest.approx(7206.3199)
        assert rows[-1].source == 'wind'
        assert rows[-1].price_mode == 'raw'
        # 万得路**不碰**韭圈儿适配器：源归属是常量，不做运行时回退
        job.adapter.fetch_index_daily.assert_not_called()

    def test_unconfigured_is_degraded_not_silent_empty(self, job, db, monkeypatch):
        """缺 Token / 地址 ⇒ `stats['degraded']` + warning，不记 errors，也不算成功。

        断言 `degraded` 而不只是「没崩」：静默返回空会让前端「暂无基准」与
        「这只指数没有数据」完全同形（#171 同族）。
        """
        monkeypatch.setattr(index_daily_job_module.wind_index, 'is_available', lambda: False)

        result = job.run(full_sync=False, targets=['885002.WI'])

        assert result['stats']['degraded'] == 1
        assert result['stats']['success'] == 0
        assert result['stats']['errors'] == []
        assert result['stats'].get('unlisted', 0) == 0  # 不能伪装成「源侧未收录」
        assert db.query(IndexDaily).count() == 0

    def test_configured_but_failing_records_error(self, job, db, monkeypatch):
        monkeypatch.setattr(index_daily_job_module.wind_index, 'is_available', lambda: True)
        # 批量入口的单只失败以 `errors` 返回（不抛整批），job 再逐条转进 stats
        monkeypatch.setattr(
            index_daily_job_module.wind_index,
            'fetch_index_daily_many',
            lambda codes, full_sync=False: {'rows': {}, 'errors': {c: 'quota exceeded' for c in codes}},
        )

        result = job.run(full_sync=False, targets=['885002.WI'])

        assert result['status'] == 'failed', '配置齐了还失败 = 真故障，不能报绿'
        assert result['stats']['failed'] == 1
        assert result['stats'].get('degraded', 0) == 0
        assert result['stats']['errors'][0]['stage'] == 'fetch_daily_wind'
        assert 'quota exceeded' in result['stats']['errors'][0]['error']

    def test_batch_fetches_all_wind_codes_in_one_call(self, job, db, monkeypatch):
        """11 只万得目标必须**一次批量取**，不是逐只调用。

        逐只调用 = 建 11 次 MCP 会话（`fetch_index_daily` 内部 build_transport），
        在每日调度里是纯浪费。2026-12-23 换源前只有 1 只目标、这个前提不成立，
        换源后变成 11 只——本用例钉的就是「批量」这件事本身，防回归到逐只。
        """
        seen = []

        def fake_many(codes, full_sync=False):
            seen.append(sorted(codes))
            return {'rows': {c: [{'trade_date': date(2026, 10, 20), 'close': 100.0}] for c in codes}, 'errors': {}}

        monkeypatch.setattr(index_daily_job_module.wind_index, 'is_available', lambda: True)
        monkeypatch.setattr(index_daily_job_module.wind_index, 'fetch_index_daily_many', fake_many)

        job.run(full_sync=False, targets=None)

        assert len(seen) == 1, f'应只批量调用一次，实际 {len(seen)} 次'
        assert set(seen[0]) == {c.strip() for c in WIND_MCP_INDEX_CODES}


class TestBenchmarkAlignment:
    """交易所清单必须覆盖乖离率侧的全部宽基基准（同一批「常用基准」的两处登记）。

    刻意用**测试**而非 import 锁一致性：`index_daily_job`（sync 家族）反向 import
    `bias.constants`（bias 家族）会违反 `architecture.md` §6 的家族边界。
    """

    def test_covers_all_bias_benchmarks(self):
        tencent_codes = {code for code, _ in TENCENT_INDEX_TARGETS}
        missing = set(BENCHMARK_INDICES) - tencent_codes
        assert not missing, f'交易所清单缺基准：{sorted(missing)}'

    def test_names_match_bias_benchmarks(self):
        mapping = dict(TENCENT_INDEX_TARGETS)
        for code, name in BENCHMARK_INDICES.items():
            assert mapping[code] == name, f'{code} 名称两侧不一致：{mapping[code]} != {name}'


class TestTencentRouting:
    """`.SH` / `.SZ` 走腾讯直连；`.WI` 仍走韭圈儿（分流按后缀，不靠清单查表）。"""

    @pytest.fixture
    def job(self, db):
        return IndexDailySyncJob(MagicMock(), db)

    def test_exchange_code_routes_to_tencent(self, job, db, monkeypatch):
        calls = []

        def fake_fetch(symbol, start_date=None, **kwargs):
            calls.append((symbol, start_date))
            return [('2026-09-29', 4300.0), ('2026-09-30', 4357.62)]

        monkeypatch.setattr(index_daily_job_module, 'fetch_daily_tencent', fake_fetch)
        result = job.run(full_sync=False, targets=['000300.SH'])

        assert result['status'] == 'success'
        assert calls[0][0] == '000300.SH'
        # 增量（非全量）必须传 12 月起点，不能退化成「成立以来」全量翻页
        assert calls[0][1] is not None
        rows = db.query(IndexDaily).filter_by(index_code='000300.SH').order_by(IndexDaily.trade_date).all()
        assert [r.source for r in rows] == ['tencent', 'tencent']
        assert [r.price_mode for r in rows] == ['raw', 'raw']
        assert float(rows[-1].close) == 4357.62
        # 韭圈儿通道一次都不该被碰
        job.adapter.fetch_index_daily.assert_not_called()

    def test_full_sync_asks_tencent_for_all_history(self, job, db, monkeypatch):
        seen = {}

        def fake_fetch(symbol, start_date=None, **kwargs):
            seen['start_date'] = start_date
            return [('2026-09-30', 4357.62)]

        monkeypatch.setattr(index_daily_job_module, 'fetch_daily_tencent', fake_fetch)
        job.run(full_sync=True, targets=['000300.SH'])
        assert seen['start_date'] is None, '全量应翻到源侧耗尽（start_date=None）'

    def test_wind_code_no_longer_uses_jiucaishuo(self, job, db, monkeypatch):
        """万得系**不再**走韭圈儿（2026-12-23 #4000 换源）。

        原用例叫 `test_wind_code_still_uses_jiucaishuo`，断言 `source='jiucaishuo'`
        且 `price_mode='anchored'`。换源后这两条都反了：韭圈儿给的是 normalized/anchored
        （非真实点位、且有归一化重置接缝），万得给 `raw`。所以「仍然走韭圈儿」这个契约
        不是放宽了，而是**被明确废止**——保留这个用例并让它继续绿，等于把已废止的契约
        留在测试里当下一个坑。
        """
        monkeypatch.setattr(index_daily_job_module.wind_index, 'is_available', lambda: True)
        monkeypatch.setattr(
            index_daily_job_module.wind_index,
            'fetch_index_daily_many',
            lambda codes, full_sync=False: {
                'rows': {c: [{'trade_date': date(2026, 9, 30), 'close': 6457.3}] for c in codes},
                'errors': {},
            },
        )

        def boom(*args, **kwargs):
            raise AssertionError('万得系不该走腾讯通道')

        monkeypatch.setattr(index_daily_job_module, 'fetch_daily_tencent', boom)
        job.run(full_sync=False, targets=['881001.WI'])
        row = db.query(IndexDaily).one()
        assert row.source == 'wind'
        assert row.price_mode == 'raw'
        job.adapter.fetch_index_daily.assert_not_called()

    def test_tencent_empty_is_tolerated(self, job, db, monkeypatch):
        """腾讯取空（通道异常 / 非交易日）不得让整个 job 失败。"""
        monkeypatch.setattr(index_daily_job_module, 'fetch_daily_tencent', lambda *a, **k: [])
        result = job.run(full_sync=False, targets=['000300.SH'])
        assert result['status'] == 'success'
        assert db.query(IndexDaily).count() == 0
