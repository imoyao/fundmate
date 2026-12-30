# -*- coding: utf-8 -*-
"""指数名称别名与消歧（#3802）。

覆盖卡面三条验收：
1. 「光伏产业」→ 931151 唯一解析（含派生后缀「光伏产业指数」）；
2. 同名歧义（电力设备 = 中证 / 国证）返回多候选并标记需追问；
3. 别名读取不把全表扫描带进请求热路径（短输入 / 精确命中都只走唯一索引）。
"""

import pytest

from app.core.db_factory import DATA_DOMAIN_REGISTRY
from app.domains.indices.models import IndexAlias, IndexCatalog
from app.services.index.index_alias import (
    STATUS_AMBIGUOUS,
    STATUS_NO_MATCH,
    STATUS_RESOLVED,
    alias_variants,
    normalize_alias,
    rebuild_aliases,
    resolve_index,
)


@pytest.fixture()
def seeded(db):
    """名录：光伏产业（CSI）/ 电力设备双码 / 创业板指；别名由 rebuild 生成。"""
    db.add_all(
        [
            IndexCatalog(index_code='931151', name='光伏产业', exchange='CSI', source='csindex'),
            IndexCatalog(index_code='931798', name='光伏龙头30', exchange='CSI', source='csindex'),
            IndexCatalog(index_code='931932', name='电力设备', exchange='CSI', source='csindex'),
            IndexCatalog(index_code='980148', name='电力设备', exchange='CNI', source='cni'),
            IndexCatalog(index_code='399006', name='创业板指', exchange='SZ', source='sina'),
            IndexCatalog(index_code='000510', name='中证A500', exchange='SH', source='sina'),
        ]
    )
    db.commit()
    rebuild_aliases(db)
    return db


# ── 归一化 / 派生 ────────────────────────────────────────────────────────────


def test_normalize_alias_folds_width_and_whitespace():
    assert normalize_alias(' 中证 Ａ５００ ') == '中证A500'
    assert normalize_alias('') == ''
    assert normalize_alias(None) == ''


def test_alias_variants_add_and_strip_suffix():
    assert alias_variants('光伏产业') == [('光伏产业', 'canonical'), ('光伏产业指数', 'derived')]
    assert alias_variants('中证白酒指数') == [('中证白酒指数', 'canonical'), ('中证白酒', 'derived')]
    assert alias_variants('') == []


def test_index_aliases_registered_as_market():
    assert DATA_DOMAIN_REGISTRY.get('index_aliases') == 'market'


# ── 重建：名录上游 + 人工叫法 ────────────────────────────────────────────────


def test_rebuild_creates_canonical_derived_and_curated(seeded):
    rows = seeded.query(IndexAlias).all()
    kinds = {(r.index_code, r.normalized_alias, r.alias_kind) for r in rows}
    assert ('931151', '光伏产业', 'canonical') in kinds
    assert ('931151', '光伏产业指数', 'derived') in kinds
    assert ('399006', '创业板', 'curated') in kinds
    assert all(r.normalized_alias == normalize_alias(r.alias) for r in rows)


def test_rebuild_is_idempotent_and_drops_stale_aliases(seeded):
    seeded.add(IndexAlias(index_code='999999', alias='旧指数', normalized_alias='旧指数', alias_kind='derived'))
    seeded.commit()
    written = rebuild_aliases(seeded)
    assert seeded.query(IndexAlias).count() == written
    assert seeded.query(IndexAlias).filter_by(index_code='999999').count() == 0
    # 同样的名录再跑一次，行数不增长（覆盖式重建）
    assert rebuild_aliases(seeded) == written
    assert seeded.query(IndexAlias).count() == written


# ── 解析：全名 > 别名 > 唯一候选 ─────────────────────────────────────────────


def test_resolve_canonical_name_unique(seeded):
    got = resolve_index(seeded, '光伏产业')
    assert got.status == STATUS_RESOLVED
    assert got.index_code == '931151'
    assert got.matched_by == 'canonical'
    assert got.resolved and not got.needs_followup


def test_resolve_derived_suffix_alias(seeded):
    """用户口中的「光伏产业指数」= 正式名 + 指数后缀。"""
    got = resolve_index(seeded, '光伏产业指数')
    assert got.status == STATUS_RESOLVED
    assert got.index_code == '931151'
    assert got.matched_by == 'derived'


def test_resolve_curated_alias(seeded):
    got = resolve_index(seeded, '创业板')
    assert got.status == STATUS_RESOLVED
    assert got.index_code == '399006'
    assert got.matched_by == 'curated'


def test_resolve_duplicate_name_is_ambiguous_and_needs_followup(seeded):
    for query in ('电力设备', '电力设备指数'):
        got = resolve_index(seeded, query)
        assert got.status == STATUS_AMBIGUOUS
        assert got.needs_followup and not got.resolved
        codes = {c['index_code'] for c in got.candidates}
        assert codes == {'931932', '980148'}


def test_resolve_prefix_only_when_unique(seeded):
    unique = resolve_index(seeded, '光伏龙')
    assert unique.status == STATUS_RESOLVED
    assert unique.index_code == '931798'

    ambiguous = resolve_index(seeded, '光伏')
    assert ambiguous.status == STATUS_AMBIGUOUS
    assert {c['index_code'] for c in ambiguous.candidates} == {'931151', '931798'}


def test_resolve_unknown_returns_no_match_without_guessing(seeded):
    got = resolve_index(seeded, '隆基绿能')
    assert got.status == STATUS_NO_MATCH
    assert got.index_code is None
    assert got.needs_followup


def test_like_wildcards_are_literal(seeded):
    """`%` / `_` 不能把前缀查询放大成全表匹配。"""
    assert resolve_index(seeded, '光伏%').status == STATUS_NO_MATCH
    assert resolve_index(seeded, '光伏_业').status == STATUS_NO_MATCH


def test_truncated_prefix_never_reported_as_unique(seeded, monkeypatch):
    """前缀命中上限是读取限制，不是「只剩一个」的事实（#171 同族：拿不到 ≠ 空）。"""
    from app.services.index import index_alias

    monkeypatch.setattr(index_alias, '_PREFIX_SCAN_LIMIT', 1)
    got = resolve_index(seeded, '光伏产')
    assert got.status == STATUS_AMBIGUOUS
    assert got.needs_followup


def test_short_or_empty_query_never_hits_database():
    """空 / 单字输入直接判无结果：即使传 None 会话也不能抛（证明未查库）。"""
    for text in ('', '   ', '光'):
        got = resolve_index(None, text)  # type: ignore[arg-type]
        assert got.status == STATUS_NO_MATCH
        assert got.candidates == ()
