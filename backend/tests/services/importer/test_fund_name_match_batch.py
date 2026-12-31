# -*- coding: utf-8 -*-
"""#3611：按名称反查基金代码从 N+1 改为批量（固定 3 条 SQL）。

## 为什么必须钉「SQL 次数」而不是「耗时」

耗时在本机 SQLite 上是毫秒级，跑一遍很快**证明不了**线上不超时——线上跑在 Turso /
Supabase 上，逐条查询是逐行 HTTP 往返。能本地钉住的只有**语句数量**：
1. 批量版：无论 N 个名称，恒 3 条（持仓 symbol / 自选 symbol / 候选基金 or_ 查询）；
2. 逐条版（旧实现）：每条名称 3+ 条，随 N 线性增长。

## 反向验证就在文件内

`_legacy_match_one` 是旧实现的等价搬运。测试先断言「逐条版查询数随 N 增长」成立，
再断言「批量版恒定」——若有人把被测函数悄悄换回逐条循环，第二条断言立刻转红。
"""

from typing import List, Tuple

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.services.importer.fund_name_match import clean_fund_name, match_funds_by_names


def _build(session: Session, funds: List[Tuple[str, str]], positions=(), watchlist=()) -> None:
    from app.domains.funds.models import Fund
    from app.domains.positions.models import Position
    from app.domains.watchlist.models import WatchlistItem

    session.add_all([Fund(fund_code=c, name=n) for c, n in funds])
    session.add_all([Position(symbol=s) for s in positions])
    session.add_all([WatchlistItem(symbol=s) for s in watchlist])
    session.commit()


def _count_sql(session: Session, fn) -> Tuple[object, List[str]]:
    """统计一次调用在 session 引擎上发出的 SQL 语句。"""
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


def _legacy_match_one(db, fund_name: str):
    """旧逐条实现的等价搬运：3 条 SQL / 名称。仅用于反向验证的前提断言。"""
    from app.domains.funds.models import Fund
    from app.domains.positions.models import Position
    from app.domains.watchlist.models import WatchlistItem

    clean = clean_fund_name(fund_name)
    pattern = f'%{clean}%'
    holding = [s for (s,) in db.query(Position.symbol).filter(Position.symbol.isnot(None)).all()]
    if holding:
        row = db.query(Fund.fund_code).filter(Fund.fund_code.in_(holding), Fund.name.ilike(pattern)).first()
        if row:
            return row[0]
    watch = [s for (s,) in db.query(WatchlistItem.symbol).filter(WatchlistItem.symbol.isnot(None)).all()]
    if watch:
        row = db.query(Fund.fund_code).filter(Fund.fund_code.in_(watch), Fund.name.ilike(pattern)).first()
        if row:
            return row[0]
    candidates = db.query(Fund.fund_code, Fund.name).filter(Fund.name.ilike(pattern)).limit(10).all()
    if not candidates:
        return None
    scored = [(abs(len(clean) - len(clean_fund_name(name))), code) for code, name in candidates]
    scored.sort(key=lambda x: x[0])
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        return None
    return scored[0][1]


@pytest.fixture
def db():
    """单库内存会话；三个 fixtures 自建按域表，避免 conftest 双引擎干扰计数。"""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine('sqlite:///:memory:', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    from app.core.database import Base

    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()
    engine.dispose()


def _funds(n: int) -> List[Tuple[str, str]]:
    return [(f'{i:06d}', f'测试基金产品{i}号') for i in range(1, n + 1)]


def test_batch_sql_count_is_constant(db):
    """1 个名称与 30 个名称的 SQL 次数相同（固定 3 条）——N+1 已消除。"""
    _build(db, _funds(30))
    names = [f'测试基金产品{i}号' for i in range(1, 31)]

    _, one_sql = _count_sql(db, lambda: match_funds_by_names(db, names[:1]))
    _, many_sql = _count_sql(db, lambda: match_funds_by_names(db, names))

    assert len(one_sql) == 3, f'单名称应为 3 条 SQL，实际 {len(one_sql)}：{one_sql}'
    assert len(many_sql) == 3, f'30 个名称仍应 3 条 SQL，实际 {len(many_sql)}：{many_sql}'


def test_legacy_sql_count_grows_with_names(db):
    """反向验证前提：逐条版查询数随名称数增长——证明上面的计数观测点真的能区分两种实现。"""
    _build(db, _funds(30))
    names = [f'测试基金产品{i}号' for i in range(1, 31)]

    _, one_sql = _count_sql(db, lambda: _legacy_match_one(db, names[0]))
    _, many_sql = _count_sql(db, lambda: [_legacy_match_one(db, n) for n in names])

    assert len(many_sql) >= len(one_sql) * 20, (
        f'逐条版 SQL 应随名称数线性增长（1 条 {len(one_sql)} / 30 条 {len(many_sql)}）'
    )


def test_batch_result_equals_legacy(db):
    """批量结果与逐条实现逐项相等（含三级优先与并列放弃）。"""
    _build(
        db,
        funds=[
            ('000001', '华夏成长混合A'),
            ('000002', '华夏成长混合C'),
            ('000003', '易方达蓝筹精选'),
            ('000004', '招商中证白酒指数'),
        ],
        positions=['000001'],
        watchlist=['000003'],
    )
    names = [
        '华夏成长混合A',  # 持仓命中 → 000001
        '易方达蓝筹',  # 自选命中 → 000003
        '招商中证白酒',  # 全库兜底 → 000004
        '完全不存在的基金',  # 无命中 → None
    ]

    batch = match_funds_by_names(db, names)
    legacy = {n: _legacy_match_one(db, n) for n in names}

    assert batch == legacy
    assert batch['华夏成长混合A'] == '000001'
    assert batch['易方达蓝筹'] == '000003'
    assert batch['招商中证白酒'] == '000004'
    assert batch['完全不存在的基金'] is None


def test_batch_tie_break_unchanged(db):
    """全库两个候选长度差并列 → 放弃自动匹配（口径与逐条版一致）。"""
    _build(db, funds=[('000001', '华夏成长混合A'), ('000002', '华夏成长混合C')])
    name = '华夏成长混合'  # 清洗长度 6，两个候选长度 7，差均为 1 → 并列
    assert match_funds_by_names(db, [name])[name] is None
    assert _legacy_match_one(db, name) is None


def test_empty_names_no_query(db):
    """空名称列表不应发出任何 SQL（早退）。"""
    _, statements = _count_sql(db, lambda: match_funds_by_names(db, []))
    assert statements == []


def test_noise_word_names_match_after_cleanup(db):
    """含噪词名称（ETF联接/LOF/指数）清洗后可比中；A/C 不混同、同公司他基金不误中。

    回归 2026-12-14 真库 000950/110020 错配：账单名「易方达沪深300ETF联接A」
    清洗后是「易方达沪深300A」，不是库内原名子串，旧实现精确匹配返回 None。
    """
    _build(
        db,
        funds=[
            ('110020', '易方达沪深300ETF联接A'),
            ('007339', '易方达沪深300ETF联接C'),
            ('000950', '易方达证券保险ETF联接A'),
            ('010736', '易方达沪深300指数增强A'),
            ('161005', '富国天惠成长混合(LOF)A'),
        ],
    )
    result = match_funds_by_names(
        db,
        ['易方达沪深300ETF联接A', '易方达沪深300ETF联接C', '易方达证券保险ETF联接A', '富国天惠成长混合(LOF)A'],
    )
    assert result['易方达沪深300ETF联接A'] == '110020'
    assert result['易方达沪深300ETF联接C'] == '007339'
    assert result['易方达证券保险ETF联接A'] == '000950'
    assert result['富国天惠成长混合(LOF)A'] == '161005'


def test_noise_word_name_still_respects_sql_count(db):
    """放宽 pattern 后仍固定 3 条 SQL（不加 LIKE 变体，见模块 docstring 成本约束）。"""
    _build(db, [('110020', '易方达沪深300ETF联接A'), ('007339', '易方达沪深300ETF联接C')])
    _, statements = _count_sql(db, lambda: match_funds_by_names(db, ['易方达沪深300ETF联接A']))
    assert len(statements) == 3


def test_noise_word_name_ambiguous_still_rejected(db):
    """清洗后两条候选等长并列 → 仍放弃自动匹配（不把歧义当确定）。"""
    _build(db, [('000001', '华夏沪深300ETF联接A'), ('000002', '华夏沪深300指数A')])
    assert match_funds_by_names(db, ['华夏沪深300ETF联接A'])['华夏沪深300ETF联接A'] is None


def test_noise_word_name_does_not_cross_share_class(db):
    """持有 C 类时，账单写 A 类不得被 C 类吃掉（A/C 份额类别不混同）。"""
    _build(
        db,
        funds=[('110020', '易方达沪深300ETF联接A'), ('007339', '易方达沪深300ETF联接C')],
        positions=['007339'],
    )
    assert match_funds_by_names(db, ['易方达沪深300ETF联接A'])['易方达沪深300ETF联接A'] == '110020'
