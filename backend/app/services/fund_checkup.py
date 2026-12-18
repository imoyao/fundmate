# -*- coding: utf-8 -*-
"""自选体检第一期：持仓/自选基金的客观事实卡（#3724）。

只回答「这只基金现在有哪些值得关注的事实」，**不做**卖出/替换/加仓建议，
也不承诺收益。数据全部来自本地快照：user 域取持仓/自选 symbol，market 域读
``funds`` / ``fund_risk_metrics`` / 经理任期；请求路径零外部调用。

口径纪律：
- 风险快照只认 ``caliber_version=CALIBER_VERSION`` 且 ``basis='acc_nav'``，
  缺失或口径不一致 → ``None``，绝不写 0；
- 同类分位走 ``peer_percentiles_for``（样本不足时该指标缺席）；
- 标签只陈述事实：回撤较大、规模偏低、同类排名靠后、经理任期短；
  数据不足时写「数据不足」，不猜「健康」。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.money import Money
from app.services.fund_compare import CAVEATS, COMPARE_METRICS, _number, _risk_snapshot
from app.services.fund_risk_ranking import peer_percentiles_for

#: 回撤绝对值超过此值标注「回撤较大」。
#: 单位=百分数：本地 fund_risk_metrics 快照存的是百分数（-22.82 表示 -22.82%，
#: fund_risk_metrics.py 里 max_drawdown 由 `*100` 得出）。注意与黑马健康度的
#: DRAWDOWN_WARN=0.30 **数值相同但单位不同**——那边读 FOF 源端小数（-0.308659），
#: 这里读本地快照百分数，切勿以「同一阈值」为由互相照抄（2026-12-17 单位 bug 根因）。
DRAWDOWN_WARN = 30.0
#: 基金规模低于此值标注「规模偏小」（亿元）。
SCALE_WARN = 2.0
#: 同类分位低于此值标注「同类表现靠后」。
#: 单位=0~100：peer_percentiles.percentile_rank 返回 0~100（fund_peer_rank.py:63-72），
#: 不是 0~1 小数；旧值 0.20 导致只有分位恰好为 0 才触发，标签形同虚设。
PEER_WARN = 20.0
#: 在管任期不足一年标注「经理在任时间短」。
TENURE_WARN_DAYS = 365
#: 一次最多体检的基金数（用户持仓+自选实测约 500，留余量）。
MAX_ITEMS = 800

#: 「事实异常」标签集：只有这四类算异常；「风险指标数据不足」是数据状态，
#: 不是基金的问题，不进异常组（2026-12-17 重构：默认只列异常、其余折叠）。
ABNORMAL_LABELS = (
    '近三年最大回撤较大',
    '最新规模偏小',
    '同类表现靠后',
    '在管经理任期较短',
)
DATA_MISSING_LABEL = '风险指标数据不足'


def _bare_fund_code(symbol: str) -> str:
    """只收场外基金形态（裸 6 位 / ``xxxxxx.OF``）；场内股票与 ETF 不进一期。

    ``SH600519`` / ``SZ159915`` 抽数字后也是 6 位，但它们不是场外基金；
    这类 symbol 在体检里应被跳过而不是误标成同名基金。
    """
    text = (symbol or '').strip()
    if len(text) == 6 and text.isdigit():
        return text
    if len(text) == 9 and text.endswith('.OF') and text[:6].isdigit():
        return text[:6]
    return ''


def _fund_symbols(holding: Sequence[str], watchlist: Sequence[str]) -> Tuple[List[str], Dict[str, str]]:
    """合并两个 symbol 集合：只保留场外基金裸码，标注来源；稳定排序。"""
    source: Dict[str, str] = {}
    for symbol in holding:
        code = _bare_fund_code(symbol)
        if code:
            source[code] = 'both' if code in source else 'holding'
    for symbol in watchlist:
        code = _bare_fund_code(symbol)
        if code:
            source[code] = 'both' if code in source else 'watchlist'
    return sorted(source)[:MAX_ITEMS], source


def holdings_by_fund(
    user_db: Session,
    *,
    family_id: Optional[int],
    today: Optional[date] = None,
) -> Dict[str, Dict[str, Any]]:
    """按基金裸码汇总当前家庭的真实持仓（user 域，只读）。

    「当前持仓」一律走 ``common.position_scope.active_holdings``：E 账户 ``shadow``
    镜像行与已清仓 ``cleared`` 行都不得进统计。市值逐行走唯一口径
    ``position_valuation.market_value_cents``（处理人工覆盖与 balance 模式），
    成本走 ``Money.multiply_price_quantity``（价格 0.0001 元 × 份额 0.0001 份 → 分）。

    没有有效份额且市值为 0 的标的不产出条目（前端拿到 ``None`` 即降级为「—」）。
    只收 ``asset_type='fund'``：6 位股票代码与基金裸码同形，不能混进基金汇总。
    """
    from app.domains.positions.models import Position
    from app.services.common.position_scope import active_holdings
    from app.services.position_valuation import market_value_cents

    if family_id is None:
        return {}
    base = today or date.today()
    rows = (
        active_holdings(user_db.query(Position))
        .filter(
            Position.family_id == family_id,
            func.lower(Position.asset_type) == 'fund',
        )
        .all()
    )
    buckets: Dict[str, Dict[str, Any]] = {}
    for pos in rows:
        code = _bare_fund_code(pos.symbol)
        if not code:
            continue
        bucket = buckets.setdefault(
            code,
            {
                'value_cents': 0,
                'cost_cents': 0,
                'quantity_units': 0,
                'accounts': set(),
                'first_date': None,
            },
        )
        bucket['value_cents'] += market_value_cents(pos)
        bucket['cost_cents'] += Money.multiply_price_quantity(pos.avg_price or 0, pos.quantity or 0)
        bucket['quantity_units'] += pos.quantity or 0
        account = (pos.account_name or '').strip()
        if account:
            bucket['accounts'].add(account)
        confirmed = pos.confirm_date
        if isinstance(confirmed, date):
            first = bucket['first_date']
            if first is None or confirmed < first:
                bucket['first_date'] = confirmed

    result: Dict[str, Dict[str, Any]] = {}
    for code, bucket in buckets.items():
        if not bucket['quantity_units'] and not bucket['value_cents']:
            continue
        quantity = Money.min_unit_to_shares(bucket['quantity_units'])
        value_yuan = Money.cents_to_yuan(bucket['value_cents'])
        cost_yuan = Money.cents_to_yuan(bucket['cost_cents'])
        pnl = value_yuan - cost_yuan
        first = bucket['first_date']
        result[code] = {
            'market_value': round(value_yuan, 2),
            'pnl': round(pnl, 2),
            # 百分数口径：18.40 表示 +18.40%（与 checkupModel.formatRate 同语义）。
            'pnl_percent': round(pnl / cost_yuan * 100, 2) if cost_yuan else None,
            'quantity': round(quantity, 4),
            'cost_price': round(cost_yuan / quantity, 4) if quantity else None,
            'accounts': sorted(bucket['accounts']),
            'holding_days': (base - first).days if first else None,
        }
    return result


def _fund_meta(db: Session, codes: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    """market 域批量取基金名/类型/规模；无记录不造占位行。"""
    from app.domains.funds.models import Fund

    if not codes:
        return {}
    result: Dict[str, Dict[str, Any]] = {}
    for start in range(0, len(codes), 500):
        rows = (
            db.query(Fund.fund_code, Fund.name, Fund.fund_type_id, Fund.scale)
            .filter(Fund.fund_code.in_(codes[start : start + 500]))
            .all()
        )
        for code, name, type_id, scale in rows:
            result[code] = {
                'fund_name': name,
                'fund_type_id': type_id,
                'scale': _number(scale),
            }
    return result


def _managers(db: Session, codes: Sequence[str], today: date) -> Dict[str, List[Dict[str, Any]]]:
    """market 域内 join（同域合法）：基金 → 在管经理 → 在任天数。"""
    from app.domains.funds.models import Fund, FundManager, Manager, ManagerTenure

    if not codes:
        return {}
    fund_ids = dict(db.query(Fund.fund_code, Fund.id).filter(Fund.fund_code.in_(codes)).all())
    if not fund_ids:
        return {}
    reverse = {fid: code for code, fid in fund_ids.items()}
    pairs = (
        db.query(FundManager.fund_id, FundManager.mgr_id, Manager.name)
        .join(Manager, FundManager.mgr_id == Manager.id)
        .filter(FundManager.fund_id.in_(list(reverse)))
        .all()
    )
    tenures = {
        (fid, mgr_id): tenure_start
        for fid, mgr_id, tenure_start in db.query(ManagerTenure.fund_id, ManagerTenure.mgr_id, ManagerTenure.start_date)
        .filter(
            ManagerTenure.fund_id.in_(list(reverse)),
            ManagerTenure.current.is_(True),
        )
        .all()
    }
    result: Dict[str, List[Dict[str, Any]]] = {code: [] for code in codes}
    for fid, mgr_id, name in pairs:
        code = reverse[fid]
        start = tenures.get((fid, mgr_id))
        result[code].append(
            {
                'name': name,
                'days_in_office': (today - start).days if isinstance(start, date) else None,
            }
        )
    return result


def _labels(
    metrics: Dict[str, Any],
    fund: Dict[str, Any],
    percentiles: Dict[str, float],
    tenure_rows: List[Dict[str, Any]],
    has_snapshot: bool,
) -> List[str]:
    """把客观数值翻译成事实标签；没有数值就不下结论。"""
    flags: List[str] = []
    drawdown = metrics.get('max_drawdown')
    if isinstance(drawdown, (int, float)) and abs(float(drawdown)) >= DRAWDOWN_WARN:
        flags.append('近三年最大回撤较大')
    scale = fund.get('scale')
    if isinstance(scale, (int, float)) and 0 < float(scale) < SCALE_WARN:
        flags.append('最新规模偏小')
    if any(
        isinstance(percentiles.get(metric), (int, float)) and percentiles[metric] < PEER_WARN
        for metric in ('sharpe', 'annual_return', 'win_rate')
    ):
        flags.append('同类表现靠后')
    if tenure_rows and all((row['days_in_office'] or 0) < TENURE_WARN_DAYS for row in tenure_rows):
        flags.append('在管经理任期较短')
    if not has_snapshot:
        flags.append('风险指标数据不足')
    return flags


def build_checkup(
    market_db: Session,
    *,
    holding: Sequence[str],
    watchlist: Sequence[str],
    holdings: Optional[Mapping[str, Mapping[str, Any]]] = None,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """组装体检结果；任何维度缺数都用 None/空列表降级，不中断整批。

    ``holdings`` 是 user 域已算好的「裸码 → 持仓摘要」（``holdings_by_fund`` 的产物）：
    市场域与用户域不做跨域 join，持仓汇总由调用方先取、再按码贴到条目上。
    没有对应条目（仅自选 / 无有效持仓 / 显式 symbols 查询）时为 ``None``。
    """
    base = today or date.today()
    codes, source = _fund_symbols(holding, watchlist)
    if not codes:
        return {
            'as_of': base.isoformat(),
            'items': [],
            'coverage': {'requested': 0, 'with_metrics': 0, 'missing': 0, 'abnormal': 0},
            'caveats': list(CAVEATS),
        }

    meta = _fund_meta(market_db, codes)
    managers = _managers(market_db, codes, base)
    percentiles = peer_percentiles_for(market_db, codes)

    items: List[Dict[str, Any]] = []
    with_metrics = 0
    for code in codes:
        snapshot = _risk_snapshot(market_db, code)
        metrics = snapshot['metrics'] if snapshot else {m: None for m in COMPARE_METRICS}
        if snapshot:
            with_metrics += 1
        fund = meta.get(code, {})
        pct = percentiles.get(code, {})
        tenure_rows = managers.get(code, [])
        flags = _labels(metrics, fund, pct, tenure_rows, snapshot is not None)
        abnormal_flags = [flag for flag in flags if flag in ABNORMAL_LABELS]
        items.append(
            {
                'symbol': code,
                'fund_code': code,
                'fund_name': fund.get('fund_name'),
                'managers': tenure_rows,
                'source': source[code],
                'data_status': 'ok' if snapshot else 'missing',
                'metrics': metrics,
                'caliber': {
                    'as_of': snapshot['as_of'] if snapshot else None,
                    'sample_points': snapshot['sample_points'] if snapshot else None,
                    'basis': snapshot['basis'] if snapshot else None,
                    'window_label': snapshot['window_label'] if snapshot else None,
                },
                'peer_percentile': pct,
                'scale': fund.get('scale'),
                'labels': flags,
                # 分组字段：异常优先排序 + 前端默认视图/折叠区派生（2026-12-17）。
                'is_abnormal': bool(abnormal_flags),
                'abnormal_labels': abnormal_flags,
                # 持仓摘要：仅当该码在家庭当前持仓里（source=holding/both）才有值。
                'holding': dict(holdings[code]) if holdings and code in holdings else None,
            }
        )

    # 异常优先排序：异常在前、标签多的在前、有指标的在前、代码升序兜底。
    # 修掉旧实现「按代码升序 + 前端截前 10」把 120 只有指标基金全埋掉的问题。
    items.sort(
        key=lambda item: (
            -int(item['is_abnormal']),
            -len(item['abnormal_labels']),
            -int(item['data_status'] == 'ok'),
            item['symbol'],
        )
    )
    abnormal_count = sum(1 for item in items if item['is_abnormal'])

    return {
        'as_of': base.isoformat(),
        'items': items,
        'coverage': {
            'requested': len(codes),
            'with_metrics': with_metrics,
            'missing': len(codes) - with_metrics,
            'abnormal': abnormal_count,
        },
        'caveats': list(CAVEATS),
    }


__all__ = ['build_checkup', 'holdings_by_fund']
