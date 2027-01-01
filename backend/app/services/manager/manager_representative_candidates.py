# -*- coding: utf-8 -*-
"""代表作候选的批量取数（在任任期 + 类型 + 共管 + 任期年化）。

## 为什么拆成独立模块

旧的 `_candidates` 对每只候选基金发 2 条净值点查（`_annualized`），一位经理 42 只 =
84 条 SQL；基金详情页按经理逐个算、对比页串起 6 位经理时实测 27.6 秒（N+1）。
现改为 `_candidates_multi` 一次 IN 取齐基金 / 任期 / 共管，再用 `_annualized_many`
把全部候选的「首末两个净值点」收成一条 `WITH c(...) AS (VALUES ...)` CTE——
每行仍是 `daily_worth(fund_code, date)` 唯一索引点查，SQL 数从 2N 降到 1。

**挑选规则不在这里**——只在 `services/manager/representative_fund.select_representative`
一份；本模块只负责把候选行凑齐，返回给它。
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.manager.representative_fund import MIN_REPRESENTATIVE_DAYS

#: 单条 CTE 最多携带多少个 (fund_code, start, stop) 三元组。
#: 3 params/行 + 每行 6 个相关子查询，80 行 ≈ 240 个绑定参数（远低于 SQLite 999 上限），
#: 同时把查询条数与单条耗时压在可接受范围（批量输入通常 1~6 位经理 × ≤42 只）。
_ANNUALIZED_BATCH_SIZE = 80

#: 非权益类类型名（与 `services/advisor/advisor_comparison._EXCLUDED_FUND_TYPE_NAMES` 同口径）。
#: 「混合型」刻意不在列：库里无偏股/偏债二级分类，混合型统一归权益类。
_NON_EQUITY_PREFIXES = ('货币型', '债券型')


def is_equity_type(name: Optional[str]) -> Optional[bool]:
    """类型名 → 是否权益类；名称未知返回 ``None``（不猜，视作未知档参与）。"""
    label = (name or '').strip()
    if not label:
        return None
    return not any(label.startswith(prefix) for prefix in _NON_EQUITY_PREFIXES)


def _coerce_date(value: Any) -> Optional[date]:
    """原始 SQL 返回的日期：SQLite 是 ISO 字符串，其它驱动可能是 date。"""
    if value is None or isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _spec_key(code: Any, start: Any, stop: Any) -> Optional[Tuple[str, date, date]]:
    """把 SQL 回传的 (code, start_d, stop_d) 还原成 `_annualized_many` 的入参键。"""
    start_d = _coerce_date(start)
    stop_d = _coerce_date(stop)
    if start_d is None or stop_d is None:
        return None
    return (str(code), start_d, stop_d)


def _annualized_chunk_sql(chunk: List[Tuple[str, date, date]]) -> Tuple[Any, Dict[str, Any]]:
    """给一批 (fund_code, start, stop) 构造一条 CTE + 首末净值点查 SQL。

    每行用 6 个相关子查询分别取首末的 date / acc_nav / unit_nav（每行仍是唯一索引
    点查）；SQL 直接用裸表名 `daily_worth`，日期按 ISO 文本比较，与 SQLite 存储格式一致。
    """
    params: Dict[str, Any] = {}
    values_sql: List[str] = []
    for i, (code, start, stop) in enumerate(chunk):
        params[f'c{i}'] = code
        params[f'd{i}'] = start.isoformat()
        params[f'e{i}'] = stop.isoformat()
        values_sql.append(f'(:c{i}, :d{i}, :e{i})')
    sql = text(
        'WITH c(fund_code, start_d, stop_d) AS (VALUES ' + ','.join(values_sql) + ') '
        'SELECT c.fund_code AS code, c.start_d AS start_d, c.stop_d AS stop_d, '
        '(SELECT date FROM daily_worth WHERE fund_code = c.fund_code '
        '  AND date >= c.start_d ORDER BY date ASC LIMIT 1) AS lo_date, '
        '(SELECT acc_nav FROM daily_worth WHERE fund_code = c.fund_code '
        '  AND date >= c.start_d ORDER BY date ASC LIMIT 1) AS lo_acc, '
        '(SELECT unit_nav FROM daily_worth WHERE fund_code = c.fund_code '
        '  AND date >= c.start_d ORDER BY date ASC LIMIT 1) AS lo_unit, '
        '(SELECT date FROM daily_worth WHERE fund_code = c.fund_code '
        '  AND date <= c.stop_d ORDER BY date DESC LIMIT 1) AS hi_date, '
        '(SELECT acc_nav FROM daily_worth WHERE fund_code = c.fund_code '
        '  AND date <= c.stop_d ORDER BY date DESC LIMIT 1) AS hi_acc, '
        '(SELECT unit_nav FROM daily_worth WHERE fund_code = c.fund_code '
        '  AND date <= c.stop_d ORDER BY date DESC LIMIT 1) AS hi_unit '
        'FROM c'
    )
    return sql, params


def _annualized_from_row(row: Any) -> Optional[float]:
    """由 CTE 行算任期年化；净值缺失 / 覆盖天数 ≤ 0 返回 ``None``（不编数）。"""
    lo_date = _coerce_date(row.lo_date)
    hi_date = _coerce_date(row.hi_date)
    if lo_date is None or hi_date is None or lo_date >= hi_date:
        return None
    # 首末任一点 acc_nav 缺失就整体退回 unit_nav——两端口径必须一致，混用会把
    # 「累计净值涨了」和「单位净值跌了」拼成一个不存在的年化。
    if row.lo_acc is not None and row.hi_acc is not None:
        from_nav, to_nav = row.lo_acc, row.hi_acc
    else:
        from_nav, to_nav = row.lo_unit, row.hi_unit
    if from_nav is None or to_nav is None or float(from_nav) <= 0:
        return None
    days = (hi_date - lo_date).days
    if days <= 0:
        return None
    value = (float(to_nav) / float(from_nav)) ** (365.0 / days) - 1.0
    return round(value, 6) if value == value and abs(value) != float('inf') else None


def _annualized_many(
    db: Session,
    specs: List[Tuple[str, date, date]],
) -> Dict[Tuple[str, date, date], Optional[float]]:
    """批量任期年化：``[(fund_code, start, stop)]`` → ``{(fund_code, start, stop): 年化小数}``。

    逐条口径与 :func:`_annualized` 一致：首点 = ``date >= start`` 的首条净值、
    末点 = ``date <= stop`` 的末条净值；覆盖天数用**实际取到的首末净值日**之差
    （任期首尾常落在非交易日）。
    """
    unique_specs = sorted(set(specs), key=lambda s: (s[0], s[1], s[2]))
    if not unique_specs:
        return {}
    out: Dict[Tuple[str, date, date], Optional[float]] = {}
    for offset in range(0, len(unique_specs), _ANNUALIZED_BATCH_SIZE):
        chunk = unique_specs[offset : offset + _ANNUALIZED_BATCH_SIZE]
        sql, params = _annualized_chunk_sql(chunk)
        for row in db.execute(sql, params):
            key = _spec_key(row.code, row.start_d, row.stop_d)
            if key is not None:
                out[key] = _annualized_from_row(row)
    return out


def _annualized(db: Session, fund_code: str, start: date, end: Optional[date], base: date) -> Optional[float]:
    """单只任期年化：``(末/首)^(365/覆盖天数) − 1``，只取首末两个净值点。"""
    stop = end or base
    return _annualized_many(db, [(fund_code, start, stop)]).get((fund_code, start, stop))


def _co_managed(db: Session, fund_ids: List[int], base: date) -> Dict[int, bool]:
    """每只基金在基准日是否有 >1 位经理在任（共管）。"""
    from app.domains.funds.models import ManagerTenure  # noqa: PLC0415

    if not fund_ids:
        return {}
    rows = (
        db.query(ManagerTenure.fund_id, ManagerTenure.mgr_id)
        .filter(ManagerTenure.fund_id.in_(fund_ids), ManagerTenure.end_date.is_(None))
        .distinct()
        .all()
    )
    counts: Dict[int, int] = {}
    for fund_id, mgr_id in rows:
        counts[fund_id] = counts.get(fund_id, 0) + 1
    return {fid: counts.get(fid, 0) > 1 for fid in fund_ids}


def _load_relations(db: Session, ids: List[int]) -> Dict[int, List[Any]]:
    """一次 IN 取多位经理的「基金 × 类型」关联，按 ``mgr_id`` 分组（组内基金码升序）。"""
    from app.domains.funds.models import Fund, FundManager, FundType, FundVariety  # noqa: PLC0415

    rels = (
        db.query(
            FundManager.mgr_id,
            Fund.id,
            Fund.fund_code,
            Fund.name,
            FundManager.is_classic,
            FundType.name,
            FundVariety.name,
        )
        .join(Fund, Fund.id == FundManager.fund_id)
        .outerjoin(FundType, Fund.fund_type_id == FundType.id)
        .outerjoin(FundVariety, Fund.fund_variety_id == FundVariety.id)
        .filter(FundManager.mgr_id.in_(ids))
        .order_by(FundManager.mgr_id, Fund.fund_code)
        .all()
    )
    grouped: Dict[int, List[Any]] = {mid: [] for mid in ids}
    for rel in rels:
        grouped[rel[0]].append(rel[1:])
    return grouped


def _load_current_segments(db: Session, ids: List[int], fund_ids: List[int]) -> Dict[int, Dict[int, Any]]:
    """批量取「当前在任段」：`current=True` 优先，其次 `end_date IS NULL`，再取最晚起点。"""
    from app.domains.funds.models import ManagerTenure  # noqa: PLC0415

    best_by_mgr: Dict[int, Dict[int, Any]] = {mid: {} for mid in ids}
    if not fund_ids:
        return best_by_mgr
    rows = db.query(ManagerTenure).filter(ManagerTenure.mgr_id.in_(ids), ManagerTenure.fund_id.in_(fund_ids)).all()
    for tenure in rows:
        if tenure.start_date is None or (tenure.end_date is not None and not tenure.current):
            continue
        best = best_by_mgr[tenure.mgr_id]
        prev = best.get(tenure.fund_id)
        if prev is None or (tenure.current, tenure.start_date) > (prev.current, prev.start_date):
            best[tenure.fund_id] = tenure
    return best_by_mgr


def _candidate_row(
    fund_id: int,
    fund_code: str,
    name: Optional[str],
    is_classic: Any,
    type_name: Optional[str],
    variety_name: Optional[str],
    tenure: Any,
    co_managed: bool,
    base: date,
) -> Optional[Dict[str, Any]]:
    """组装一条候选行；不合格返回 ``None``（不凑数）。"""
    row_type = variety_name or type_name
    if tenure is None:
        # 人工手标不受「任期未回填」影响——库里任期只对目标池回填（稀疏），
        # 手标是人给的答案，不能因为机械判据拿不到输入就丢掉它。
        if not is_classic:
            return None
        return {
            'fund_id': fund_id,
            'fund_code': fund_code,
            'fund_name': name or '',
            'fund_type': row_type or None,
            'is_classic': True,
            'is_equity': is_equity_type(row_type),
            'is_co_managed': False,
            'start_date': None,
            'days_in_office': 0,
            'is_current': True,
            'annualized_return': None,
        }
    days = ((tenure.end_date or base) - tenure.start_date).days
    if days < MIN_REPRESENTATIVE_DAYS and not is_classic:
        return None
    return {
        'fund_id': fund_id,
        'fund_code': fund_code,
        'fund_name': name or '',
        'fund_type': row_type or None,
        'is_classic': bool(is_classic),
        'is_equity': is_equity_type(row_type),
        'is_co_managed': co_managed,
        'start_date': tenure.start_date.isoformat(),
        'days_in_office': days,
        'is_current': True,
        'annualized_return': None,
    }


def _candidates_multi(db: Session, mgr_ids: List[int], base: date) -> Dict[int, List[Dict[str, Any]]]:
    """多位经理的在任候选行（一次 IN 取基金/任期/共管 + 一条 CTE 算年化）。

    返回 ``{mgr_id: [候选行...]}``（每位按 ``fund_code`` 升序，与逐位调用同口径）。
    """
    ids = sorted(set(mgr_ids))
    if not ids:
        return {}
    rels_by_mgr = _load_relations(db, ids)
    # rels_by_mgr 的值是 rel[1:]（首元素是 Fund.id），故取 rel[0] 作为基金 id 列表
    fund_ids = sorted({rel[0] for rels in rels_by_mgr.values() for rel in rels})
    segments_by_mgr = _load_current_segments(db, ids, fund_ids)
    co = _co_managed(db, fund_ids, base) if fund_ids else {}

    rows_by_mgr: Dict[int, List[Dict[str, Any]]] = {mid: [] for mid in ids}
    pending: List[Tuple[Dict[str, Any], Tuple[str, date, date]]] = []
    for mid in ids:
        for fund_id, fund_code, name, is_classic, type_name, variety_name in rels_by_mgr[mid]:
            tenure = segments_by_mgr[mid].get(fund_id)
            row = _candidate_row(
                fund_id,
                fund_code,
                name,
                is_classic,
                type_name,
                variety_name,
                tenure,
                co.get(fund_id, False),
                base,
            )
            if row is None:
                continue
            rows_by_mgr[mid].append(row)
            if tenure is not None:
                pending.append((row, (fund_code, tenure.start_date, tenure.end_date or base)))
    if pending:
        ann = _annualized_many(db, [spec for _, spec in pending])
        for row, spec in pending:
            row['annualized_return'] = ann.get(spec)
    return rows_by_mgr


def _candidates(db: Session, mgr_id: int, base: date) -> List[Dict[str, Any]]:
    """一位经理的在任候选行（带类型 / 年化 / 共管标记）。"""
    return _candidates_multi(db, [mgr_id], base).get(mgr_id, [])
