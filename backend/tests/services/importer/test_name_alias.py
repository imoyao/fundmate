# -*- coding: utf-8 -*-
"""产品名称别名表（#3643 补码记忆层）单测。

三级记忆链：①持久别名表 → ②账本名称反查 → ③人工补码（commit 写回①）。
这里钉住三件事：
- 链序：①命中就**不问**②（monkeypatch ②为哨兵，命中路径被调用即炸）；
- 写回：commit 侧 upsert 幂等、同名改码留 prev_symbol、error/缺码/非基金行不写；
- best-effort：写回失败不影响导入主流程。
"""

from datetime import date
from decimal import Decimal

from app.domains.importers.models import ProductNameAlias
from app.services.common.import_records import StandardTransactionRecord
from app.services.importer.name_alias import (
    fill_symbols_from_memory,
    lookup_aliases,
    normalize_product_name,
    record_import_aliases,
    search_alias_provider,
)
from app.services.importer.orchestrator_parse import ParsingMixin


class _Probe(ParsingMixin):
    """只借 ParsingMixin 的 enrich 子步骤，不构造整个编排器（那要 parser registry）。"""

    def __init__(self, db):
        self.db = db


def _rec(name: str, symbol: str, asset_type: str = 'fund') -> StandardTransactionRecord:
    return StandardTransactionRecord(
        confirm_date=date(2026, 5, 11),
        asset_type=asset_type,
        symbol=symbol,
        name=name,
        business_type='buy',
        amount=Decimal('100'),
        account_name='',
    )


def _seed(db, name: str, symbol: str, **kw) -> ProductNameAlias:
    row = ProductNameAlias(
        normalized_name=normalize_product_name(name),
        name=name,
        symbol=symbol,
        **kw,
    )
    db.add(row)
    db.flush()
    return row


# ── 归一化 ────────────────────────────────────────────────────────────


def test_normalize_folds_width_space_case():
    assert normalize_product_name(' 华夏\u300090后浪养老 ') == '华夏90后浪养老'
    assert normalize_product_name('嘉实新兴市场ａ1（qdii）') == '嘉实新兴市场A1(QDII)'
    assert normalize_product_name(None) == ''
    # A/C 类尾巴不剥：不同份额是不同身份（#3625 教训）
    assert normalize_product_name('华夏鼎茂债券C') != normalize_product_name('华夏鼎茂债券A')


# ── 链序：①命中就不问② ───────────────────────────────────────────────


def test_alias_hit_short_circuits_ledger_match(db, monkeypatch):
    """别名表命中的行直接补码并置 alias_matched；②账本反查不许被调用。"""
    _seed(db, '汇添富全额宝', '000397')

    def _boom(db, names):
        raise AssertionError('别名表已命中，不应再走②账本名称反查')

    monkeypatch.setattr('app.services.importer.orchestrator_parse.match_funds_by_names', _boom)
    recs = [_rec('汇添富全额宝', 'UNKNOWN')]
    fill_symbols_from_memory(db, recs)
    assert recs[0].symbol == '000397'
    assert recs[0].alias_matched is True


def test_alias_miss_falls_through_to_ledger(db):
    """别名表未命中的行保持原占位，留给②账本反查处理（fill 不越权改写）。"""
    recs = [_rec('建信潜力新蓝筹股票C', 'UNKNOWN')]
    filled = fill_symbols_from_memory(db, recs)
    assert filled == 0
    assert recs[0].symbol == 'UNKNOWN'
    assert recs[0].alias_matched is False


def test_alias_never_overwrites_real_code(db):
    """已带真码的行不进 pending、也不被改写（①只服务缺码行）。"""
    _seed(db, '华夏鼎茂债券C', '004043')
    recs = [_rec('华夏鼎茂债券C', '001101')]
    filled = fill_symbols_from_memory(db, recs)
    assert filled == 0
    assert recs[0].symbol == '001101'
    assert recs[0].alias_matched is False


def test_probe_enrich_chain_end_to_end(db):
    """走真实的 enrich 子步骤：别名命中行补码 + 标记，非命中行原样。"""
    _seed(db, '汇添富全额宝', '000397')
    probe = _Probe(db)
    recs = [_rec('汇添富全额宝', 'UNKNOWN'), _rec('华夏财富宝', 'UNKNOWN')]
    fill_symbols_from_memory(probe.db, recs)
    assert recs[0].symbol == '000397' and recs[0].alias_matched
    assert recs[1].symbol == 'UNKNOWN' and not recs[1].alias_matched


# ── 写回（记忆链③） ──────────────────────────────────────────────────


def test_record_writes_new_mapping(db):
    recs = [_rec('汇添富全额宝', '000397')]
    recs[0].source = 'licaitong_fund'
    written = record_import_aliases(db, recs)
    assert written == 1
    rows = lookup_aliases(db, ['汇添富全额宝'])
    row = rows[normalize_product_name('汇添富全额宝')]
    assert row.symbol == '000397'
    assert row.name == '汇添富全额宝'
    assert row.source_hint == 'licaitong_fund'
    assert row.prev_symbol is None
    assert row.origin == 'user_confirmed'


def test_record_upsert_idempotent_and_keeps_prev_symbol(db):
    _seed(db, '汇添富全额宝', '000397')
    # 同名同码：不写（幂等）
    assert record_import_aliases(db, [_rec('汇添富全额宝', '000397')]) == 0
    # 同名改码：新码生效、旧码留痕
    assert record_import_aliases(db, [_rec('汇添富全额宝', '000497')]) == 1
    row = lookup_aliases(db, ['汇添富全额宝'])[normalize_product_name('汇添富全额宝')]
    assert row.symbol == '000497'
    assert row.prev_symbol == '000397'


def test_record_skips_error_missing_or_non_fund(db):
    err = _rec('坏行', 'UNKNOWN')
    err.error = '解析失败'
    non_fund = _rec('威唐转债', '123097', asset_type='bond')
    cashless = _rec('', '')
    assert record_import_aliases(db, [err, non_fund, cashless]) == 0
    assert db.query(ProductNameAlias).count() == 0


def test_record_dedupes_same_name_different_rows(db):
    """同批同产品多行（买卖都有）：只落一条映射，代码取该名下唯一值。"""
    recs = [_rec('汇添富全额宝', '000397'), _rec('汇添富全额宝', '000397')]
    assert record_import_aliases(db, recs) == 1
    assert db.query(ProductNameAlias).count() == 1


def test_record_failure_is_best_effort(db, monkeypatch):
    """SAVEPOINT 内任何异常：返回 0、不外抛（导入主流程已提交，别名只是加速器）。"""
    recs = [_rec('汇添富全额宝', '000397')]

    def _boom():
        raise RuntimeError('db gone')

    monkeypatch.setattr(db, 'begin_nested', _boom)
    assert record_import_aliases(db, recs) == 0
    assert db.query(ProductNameAlias).count() == 0


# ── 搜索 provider ─────────────────────────────────────────────────────


def test_search_provider_exact_and_prefix(db):
    _seed(db, '汇添富全额宝', '000397')
    exact = search_alias_provider(db, '汇添富全额宝')
    assert len(exact) == 1
    assert exact[0]['code'] == '000397'
    assert exact[0]['extra'] == {'alias': True}
    prefix = search_alias_provider(db, '汇添富')
    assert len(prefix) == 1
    assert search_alias_provider(db, '不存在的产品名') == []
    assert search_alias_provider(db, '  ') == []


def test_full_memory_cycle(db):
    """完整记忆环：commit 写回 → 下次导入命中 → 用户改码 → 再下次命中新码。

    这条就是 #3643 验收的「命中→改→重导命中新码」服务级等价物。
    """
    # 第一次导入：用户确认 X → A
    assert record_import_aliases(db, [_rec('汇添富全额宝', '000397')]) == 1
    first = [_rec('汇添富全额宝', 'UNKNOWN')]
    fill_symbols_from_memory(db, first)
    assert first[0].symbol == '000397'
    # 用户在补码抽屉里改了码，第二次导入 commit 写回 X → B（旧码留痕）
    assert record_import_aliases(db, [_rec('汇添富全额宝', '000497')]) == 1
    second = [_rec('汇添富全额宝', 'UNKNOWN')]
    fill_symbols_from_memory(db, second)
    assert second[0].symbol == '000497'
    row = lookup_aliases(db, ['汇添富全额宝'])[normalize_product_name('汇添富全额宝')]
    assert row.prev_symbol == '000397'


def test_lookup_returns_empty_for_blank_names(db):
    assert lookup_aliases(db, ['', None]) == {}


# ── #3647：组合行进别名表 ─────────────────────────────────────────────


def test_record_writes_portfolio_asset_type(db):
    """组合行确认后写回别名表，asset_type 落列——命中时连品类一起回放。"""
    recs = [_rec('华夏90后浪养老', 'LCT-90后浪', asset_type='portfolio')]
    assert record_import_aliases(db, recs) == 1
    row = lookup_aliases(db, ['华夏90后浪养老'])[normalize_product_name('华夏90后浪养老')]
    assert row.symbol == 'LCT-90后浪'
    assert row.asset_type == 'portfolio'


def test_fill_retypes_fund_row_from_portfolio_alias(db):
    """组合没有公开代码可反查，别名是它唯一的自动识别来源：
    fund 缺码行命中 portfolio 别名 → 补码 + 品类改写 + 标记。"""
    _seed(db, '华夏90后浪养老', 'LCT-90后浪', asset_type='portfolio')
    recs = [_rec('华夏90后浪养老', 'UNKNOWN')]
    filled = fill_symbols_from_memory(db, recs)
    assert filled == 1
    assert recs[0].symbol == 'LCT-90后浪'
    assert recs[0].asset_type == 'portfolio'
    assert recs[0].alias_matched is True


def test_fill_keeps_fund_type_on_fund_alias(db):
    """fund 别名命中 fund 行：品类不动（回归锚点，防品类改写误伤基金链路）。"""
    _seed(db, '汇添富全额宝', '000397')
    recs = [_rec('汇添富全额宝', 'UNKNOWN')]
    fill_symbols_from_memory(db, recs)
    assert recs[0].symbol == '000397'
    assert recs[0].asset_type == 'fund'


def test_portfolio_memory_cycle(db):
    """组合完整记忆环：确认 → 落表 → 下次导入直接识别成组合行。"""
    assert record_import_aliases(db, [_rec('华夏90后浪养老', 'LCT-90后浪', asset_type='portfolio')]) == 1
    recs = [_rec('华夏90后浪养老', 'UNKNOWN')]
    fill_symbols_from_memory(db, recs)
    assert recs[0].symbol == 'LCT-90后浪'
    assert recs[0].asset_type == 'portfolio'
    assert recs[0].alias_matched is True
