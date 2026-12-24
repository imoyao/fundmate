# -*- coding: utf-8 -*-
"""产品对比统一服务（基金 / 指数 / 基金经理）—— #1969 设计落地。

## 回答什么问题

「把这几个标的并排放一起，它们各自长什么样」。一套「行 × 列」信封，三个品类共用：

    columns（每一列 = 一个标的）→ trend（归一化走势）→ blocks[]（指标矩阵）

品类差别只体现在**注入哪些 blocks**（基金：收益/风险/持仓/费率/资料；指数：收益/估值/成分；
经理：代表作/风险/风格/重仓重叠）。前端只有一份渲染器。

## 纪律（与既有对比同一条）

- **只呈现事实**：逐项按指标方向标 ``best`` / ``close`` / ``null``，**不做总分、不做胜出项数、
  不排序**（D112 合规边界）；
- 方向读权威表 ``fund_risk_ranking.SORTABLE_METRICS``，本模块不重抄一份方向表；
- 每块独立降级：某块缺数给 ``null``，不补 0、不拖垮整页；
- 人数闸门：基金/指数 2–5、经理 2–4；越界抛 ``ValueError``（视图转 400，不静默截断）；
- 品类一致才可比：``type`` 只认 ``fund | index | manager``，符号不存在抛 ``LookupError``（404）。

## 不做的事

- 不写库、不落表（读路径组装）；
- 不做「同类分位」的第二套口径：跨基金类型时**不下发优/接近判定**（分位口径见
  ``fund_compare``），并追加一条 caveat 说明，避免拿绝对值跨类比出假结论。
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence

from loguru import logger
from sqlalchemy.orm import Session

#: 走势可选区间档（与 ``product_trend.RANGE_DAYS`` 同键；前端 SegmentedControl 的选项）
TREND_WINDOWS = ('1M', '3M', '6M', '1Y', '3Y', '5Y')

#: 支持的对比品类（与视图 ``type`` 参数同名）
KINDS = ('fund', 'index', 'manager')

#: 各品类的人数上下限：后端是最终闸门，前端只做提前禁用
LIMITS: Dict[str, tuple] = {'fund': (2, 5), 'index': (2, 5), 'manager': (2, 4)}

#: 逐项「优 / 接近」的接近阈值：相对最优值的差 ≤ 5% 视为接近（与重叠度抽屉同一规则）
CLOSE_RATIO = 0.05

DISCLAIMER = '客观参考，非投资建议'

CAVEATS = (
    '「—」表示该项缺数据、样本不足或算不出，不是 0',
    '逐项标记只表示该指标数值的优劣方向，不做总分、不排序、不构成买卖建议',
)

#: 基金风险块的指标表（顺序即行顺序；方向读 SORTABLE_METRICS）
RISK_ROWS: Sequence[tuple] = (
    ('annual_return', '年化收益', '%'),
    ('annual_volatility', '年化波动', '%'),
    ('max_drawdown', '最大回撤', '%'),
    ('current_drawdown', '本轮回撤', '%'),
    ('sharpe', '夏普', ''),
    ('sortino', '索提诺', ''),
    ('calmar', '卡玛', ''),
    ('ulcer_index', '溃疡指数', ''),
    ('upi', 'UPI', ''),
    ('return_drawdown_ratio', '收益回撤比', ''),
    ('win_rate', '胜率', '%'),
)

#: 基准相对块（按 fund_type 映射基准，缺失整块降级）
BENCHMARK_ROWS: Sequence[tuple] = (
    ('excess_return', '超额收益', '%', 'higher'),
    ('information_ratio', '信息比率', '', 'higher'),
    ('upside_capture', '上行捕获', '%', 'higher'),
    ('downside_capture', '下行捕获', '%', 'lower'),
)

#: 指数收益窗口（与 index_metrics._WINDOWS 同键同序）
INDEX_RETURN_ROWS: Sequence[tuple] = (
    ('m1', '近1月'),
    ('m3', '近3月'),
    ('ytd', '今年以来'),
    ('y1', '近1年'),
    ('y2', '近2年'),
    ('y3', '近3年'),
)


def _num(value: Any) -> Optional[float]:
    """Decimal / None → JSON 友好的 float / None；不把缺失伪装成 0。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _direction_flag(name: str) -> str:
    """指标方向（读权威表）→ ``higher`` / ``lower``。"""
    from app.services.fund_risk_ranking import SORTABLE_METRICS

    return 'higher' if SORTABLE_METRICS.get(name, True) else 'lower'


def _verdicts(values: Sequence[Optional[float]], direction: Optional[str]) -> List[Optional[str]]:
    """逐项判定：``best``（该行最优） / ``close``（离最优 ≤ 5%） / ``None``（不判）。

    有效值不足 2 个或方向缺失时一律不判 —— 拿 1 个数说「它最优」没有意义。
    """
    out: List[Optional[str]] = [None] * len(values)
    valid = [v for v in values if v is not None]
    if len(valid) < 2 or direction not in ('higher', 'lower'):
        return out
    best = max(valid) if direction == 'higher' else min(valid)
    scale = max(abs(v) for v in valid)
    tolerance = abs(scale) * CLOSE_RATIO
    # 并列最优（如两只「同值」）不选边：都标 close，不硬说其中一个是唯一最优
    tied_best = sum(1 for v in valid if v == best) > 1
    for i, value in enumerate(values):
        if value is None:
            continue
        if value == best:
            out[i] = 'close' if tied_best else 'best'
        elif abs(value - best) <= tolerance:
            out[i] = 'close'
    return out


def _table_row(
    key: str,
    label: str,
    unit: str,
    values: Sequence[Optional[float]],
    direction: Optional[str],
) -> Dict[str, Any]:
    return {
        'key': key,
        'label': label,
        'unit': unit,
        'direction': direction,
        'values': list(values),
        'verdict': _verdicts(values, direction),
    }


def _facts_row(key: str, label: str, values: Sequence[Any]) -> Dict[str, Any]:
    """文本类事实（成立日 / 公司 / 评级 …）：同属 table 行，但 ``verdict`` 恒为 null。

    刻意与数值行走同一种 layout —— 前端只有一份渲染器（``table`` / ``matrix`` 两种），
    为事实再开一个 layout 等于让前端长出第二套分支。
    """
    texts = ['—' if v is None or v == '' else str(v) for v in values]
    return {
        'key': key,
        'label': label,
        'unit': '',
        'direction': None,
        'values': texts,
        'verdict': [None] * len(texts),
    }


def _block(key: str, title: str, layout: str, **payload: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {'key': key, 'title': title, 'layout': layout}
    out.update(payload)
    return out


def _parse_symbols(raw: Any) -> List[str]:
    """逗号分隔（或序列）→ 去重保序的原始代码列表；空串忽略。"""
    if isinstance(raw, (list, tuple)):
        items = [str(x).strip() for x in raw]
    else:
        items = [part.strip() for part in str(raw or '').split(',')]
    out: List[str] = []
    for item in items:
        if item and item not in out:
            out.append(item)
    return out


def _check_limits(kind: str, symbols: Sequence[str]) -> None:
    low, high = LIMITS[kind]
    if len(symbols) < low:
        raise ValueError(f'至少需要 {low} 个{caption(kind)}才能对比，收到 {len(symbols)} 个')
    if len(symbols) > high:
        raise ValueError(f'「{kind}」最多对比 {high} 个，收到 {len(symbols)} 个')


def caption(kind: str) -> str:
    """品类的用户可读称呼（错误文案用，不铺在页面上）。"""
    return {'fund': '基金', 'index': '指数', 'manager': '基金经理'}.get(kind, kind)


def _normalized_points(trend: Optional[Dict[str, Any]]) -> List[List[Any]]:
    """把走势序列归一到起点 = 100（同区间起点同刻度，才比得出相对强弱）。"""
    if not trend:
        return []
    dates = trend.get('dates') or []
    values = trend.get('values') or []
    if len(dates) < 2 or len(dates) != len(values):
        return []
    base = None
    for value in values:
        if value is not None and float(value) > 0:
            base = float(value)
            break
    if base is None:
        return []
    return [[d, round(float(v) / base * 100, 2)] for d, v in zip(dates, values) if v is not None]


# ── 基金组装器 ───────────────────────────────────────────────────────────


def _fund_columns(db: Session, symbols: Sequence[str]) -> List[Dict[str, Any]]:
    """每一列 = 一只基金；``fund_type_id`` 随列带出（``basis`` 判定的权威来源）。"""
    from app.domains.funds.models import Fund

    columns: List[Dict[str, Any]] = []
    for raw in symbols:
        code = (raw or '').strip()
        fund = db.query(Fund).filter(Fund.fund_code == code).first()
        if fund is None:
            raise LookupError(f'基金不存在：{code}')
        fund_type = getattr(fund, 'fund_type', None)
        badges: List[str] = []
        type_label = getattr(fund_type, 'name', None)
        if type_label:
            badges.append(type_label)
        if fund.morningstar_rating:
            badges.append(f'晨星{int(fund.morningstar_rating)}星')
        columns.append(
            {
                # key 用**入参原样**：前端篮子里存的就是这个 token，回传它才能让
                # 「移除这一列」命中同一格（归一后的 code 只作展示 / 查询用）
                'key': raw,
                'name': fund.name,
                'code': code,
                'type_label': type_label,
                'badges': badges,
                'asset_type': 'fund',
                'fund_type_id': getattr(fund, 'fund_type_id', None),
            }
        )
    return columns


def _fund_safe(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """单块降级：组装失败只让该块变空，不拖垮整页对比。"""
    try:
        return fn(*args, **kwargs)
    except Exception:  # noqa: BLE001 — 块级降级是既定纪律（与 fund_compare 同款）
        return None


def _fund_perf(db: Session, code: str) -> Optional[Dict[str, Any]]:
    from app.services.fund_performance import build_fund_performance

    return _fund_safe(build_fund_performance, db, code)


def _fund_returns_block(perfs: Sequence[Optional[Dict[str, Any]]]) -> Dict[str, Any]:
    first = next((p for p in perfs if p and p.get('intervals')), None)
    if not first:
        return _block('returns', '区间收益', 'table', rows=[])
    rows = []
    for item in first['intervals']:
        key = item['key']
        values = []
        for perf in perfs:
            lookup = next((it for it in (perf or {}).get('intervals', []) if it['key'] == key), None)
            values.append(_num((lookup or {}).get('value')))
        rows.append(_table_row(f'ret_{key}', item['label'], '%', values, 'higher'))
    return _block('returns', '区间收益', 'table', rows=rows)


def _fund_snapshots(db: Session, symbols: Sequence[str]) -> List[Optional[Dict[str, Any]]]:
    from app.services.fund_compare import _risk_snapshot

    return [_risk_snapshot(db, code) for code in symbols]


def _fund_basis(columns: Sequence[Dict[str, Any]]) -> str:
    """同类（``fund_type_id`` 全等且已知）→ 可直比绝对值；否则只比分位（不下发优/接近）。"""
    types = [col.get('fund_type_id') for col in columns]
    if not types or any(t is None for t in types):
        return 'percentile'
    return 'absolute' if len(set(types)) == 1 else 'percentile'


def _fund_risk_block(snapshots: Sequence[Optional[Dict[str, Any]]], basis: str) -> Dict[str, Any]:
    rows = []
    for key, label, unit in RISK_ROWS:
        values = [_num(((s or {}).get('metrics') or {}).get(key)) for s in snapshots]
        direction = _direction_flag(key)
        row = _table_row(key, label, unit, values, direction)
        if basis != 'absolute':
            row['verdict'] = [None] * len(values)
        rows.append(row)
    return _block('risk', '风险与风险调整', 'table', rows=rows)


def _fund_benchmark_block(perfs: Sequence[Optional[Dict[str, Any]]]) -> Dict[str, Any]:
    names = [((p or {}).get('benchmark') or {}).get('name') for p in perfs]
    rows = []
    for key, label, unit, direction in BENCHMARK_ROWS:
        values = [_num(((p or {}).get('benchmark') or {}).get(key)) for p in perfs]
        rows.append(_table_row(key, label, unit, values, direction))
    return _block('benchmark', '相对业绩基准', 'table', rows=rows, benchmark_names=names)


def _fund_holdings_block(db: Session, symbols: Sequence[str]) -> Dict[str, Any]:
    from app.services.fund_holdings_detail import build_fund_holdings_detail

    details = [_fund_safe(build_fund_holdings_detail, db, code, holding_top_n=10) for code in symbols]
    positions: List[Optional[float]] = []
    top10: List[Optional[float]] = []
    top_rows: List[List[Any]] = []
    for item in details:
        top_rows.append(((item or {}).get('holdings') or {}).get('rows') or [])
    for code, rows in zip(symbols, top_rows):
        positions.append(_num(_fund_equity_position(db, code)))
        ratios = [_num(r.get('ratio')) for r in rows[:10]]
        ratios = [r for r in ratios if r is not None]
        top10.append(round(sum(ratios), 2) if ratios else None)
    table = [
        _table_row('equity_position', '股票仓位', '%', positions, None),
        _table_row('top10_concentration', '前十大集中度', '%', top10, None),
    ]
    # 前十大重仓并排：一行 = 一个名次、一列 = 一只基金（与其它表同一把尺子）。
    # 名次不足 10 的列给「—」，不补空行占位——「没披露这么多」是事实而不是 0。
    for rank in range(1, 11):
        texts = []
        for rows in top_rows:
            row = rows[rank - 1] if len(rows) >= rank else None
            if not row:
                texts.append(None)
                continue
            name = row.get('stock_name') or row.get('stock_code') or '—'
            ratio = _num(row.get('ratio'))
            texts.append(f'{name} {ratio:.2f}%' if ratio is not None else str(name))
        table.append(_facts_row(f'holding_{rank}', f'第{rank}大重仓', texts))
    return _block('holdings', '持仓与集中', 'table', rows=table)


def _fund_equity_position(db: Session, code: str) -> Optional[float]:
    from app.domains.funds.models import Fund

    fund = db.query(Fund).filter(Fund.fund_code == code).first()
    return getattr(fund, 'equity_position', None) if fund is not None else None


def _fund_fee_block(db: Session, symbols: Sequence[str]) -> Dict[str, Any]:
    from app.services.fund_fee_ledger import build_fee_ledger
    from app.services.fund_service import FundService

    costs: List[Optional[float]] = []
    balances: List[Optional[float]] = []
    for code in symbols:
        rates = _fund_safe(FundService.get_fund_fee_rates, db, code)
        ledger = _fund_safe(build_fee_ledger, db, code, rates) or {}
        costs.append(_num((ledger.get('annual_cost') or {}).get('total_annual_rate_pct')))
        balances.append(_num((ledger.get('ac_balance') or {}).get('balance_days')))
    rows = [
        _table_row('annual_cost', '年度持有成本', '%', costs, 'lower'),
        _table_row('ac_balance', 'A/C 平衡天数', '天', balances, None),
    ]
    return _block('fee', '费率', 'table', rows=rows)


def _fund_profile_block(db: Session, symbols: Sequence[str]) -> Dict[str, Any]:
    from app.services.fund_profile import build_fund_profile

    profiles = [_fund_safe(build_fund_profile, db, code, allow_backfill=False) for code in symbols]
    rows = [
        _facts_row('type', '类型', [(p or {}).get('fund_type') for p in profiles]),
        _facts_row('company', '基金公司', [(p or {}).get('company') for p in profiles]),
        _facts_row('create_time', '成立日', [(p or {}).get('create_time') for p in profiles]),
        _facts_row('scale', '规模（亿元）', [_num((p or {}).get('scale')) for p in profiles]),
        _facts_row('rating', '晨星评级', [(p or {}).get('morningstar_rating') for p in profiles]),
        _facts_row(
            'managers',
            '现任经理',
            [' / '.join(m.get('name') or '' for m in ((p or {}).get('managers') or [])) or None for p in profiles],
        ),
    ]
    return _block('profile', '基础资料', 'table', rows=rows)


def _fund_holdings_xirr(
    db: Session,
    symbols: Sequence[str],
    family_id: Optional[int],
    ledger_id: Optional[int],
    portfolio_id: Optional[int],
) -> Optional[Dict[str, Any]]:
    """「我的持有」块：登录且有持仓才出（沿用 fund_compare 的 XIRR 口径）。"""
    if family_id is None:
        return None
    from app.services.fund_compare import _scoped_xirr

    values = [
        _fund_safe(_scoped_xirr, db, code, family_id, ledger_id=ledger_id, portfolio_id=portfolio_id)
        for code in symbols
    ]
    numbers = [_num((v or {}).get('xirr')) for v in values]
    if all(n is None for n in numbers):
        return None
    row = _table_row('xirr', '持有年化 XIRR', '%', [None if n is None else round(n * 100, 2) for n in numbers], None)
    return _block('mine', '我的持有', 'table', rows=[row])


def _safe_blocks(builders: Sequence[Callable[[], Optional[Dict[str, Any]]]]) -> List[Dict[str, Any]]:
    """逐块组装：某块抛异常就跳过它（不拖垮整页），返回的那些保持原顺序。"""
    out: List[Dict[str, Any]] = []
    for build in builders:
        try:
            block = build()
        except Exception:  # noqa: BLE001 — 块级降级（既定纪律）
            logger.warning('产品对比：块组装失败，已跳过该块')
            continue
        if block:
            out.append(block)
    return out


def _assemble_fund(
    db: Session,
    symbols: Sequence[str],
    *,
    family_id: Optional[int],
    ledger_id: Optional[int],
    portfolio_id: Optional[int],
    range_key: str,
) -> Dict[str, Any]:
    columns = _fund_columns(db, symbols)
    perfs = [_fund_perf(db, code) for code in symbols]
    snapshots = _fund_snapshots(db, symbols)
    basis = _fund_basis(columns)
    blocks = _safe_blocks(
        [
            lambda: _fund_returns_block(perfs),
            lambda: _fund_risk_block(snapshots, basis),
            lambda: _fund_benchmark_block(perfs),
            lambda: _fund_holdings_block(db, symbols),
            lambda: _fund_fee_block(db, symbols),
            lambda: _fund_profile_block(db, symbols),
            lambda: _fund_holdings_xirr(db, symbols, family_id, ledger_id, portfolio_id),
        ]
    )
    caveats = list(CAVEATS)
    if basis != 'absolute':
        caveats.append('这几个基金不属于同一类型，绝对值不可直接比较（本页不下发优/接近判定）')
    trend = _fund_trend(db, symbols, range_key)
    return {
        'basis': basis,
        'columns': columns,
        'blocks': blocks,
        'trend': trend,
        'caveats': caveats,
        'sources': ['daily_worth', 'fund_risk_metrics', 'fund_holdings', 'fee_ratios', 'funds'],
        'as_of': _fund_as_of(perfs),
    }


def _fund_as_of(perfs: Sequence[Optional[Dict[str, Any]]]) -> Optional[str]:
    dates = [(p or {}).get('as_of') for p in perfs if (p or {}).get('as_of')]
    return max(dates) if dates else None


def _fund_trend(db: Session, symbols: Sequence[str], range_key: str) -> Dict[str, Any]:
    from app.services.product_trend import fetch_product_trend

    series = []
    for code in symbols:
        trend = _fund_safe(fetch_product_trend, db, code, 'fund', range_key)
        points = _normalized_points(trend)
        if points:
            series.append({'key': code, 'points': points})
    return {'range': range_key, 'windows': list(TREND_WINDOWS), 'series': series}


# ── 指数组装器 ───────────────────────────────────────────────────────────


def _index_columns(db: Session, symbols: Sequence[str]) -> List[Dict[str, Any]]:
    from app.domains.indices.models import IndexCatalog
    from app.services.index_profile import _bare_index_code

    columns: List[Dict[str, Any]] = []
    for raw in symbols:
        code = _bare_index_code(raw)
        row = db.query(IndexCatalog).filter(IndexCatalog.index_code == code).first() if code else None
        if row is None:
            raise LookupError(f'指数不存在：{raw}')
        columns.append(
            {
                'key': raw,
                'name': row.name,
                'code': code,
                'type_label': '指数',
                'badges': [],
                'asset_type': 'index',
            }
        )
    return columns


def _index_returns_block(db: Session, codes: Sequence[str]) -> Dict[str, Any]:
    from app.services.index_metrics import build_index_returns

    results = [_fund_safe(build_index_returns, db, code) for code in codes]
    rows = []
    for key, label in INDEX_RETURN_ROWS:
        values = [_num(((r or {}).get('returns') or {}).get(key)) for r in results]
        rows.append(_table_row(f'ret_{key}', label, '%', values, 'higher'))
    vols = [_num((r or {}).get('volatility_y1')) for r in results]
    rows.append(_table_row('volatility_y1', '近1年年化波动', '%', vols, 'lower'))
    return _block('returns', '区间收益', 'table', rows=rows)


def _index_valuation_block(db: Session, codes: Sequence[str]) -> Dict[str, Any]:
    from app.services.index_profile import build_index_profile

    profiles = [_fund_safe(build_index_profile, db, code) for code in codes]
    rows = [
        _table_row('pe', '市盈率 PE', '', [_num((p or {}).get('pe')) for p in profiles], 'lower'),
        _table_row(
            'pe_percentile', 'PE 历史分位', '%', [_num((p or {}).get('pe_percentile')) for p in profiles], 'lower'
        ),
        _table_row(
            'dividend_yield', '股息率', '%', [_num((p or {}).get('dividend_yield')) for p in profiles], 'higher'
        ),
    ]
    rows.extend(
        [
            _facts_row('publisher', '发布机构', [(p or {}).get('publisher_label') for p in profiles]),
            _facts_row('valuation_date', '估值日期', [(p or {}).get('valuation_date') for p in profiles]),
        ]
    )
    return _block('valuation', '估值', 'table', rows=rows)


def _index_weights_block(db: Session, codes: Sequence[str]) -> Dict[str, Any]:
    from app.services.index_metrics import build_index_weights

    results = [_fund_safe(build_index_weights, db, code) for code in codes]
    rows = [
        _table_row('top10_weight', '前十大权重合计', '%', [_num((r or {}).get('top10_weight')) for r in results], None),
        _table_row(
            'constituent_count',
            '成分股数',
            '只',
            [_num((r or {}).get('constituent_count')) for r in results],
            None,
        ),
    ]
    # 前十大权重并排：一行 = 一个名次、一列 = 一个指数（与其它表同一把尺子）。
    weights = [(r or {}).get('top10') or [] for r in results]
    for rank in range(1, 11):
        texts = []
        for items in weights:
            item = items[rank - 1] if len(items) >= rank else None
            if not item:
                texts.append(None)
                continue
            weight = _num(item.get('weight'))
            name = item.get('name') or item.get('code') or '—'
            texts.append(f'{name} {weight:.2f}%' if weight is not None else str(name))
        rows.append(_facts_row(f'weight_{rank}', f'第{rank}大权重', texts))
    return _block('weights', '成分与集中', 'table', rows=rows)


def _index_trend(db: Session, codes: Sequence[str], range_key: str) -> Dict[str, Any]:
    from app.services.product_trend import fetch_product_trend

    series = []
    for code in codes:
        trend = _fund_safe(fetch_product_trend, db, code, 'index', range_key)
        points = _normalized_points(trend)
        if points:
            series.append({'key': code, 'points': points})
    return {'range': range_key, 'windows': list(TREND_WINDOWS), 'series': series}


def _assemble_index(db: Session, symbols: Sequence[str], *, range_key: str, **_unused: Any) -> Dict[str, Any]:
    columns = _index_columns(db, symbols)
    codes = [col['key'] for col in columns]
    blocks = _safe_blocks(
        [
            lambda: _index_returns_block(db, codes),
            lambda: _index_valuation_block(db, codes),
            lambda: _index_weights_block(db, codes),
        ]
    )
    return {
        'basis': 'absolute',
        'columns': columns,
        'blocks': blocks,
        'trend': _index_trend(db, codes, range_key),
        'caveats': list(CAVEATS),
        'sources': ['index_daily', 'index_valuations', 'index_valuation_baselines', 'index_catalog'],
        'as_of': None,
    }


# ── 基金经理组装器 ────────────────────────────────────────────────────────


def _assemble_manager(db: Session, symbols: Sequence[str], **_unused: Any) -> Dict[str, Any]:
    from app.services.manager.manager_compare import build_manager_compare

    data = build_manager_compare(db, list(symbols))
    managers = data['managers']
    # 列 key 回填「入参 token」：manager 侧的入参可能是 `MGR_xxx` 也可能是裸码，
    # 前端篮子存的是它自己传的那个形态——回传原始 token，移除才命中同一格。
    from app.services.manager.manager_code import bare_manager_code

    token_by_code = {bare_manager_code(raw): raw for raw in symbols}
    columns = [
        {
            'key': token_by_code.get(m['mgr_code'], m['mgr_code']),
            'name': m['name'],
            'code': m['mgr_code'],
            'type_label': m.get('company') or '基金经理',
            'badges': [],
            'asset_type': 'manager',
        }
        for m in managers
    ]
    blocks = _safe_blocks(
        [
            lambda: _manager_identity_block(managers),
            lambda: _manager_risk_block(managers, data['comparison_basis']),
            lambda: _manager_style_block(managers),
            lambda: _manager_overlap_block(managers, data['overlaps']),
        ]
    )
    return {
        'basis': data['comparison_basis'],
        'columns': columns,
        'blocks': blocks,
        'trend': {'range': None, 'windows': list(TREND_WINDOWS), 'series': []},
        'caveats': list(data['caveats']),
        'sources': ['managers', 'fund_managers', 'fund_holdings', 'fund_risk_metrics'],
        'as_of': None,
    }


def _manager_identity_block(managers: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    rows = [
        _facts_row('company', '基金公司', [m.get('company') for m in managers]),
        _facts_row('scale', '在管规模', [(m.get('scale_display') or {}).get('text') for m in managers]),
        _facts_row('tenure', '从业年限', [(m.get('tenure_display') or {}).get('text') for m in managers]),
        _facts_row(
            'fund_count',
            '在管基金数',
            [f'{m.get("fund_count")} 只' if m.get('fund_count') else None for m in managers],
        ),
        _facts_row('representative', '代表作', [(m.get('representative') or {}).get('fund_name') for m in managers]),
    ]
    return _block('identity', '身份与代表作', 'table', rows=rows)


def _manager_risk_block(managers: Sequence[Dict[str, Any]], basis: str) -> Dict[str, Any]:
    rows = []
    for key, label, unit in RISK_ROWS:
        values = [_num(((m.get('risk') or {}).get('metrics') or {}).get(key)) for m in managers]
        direction = _direction_flag(key)
        row = _table_row(key, label, unit, values, direction)
        if basis != 'absolute':
            row['verdict'] = [None] * len(values)
        rows.append(row)
    return _block('risk', '代表作风险', 'table', rows=rows)


def _manager_style_block(managers: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    rows = [
        _facts_row(
            'style_dna',
            '风格 DNA',
            [' / '.join(lb.get('label', '') for lb in (m.get('style_labels') or [])) or None for m in managers],
        ),
        _facts_row('style_drift', '风格漂移', [_drift_text(m.get('style_drift')) for m in managers]),
    ]
    return _block('style', '风格', 'table', rows=rows)


def _drift_text(drift: Optional[Dict[str, Any]]) -> Optional[str]:
    if not drift or not drift.get('available'):
        return None
    head = f'{drift.get("first_dominant") or "—"} → {drift.get("latest_dominant") or "—"}'
    return f'{head}（切换 {drift.get("switch_count") or 0} 次）'


def _manager_overlap_block(managers: Sequence[Dict[str, Any]], overlaps: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    labels = [m['name'] for m in managers]
    codes = [m['mgr_code'] for m in managers]
    index = {code: i for i, code in enumerate(codes)}
    cells: List[List[Optional[float]]] = [[None] * len(codes) for _ in codes]
    for pair in overlaps:
        i = index.get(pair.get('mgr_code_a'))
        j = index.get(pair.get('mgr_code_b'))
        if i is None or j is None or not pair.get('available'):
            continue
        value = _num(pair.get('weighted_overlap'))
        cells[i][j] = value
        cells[j][i] = value
    return _block('overlap', '代表作重仓重叠（加权重叠 %）', 'matrix', labels=labels, cells=cells)


# ── 入口 ──────────────────────────────────────────────────────────────────

_ASSEMBLERS: Dict[str, Callable[..., Dict[str, Any]]] = {
    'fund': _assemble_fund,
    'index': _assemble_index,
    'manager': _assemble_manager,
}


def build_compare(
    db: Session,
    kind: str,
    raw_symbols: Any,
    *,
    family_id: Optional[int] = None,
    ledger_id: Optional[int] = None,
    portfolio_id: Optional[int] = None,
    range_key: str = '1Y',
) -> Dict[str, Any]:
    """统一的「行 × 列」对比信封。

    Args:
        db: 路由会话（跨域按表路由）。
        kind: ``fund`` / ``index`` / ``manager``。
        raw_symbols: 逗号分隔的标的关键字（或序列）。
        family_id: 家庭 ID（仅「我的持有」块用；None 时该块不出现）。
        ledger_id / portfolio_id: 三级作用域（互斥，由视图层校验）。
        range_key: 走势区间档（``1M/3M/6M/1Y/3Y/5Y``）。

    Raises:
        ValueError: 品类非法 / 人数越界 / 区间档非法 → 视图转 400。
        LookupError: 某个标的查无此码 → 视图转 404。
    """
    from app.services.product_trend import RANGE_DAYS

    normalized_kind = (kind or '').strip().lower()
    if normalized_kind not in KINDS:
        raise ValueError(f'type 仅支持 {" / ".join(KINDS)}，收到 {kind!r}')
    range_upper = (range_key or '1Y').strip().upper()
    if range_upper == 'ALL':
        range_upper = '5Y'  # 前端「成立以来」档：最长可用窗口（序列起点即成立以来）
    if range_upper not in RANGE_DAYS:
        raise ValueError(f'range 仅支持 {"/".join(RANGE_DAYS)} / ALL，收到 {range_key!r}')

    symbols = _parse_symbols(raw_symbols)
    _check_limits(normalized_kind, symbols)

    assembler = _ASSEMBLERS[normalized_kind]
    payload = assembler(
        db,
        symbols,
        family_id=family_id,
        ledger_id=ledger_id,
        portfolio_id=portfolio_id,
        range_key=range_upper,
    )
    low, high = LIMITS[normalized_kind]
    for col in payload.get('columns') or []:
        col.pop('fund_type_id', None)
    return {
        'kind': normalized_kind,
        'range': range_upper,
        'limits': {'min': low, 'max': high, 'type': normalized_kind},
        'disclaimer': DISCLAIMER,
        **payload,
    }


__all__ = ['build_compare', 'KINDS', 'LIMITS', 'CLOSE_RATIO', 'DISCLAIMER']
