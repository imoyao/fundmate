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

from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from loguru import logger
from sqlalchemy.orm import Session

from app.services.product.product_compare_helpers import (
    CLOSE_RATIO,
    RISK_ROWS,
    verdicts,
)
from app.services.product.product_compare_helpers import block as _block
from app.services.product.product_compare_helpers import direction_flag as _direction_flag
from app.services.product.product_compare_helpers import facts_row as _facts_row
from app.services.product.product_compare_helpers import normalized_points as _normalized_points  # noqa: F401
from app.services.product.product_compare_helpers import num as _num
from app.services.product.product_compare_helpers import safe_blocks as _safe_blocks
from app.services.product.product_compare_helpers import table_row as _table_row
from app.services.product.product_compare_helpers import trend_block as _trend_block
from app.services.product.product_compare_manager import assemble_manager as _assemble_manager

#: 测试与既有调用点读 `pc._verdicts` / `pc._normalized_points`；实现已下沉到 helpers 纯函数模块
_verdicts = verdicts

#: 支持的对比品类（与视图 ``type`` 参数同名）
KINDS = ('fund', 'index', 'manager')

#: 各品类的人数上下限：后端是最终闸门，前端只做提前禁用
LIMITS: Dict[str, tuple] = {'fund': (2, 5), 'index': (2, 5), 'manager': (2, 4)}

DISCLAIMER = '客观参考，非投资建议'

CAVEATS = (
    '「—」表示该项缺数据、样本不足或算不出，不是 0',
    '逐项标记只表示该指标数值的优劣方向，不做总分、不排序、不构成买卖建议',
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


# ── 基金组装器 ───────────────────────────────────────────────────────────


def _fund_columns(db: Session, symbols: Sequence[str]) -> List[Dict[str, Any]]:
    """每一列 = 一只基金；``fund_type_id`` 随列带出（``basis`` 判定的权威来源）。

    一次 IN + join FundType 取齐全部列（旧实现逐只查 Fund + lazy load 类型，
    4 只 = 8 条 SQL，且持仓块又重复查一遍 Fund 取股票仓位）。
    """
    from app.domains.funds.models import Fund, FundType

    codes = [(raw or '').strip() for raw in symbols]
    by_code = {
        fund.fund_code: (fund, type_name)
        for fund, type_name in (
            db.query(Fund, FundType.name)
            .outerjoin(FundType, Fund.fund_type_id == FundType.id)
            .filter(Fund.fund_code.in_(codes))
            .all()
        )
    }
    columns: List[Dict[str, Any]] = []
    for raw, code in zip(symbols, codes):
        entry = by_code.get(code)
        if entry is None:
            raise LookupError(f'基金不存在：{code}')
        fund, type_label = entry
        badges: List[str] = []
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
                # 顺带带出股票仓位，供持仓块复用（避免再逐只查一次 Fund）
                'equity_position': getattr(fund, 'equity_position', None),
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
    from app.services.fund.fund_performance import build_fund_performance

    return _fund_safe(build_fund_performance, db, code)


def _fund_returns_block(perfs: Sequence[Optional[Dict[str, Any]]], *, judge: bool = True) -> Dict[str, Any]:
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
        rows.append(_table_row(f'ret_{key}', item['label'], '%', values, 'higher', judge=judge))
    return _block('returns', '区间收益', 'table', rows=rows)


def _fund_snapshots(db: Session, symbols: Sequence[str]) -> List[Optional[Dict[str, Any]]]:
    from app.services.fund.fund_compare import _risk_snapshot

    return [_risk_snapshot(db, code) for code in symbols]


def _fund_basis(columns: Sequence[Dict[str, Any]]) -> str:
    """同类（``fund_type_id`` 全等且已知）→ 可直比绝对值；否则只比分位（不下发优/接近）。"""
    types = [col.get('fund_type_id') for col in columns]
    if not types or any(t is None for t in types):
        return 'percentile'
    return 'absolute' if len(set(types)) == 1 else 'percentile'


def _fund_risk_block(
    snapshots: Sequence[Optional[Dict[str, Any]]],
    basis: str,
    *,
    symbols: Sequence[str] = (),
    percentiles: Optional[Dict[str, Dict[str, float]]] = None,
) -> Dict[str, Any]:
    """风险块：同类直比绝对值；跨类改看同类分位（越大越好，样本不足给「—」）。

    分位态的 `values` 恒为「同类分位」，优/接近也只判分位；`reference_values`
    附指标绝对值（「实际 …」）供参考，**不参与判优**——避免「回撤 61.3% 优」
    被读成回撤幅度本身。行名由 `compare_on='percentile'` 带出「同类分位」标签。
    """
    rows = []
    pcts = percentiles or {}
    for key, label, unit in RISK_ROWS:
        if basis == 'percentile':
            values = [_fund_pct(pcts, code, key) for code in symbols]
            row = _table_row(key, label, '%', values, 'higher')
            row['reference_values'] = [
                _reference_text(_num(((s or {}).get('metrics') or {}).get(key)), unit) for s in snapshots
            ]
            rows.append(row)
        else:
            values = [_num(((s or {}).get('metrics') or {}).get(key)) for s in snapshots]
            rows.append(_table_row(key, label, unit, values, _direction_flag(key)))
    if basis == 'percentile':
        return _block(
            'risk',
            '风险与同类分位',
            'table',
            rows=rows,
            compare_on='percentile',
            caveats=[
                '跨基金类型时不直比绝对值：被比较与判「优」的是同类分位（行名旁标「同类分位」，次行「实际 …」为绝对值仅作参考，越大越好）',
                '「优」指本次对比中分位最高，不代表同类表现优秀；同类样本不足的指标分位给「—」，不是 0',
            ],
        )
    return _block('risk', '风险与风险调整', 'table', rows=rows)


def _reference_text(value: Optional[float], unit: Optional[str]) -> Optional[str]:
    """绝对值的参考行文案（与分位主行区分，不参与判优，统一两位小数）。"""
    return None if value is None else f'{float(value):.2f}{unit or ""}'


def _fund_pct(percentiles: Dict[str, Dict[str, float]], code: str, metric: str) -> Optional[float]:
    value = (percentiles.get(code) or {}).get(metric)
    return None if value is None else round(float(value), 1)


def _fund_benchmark_block(perfs: Sequence[Optional[Dict[str, Any]]], *, judge: bool = True) -> Dict[str, Any]:
    names = [((p or {}).get('benchmark') or {}).get('name') for p in perfs]
    rows = []
    for key, label, unit, direction in BENCHMARK_ROWS:
        values = [_num(((p or {}).get('benchmark') or {}).get(key)) for p in perfs]
        rows.append(_table_row(key, label, unit, values, direction, judge=judge))
    return _block('benchmark', '相对业绩基准', 'table', rows=rows, benchmark_names=names)


def _fund_holdings_block(
    db: Session,
    symbols: Sequence[str],
    equity_positions: Optional[Mapping[str, Optional[float]]] = None,
) -> Dict[str, Any]:
    from app.services.fund.fund_holdings_detail import build_fund_holdings_detail

    details = [_fund_safe(build_fund_holdings_detail, db, code, holding_top_n=10) for code in symbols]
    positions: List[Optional[float]] = []
    top10: List[Optional[float]] = []
    top_rows: List[List[Any]] = []
    for item in details:
        top_rows.append(((item or {}).get('holdings') or {}).get('rows') or [])
    for code, rows in zip(symbols, top_rows):
        if equity_positions is not None:
            positions.append(_num(equity_positions.get(code)))
        else:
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
        cells = [_holding_cell(rows[rank - 1] if len(rows) >= rank else None) for rows in top_rows]
        facts = _facts_row(f'holding_{rank}', f'第{rank}大重仓', [c[0] for c in cells])
        facts['cell_parts'] = [c[1] for c in cells]
        table.append(facts)
    return _block('holdings', '持仓与集中', 'table', rows=table)


def _holding_cell(row: Optional[Dict[str, Any]]) -> tuple:
    """单只重仓股 → (兼容纯文本, 富文本单元格含裸码链接)。"""
    if not row:
        return None, None
    name = row.get('stock_name') or row.get('stock_code') or '—'
    code = str(row.get('stock_code') or '').strip()
    ratio = _num(row.get('ratio'))
    sub = f'{ratio:.2f}%' if ratio is not None else None
    return (
        f'{name} {sub}' if sub else str(name),
        {
            'label': str(name),
            'sub': sub,
            # 裸码下发，站内个股路由规则收口在前端 stockDetailRoute
            'link': {'asset_type': 'stock', 'symbol': code} if code else None,
        },
    )


def _fund_equity_position(db: Session, code: str) -> Optional[float]:
    from app.domains.funds.models import Fund

    fund = db.query(Fund).filter(Fund.fund_code == code).first()
    return getattr(fund, 'equity_position', None) if fund is not None else None


def _fund_fee_block(db: Session, symbols: Sequence[str], *, judge: bool = True) -> Dict[str, Any]:
    from app.services.fund.fund_fee_ledger import build_fee_ledger
    from app.services.fund.fund_service import FundService

    costs: List[Optional[float]] = []
    balances: List[Optional[float]] = []
    reasons: List[str] = []
    for code in symbols:
        rates = _fund_safe(FundService.get_fund_fee_rates, db, code)
        ledger = _fund_safe(build_fee_ledger, db, code, rates) or {}
        costs.append(_num((ledger.get('annual_cost') or {}).get('total_annual_rate_pct')))
        ac = ledger.get('ac_balance') or {}
        balances.append(_num(ac.get('balance_days')))
        if ac.get('reason'):
            reasons.append(ac['reason'])
    balance_row = _table_row('ac_balance', 'A/C 平衡天数', '天', balances, None)
    if reasons:
        # 缺数原因挂行标签问号：与详情页 DiagnosisFeePanel 同源，不铺页面正文
        balance_row['tip'] = (
            reasons[0] if len(set(reasons)) == 1 else '按标准申购费率与销售服务费年率计算；缺任一费率时无法测算'
        )
    rows = [
        _table_row('annual_cost', '年度持有成本', '%', costs, 'lower', judge=judge),
        balance_row,
    ]
    return _block('fee', '费率', 'table', rows=rows)


def _fund_profile_block(db: Session, symbols: Sequence[str]) -> Dict[str, Any]:
    from app.services.fund.fund_profile import build_fund_profile

    profiles = [_fund_safe(build_fund_profile, db, code, allow_backfill=False) for code in symbols]
    cells = [_manager_cell(p) for p in profiles]
    managers_row = _facts_row('managers', '现任经理', [c[0] for c in cells])
    managers_row['cell_parts'] = [c[1] for c in cells]
    rows = [
        _facts_row('type', '类型', [(p or {}).get('fund_type') for p in profiles]),
        _facts_row('company', '基金公司', [(p or {}).get('company') for p in profiles]),
        _facts_row('create_time', '成立日', [(p or {}).get('create_time') for p in profiles]),
        _facts_row('scale', '规模（亿元）', [_num((p or {}).get('scale')) for p in profiles]),
        _facts_row('rating', '晨星评级', [(p or {}).get('morningstar_rating') for p in profiles]),
        managers_row,
    ]
    return _block('profile', '基础资料', 'table', rows=rows)


def _manager_cell(profile: Optional[Dict[str, Any]]) -> tuple:
    """单只基金的现任经理 → (兼容纯文本, 每位经理可点的新标签页内链片段)。"""
    from app.services.common.manager_symbol import manager_symbol

    items = []
    for m in (profile or {}).get('managers') or []:
        symbol = manager_symbol(m.get('mgr_code'))
        items.append(
            {
                'label': m.get('name') or '',
                'link': {'asset_type': 'manager', 'symbol': symbol} if symbol else None,
            }
        )
    text = ' / '.join(i['label'] for i in items if i['label']) or None
    return text, ({'items': items} if items else None)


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
    from app.services.fund.fund_compare import _scoped_xirr

    values = [
        _fund_safe(_scoped_xirr, db, code, family_id, ledger_id=ledger_id, portfolio_id=portfolio_id)
        for code in symbols
    ]
    numbers = [_num((v or {}).get('xirr')) for v in values]
    if all(n is None for n in numbers):
        return None
    row = _table_row('xirr', '持有年化 XIRR', '%', [None if n is None else round(n * 100, 2) for n in numbers], None)
    return _block('mine', '我的持有', 'table', rows=[row])


def _assemble_fund(
    db: Session,
    symbols: Sequence[str],
    *,
    family_id: Optional[int],
    ledger_id: Optional[int],
    portfolio_id: Optional[int],
    range_key: str,
) -> Dict[str, Any]:
    # 冷基金按需回填接线（#4305，回填服务本体在 #4308）：缺风险快照的标的丢后台补，
    # 本次照常返回已有数据（首屏不等上游）；pending 列 key 随信封下发，
    # 前端据此对缺数格做骨架屏 + 局部轮询。回填服务未落地时出口为 None → 无 pending。
    pending_keys: List[str] = []
    from app.services.fund import ensure_fund_metrics_for  # noqa: PLC0415 — R9 公共出口

    if ensure_fund_metrics_for is not None:
        try:
            pending_codes = set(ensure_fund_metrics_for(db, list(symbols)) or [])
            pending_keys = [raw for raw in symbols if (raw or '').strip() in pending_codes]
        except Exception:  # noqa: BLE001 — 按需回填是加分项，判定失败不影响主流程
            pass

    columns = _fund_columns(db, symbols)
    perfs = [_fund_perf(db, code) for code in symbols]
    snapshots = _fund_snapshots(db, symbols)
    basis = _fund_basis(columns)
    judge = basis == 'absolute'
    percentiles: Dict[str, Dict[str, float]] = {}
    if not judge:
        try:
            from app.services.fund.fund_risk_ranking import peer_percentiles_for

            percentiles = peer_percentiles_for(db, symbols)
        except Exception:  # noqa: BLE001 — 分位是加分项，失败时风险块降级为「—」
            logger.warning('产品对比：同类分位计算失败，风险块降级')
    blocks = _safe_blocks(
        [
            lambda: _fund_returns_block(perfs, judge=judge),
            lambda: _fund_risk_block(snapshots, basis, symbols=symbols, percentiles=percentiles),
            lambda: _fund_benchmark_block(perfs, judge=judge),
            lambda: _fund_holdings_block(db, symbols, {col['code']: col.get('equity_position') for col in columns}),
            lambda: _fund_fee_block(db, symbols, judge=judge),
            lambda: _fund_profile_block(db, symbols),
            lambda: _fund_holdings_xirr(db, symbols, family_id, ledger_id, portfolio_id),
        ]
    )
    caveats = list(CAVEATS)
    if range_key == 'ALL':
        # 全历史优先在线补全，但失败时只能展示本地可用段——把「可能是半段历史」说出来，
        # 而不是让用户以为曲线起点就是基金成立日。
        caveats.append('「全部」按可用历史展示；本地历史不足且在线取数失败时，曲线起点可能晚于成立日')
    if basis != 'absolute':
        caveats.append('这几个基金不属于同一类型：风险指标改看同类分位，其余块仍展示绝对值供参考、但不标「优 / 接近」')
    trend = _fund_trend(db, symbols, range_key)
    return {
        'basis': basis,
        'columns': columns,
        'blocks': blocks,
        'trend': trend,
        'caveats': caveats,
        'sources': ['daily_worth', 'fund_risk_metrics', 'fund_holdings', 'fee_ratios', 'funds'],
        'as_of': _fund_as_of(perfs),
        # 本轮派发后台回填的列 key（#4305）：出数后随下次响应消失；无 pending 时为空表
        'pending_keys': pending_keys,
    }


def _fund_as_of(perfs: Sequence[Optional[Dict[str, Any]]]) -> Optional[str]:
    dates = [(p or {}).get('as_of') for p in perfs if (p or {}).get('as_of')]
    return max(dates) if dates else None


def _fund_trend(db: Session, symbols: Sequence[str], range_key: str) -> Dict[str, Any]:
    from app.services.product import product_compare_trend

    series = []
    for code in symbols:
        points = _fund_safe(product_compare_trend.points_for, db, code, 'fund', range_key) or []
        if points:
            series.append({'key': code, 'points': points})
    return _trend_block(range_key, series, '所选基金缺少可用净值序列，暂无法画走势')


# ── 指数组装器 ───────────────────────────────────────────────────────────


def _index_columns(db: Session, symbols: Sequence[str]) -> List[Dict[str, Any]]:
    from app.domains.indices.models import IndexCatalog
    from app.services.index.index_profile import _bare_index_code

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
    from app.services.index.index_metrics import build_index_returns

    results = [_fund_safe(build_index_returns, db, code) for code in codes]
    rows = []
    for key, label in INDEX_RETURN_ROWS:
        values = [_num(((r or {}).get('returns') or {}).get(key)) for r in results]
        rows.append(_table_row(f'ret_{key}', label, '%', values, 'higher'))
    vols = [_num((r or {}).get('volatility_y1')) for r in results]
    rows.append(_table_row('volatility_y1', '近1年年化波动', '%', vols, 'lower'))
    return _block('returns', '区间收益', 'table', rows=rows)


def _index_valuation_block(db: Session, codes: Sequence[str]) -> Dict[str, Any]:
    from app.services.index.index_profile import build_index_profile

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
    from app.services.index.index_metrics import build_index_weights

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
        texts: List[Any] = []
        parts: List[Optional[Dict[str, Any]]] = []
        for items in weights:
            item = items[rank - 1] if len(items) >= rank else None
            if not item:
                texts.append(None)
                parts.append(None)
                continue
            weight = _num(item.get('weight'))
            name = item.get('name') or item.get('code') or '—'
            code = str(item.get('code') or '').strip()
            sub = f'{weight:.2f}%' if weight is not None else None
            texts.append(f'{name} {sub}' if sub else str(name))
            parts.append(
                {
                    'label': str(name),
                    'sub': sub,
                    'link': {'asset_type': 'stock', 'symbol': code} if code else None,
                }
            )
        facts = _facts_row(f'weight_{rank}', f'第{rank}大权重', texts)
        facts['cell_parts'] = parts
        rows.append(facts)
    return _block('weights', '成分与集中', 'table', rows=rows)


def _index_trend(db: Session, codes: Sequence[str], range_key: str) -> Dict[str, Any]:
    from app.services.product import product_compare_trend

    series = []
    for code in codes:
        points = _fund_safe(product_compare_trend.points_for, db, code, 'index', range_key) or []
        if points:
            series.append({'key': code, 'points': points})
    return _trend_block(range_key, series, '所选指数缺少可用日线，暂无法画走势')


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
    caveats = list(CAVEATS)
    if range_key == 'ALL':
        caveats.append('「全部」按库内可用日线展示；无日线或历史不足时，曲线起点可能晚于指数发布日')
    return {
        'basis': 'absolute',
        'columns': columns,
        'blocks': blocks,
        'trend': _index_trend(db, codes, range_key),
        'caveats': caveats,
        'sources': ['index_daily', 'index_valuations', 'index_valuation_baselines', 'index_catalog'],
        'as_of': None,
    }


# ── 基金经理组装器 ────────────────────────────────────────────────────────


# ── 入口 ──────────────────────────────────────────────────────────────────

_ASSEMBLERS: Dict[str, Callable[..., Dict[str, Any]]] = {
    'fund': _assemble_fund,
    'index': _assemble_index,
    'manager': _assemble_manager,
}


def _validate_args(kind: str, raw_symbols: Any, range_key: str) -> tuple:
    """品类 / 区间 / 人数闸门（整页与增量走势共用，避免两套口径漂移）。"""
    from app.services.product.product_trend import RANGE_DAYS

    normalized_kind = (kind or '').strip().lower()
    if normalized_kind not in KINDS:
        raise ValueError(f'type 仅支持 {" / ".join(KINDS)}，收到 {kind!r}')
    range_upper = (range_key or '1Y').strip().upper()
    # ``ALL`` = 全历史档（§10.2）：原样下发，走势走 ``product_compare_trend`` 的
    # 全历史分支（基金可在线补全、不落库）；不再映射成 5Y——那会让「全部」名不副实。
    if range_upper != 'ALL' and range_upper not in RANGE_DAYS:
        raise ValueError(f'range 仅支持 {"/".join(RANGE_DAYS)} / ALL，收到 {range_key!r}')
    symbols = _parse_symbols(raw_symbols)
    _check_limits(normalized_kind, symbols)
    return normalized_kind, range_upper, symbols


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
        range_key: 走势区间档（``1M/3M/6M/1Y/3Y/5Y`` 或 ``ALL`` 全历史）。

    Raises:
        ValueError: 品类非法 / 人数越界 / 区间档非法 → 视图转 400。
        LookupError: 某个标的查无此码 → 视图转 404。
    """
    normalized_kind, range_upper, symbols = _validate_args(kind, raw_symbols, range_key)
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


def build_compare_trend(
    db: Session,
    kind: str,
    raw_symbols: Any,
    *,
    range_key: str = '1Y',
) -> Dict[str, Any]:
    """只重算走势（切换区间时局部更新，不重建表格、不整页换骨架）。

    与 :func:`build_compare` 共用 ``_validate_args`` 与各品类 ``_*_trend``，
    保证同一区间的曲线与整页请求逐点一致；``caveat`` 为该区间需追加的口径提示。
    """
    from app.services.product.product_compare_manager import build_manager_trend

    normalized_kind, range_upper, symbols = _validate_args(kind, raw_symbols, range_key)
    caveat: Optional[str] = None
    if normalized_kind == 'fund':
        _fund_columns(db, symbols)  # 非法标的照旧 404
        trend = _fund_trend(db, symbols, range_upper)
        if range_upper == 'ALL':
            caveat = '「全部」按可用历史展示；本地历史不足且在线取数失败时，曲线起点可能晚于成立日'
    elif normalized_kind == 'index':
        columns = _index_columns(db, symbols)
        trend = _index_trend(db, [c['key'] for c in columns], range_upper)
        if range_upper == 'ALL':
            caveat = '「全部」按库内可用日线展示；无日线或历史不足时，曲线起点可能晚于指数发布日'
    else:
        trend = build_manager_trend(db, symbols, range_upper)
        if range_upper == 'ALL':
            caveat = '「全部」以代表作可用历史展示；缺失段不代表经理任职业绩的起点'
    return {'kind': normalized_kind, 'range': range_upper, 'trend': trend, 'caveat': caveat}


__all__ = ['build_compare', 'build_compare_trend', 'KINDS', 'LIMITS', 'CLOSE_RATIO', 'DISCLAIMER']
