# -*- coding: utf-8 -*-
"""持仓导入编排器测试（#1012）。

覆盖：
- parse_and_preview_holdings：自动创建「基金E账户」聚合账户、预览行字段完整、去重标记；
- commit_holdings：落 positions、不建交易流水、统计正确；
- 重复导入幂等（import_hash 去重）。
"""

from datetime import date
from pathlib import Path

from app.domains.ledgers.models import Ledger
from app.domains.positions.models import FundCompanyObservation, Position
from app.domains.transactions.models import Transaction
from app.services.importer.orchestrator import ImportOrchestrator

FIXTURES = Path(__file__).resolve().parent.parent.parent / 'fixtures'
SAMPLE = FIXTURES / 'e_account_holding_sample.xlsx'


def _orch(db):
    return ImportOrchestrator(db, family_id=1)


def test_parse_and_preview_holdings_auto_creates_ledger(db):
    """未指定 ledger_id → 自动创建/复用「基金E账户」聚合账户并回填预览行。"""
    orch = _orch(db)
    result = orch.parse_and_preview_holdings(SAMPLE.read_bytes(), 'e_account_holding')

    assert result['total'] == 3
    assert result['error_count'] == 0
    assert result['duplicate_count'] == 0
    assert result['ledger_id'] is not None
    assert result['ledger_name'] == '基金E账户'

    ledger = db.query(Ledger).filter_by(ledger_type='e_account', family_id=1).first()
    assert ledger is not None
    assert ledger.id == result['ledger_id']

    # 预览行字段完整（前端确认表格所需）
    row = result['rows'][0]
    assert row['symbol'] == '012345'
    assert row['name'] == '示例红利优选混合A'
    assert row['quantity'] == 10000.0
    assert row['snapshot_date'] == '2026-08-12'
    assert row['ledger_id'] == ledger.id
    assert row['source_broker'] == '示例基金销售'
    assert row['fund_manager'] == '示例基金管理'
    assert row['dividend_preference'] == '现金分红'
    assert row['import_hash']
    assert row['is_duplicate'] is False

    # 预览阶段不落库
    assert db.query(Position).count() == 0


def test_parse_and_preview_reuses_existing_ledger(db):
    """已有聚合账户 → 复用，不重复创建。"""
    orch = _orch(db)
    first = orch.parse_and_preview_holdings(SAMPLE.read_bytes(), 'e_account_holding')
    second = orch.parse_and_preview_holdings(SAMPLE.read_bytes(), 'e_account_holding')

    assert first['ledger_id'] == second['ledger_id']
    assert db.query(Ledger).filter_by(ledger_type='e_account', family_id=1).count() == 1


def test_commit_holdings_writes_positions_without_transactions(db):
    """提交：落 positions、不建交易流水、统计正确。"""
    orch = _orch(db)
    preview = orch.parse_and_preview_holdings(SAMPLE.read_bytes(), 'e_account_holding')

    result = orch.commit_holdings(preview['rows'])
    assert result['imported'] == 3
    assert result['skipped'] == 0
    assert result['errors'] == []

    assert db.query(Position).count() == 3
    assert db.query(Transaction).count() == 0  # 核心：不建流水

    pos = db.query(Position).filter_by(symbol='012345').first()
    assert pos.ledger_id == preview['ledger_id']
    assert pos.source == 'e_account_holding'


def test_commit_holdings_skips_duplicates(db):
    """重复导入：第二次预览标重，提交跳过，持仓不重复。"""
    orch = _orch(db)
    first = orch.parse_and_preview_holdings(SAMPLE.read_bytes(), 'e_account_holding')
    orch.commit_holdings(first['rows'])

    # 第二次预览：同快照日 → import_hash 撞已有 → 标重
    second = orch.parse_and_preview_holdings(SAMPLE.read_bytes(), 'e_account_holding')
    assert second['duplicate_count'] == 3
    assert all(r['is_duplicate'] for r in second['rows'])

    result = orch.commit_holdings(second['rows'])
    assert result['imported'] == 0
    assert result['skipped'] == 3
    assert db.query(Position).count() == 3  # 不重复


def test_commit_holdings_skips_error_rows(db):
    """提交时过滤 error 行。"""
    orch = _orch(db)
    preview = orch.parse_and_preview_holdings(SAMPLE.read_bytes(), 'e_account_holding')
    rows = preview['rows']
    rows[0]['error'] = '模拟错误'

    result = orch.commit_holdings(rows)
    assert result['imported'] == 2
    assert result['skipped'] == 1
    assert db.query(Position).count() == 2


def _cleared_position(make_position, cleared_at):
    return make_position(
        symbol='012345',
        account_name='支付宝',
        asset_type='fund',
        quantity=0,
        ownership_status='cleared',
        cleared_at=cleared_at,
    )


def _holding_row(pos, snapshot_date):
    return {
        'symbol': '012345',
        'name': '示例红利优选混合A',
        'type': 'fund',
        'quantity': 10000.0,
        'price': 1.2,
        'snapshot_date': snapshot_date,
        'ledger_id': pos.ledger_id,
        'account_name': '支付宝',
        'source': 'e_account_holding',
    }


def test_commit_holdings_skips_stale_snapshot_for_cleared_position(db, make_position):
    """快照日 <= 清仓日：上一轮的陈旧数据，不得把 cleared 行复活成幽灵份额。"""
    pos = _cleared_position(make_position, date(2026, 1, 13))

    result = _orch(db).commit_holdings([_holding_row(pos, '2025-12-01')])

    assert result['imported'] == 0
    assert result['skipped'] == 1
    db.refresh(pos)
    assert pos.ownership_status == 'cleared'
    assert pos.quantity == 0


def test_commit_holdings_accepts_snapshot_after_cleared(db, make_position):
    """快照日晚于清仓日 = 新一轮周期，正常导入（守卫不得误伤正当再建仓）。"""
    pos = _cleared_position(make_position, date(2026, 1, 13))

    result = _orch(db).commit_holdings([_holding_row(pos, '2026-03-01')])

    assert result['imported'] == 1
    assert result['skipped'] == 0
    db.refresh(pos)
    assert pos.ownership_status == 'active'
    assert pos.quantity > 0


def test_commit_holdings_skips_snapshot_without_cleared_at(db, make_position):
    """历史清仓行没有 cleared_at：没有可靠下界可判，保守跳过，交对账工作台校准。"""
    pos = _cleared_position(make_position, None)

    result = _orch(db).commit_holdings([_holding_row(pos, '2026-03-01')])

    assert result['imported'] == 0
    assert result['skipped'] == 1
    db.refresh(pos)
    assert pos.ownership_status == 'cleared'


def test_commit_holdings_stores_bare_code_for_prefixed_fund_symbol(db):
    """AI 识别给出的 `SZ160222` 形态：持仓与基金公司观察值都必须落成裸码。

    为什么：`catalog_enrich` 把 16x 代码一律判成场内（`symbol=SZ160222` +
    `venue=EXCHANGE`），而 160222 实为**场外**指数基金（`funds.fund_code='160222'`）。
    持仓侧 `resolve_snapshot_intent` 会按 venue（这里 asset_type='fund' → OTC）归一成
    裸码，但 `record_fund_company_observations` 直接拿预览行 symbol 当 `fund_code`——
    不剥前缀就写成 `SZ160222`，`fund_company_backfill` 用裸码 `in_` 查 `funds` 零命中，
    观察值静默丢失（不报错、不计数，只体现在覆盖率不涨）。
    """
    orch = _orch(db)
    ledger = orch.get_or_create_e_account_ledger()
    row = {
        'symbol': 'SZ160222',
        'name': '国泰国证食品饮料行业指数A',
        'type': 'fund',
        'quantity': 3213.765,
        'price': 0.7105,
        'amount': 2283.32,
        'snapshot_date': '2026-12-05',
        'ledger_id': ledger.id,
        'account_name': '基金E账户',
        'source': 'ai_holding',
        'fund_manager': '国泰基金管理有限公司',
    }

    result = orch.commit_holdings([row])

    assert result['imported'] == 1
    # 持仓按 OTC 约定存裸码（与既有 160222 行同形，不产生重复持仓）
    assert [p.symbol for p in db.query(Position).all()] == ['160222']
    # 观察值同样必须是裸码，否则 market 域 job 按 fund_code 反查不到这只基金
    observations = db.query(FundCompanyObservation).all()
    assert [o.fund_code for o in observations] == ['160222']
