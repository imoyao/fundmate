# -*- coding: utf-8 -*-
"""名称猜测（`guess_funds_by_names`）与候选端点。

## 本文件钉住什么

1. **猜测绝不写回 symbol**：所有候选都要用户确认（owner 2026-12-18 裁定）。
2. **三道闸门缺一不可**（错配是账本污染，不是体验问题）：
   - 份额类别：`华夏成长混合A` 不许被 `华夏成长混合C` 吃掉；
   - 结构名前缀：`华夏债券A` 不许被 `华夏混合A` 吃掉（剥类型词后两者同键）；
   - 分差：并列时不标 confident（实测唯一错配「南方中证500信息ETF联接A」gap=0.039）。
3. **固定 1 条 SQL**：猜测走全表一次取回 + 内存索引，不随名称数增长（N+1 红线）。
4. **索引缓存**：TTL 内复用，`reset_fund_index_cache()` 可清（测试隔离）。
"""

from typing import List, Tuple

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.services.importer.fund_name_match import (
    MIN_COMMON_PREFIX,
    MIN_GAP,
    _guess_key,
    _split_class,
    _structural,
    guess_funds_by_names,
    match_funds_by_names,
    reset_fund_index_cache,
)


def _guess(db, names, **kw):
    """本地索引一路的猜测（关掉东财兜底）——闸门用例只测本地判据，不联网。"""
    return guess_funds_by_names(db, names, allow_remote=kw.get('allow_remote', False))


@pytest.fixture(autouse=True)
def _clear_index():
    """每个用例都从空缓存开始——索引是进程级全局，不隔离会串味。"""
    reset_fund_index_cache()
    yield
    reset_fund_index_cache()


def _build(session: Session, funds: List[Tuple[str, str]], positions=(), watchlist=()) -> None:
    from app.domains.funds.models import Fund
    from app.domains.positions.models import Position
    from app.domains.watchlist.models import WatchlistItem

    session.add_all([Fund(fund_code=c, name=n) for c, n in funds])
    session.add_all([Position(symbol=s) for s in positions])
    session.add_all([WatchlistItem(symbol=s) for s in watchlist])
    session.commit()


def _count_sql(session: Session, fn) -> Tuple[object, List[str]]:
    statements: List[str] = []

    def _on_execute(_conn, _cursor, statement, _params, _ctx, _many):
        statements.append(statement)

    engine = session.get_bind()
    event.listen(engine, 'before_cursor_execute', _on_execute)
    try:
        result = fn()
    finally:
        event.remove(engine, 'before_cursor_execute', _on_execute)
    return result, statements


# ─────────────────────── 归一化口径 ───────────────────────


def test_structural_keeps_type_words_for_prefix_gate():
    """结构名**保留类型词**——这是「华夏债券A vs 华夏混合A」能被拦下的唯一原因。"""
    assert _structural('华夏债券A') == '华夏债券'
    assert _structural('华夏混合A') == '华夏混合'
    # 剥完类型词两者同键，若拿它当前缀闸门就会误判成同一只
    assert _guess_key('华夏债券A') == _guess_key('华夏混合A') == '华夏'


def test_split_class_handles_tail_and_lei_suffix():
    """`C类` 与 `C` 同义；无尾巴时类别为空串。"""
    assert _split_class('广发景明中短债C类') == ('广发景明中短债', 'C')
    assert _split_class('广发景明中短债C') == ('广发景明中短债', 'C')
    assert _split_class('兴银现金增利货币') == ('兴银现金增利货币', '')


def test_structural_strips_only_structural_noise():
    """LOF / QDII / 发起式 / 交易型 / 基金 剥掉；债券 / 混合 / 指数 保留。"""
    assert _structural('易方达科润混合(LOF)') == '易方达科润混合'
    assert _structural('浦银全球智能科技(QDII)') == '浦银全球智能科技'
    assert _structural('博时收益宝交易型货币B') == '博时收益宝货币'


# ─────────────────────── 猜测命中 ───────────────────────


def test_guess_matches_short_name_variant(db):
    """账单写全称、库内存简称——这是最常见的差异类型（实测 22/40 属此类）。"""
    _build(db, [('005756', '平安短债E'), ('005754', '平安短债A')])
    guesses = _guess(db, ['平安短债债券E'])
    assert guesses, '应给出候选'
    assert guesses['平安短债债券E'][0].code == '005756'
    assert guesses['平安短债债券E'][0].confident is True


def test_guess_matches_extra_type_words(db):
    """库内名多「灵活配置混合」等类型词，账单名没有。"""
    _build(db, [('519759', '交银周期回报灵活配置混合C'), ('519738', '交银周期回报灵活配置混合A')])
    guesses = _guess(db, ['交银周期回报C'])
    assert guesses['交银周期回报C'][0].code == '519759'
    assert guesses['交银周期回报C'][0].confident is True


def test_guess_rejects_share_class_mismatch(db):
    """闸门 a：账单名带 A，库内只有 C → 不得把 C 当成 A。"""
    _build(db, [('000002', '华夏成长混合C')])
    guesses = _guess(db, ['华夏成长混合A'])
    assert guesses.get('华夏成长混合A', []) == [], 'A/C 不同份额不得互猜'


def test_guess_rejects_cross_type_same_company(db):
    """闸门 b：`华夏债券A` 不得被 `华夏混合A` 吃掉（剥类型词后两者同键）。"""
    _build(db, [('000001', '华夏混合A')])
    guesses = _guess(db, ['华夏债券A'])
    assert guesses.get('华夏债券A', []) == [], f'前缀不足 {MIN_COMMON_PREFIX} 字必须拒绝'


def test_guess_tie_is_not_confident(db):
    """闸门 c：并列（gap < MIN_GAP）时置信为假——用户必须自己选。"""
    _build(db, [('160222', '国泰国证食品饮料行业(LOF)A'), ('015040', '国泰国证食品饮料行业(LOF)C')])
    guesses = _guess(db, ['国泰国证食品饮料行业指数基金'])
    top = guesses['国泰国证食品饮料行业指数基金'][0]
    assert top.gap < MIN_GAP
    assert top.confident is False, 'A/C 并列时必须交给用户确认'


def test_guess_returns_at_most_three_candidates(db):
    """候选上限 3 条（抽屉展示位就这么多）。

    名称刻意用真实长度：结构名短于 :data:`MIN_COMMON_PREFIX` 的产品过不了前缀闸门
    （这是有意的保守，见 `test_guess_rejects_short_structural_name`）。
    """
    _build(
        db,
        [
            ('000001', '测试稳健增利债券A'),
            ('000002', '测试稳健增利债券C'),
            ('000003', '测试稳健增利债券E'),
            ('000004', '测试稳健增利债券I'),
        ],
    )
    guesses = _guess(db, ['测试稳健增利债券A'])
    assert len(guesses['测试稳健增利债券A']) <= 3


def test_guess_rejects_short_structural_name(db):
    """结构名短于前缀闸门的产品一律不猜——宁可让用户手填，也不冒错配风险。"""
    _build(db, [('000001', '测试甲A')])
    assert _guess(db, ['测试甲A']) == {}


def test_guess_no_candidate_returns_empty(db):
    """完全猜不出 → 名称不出现在返回值里（调用方按「无建议」处理）。"""
    _build(db, [('000001', '华夏成长混合A')])
    assert _guess(db, ['完全不相干的某某产品']) == {}


def test_guess_never_touches_symbol(db):
    """本函数只产出候选，绝不写回 symbol——写码仍归前端 setRowsCode。"""
    _build(db, [('005756', '平安短债E')])
    from app.domains.funds.models import Fund

    guesses = _guess(db, ['平安短债债券E'])
    assert guesses['平安短债债券E'][0].code == '005756'
    row = db.query(Fund).filter_by(fund_code='005756').one()
    assert row.name == '平安短债E', '猜测不得改写库内基金数据'


# ─────────────────────── 成本：SQL 次数 ───────────────────────


def test_guess_sql_count_is_constant(db):
    """1 个名称与 30 个名称都只发 1 条 SQL（全表一次取回，不随名称数增长）。"""
    _build(db, [(f'{i:06d}', f'测试产品{i}号A') for i in range(1, 31)])
    names = [f'测试产品{i}号A' for i in range(1, 31)]

    reset_fund_index_cache()
    _, one_sql = _count_sql(db, lambda: _guess(db, names[:1]))
    # 第二次命中索引缓存，只应有 0 条 SQL
    _, many_sql = _count_sql(db, lambda: _guess(db, names))

    assert len(one_sql) == 1, f'冷启应为 1 条 SQL（全表取回），实际 {len(one_sql)}：{one_sql}'
    assert len(many_sql) == 0, f'索引命中后应为 0 条 SQL，实际 {len(many_sql)}：{many_sql}'


def test_exact_match_sql_count_unchanged(db):
    """精确级（解析期链路）仍是固定 3 条 SQL——本次改动不得把它加厚。"""
    _build(db, [(f'{i:06d}', f'测试基金产品{i}号') for i in range(1, 31)])
    names = [f'测试基金产品{i}号' for i in range(1, 31)]

    _, one_sql = _count_sql(db, lambda: match_funds_by_names(db, names[:1]))
    _, many_sql = _count_sql(db, lambda: match_funds_by_names(db, names))

    assert len(one_sql) == 3, f'单名称应为 3 条 SQL，实际 {len(one_sql)}：{one_sql}'
    assert len(many_sql) == 3, f'30 个名称仍应 3 条 SQL，实际 {len(many_sql)}：{many_sql}'


# ─────────────────────── 端点 ───────────────────────


def test_guess_endpoint_returns_candidates(client, db):
    _build(db, [('005756', '平安短债E')])
    res = client.post('/api/importers/guess-codes/', json={'names': ['平安短债债券E']})
    assert res.status_code == 200
    guesses = res.get_json()['data']['guesses']
    assert guesses['平安短债债券E'][0]['code'] == '005756'
    assert guesses['平安短债债券E'][0]['confident'] is True


def test_guess_endpoint_rejects_empty_payload(client):
    assert client.post('/api/importers/guess-codes/', json={'names': []}).status_code == 400
    assert client.post('/api/importers/guess-codes/', json={}).status_code == 400


# ─────────────────────── 东财兜底 ───────────────────────


def _fake_suggest(monkeypatch, rows, calls=None):
    """把东财联想替换成假实现（**不联网**），返回被查询的关键字列表。"""
    from app.services.adapters import eastmoney_fund_suggest

    seen: List[str] = calls if calls is not None else []

    def _fake(keyword, timeout=6.0):
        seen.append(keyword)
        return rows(keyword) if callable(rows) else rows

    monkeypatch.setattr(eastmoney_fund_suggest, 'search_funds_by_name', _fake)
    return seen


def test_remote_guess_fills_gap_when_local_has_nothing(db, monkeypatch):
    """本地库没有这只基金时，由东财候选补上——这是兜底存在的理由。"""
    _build(db, [('000001', '华夏成长混合A')])
    _fake_suggest(monkeypatch, [{'code': '024808', 'name': '测试稳健增利债券A'}])

    guesses = _guess(db, ['测试稳健增利债券A'], allow_remote=True)
    assert guesses['测试稳健增利债券A'][0].code == '024808'
    assert guesses['测试稳健增利债券A'][0].source == 'eastmoney'


def test_remote_not_called_when_local_has_candidates(db, monkeypatch):
    """本地已猜出来就不打外部接口——省一次往返，也不让低权威结果混进本地结论。"""
    _build(db, [('005756', '平安短债E')])
    seen = _fake_suggest(monkeypatch, [{'code': '999999', 'name': '不该被使用A'}])

    guesses = _guess(db, ['平安短债债券E'], allow_remote=True)
    assert guesses['平安短债债券E'][0].code == '005756'
    assert guesses['平安短债债券E'][0].source == 'local'
    assert seen == [], '本地有候选时不得发起东财查询'


def test_remote_failure_degrades_to_no_candidate(db, monkeypatch):
    """上游异常（适配器内部已吞）时整体退化为「无候选」，绝不抛出。"""
    from app.services.adapters import eastmoney_fund_suggest

    _build(db, [('000001', '华夏成长混合A')])

    def _boom(keyword, timeout=6.0):
        raise RuntimeError('上游炸了')

    monkeypatch.setattr(eastmoney_fund_suggest, 'search_funds_by_name', _boom)
    assert _guess(db, ['测试稳健增利债券A'], allow_remote=True) == {}


def test_remote_guesses_pass_same_gates(db, monkeypatch):
    """东财候选同样过三道闸门：A/C 不同份额不得互猜（口径不得分裂）。"""
    _build(db, [('000001', '华夏成长混合A')])
    _fake_suggest(monkeypatch, [{'code': '000002', 'name': '测试稳健增利债券C'}])

    assert _guess(db, ['测试稳健增利债券A'], allow_remote=True) == {}


def test_remote_lookup_count_is_capped(db, monkeypatch):
    """补查条数有上限：不能因为一批缺码有 200 个名称就发 200 次 HTTP。"""
    from app.services.importer.fund_name_match import MAX_REMOTE_LOOKUPS

    _build(db, [('000001', '华夏成长混合A')])
    seen = _fake_suggest(monkeypatch, [])

    names = [f'不存在的产品{i}号债券A' for i in range(MAX_REMOTE_LOOKUPS + 15)]
    _guess(db, names, allow_remote=True)
    assert len(seen) == MAX_REMOTE_LOOKUPS
