# -*- coding: utf-8 -*-
"""演示账户的**验证**：每条判据都能红，红了必须说清是哪一条。

判据清单见 docs/dev/demo-account.md §7。核心三条：
- 市值合计 ≈ 200 万（±2%，净值漂移容差）；
- 每笔持仓的**份额都能由流水重算出来**（`compute_anchored_state` 与 `positions.quantity` 相等）
  ——这条是「没有直插持仓」的机器化证据；
- 家庭 1 的指纹前后逐位相等（#1982 事故的机器化版本）。
"""

import json
import os
from typing import Dict, List, Optional, Tuple

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.money import Money
from app.core.time_utils import today_shanghai
from app.domains.families.models import Family
from app.domains.positions.models import Position
from app.services.entitlements.check import PRO_FEATURES, check_entitlement
from app.services.position.position_service import compute_anchored_state
from app.services.position.position_valuation import market_value_cents
from app.services.summary_service import get_summary_data
from scripts.demo import reset, spec

TOLERANCE = 0.02

EXPECTED_TYPES = {
    'stock',
    'etf',
    'fund',
    'bond',
    'money_fund',
    'bank_wealth',
    'portfolio',
    'bank',
}

# 判据 5：每页至少有一条数据。路径按各域的 url_prefix 实测拼出（见源码 grep）
PAGE_ENDPOINTS: Tuple[Tuple[str, str], ...] = (
    ('总览', '/api/summary/'),
    ('资产快照', '/api/summary/snapshots/'),
    ('持仓', '/api/positions/'),
    ('交易流水', '/api/transactions/'),
    ('分红', '/api/dividends/summary/'),
    ('对账差异', '/api/reconciliation/discrepancies/'),
    ('定投计划', '/api/recurring-plans/'),
    ('组合', '/api/portfolios/'),
    ('目标配比', '/api/strategy/allocation/'),
    ('自选', '/api/watchlist/items/'),
)


class Check:
    def __init__(self, name: str):
        self.name = name
        self.ok = False
        self.detail = ''

    def pass_(self, detail: str = '') -> 'Check':
        self.ok, self.detail = True, detail
        return self

    def fail(self, detail: str) -> 'Check':
        self.ok, self.detail = False, detail
        return self

    def __str__(self) -> str:
        mark = 'PASS' if self.ok else 'FAIL'
        return f'[{mark}] {self.name}：{self.detail}'


def family_fingerprint(db: Session, family_id: int) -> Dict[str, float]:
    """家庭指纹：行数 + 金额合计。**不含 updated_at**——价格回写会改时间戳，
    但它不改变「这笔钱是多少」，用时间戳当判据会天天假红（与 #2132 同类教训）。
    """
    fingerprint: Dict[str, float] = {}
    for table in ('positions', 'transactions', 'assets', 'target_allocations', 'watchlist', 'ledgers'):
        row = db.execute(text(f'SELECT COUNT(*) FROM {table} WHERE family_id = :f'), {'f': family_id}).first()
        fingerprint[f'{table}.count'] = float(row[0] or 0)

    row = db.execute(
        text("SELECT COALESCE(SUM(quantity), 0) FROM positions WHERE family_id = :f AND ownership_status != 'cleared'"),
        {'f': family_id},
    ).first()
    fingerprint['positions.quantity'] = float(row[0] or 0)

    row = db.execute(
        text('SELECT COALESCE(SUM(amount), 0) FROM transactions WHERE family_id = :f'),
        {'f': family_id},
    ).first()
    fingerprint['transactions.amount'] = float(row[0] or 0)
    return fingerprint


BASELINE_PATH = os.path.join(os.path.dirname(__file__), '..', '..', 'data', 'demo_baseline.json')


def save_baseline(family_id: int = 1, path: str = BASELINE_PATH) -> Dict[str, float]:
    from app.core.database import get_db

    with get_db() as db:
        fingerprint = family_fingerprint(db, family_id)
    with open(path, 'w', encoding='utf-8') as handle:
        json.dump(fingerprint, handle, ensure_ascii=False, indent=2)
    return fingerprint


def _check_total_value(db: Session, demo_id: int) -> Check:
    check = Check('投资资产合计 ≈ 200 万')
    summary = get_summary_data(db, demo_id)
    total = float(summary.get('total_assets_cny') or 0)
    low, high = spec.TOTAL_TARGET_YUAN * (1 - TOLERANCE), spec.TOTAL_TARGET_YUAN * (1 + TOLERANCE)
    detail = f'总资产 {total:,.2f} 元（目标 {spec.TOTAL_TARGET_YUAN:,}，容差 ±{TOLERANCE:.0%}）'
    if low <= total <= high:
        return check.pass_(detail)
    return check.fail(detail)


def _check_positive_pnl(db: Session, demo_id: int) -> Check:
    """持仓浮盈必须为正——用户看演示账户第一眼看到的就是这个数字。

    口径与持仓页 / ``list_position_pnl`` 同源：成本 = 成本均价 × 份额，市值走
    ``market_value_cents``（balance 类人工余额也算成本，收益 0）。不能拿「总价
    接近 200 万」当代理——市值对了、成本更高照样是负收益（旧剧本就是这样漏过的）。
    """
    check = Check('持仓浮盈为正')
    cost_cents = value_cents = 0
    rows = db.query(Position).filter(Position.family_id == demo_id).all()
    for row in rows:
        value = market_value_cents(row)
        value_cents += value
        if row.valuation_mode == 'balance':
            # 人工余额类（银行理财 / 投顾 / 活期）没有份额成本均价；余额本身就是成本，
            # 收益记 0。漏掉它们会把 24 万本金当成白赚，收益率从 2.6% 虚高到 17%。
            cost_cents += value
        elif row.avg_price:
            cost_cents += Money.multiply_price_quantity(row.avg_price, row.quantity)
    pnl_cents = value_cents - cost_cents
    rate = pnl_cents / cost_cents * 100 if cost_cents else 0
    detail = (
        f'浮盈 {Money.cents_to_yuan(pnl_cents):,.2f} 元'
        f'（成本 {Money.cents_to_yuan(cost_cents):,.2f}，收益率 {rate:.2f}%）'
    )
    return check.pass_(detail) if pnl_cents > 0 else check.fail(detail)


def _check_positions(db: Session, demo_id: int) -> Check:
    check = Check('持仓数量与品类覆盖')
    rows = db.query(Position).filter(Position.family_id == demo_id).all()
    types = {row.asset_type for row in rows}
    missing = EXPECTED_TYPES - types
    detail = f'{len(rows)} 笔持仓，覆盖品类 {len(types)} 类'
    if len(rows) != len(spec.INSTRUMENTS):
        return check.fail(f'{detail}（期望 {len(spec.INSTRUMENTS)} 笔）')
    if missing:
        return check.fail(f'{detail}，缺品类 {sorted(missing)}')
    return check.pass_(detail)


def _check_anchor(db: Session, demo_id: int) -> Check:
    """份额必须能由流水重算出来——「没有直插 positions」的证据。"""
    check = Check('持仓份额 = 流水派生份额')
    broken: List[str] = []
    rows = db.query(Position).filter(Position.family_id == demo_id).all()
    for row in rows:
        if row.valuation_mode == 'balance':
            continue  # balance 品类没有份额语义（quantity 恒 0）
        try:
            qty_units, _avg = compute_anchored_state(db, row)
        except Exception as exc:  # 计算本身失败也要算这一条红
            broken.append(f'{row.symbol}: 重算异常 {exc}')
            continue
        if int(qty_units) != int(row.quantity):
            broken.append(f'{row.symbol}: 持仓 {row.quantity} vs 派生 {qty_units}')
    if broken:
        return check.fail('；'.join(broken[:5]))
    return check.pass_(f'{len(rows)} 笔逐笔相等')


def _check_reconciliation(db: Session, demo_id: int) -> Check:
    check = Check('对账差异 = 1（仅演示用孤儿流水）')
    row = db.execute(
        text("SELECT COUNT(*) FROM discrepancies WHERE family_id = :f AND status = 'pending'"),
        {'f': demo_id},
    ).first()
    count = int(row[0] or 0)
    if count == 1:
        return check.pass_('1 条 pending（orphan）')
    return check.fail(f'pending 差异 {count} 条')


def _check_pro(db: Session, demo_id: int) -> Check:
    """四项 Pro 权益必须全部 granted——否则演示时点开高级洞察就是付费墙。

    判据刻意复用 ``check_entitlement``（运行时同一个函数），而不是自己查表比字段：
    自写一套「granted=True 就算过」会漏掉 ``expires_at`` 过期分支，等到某天判据仍绿、
    页面已经 403——假绿比不查更糟。
    """
    check = Check('Pro 权益全部开通')
    missing = [feature for feature in sorted(PRO_FEATURES) if not check_entitlement(db, demo_id, feature).granted]
    if missing:
        return check.fail(f'未开通 {missing}（Pro 页面会 403 / 显示付费墙）')
    return check.pass_(f'{len(PRO_FEATURES)} 项均 granted（无限期）')


def _check_pages(db: Session, demo_id: int) -> List[Check]:
    """用真 HTTP 跑一遍（含 `X-User-Id` 旁路）——比直接调服务更接近用户看到的页面。"""
    checks: List[Check] = []
    user_id = db.execute(text('SELECT id FROM users WHERE family_id = :f ORDER BY id LIMIT 1'), {'f': demo_id}).first()
    if not user_id:
        return [Check('演示用户存在').fail('演示家庭下没有 users 行')]
    os.environ.setdefault('APP_INSTANCE_GUARD', '0')

    from app.main import create_app  # noqa: PLC0415  (只在需要 HTTP 时才建 app)

    app = create_app()
    client = app.test_client()
    headers = {'X-User-Id': str(int(user_id[0]))}

    me = client.get('/api/auth/me', headers=headers)
    me_check = Check('演示用户身份解析')
    if me.status_code == 200:
        payload = me.get_json() or {}
        data = payload.get('data') or {}
        username = data.get('username')
        if username == spec.DEMO_USERNAME:
            me_check.pass_(f'username={username}')
        else:
            me_check.fail(f'username={username}（期望 {spec.DEMO_USERNAME}）')
    else:
        me_check.fail(f'HTTP {me.status_code}')
    checks.append(me_check)

    for label, url in PAGE_ENDPOINTS:
        check = Check(f'页面有数据：{label}')
        resp = client.get(url, headers=headers)
        if resp.status_code != 200:
            checks.append(check.fail(f'HTTP {resp.status_code} {url}'))
            continue
        payload = resp.get_json() or {}
        data = payload.get('data', payload)
        if isinstance(data, dict):
            data = data.get('items') or data.get('list') or data
        empty = data in (None, [], {}) or (isinstance(data, dict) and not any(data.values()))
        if empty:
            checks.append(check.fail(f'返回空 {url}'))
        else:
            checks.append(check.pass_(url))
    return checks


def _check_family1(baseline_path: str = BASELINE_PATH) -> Check:
    check = Check('家庭 1 数据未被演示数据影响')
    if not os.path.exists(baseline_path):
        return check.fail(f'缺少基线文件 {baseline_path}（seed 时应先写入）')
    with open(baseline_path, encoding='utf-8') as handle:
        baseline = json.load(handle)

    from app.core.database import get_db

    with get_db() as db:
        current = family_fingerprint(db, 1)
    diffs = [
        f'{key}: {baseline[key]} → {current[key]}'
        for key in baseline
        if abs(float(baseline[key]) - float(current[key])) > 1e-6
    ]
    if diffs:
        return check.fail('；'.join(diffs))
    return check.pass_(f'{len(baseline)} 项指纹逐位相等')


def verify(db: Session, *, with_http: bool = True) -> Tuple[List[Check], Dict[str, object]]:
    checks: List[Check] = []
    demo_id: Optional[int] = reset.find_demo_family(db)
    family_check = Check('演示家庭存在')
    if demo_id is None:
        family_check.fail(f'找不到名为「{spec.DEMO_FAMILY_NAME}」的家庭')
        return [family_check], {}
    family_row = db.query(Family).filter(Family.id == demo_id).first()
    family_check.pass_(f'id={demo_id} name={family_row.name}')
    checks.append(family_check)

    checks.append(_check_total_value(db, demo_id))
    checks.append(_check_positive_pnl(db, demo_id))
    checks.append(_check_positions(db, demo_id))
    checks.append(_check_anchor(db, demo_id))
    checks.append(_check_reconciliation(db, demo_id))
    checks.append(_check_pro(db, demo_id))
    checks.append(_check_family1())
    if with_http:
        checks.extend(_check_pages(db, demo_id))

    summary = get_summary_data(db, demo_id)
    meta = {
        'family_id': demo_id,
        'total_assets': summary.get('total_assets_cny'),
        'checked_at': today_shanghai().isoformat(),
        'failed': sum(1 for item in checks if not item.ok),
    }
    return checks, meta
