# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/8/12
# File : test_ocr_import.py
"""OCR 导入与用量限次 API 测试.

覆盖：用量查询 / 文本批量导入（mock LLM）/ 用量超限 / 图片空内容校验。
不依赖真实火山方舟 Key——通过 monkeypatch 替换 ai_recognizer 的底层调用。
"""

import base64
from datetime import date

import pytest

from app.domains.usage.models import UserUsage
from app.services.ai_recognizer import guards as ai_guards
from app.services.ai_recognizer import image_dedup
from app.services.ai_recognizer import llm as llm_module
from app.services.ai_recognizer.catalog import _enrich_items, _name_hits
from app.services.ai_recognizer.recognizers.watchlist_recognizer import (
    WatchlistRecognizer,
)

# 旧兼容门面 ocr_service 已删：默认自选识别器直接用真实实现。
_ocr_recognizer = WatchlistRecognizer()


@pytest.fixture(autouse=True)
def _reset_ocr_guards(monkeypatch):
    """重置限流/熔断/token 预算等内存防护状态，避免用例间相互干扰。

    限流与熔断是模块级单例状态（ai_recognizer.guards，P1 重构后为权威模块），
    若不重置，前一个用例的调用计数会污染后一个用例。
    """
    monkeypatch.setattr(ai_guards, 'OCR_RATE_LIMIT_MAX', 1000)
    monkeypatch.setattr(ai_guards, 'OCR_MELTDOWN_THRESHOLD', 1000)
    ai_guards._RATE_LIMIT_BUCKETS.clear()
    ai_guards._MELTDOWN_STATE.clear()
    image_dedup.reset_for_test()
    yield
    ai_guards._RATE_LIMIT_BUCKETS.clear()
    ai_guards._MELTDOWN_STATE.clear()
    image_dedup.reset_for_test()


def _post(client, url, data):
    # 注意：/api/ocr/* 无尾斜杠（SPEC 例外清单之外的端点按路由定义），不要自动补 /
    resp = client.post(url, json=data)
    return resp


def _fake_llm_json(payload_json: str):
    """构造 mock LLM 的 patcher：固定返回给定 JSON 数组。"""
    return lambda content, system_prompt, **kw: payload_json


class TestUsage:
    def test_usage_initial_remaining(self, client, db):
        """首次查询用量：used=0, remaining=quota（读环境配置，默认 5）。"""
        quota = ai_guards.OCR_DAILY_QUOTA
        resp = client.get('/api/usage/ocr_import')
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['used'] == 0
        assert data['quota'] == quota
        assert data['remaining'] == quota

    def test_usage_consume_increments(self, client, db):
        """消费一次后 remaining 减 1。"""
        quota = ai_guards.OCR_DAILY_QUOTA
        resp = client.post('/api/ocr/parse', json={'text': '110011 易方达中小盘'})
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['usage']['used'] == 1
        assert data['usage']['remaining'] == quota - 1

    def test_usage_quota_exceeded(self, client, db, monkeypatch):
        """用量超限返回 429，且不再调用 LLM。"""
        # 直接写入超限记录
        from app.core.database import SessionLocal

        quota = ai_guards.OCR_DAILY_QUOTA
        with SessionLocal() as s:
            s.add(
                UserUsage(
                    user_id=1,
                    feature='ocr_import',
                    period_date=date.today(),
                    count=quota,
                    quota=quota,
                )
            )
            s.commit()

        called = {'n': 0}

        def _fake_llm(content, system_prompt, **kw):
            called['n'] += 1
            return '[]'

        monkeypatch.setattr(llm_module, 'call_llm', _fake_llm)
        resp = client.post('/api/ocr/parse', json={'text': '110011'})
        assert resp.status_code == 429
        assert called['n'] == 0  # 超限直接拦截，未触发识别（不调 LLM）


class TestParseText:
    def test_parse_text_success(self, client, db, monkeypatch):
        """文本批量导入：返回识别条目 + 消耗用量（mock LLM 层，避免真实外呼）。"""
        monkeypatch.setattr(
            llm_module,
            'call_llm',
            lambda content, system_prompt, **kw: (
                '[{"code":"110011","name":"易方达中小盘混合"},{"code":"005827","name":"易方达蓝筹精选"}]'
            ),
        )
        # 名称在代码前（不满足「代码 名称」正则）→ 走 LLM 层，验证全链路
        resp = _post(client, '/api/ocr/parse', {'text': '我的持仓：易方达中小盘 110011；易方达蓝筹精选 005827'})
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert len(data['items']) == 2
        assert data['items'][0]['code'] == '110011'
        assert data['usage']['used'] == 1

    def test_parse_text_empty_rejected(self, client, db, monkeypatch):
        """空文本在 service 层直接 400，不消耗配额。"""
        from app.core.exceptions import SBException

        # 直接调真实 service：空文本在入口即抛 400，不会外呼 LLM（无需网络）
        with pytest.raises(SBException) as exc:
            _ocr_recognizer.recognize_text('   ')
        assert exc.value.status_code == 400

    def test_parse_text_duplicate_hint_on_same_content(self, client, db, monkeypatch):
        """同一段文本重复识别：第二次下发 duplicate_hint（图片通道早有，文本此前完全没有）。"""
        monkeypatch.setattr(
            llm_module,
            'call_llm',
            lambda content, system_prompt, **kw: '[{"code":"110011","name":"易方达中小盘"}]',
        )
        text = '我的持仓：易方达中小盘 110011'
        first = _post(client, '/api/ocr/parse', {'text': text})
        assert first.status_code == 200
        assert 'duplicate_hint' not in first.get_json()['data']

        second = _post(client, '/api/ocr/parse', {'text': text})
        assert second.status_code == 200
        hint = second.get_json()['data']['duplicate_hint']
        assert hint['count'] == 2
        assert hint['seconds_ago'] >= 0

    def test_parse_text_duplicate_hint_ignores_whitespace(self, client, db, monkeypatch):
        """换行/空格差异不影响文本指纹：规范化后同一段内容仍算重复。"""
        monkeypatch.setattr(
            llm_module,
            'call_llm',
            lambda content, system_prompt, **kw: '[{"code":"110011","name":"易方达中小盘"}]',
        )
        assert _post(client, '/api/ocr/parse', {'text': '110011  易方达'}).status_code == 200
        resp = _post(client, '/api/ocr/parse', {'text': '  110011\n易方达  '})
        assert resp.status_code == 200
        assert 'duplicate_hint' in resp.get_json()['data']


class TestRecognize:
    def test_recognize_empty_image_rejected(self, client, db):
        """空图片 base64 解码失败 → 400（解码在 views 层拦截，不调 LLM）。"""
        resp = _post(client, '/api/ocr/recognize', {'image_base64': 'not-valid-base64!!'})
        assert resp.status_code == 400

    def test_recognize_success(self, client, db, monkeypatch):
        """图片识别成功：返回条目 + 消耗用量（mock LLM 层）。"""
        import base64

        monkeypatch.setattr(
            llm_module,
            'call_llm',
            lambda content, system_prompt, **kw: '[{"code":"510300","name":"沪深300ETF"}]',
        )
        img_b64 = base64.b64encode(b'fake-image-bytes').decode('ascii')
        resp = _post(client, '/api/ocr/recognize', {'image_base64': img_b64})
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['items'][0]['code'] == '510300'
        assert data['usage']['remaining'] == ai_guards.OCR_DAILY_QUOTA - 1

    def test_recognize_failure_refunds_usage(self, client, db, monkeypatch):
        """识别失败（服务 503）返还本次配额：失败不白耗次数（用户反馈测试期痛点）。"""
        import base64

        from app.core.exceptions import ErrorCode, SBException

        def _fail(content, system_prompt, **kw):
            raise SBException(
                code=ErrorCode.OCR_SERVICE_UNAVAILABLE.code,
                message='OCR 识别服务暂时不可用，请稍后重试',
                status_code=ErrorCode.OCR_SERVICE_UNAVAILABLE.http_status,
            )

        monkeypatch.setattr(llm_module, 'call_llm', _fail)
        img_b64 = base64.b64encode(b'fake-image-bytes').decode('ascii')
        resp = _post(client, '/api/ocr/recognize', {'image_base64': img_b64})
        assert resp.status_code == 503
        # 失败后用量回到初始（0 次），下一次仍可正常识别
        data = client.get('/api/usage/ocr_import').get_json()['data']
        assert data['used'] == 0
        assert data['remaining'] == ai_guards.OCR_DAILY_QUOTA


class TestEnrichItems:
    """识别结果类型反查：Securities(场内) → Funds(场外) → 兜底。

    回归自选导入失败：股票/深市 ETF 被前端按 code 前缀误判为场外基金导入，
    导致 type/venue/symbol 全错、与持仓断裂。
    """

    def test_enrich_stock_uses_securities(self, db):
        """股票 600519：命中 Securities → type=stock / venue=EXCHANGE / symbol=SH600519。"""
        from app.domains.securities.models import Security

        db.add(Security(symbol='SH600519', name='贵州茅台', market='SH', type='stock'))
        db.commit()

        items = _enrich_items([{'code': '600519', 'name': '贵州茅台'}])
        assert items[0] == {
            'code': '600519',
            'name': '贵州茅台',
            'symbol': 'SH600519',
            'type': 'stock',
            'market': 'SH',
            'venue': 'EXCHANGE',
        }

    def test_enrich_etf_uses_securities(self, db):
        """ETF 510300：命中 Securities → type=etf / venue=EXCHANGE。"""
        from app.domains.securities.models import Security

        db.add(Security(symbol='SH510300', name='300ETF', market='SH', type='etf'))
        db.commit()

        items = _enrich_items([{'code': '510300', 'name': '300ETF'}])
        assert items[0]['type'] == 'etf'
        assert items[0]['venue'] == 'EXCHANGE'
        assert items[0]['symbol'] == 'SH510300'

    def test_enrich_otc_fund_uses_funds(self, db):
        """场外基金 110011：命中 Funds → type=fund / venue=OTC / symbol=裸代码。"""
        from app.domains.funds.models import Fund

        db.add(Fund(fund_code='110011', name='易方达中小盘混合'))
        db.commit()

        items = _enrich_items([{'code': '110011', 'name': '易方达中小盘'}])
        assert items[0] == {
            'code': '110011',
            'name': '易方达中小盘混合',
            'symbol': '110011',
            'type': 'fund',
            'market': 'CN_A',
            'venue': 'OTC',
        }

    def test_enrich_sh_etf_by_code_rule(self, db):
        """沪市 ETF 510300：Securities 未收录但 5 开头 → etf / EXCHANGE / 标准化 symbol。"""
        items = _enrich_items([{'code': '510300', 'name': '300ETF'}])
        assert items[0]['type'] == 'etf'
        assert items[0]['venue'] == 'EXCHANGE'
        assert items[0]['symbol'] == 'SH510300'
        assert items[0]['market'] == 'SH'

    def test_enrich_sz_etf_by_code_rule(self, db):
        """深市 ETF 159915：159 开头 → etf / EXCHANGE / SZ159915。"""
        items = _enrich_items([{'code': '159915', 'name': '创业板ETF'}])
        assert items[0]['type'] == 'etf'
        assert items[0]['venue'] == 'EXCHANGE'
        assert items[0]['symbol'] == 'SZ159915'

    def test_enrich_lof_does_not_infer_exchange(self, db):
        """深市 LOF 161725：16x 代码段**不构成场所事实** ⇒ 缺省场外、裸码。

        LOF 场内外都能买（场外申赎 / 场内买卖 / 转托管），代码段只说得清「具备场内
        能力」，说不清「这笔在哪买」。曾经这里断言 `SZ161725` + EXCHANGE，等于把
        「能力」当「事实」，场外申购的 LOF 因此在预览显示带前缀、落库却是裸码
        （2026-12-08 160222 实测）。场所改由预览页「场所」列确认。

        变异探针：把 `is_etf_code` 换回 `is_listed_fund_code`，本用例转红。
        """
        items = _enrich_items([{'code': '161725', 'name': '招商中证白酒'}])
        assert items[0]['type'] == 'fund'
        assert items[0]['venue'] == 'OTC'
        assert items[0]['symbol'] == '161725'

    def test_enrich_fallback_default_otc(self, db):
        """两表都未命中且非场内模式 → 兜底 type=fund / venue=OTC（6 位代码大概率场外基金）。"""
        items = _enrich_items([{'code': '999999', 'name': '未知'}])
        assert items[0]['type'] == 'fund'
        assert items[0]['venue'] == 'OTC'
        assert items[0]['symbol'] == '999999'

    def test_enrich_keeps_ocr_name_when_table_missing(self, db):
        """表内未命中时保留 OCR 识别出的名称。"""
        items = _enrich_items([{'code': '888888', 'name': '某基金'}])
        assert items[0]['name'] == '某基金'


class TestTxnImportNavFill:
    """交易场景：识别完必须把净值/份额补齐（2026-12-08 反馈：识别对了却整表手填）。

    截图（国泰「交易明细」）只给金额或份额，净值一律不给；补不上的根因是候选行 symbol
    被 catalog 归一成 `SZ160222`，而 `daily_worth.fund_code` 存裸码 ⇒ 查询零命中且不报错。
    """

    def _seed_fund(self, db):
        from decimal import Decimal

        from app.domains.funds.models import DailyWorth, Fund

        db.add(Fund(fund_code='160222', name='国泰国证食品饮料行业(LOF)A', full_name='国泰国证食品饮料行业指数A'))
        db.add(
            DailyWorth(
                fund_code='160222', date=date(2026, 6, 10), unit_nav=Decimal('0.6588'), acc_nav=Decimal('0.6588')
            )
        )
        db.commit()

    def test_buy_fills_nav_and_shares(self, client, db, monkeypatch):
        """买入只给金额 3000 → 净值 0.6588（T 日）、份额 4553.7341。"""
        self._seed_fund(db)
        monkeypatch.setattr(
            llm_module,
            'call_llm',
            _fake_llm_json(
                '[{"code":"","name":"国泰国证食品饮料行业指数A","business_type":"买入",'
                '"trade_date":"2026-06-10","amount":3000}]'
            ),
        )
        resp = _post(
            client, '/api/ocr/parse', {'text': '国泰国证食品饮料行业指数A 买入 3000', 'scenario': 'txn_import'}
        )
        assert resp.status_code == 200
        row = resp.get_json()['data']['rows'][0]
        assert row['price'] == 0.6588
        assert row['quantity'] == 4553.7341
        assert row['amount'] == 3000.0
        assert row['is_calculated'] is True

    def test_sell_fills_amount_from_shares(self, client, db, monkeypatch):
        """取出只给份额（「金额待确认」）→ 金额按份额 × 成交净值补，不再留 0。"""
        self._seed_fund(db)
        monkeypatch.setattr(
            llm_module,
            'call_llm',
            _fake_llm_json(
                '[{"code":"","name":"国泰国证食品饮料行业指数A","business_type":"赎回",'
                '"trade_date":"2026-06-10","shares":1000}]'
            ),
        )
        resp = _post(
            client, '/api/ocr/parse', {'text': '国泰国证食品饮料行业指数A 赎回 1000份', 'scenario': 'txn_import'}
        )
        row = resp.get_json()['data']['rows'][0]
        assert row['price'] == 0.6588
        assert row['quantity'] == 1000.0
        assert row['amount'] == 658.8


class TestTruncationMeta:
    """识别结果截断必须显式告知（2026-12-08 用户反馈：60 条只回 30 条且无提示）。"""

    def test_no_silent_truncation_at_default_cap(self, client, db, monkeypatch):
        """识别 35 条 < 默认上限 200：全部返回，truncated=False，total=returned=35。"""
        codes = [f'{110000 + i}' for i in range(35)]
        payload = '[' + ','.join(f'{{"code":"{c}","name":"基金{c}"}}' for c in codes) + ']'
        monkeypatch.setattr(llm_module, 'call_llm', _fake_llm_json(payload))
        resp = _post(client, '/api/ocr/parse', {'text': ' '.join(codes)})
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['total'] == 35
        assert data['returned'] == 35
        assert data['truncated'] is False
        assert len(data['items']) == 35

    def test_truncation_reports_total_and_returned(self, client, db, monkeypatch):
        """超过识别器 max_items：按上限返回 + truncated=True（上限取识别器，不再写死 30）。"""
        from app.services.ai_recognizer.registry import get_recognizer

        recognizer = get_recognizer('watchlist_import')
        monkeypatch.setattr(recognizer, 'max_items', 3)
        codes = ['110011', '110012', '110013', '110014', '110015']
        payload = '[' + ','.join(f'{{"code":"{c}","name":"基金{c}"}}' for c in codes) + ']'
        monkeypatch.setattr(llm_module, 'call_llm', _fake_llm_json(payload))
        resp = _post(client, '/api/ocr/parse', {'text': ' '.join(codes)})
        assert resp.status_code == 200
        data = resp.get_json()['data']
        assert data['total'] == 5
        assert data['returned'] == 3
        assert data['truncated'] is True
        assert [it['code'] for it in data['items']] == codes[:3]


class TestDuplicateImageHint:
    """同一图片短时窗重复识别：提示不拦截，配额照常消耗。"""

    def test_same_image_second_call_gets_hint(self, client, db, monkeypatch):
        """同图第二次识别返回 duplicate_hint，且 usage 仍 +1（不拦截）。"""
        monkeypatch.setattr(
            llm_module,
            'call_llm',
            lambda content, system_prompt, **kw: '[{"code":"510300","name":"沪深300ETF"}]',
        )
        img_b64 = base64.b64encode(b'same-image-bytes').decode('ascii')
        first = _post(client, '/api/ocr/recognize', {'image_base64': img_b64}).get_json()['data']
        assert 'duplicate_hint' not in first
        assert first['usage']['used'] == 1

        second = _post(client, '/api/ocr/recognize', {'image_base64': img_b64}).get_json()['data']
        assert second['duplicate_hint']['count'] == 2
        assert second['duplicate_hint']['seconds_ago'] >= 0
        assert second['usage']['used'] == 2  # 提示但不拦截，配额照常扣

    def test_different_image_no_hint(self, client, db, monkeypatch):
        """不同图片不命中重复提示（指纹按图片内容）。"""
        monkeypatch.setattr(
            llm_module,
            'call_llm',
            lambda content, system_prompt, **kw: '[{"code":"510300","name":"沪深300ETF"}]',
        )
        a = base64.b64encode(b'image-a').decode('ascii')
        b = base64.b64encode(b'image-b').decode('ascii')
        _post(client, '/api/ocr/recognize', {'image_base64': a})
        second = _post(client, '/api/ocr/recognize', {'image_base64': b}).get_json()['data']
        assert 'duplicate_hint' not in second

    def test_failed_recognition_not_recorded(self, client, db, monkeypatch):
        """识别失败返还配额，不应登记为「识别过」：重试成功时无提示。"""
        from app.core.exceptions import ErrorCode, SBException

        def _fail(content, system_prompt, **kw):
            raise SBException(
                code=ErrorCode.OCR_SERVICE_UNAVAILABLE.code,
                message='识别服务暂时不可用',
                status_code=ErrorCode.OCR_SERVICE_UNAVAILABLE.http_status,
            )

        monkeypatch.setattr(llm_module, 'call_llm', _fail)
        img_b64 = base64.b64encode(b'failed-image').decode('ascii')
        assert _post(client, '/api/ocr/recognize', {'image_base64': img_b64}).status_code == 503

        monkeypatch.setattr(
            llm_module,
            'call_llm',
            lambda content, system_prompt, **kw: '[{"code":"510300","name":"沪深300ETF"}]',
        )
        retry = _post(client, '/api/ocr/recognize', {'image_base64': img_b64}).get_json()['data']
        assert 'duplicate_hint' not in retry


class TestRateLimit:
    """接口限流：防前台刷接口产生 token/服务器开销（防护在真实调用前）。"""

    def test_rate_limit_blocks_excess_calls(self, client, db, monkeypatch):
        """每分钟超过 OCR_RATE_LIMIT_MAX 次 → 429，且不调用 LLM。"""

        monkeypatch.setattr(ai_guards, 'OCR_RATE_LIMIT_MAX', 2)
        called = {'n': 0}

        def _fake_llm(content, system_prompt, **kw):
            called['n'] += 1
            return '[{"code":"110011","name":"易方达中小盘"}]'

        monkeypatch.setattr(llm_module, 'call_llm', _fake_llm)
        for _ in range(2):
            resp = client.post('/api/ocr/parse', json={'text': '买入 110011 元'})
            assert resp.status_code == 200
        # 第三次被限流拦截：真实 LLM 未被调用
        resp = client.post('/api/ocr/parse', json={'text': '买入 110011 元'})
        assert resp.status_code == 429
        assert resp.get_json()['message'] == '操作太频繁，请稍后再试'
        assert called['n'] == 2


class TestMeltdown:
    """连续失败熔断：防「失败返还 → 无限重试 → token 空耗」."""

    def test_meltdown_blocks_calls_in_cooldown(self, client, db, monkeypatch):
        """连续失败达阈值 → 冷却期内直接 503，不再调用 LLM。"""
        from app.core.exceptions import ErrorCode, SBException

        monkeypatch.setattr(ai_guards, 'OCR_MELTDOWN_THRESHOLD', 3)

        def _fail(content, system_prompt, **kw):
            raise SBException(
                code=ErrorCode.OCR_SERVICE_UNAVAILABLE.code,
                message='服务不可用',
                status_code=ErrorCode.OCR_SERVICE_UNAVAILABLE.http_status,
            )

        monkeypatch.setattr(llm_module, 'call_llm', _fail)
        for _ in range(3):
            resp = client.post('/api/ocr/parse', json={'text': '买入 110011 元'})
            assert resp.status_code == 503
        # 熔断已触发：即使 LLM 恢复，冷却期内也直接拒绝，不产生 token
        called = {'n': 0}

        def _ok(content, system_prompt, **kw):
            called['n'] += 1
            return '[]'

        monkeypatch.setattr(llm_module, 'call_llm', _ok)
        resp = client.post('/api/ocr/parse', json={'text': '买入 110011 元'})
        assert resp.status_code == 503
        assert called['n'] == 0

    def test_success_resets_failure_count(self, client, db, monkeypatch):
        """一次成功清零失败计数，不会触发熔断。"""
        from app.core.exceptions import ErrorCode, SBException

        monkeypatch.setattr(ai_guards, 'OCR_MELTDOWN_THRESHOLD', 3)
        fail_once = {'done': False}

        def _flaky(content, system_prompt, **kw):
            if not fail_once['done']:
                fail_once['done'] = True
                raise SBException(
                    code=ErrorCode.OCR_SERVICE_UNAVAILABLE.code,
                    message='服务不可用',
                    status_code=ErrorCode.OCR_SERVICE_UNAVAILABLE.http_status,
                )
            return '[{"code":"110011","name":"易方达中小盘"}]'

        monkeypatch.setattr(llm_module, 'call_llm', _flaky)
        assert client.post('/api/ocr/parse', json={'text': '买入 110011 元'}).status_code == 503
        # 第二次成功 → 失败计数清零，后续失败从 0 重新累计
        assert client.post('/api/ocr/parse', json={'text': '买入 110011 元'}).status_code == 200
        assert client.post('/api/ocr/parse', json={'text': '买入 110011 元'}).status_code == 200


class TestTokenBudget:
    """全站 token 预算熔断（费用护栏，#823；计数落库见 #3253）。"""

    def test_budget_exceeded_rejects_calls(self, client, db):
        """当日累计 token 超预算 → 503，不发起真实调用。

        落库后不再 patch 模块常量：判定读的是当日 `user_usage` 行的
        `count >= quota`，直接写一行「已用满」即可——这条顺带证明实测值取自库，
        而不是进程内存里的模块变量。
        """
        from app.core.time_utils import today_shanghai
        from app.domains.usage.models import UserUsage

        db.add(UserUsage(user_id=0, feature='ark_tokens', period_date=today_shanghai(), count=1000, quota=1000))
        db.commit()
        resp = client.post('/api/ocr/parse', json={'text': '110011'})
        assert resp.status_code == 503
        assert '费用额度' in resp.get_json()['message']


class TestNameDisambiguation:
    """证券与基金共用代码段（002910 股票庄园牧场 vs 基金易方达供给侧改革混合）的名称消歧。"""

    def _seed_conflict(self, db):
        from app.domains.funds.models import Fund
        from app.domains.securities.models import Security

        db.add(Security(symbol='SZ002910', name='庄园牧场', market='SZ', type='stock'))
        db.add(Fund(fund_code='002910', name='易方达供给侧改革混合'))
        db.commit()

    def test_fund_wins_when_name_matches_fund(self, db):
        """OCR 名称「易方达供给侧改革混合」命中 Funds → 判为基金（修复用户反馈误判）。"""
        self._seed_conflict(db)
        items = _enrich_items([{'code': '002910', 'name': '易方达供给侧改革混合'}])
        assert items[0]['type'] == 'fund'
        assert items[0]['venue'] == 'OTC'
        assert items[0]['symbol'] == '002910'

    def test_fund_wins_when_ocr_name_has_typo(self, db):
        """OCR 名称漏字（易方达供给改革混合，缺「侧」）仍能消歧到基金。"""
        self._seed_conflict(db)
        items = _enrich_items([{'code': '002910', 'name': '易方达供给改革混合'}])
        assert items[0]['type'] == 'fund'

    def test_stock_wins_when_name_matches_security(self, db):
        """OCR 名称「庄园牧场」命中 Securities → 判为股票。"""
        self._seed_conflict(db)
        items = _enrich_items([{'code': '002910', 'name': '庄园牧场'}])
        assert items[0]['type'] == 'stock'
        assert items[0]['venue'] == 'EXCHANGE'
        assert items[0]['symbol'] == 'SZ002910'

    def test_default_fund_when_name_unresolved(self, db):
        """名称都不命中 → 默认基金（用户导入以基金为主）。"""
        self._seed_conflict(db)
        items = _enrich_items([{'code': '002910', 'name': ''}])
        assert items[0]['type'] == 'fund'


class TestRegexExtract:
    """正则优先分层：简单排版零成本提取，复杂排版 LLM 兜底。"""

    def test_regex_extracts_simple_format(self, db, monkeypatch):
        """「代码 名称」简单排版直接正则出结果，不调 LLM。"""
        called = {'n': 0}

        def _fake_call_llm(content, system_prompt, **kw):
            called['n'] += 1
            return '[]'

        monkeypatch.setattr(llm_module, 'call_llm', _fake_call_llm)
        items = _ocr_recognizer.recognize_text('我的持仓：110011 易方达中小盘；005827 易方达蓝筹精选')
        assert [it['code'] for it in items] == ['110011', '005827']
        assert called['n'] == 0  # 正则层已覆盖，未调 LLM

    def test_regex_falls_back_to_llm_for_complex(self, db, monkeypatch):
        """复杂排版（名称在代码前）正则不匹配 → LLM 兜底。"""
        monkeypatch.setattr(
            llm_module,
            'call_llm',
            lambda content, system_prompt, **kw: '[{"code":"161725","name":"招商中证白酒"}]',
        )
        items = _ocr_recognizer.recognize_text('今天买入招商中证白酒 161725 金额 1000 元')
        assert items[0]['code'] == '161725'

    def test_name_hits_typo_tolerance(self):
        """_name_hits：漏字也能命中（前 4 字 + 去后缀）。"""
        assert _name_hits('易方达供给改革混合', '易方达供给侧改革混合')
        assert not _name_hits('易方达供给改革混合', '庄园牧场')
        assert _name_hits('庄园牧场', '庄园牧场')


class TestEtfCodeSegmentImpliesExchange:
    """**只有 ETF** 的代码段能直接判场内：ETF 只能在交易所买卖，场外的联接基金是另一只基金。

    LOF（16x / 501 / 502 / 506）不在此列 —— 同一只 LOF 场内外都能买，代码段判不出场所，
    见下面 `test_lof_in_funds_table_stays_otc_by_default`。
    """

    def test_etf_in_funds_table_still_exchange(self, db):
        from app.domains.funds.models import Fund

        # 真实库场景：510300 在 Funds 表有记录（沪深300ETF华泰柏瑞），但它是场内 ETF
        db.add(Fund(fund_code='510300', name='沪深300ETF华泰柏瑞'))
        db.commit()
        items = _enrich_items([{'code': '510300', 'name': '沪深300ETF'}])
        assert items[0]['type'] == 'etf'
        assert items[0]['venue'] == 'EXCHANGE'
        assert items[0]['symbol'] == 'SH510300'

    def test_lof_in_funds_table_stays_otc_by_default(self, db):
        """Funds 表命中 LOF 161725 也只给场外缺省 —— 表里有没有它，都不改变这一判据。

        曾经这条叫 `..._still_exchange`，断言 `SZ161725` + EXCHANGE，理由是「它在
        funds 表里也能场内交易」。这是把「名录收录」当成「场所事实」：同一只 LOF 的
        场外申购与场内买入是两笔不同场所的交易，名录对两者一视同仁。
        判据只看来源（账单 / 用户确认），不看表。

        变异探针：`is_etf_code` → `is_listed_fund_code`，本用例转红。
        """
        from app.domains.funds.models import Fund

        db.add(Fund(fund_code='161725', name='招商中证白酒指数(LOF)A'))
        db.commit()
        items = _enrich_items([{'code': '161725', 'name': '招商中证白酒'}])
        assert items[0]['venue'] == 'OTC'
        assert items[0]['symbol'] == '161725'

    def test_519_otc_fund_not_misjudged_as_etf(self, db):
        """519732 交银定期支付双息平衡混合：与沪市 ETF 共用「5」开头，却是场外开放式基金。

        519xxx 是中国结算上海分公司分配的场外开放式基金段，不能场内撮合。此前
        `is_etf_code` 把所有「5」开头（除 LOF 段）判成 ETF，且分支排在 Funds 表之前，
        导致 AI 识别导入把 519732 误判成 `etf` + `EXCHANGE` + `SH519732`。

        变异探针：把 `is_etf_code` 里 `not c.startswith('519')` 去掉，本用例转红。
        """
        from app.domains.funds.models import Fund

        db.add(Fund(fund_code='519732', name='交银定期支付双息平衡混合'))
        db.commit()
        items = _enrich_items([{'code': '519732', 'name': '交银双息平衡'}])
        assert items[0]['type'] == 'fund'
        assert items[0]['venue'] == 'OTC'
        assert items[0]['symbol'] == '519732'
        assert items[0]['market'] == 'CN_A'
