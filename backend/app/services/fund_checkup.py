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
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from app.services.fund_compare import CAVEATS, COMPARE_METRICS, _number, _risk_snapshot
from app.services.fund_risk_ranking import peer_percentiles_for

#: 回撤绝对值超过此值标注「回撤较大」（与黑马健康度同一阈值）。
DRAWDOWN_WARN = 0.30
#: 基金规模低于此值标注「规模偏小」（亿元）。
SCALE_WARN = 2.0
#: 同类分位低于此值标注「同类表现靠后」（分位已归一为越大越好）。
PEER_WARN = 0.20
#: 在管任期不足一年标注「经理在任时间短」。
TENURE_WARN_DAYS = 365
#: 一次最多体检的基金数（用户持仓+自选实测约 500，留余量）。
MAX_ITEMS = 800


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
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """组装体检结果；任何维度缺数都用 None/空列表降级，不中断整批。"""
    base = today or date.today()
    codes, source = _fund_symbols(holding, watchlist)
    if not codes:
        return {
            'as_of': base.isoformat(),
            'items': [],
            'coverage': {'requested': 0, 'with_metrics': 0, 'missing': 0},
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
                'labels': flags,
            }
        )

    return {
        'as_of': base.isoformat(),
        'items': items,
        'coverage': {
            'requested': len(codes),
            'with_metrics': with_metrics,
            'missing': len(codes) - with_metrics,
        },
        'caveats': list(CAVEATS),
    }


__all__ = ['build_checkup']
