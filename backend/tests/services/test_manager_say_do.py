# -*- coding: utf-8 -*-
"""经理「说与做一致性」（P2，#4037）判据。

钉住四件事，每件都对应一次真机踩过的坑：

1. **代码后缀**：上游必须带 `.OF`，裸码返回空列表——2026-12-24 的误判就出在这里，
   一度把「查询键写错」当成「上游没有原文」。
2. **引句可定位**：`quote` 必须是 `content` 里的一句原话（`content.find(quote) >= 0`）；
   上游 `manager_view` 是**改写摘要**（实测不是原文子串），必须与引句分开命名。
3. **标签来源**：三档枚举全部由上游结构化字段映射，`不一致` / `隐形看好` / `隐形看空`
   都归「有温差」，缺字段归「信息不足」；**同一份输入两次调用必须同结果**（无模型）。
4. **成本护栏**：快照命中不重拉；TTL 过期先刷新、失败回退旧快照并标 `stale`；
   拉取失败进负缓存，30 分钟内不再打上游；关停开关生效后一次请求都不发。
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.core.time_utils import now_shanghai
from app.domains.funds.models import Fund, FundManager, Manager, ManagerSayDoCache
from app.services.manager import manager_say_do as svc

MGR = 'a1b2c3d4e5f6'
FUND = '002863'

#: 与真机一致的关键特征：`manager_view` 是**改写摘要**（「看好医药生物产业BD授权与创新
#: 带来的结构性机会。」），原文说的是「医药生物产业BD授权保持双位数甚至三位数增长」。
#: 若哪天有人把 `manager_view` 当引句直接透传，下面的定位断言会立刻转红。
_CONTENT = (
    '报告期内基金投资策略和运作分析\n'
    '2026年三季度，国内经济运行总体继续保持平稳，其中TMT、高端制造行业出口、'
    '医药生物产业BD授权保持双位数甚至三位数增长，充分体现了我国的产业优势。\n'
    '在产业层面，市场回调并未改变产业趋势的发展方向，TMT、高端制造、医药生物等领域的'
    '科技、产品和商业模式创新依然层出不穷，AI技术渗透到各行各业及各个技术领域。\n'
    '本基金重点配置于泛科技领域。\n'
    '报告期内基金的业绩表现\n'
    '截至报告期末本基金份额净值为3.7043元，本报告期内净值增长率为-3.54%。'
)


def _node(industry, status, tag, view, **extra):
    return {
        'node_type': extra.pop('node_type', '经理提及行业'),
        'action_tag': tag,
        'consistency_status': status,
        'manager_view': view,
        'industry_name': industry,
        'industry_data': extra.pop(
            'industry_data',
            [
                {
                    'name': industry.split('（')[0],
                    'tier': '一级行业',
                    'ratio_in_nv': 0.1,
                    'change_label': '增持',
                    'ratio_change': 0.01,
                }
            ],
        ),
        **extra,
    }


def _record(report_date='2026-09-30', report_type='季报', nodes=None, content=_CONTENT):
    return {
        'report_date': report_date,
        'report_type_des': report_type,
        'fund_symbol': FUND + '.OF',
        'fund_name': '金信深圳成长混合A',
        'content': content,
        'manager_brief': '三季度经济平稳，重点配置泛科技。',
        'mentioned_industry_count': 5,
        'consistent_count': 2,
        'inconsistent_count': 2,
        'implicitly_up': 1,
        'implicitly_down': 0,
        'analysis_detail': (
            [
                _node('医药生物', '一致', '知行合一增持', '看好医药生物产业BD授权与创新带来的结构性机会。'),
                _node('机械设备', '不一致', '反向减持', '看好高端制造领域产业创新与出口优势带来的结构性机会。'),
                _node(
                    '汽车',
                    '隐形看好',
                    '悄悄建仓',
                    '小作文总体观点中未明确提及',
                    node_type='未言而行行业(隐形持仓)',
                ),
                _node(
                    '电力设备',
                    '一致',
                    '整体增持',
                    '看好高端制造领域产业创新带来的结构性机会。',
                ),
                _node('电子（半导体/AI）', '不一致', '反向清仓', '看好TMT及AI技术渗透带来的科技产业创新与结构性机会。'),
            ]
            if nodes is None
            else nodes
        ),
    }


# ── 1. 代码后缀 ──


def test_bare_code_gets_of_suffix():
    """裸码必须补 `.OF`：上游把「裸码」与「带后缀码」当完全不同的查询键。"""
    assert svc.normalize_fund_code('002863') == '002863.OF'
    assert svc.normalize_fund_code(' 002863 ') == '002863.OF'


def test_suffixed_code_is_upper_cased_not_double_suffixed():
    assert svc.normalize_fund_code('002863.of') == '002863.OF'
    assert svc.normalize_fund_code('510300.SH') == '510300.SH'


def test_empty_code_stays_empty():
    """空码不能被补成 `.OF`——那会变成一次无意义的请求。"""
    assert svc.normalize_fund_code('') == ''
    assert svc.normalize_fund_code('   ') == ''


# ── 2. 摘句与定位 ──


def test_split_sentences_keeps_punctuation_and_drops_blank():
    parts = svc.split_sentences('第一句。第二句！\n\n第三句；尾巴')
    assert parts == ['第一句。', '第二句！', '第三句；', '尾巴']


def test_quote_is_verbatim_in_content():
    """引句必须是原文原句：这层的唯一价值就是「可复核」，凑一句等于没有。"""
    record = _record()
    block = svc.build_say_do_block(record, FUND + '.OF')
    quoted = [n for n in block['nodes'] if n['quote']]
    assert quoted, '至少应有一条节点能定位到原文'
    for node in quoted:
        assert node['quote'] in _CONTENT
        assert node['quote_offset'] == _CONTENT.find(node['quote'])
        assert node['quote_offset'] is not None


def test_paraphrased_manager_view_is_not_treated_as_quote():
    """上游摘要是改写：`statement_verbatim=False`，且不得被当作 `quote` 直接引用。"""
    block = svc.build_say_do_block(_record(), FUND + '.OF')
    node = block['nodes'][0]
    assert node['statement'] == '看好医药生物产业BD授权与创新带来的结构性机会。'
    assert node['statement_verbatim'] is False
    assert node['quote'] != node['statement']


def test_parenthesised_industry_splits_into_searchable_names():
    """`电子（半导体/AI）` 要能拆出可检索的名字，否则带括号的行业永远定位不到。"""
    node = _node('电子（半导体/AI）', '不一致', '反向清仓', '看好AI技术渗透带来的机会。')
    names = svc._industry_names(node)
    assert '电子（半导体/AI）' in names
    assert '电子' in names
    assert '半导体' in names
    assert 'AI' in names


def test_unmentioned_industry_has_no_quote_but_keeps_reason():
    """隐形持仓（原文未提及）不编引句，但要给出原因，让用户知道为什么这一条没有原文。"""
    block = svc.build_say_do_block(_record(), FUND + '.OF')
    implicit = [n for n in block['nodes'] if n['industry'] == '汽车'][0]
    assert implicit['quote'] is None
    assert implicit['quote_reason']
    assert implicit['label'] == svc.LABEL_DRIFT


def test_generic_phrase_alone_does_not_count_as_quote():
    """公共子串只命中「结构性机会」这类空话时，不算定位成功（句式相同 ≠ 讲同一件事）。"""
    node = _node('银行', '一致', '整体增持', '结构性机会')
    quote, matched, _ = svc.locate_quote(node, svc.split_sentences('这里的结构性机会并不指向同业。'))
    assert quote is None and matched is None


# ── 3. 标签映射 ──


@pytest.mark.parametrize(
    ('status', 'expected'),
    [
        ('一致', svc.LABEL_CONSISTENT),
        ('不一致', svc.LABEL_DRIFT),
        ('隐形看好', svc.LABEL_DRIFT),
        ('隐形看空', svc.LABEL_DRIFT),
        (None, svc.LABEL_UNKNOWN),
        ('', svc.LABEL_UNKNOWN),
        ('未知标签', svc.LABEL_UNKNOWN),
    ],
)
def test_status_mapping(status, expected):
    assert svc.map_label(status) == expected


def test_block_label_prefers_drift_and_counts_are_derived_from_nodes():
    """块级标签取「最差一档」：只要有一个温差，整块就是有温差；计数从节点重算。"""
    block = svc.build_say_do_block(_record(), FUND + '.OF')
    assert block['label'] == svc.LABEL_DRIFT
    assert block['counts'] == {'total': 5, 'consistent': 2, 'drift': 3, 'unknown': 0, 'quote_verbatim': 4}
    # 上游原值只作对账保留，不参与展示口径
    assert block['upstream_counts']['mentioned_industry'] == 5


def test_all_consistent_block_reads_consistent():
    nodes = [
        _node('医药生物', '一致', '知行合一增持', '看好医药生物产业BD授权。'),
        _node('电力设备', '一致', '整体增持', '看好高端制造领域产业创新。'),
    ]
    block = svc.build_say_do_block(_record(nodes=nodes), FUND + '.OF')
    assert block['label'] == svc.LABEL_CONSISTENT


def test_record_without_detail_is_unknown_not_consistent():
    """没有明细只能是「信息不足」——把「没数据」当成「一致」是这层最危险的错误。"""
    block = svc.build_say_do_block(_record(nodes=[]), FUND + '.OF')
    assert block['label'] == svc.LABEL_UNKNOWN
    assert block['nodes'] == []


def test_same_input_twice_gives_identical_block():
    """无模型 ⇒ 同输入必然同输出（有模型就做不到这条，也就无法回归）。"""
    first = svc.build_say_do_block(_record(), FUND + '.OF')
    second = svc.build_say_do_block(_record(), FUND + '.OF')
    assert first == second


# ── 4. 选期 ──


def test_pick_record_takes_latest_with_detail():
    records = [
        _record('2026-06-30', '季报'),
        _record('2026-06-30', '半年报', nodes=[], content=''),
        _record('2026-09-30', '季报'),
    ]
    picked = svc.pick_record(records)
    assert picked['report_date'] == '2026-09-30'


def test_pick_record_skips_periods_without_detail():
    records = [_record('2026-09-30', '季报', nodes=[]), _record('2026-06-30', '季报')]
    assert svc.pick_record(records)['report_date'] == '2026-06-30'


def test_pick_record_none_when_nothing_usable():
    assert svc.pick_record([]) is None
    assert svc.pick_record([_record(nodes=[], content='')]) is None


# ── 5. 编排与成本护栏 ──


def _seed_manager(db):
    mgr = Manager(mgr_code=MGR, name='测试经理')
    db.add(mgr)
    db.flush()
    fund = Fund(fund_code=FUND, name='测试基金')
    db.add(fund)
    db.flush()
    db.add(FundManager(fund_id=fund.id, mgr_id=mgr.id))
    db.commit()
    return mgr


class _Counter:
    """记录上游调用次数——成本护栏的断言都靠它。"""

    def __init__(self, records=None, error=None):
        self.calls = []
        self.records = records
        self.error = error

    def __call__(self, fund_code):
        self.calls.append(fund_code)
        if self.error:
            return None, self.error
        return self.records if self.records is not None else [_record()], None


def test_fresh_snapshot_skips_upstream(db, monkeypatch):
    """新鲜快照命中时一次请求都不发——这是「季报频数据」的核心收益。"""
    _seed_manager(db)
    counter = _Counter()
    monkeypatch.setattr(svc, 'fetch_consistency', counter)

    first = svc.build_manager_say_do(db, MGR)
    assert first['available'] is True and first['cached'] is False
    assert len(counter.calls) == 1

    second = svc.build_manager_say_do(db, MGR)
    assert second['cached'] is True
    assert len(counter.calls) == 1, '快照未过期不得重复打上游'


def test_refresh_bypasses_snapshot(db, monkeypatch):
    _seed_manager(db)
    counter = _Counter()
    monkeypatch.setattr(svc, 'fetch_consistency', counter)

    svc.build_manager_say_do(db, MGR)
    svc.build_manager_say_do(db, MGR, refresh=True)
    assert len(counter.calls) == 2


def test_stale_snapshot_refreshes_in_place(db, monkeypatch):
    """过期快照：重拉成功则**更新同一行**，不新增行（同一经理只留最新一期）。"""
    _seed_manager(db)
    monkeypatch.setattr(svc, 'fetch_consistency', _Counter())
    svc.build_manager_say_do(db, MGR)

    row = db.query(ManagerSayDoCache).filter(ManagerSayDoCache.mgr_code == MGR).one()
    row.fetched_at = now_shanghai() - timedelta(days=svc.CACHE_TTL_DAYS + 1)
    db.commit()

    svc.build_manager_say_do(db, MGR)
    rows = db.query(ManagerSayDoCache).filter(ManagerSayDoCache.mgr_code == MGR).all()
    assert len(rows) == 1


def test_refresh_failure_keeps_old_snapshot_marked_stale(db, monkeypatch):
    """刷新失败回退旧快照并标 stale：十天前的对账比一句「取不到」有用。"""
    _seed_manager(db)
    monkeypatch.setattr(svc, 'fetch_consistency', _Counter())
    svc.build_manager_say_do(db, MGR)

    row = db.query(ManagerSayDoCache).filter(ManagerSayDoCache.mgr_code == MGR).one()
    row.fetched_at = now_shanghai() - timedelta(days=svc.CACHE_TTL_DAYS + 1)
    db.commit()

    monkeypatch.setattr(svc, 'fetch_consistency', _Counter(error='上游 HTTP 503'))
    payload = svc.build_manager_say_do(db, MGR)
    assert payload['available'] is True
    assert payload['stale'] is True
    assert '503' in payload['reason']


def test_failure_without_snapshot_degrades_honestly(db, monkeypatch):
    _seed_manager(db)
    monkeypatch.setattr(svc, 'fetch_consistency', _Counter(error='上游 HTTP 503'))
    payload = svc.build_manager_say_do(db, MGR)
    assert payload['available'] is False
    assert payload['label'] == svc.LABEL_UNKNOWN
    assert '503' in payload['reason']


def test_negative_cache_blocks_retry(db, monkeypatch):
    """失败后 30 分钟内不再重试：避免「每次冷开都白等一次超时」。"""
    _seed_manager(db)
    counter = _Counter(error='上游超时')
    monkeypatch.setattr(svc, 'fetch_consistency', counter)

    svc.build_manager_say_do(db, MGR)
    assert len(counter.calls) == 1
    svc.build_manager_say_do(db, MGR)
    assert len(counter.calls) == 1, '负缓存期内不得再次打上游'


def test_disabled_switch_sends_no_request(db, monkeypatch):
    """一键关停：一次外部请求都不发，且给出可读原因。"""
    _seed_manager(db)
    counter = _Counter()
    monkeypatch.setattr(svc, 'fetch_consistency', counter)
    monkeypatch.setenv('MANAGER_SAY_DO_ENABLED', '0')

    payload = svc.build_manager_say_do(db, MGR)
    assert payload['available'] is False
    assert '关停' in payload['reason']
    assert counter.calls == []


def test_unknown_manager_returns_none(db):
    assert svc.build_manager_say_do(db, 'MGR_NO_SUCH') is None


def test_prefixed_symbol_resolves_to_same_manager(db, monkeypatch):
    """前端传 `MGR_<大写码>`，库里存裸小写码——漏剥前缀会让整块恒不可用。"""
    _seed_manager(db)
    monkeypatch.setattr(svc, 'fetch_consistency', _Counter())
    payload = svc.build_manager_say_do(db, 'MGR_' + MGR.upper())
    assert payload is not None and payload['available'] is True


def test_probe_order_tries_other_funds_when_representative_has_no_data(db, monkeypatch):
    """代表作没有明细时要继续探在管基金，而不是直接报「无数据」。"""
    mgr = _seed_manager(db)
    extra = Fund(fund_code='100002', name='另一只基金')
    db.add(extra)
    db.flush()
    db.add(FundManager(fund_id=extra.id, mgr_id=mgr.id))
    db.commit()

    calls = {'n': 0}

    def _fetch(fund_code):
        calls['n'] += 1
        if calls['n'] == 1:
            return [], None  # 第一只没有明细
        return [_record()], None

    monkeypatch.setattr(svc, 'fetch_consistency', _fetch)
    payload = svc.build_manager_say_do(db, MGR)
    assert payload['available'] is True
    assert payload['fund_code'] != FUND
    assert payload['probed_funds'][0]['status'] == 'empty'


def test_fetch_consistency_uses_mcp_not_direct_rest(monkeypatch):
    """取数只走见基行事 MCP ``sfg_call_api``，不另起直连 REST 链路。"""
    import json

    seen = {}

    def _do_call(fund_code):
        seen['fund_code'] = fund_code
        return json.dumps({'items': [_record()], '_source': 'seefundgo'})

    def _forbid_direct_rest(*_args, **_kwargs):
        raise AssertionError('不得直连 REST，应走 MCP')

    monkeypatch.setattr(svc, '_do_call', _do_call)
    monkeypatch.setattr(svc.requests, 'get', _forbid_direct_rest)
    svc.reset_state()
    records, error = svc.fetch_consistency(FUND)
    assert error is None
    assert len(records) == 1
    assert seen['fund_code'] == FUND + '.OF'


def test_block_keeps_report_content_and_monthly_cache_ttl():
    """页面可阅读季报原文；30 天 TTL 压低季报频数据的重复 MCP 调用成本。"""
    payload = svc.build_say_do_block(_record(), FUND)
    assert payload['report_content'] == _CONTENT
    assert svc.CACHE_TTL_DAYS == 30
