# -*- coding: utf-8 -*-
"""`index_daily` 异常点 / 断档 / 混源接缝的**唯一判定口径**（#4000）。

`scripts/check_index_daily_outliers.py`（命令行巡检）与 `local_checks`（周频本地巡检）
共用本模块，避免两份规则各自漂移——「谁在什么时候跑」是调度的事，「什么算脏点」只有
这一处定义。

顶层只依赖标准库：命令行脚本可脱离 Flask / SQLAlchemy 环境直接 import 纯函数；
`load_points` / `run_check_and_record` 里的 ORM 与审计依赖全部惰性导入。

判据（与下游 `manager_returns.build_return_series` 同口径）：

1. 同一 `(source, price_mode)` 段内相邻两日收益 |r| > 30%；跨段两行不是同一把尺子，
   相除没有收益语义，单列「源归属切换点」，不隐藏混源也不误报成单日涨跌。
2. 同一段内相邻两日间隔 > 30 自然日；跨档当单日会造出不存在的收益。
3. 真实历史行情逐条登记豁免并写明理由（阈值法区分不了真暴涨与数据错误）。
"""

import datetime as dt
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

#: 单日收益阈值（与 `services/manager/manager_returns.DEFAULT_MAX_ABS_RETURN` 同口径）
DEFAULT_THRESHOLD = 0.30
#: 相邻两日间隔上限（自然日）。覆盖春节/国庆长假（最长约 10 天），30 天足够宽
MAX_GAP_DAYS = 30
#: 本地巡检写进 `sync_logs.job_name` 的名字
JOB_NAME = 'index_daily_outlier_check'
STATUS_OK = 'ok'
STATUS_FLAGGED = 'flagged'
#: 未豁免异常点 / 切换点明细在 stats 里最多留多少条（防审计行膨胀）
SUMMARY_LIMIT = 5

#: 真实历史行情白名单：`(index_code, trade_date)` → 豁免理由。
#: 每一条都必须写清「为什么它是真的」——否则白名单会变成藏污纳垢的地方。
WHITELIST: Dict[tuple, str] = {
    ('000001.SH', '1993-01-04'): '上证 1993-01-04 当日放开限价，指数单日暴涨 671.6%（真实行情）；'
    '前一交易日在 1992-08-12，本身也是长间隙，两条都属早期数据形态',
    ('000001.SH', '1994-08-01'): '上证「三大政策」救市，单日 +33.46%（真实行情）',
    ('000001.SH', '1995-05-18'): '上证暂停国债期货交易引发股市暴涨，单日 +30.99%（真实行情）',
}


def _day_str(value: Any) -> str:
    """兼容 ORM 的 `date` 与 SQLite 的 `str`，统一成 `YYYY-MM-DD`。"""
    return value.isoformat()[:10] if hasattr(value, 'isoformat') else str(value)[:10]


def load_points(db) -> Dict[str, List[tuple]]:
    """从 `index_daily` 读全部点位，按指数分组、交易日升序（只读业务表）。"""
    from app.domains.indices.models import IndexDaily  # noqa: PLC0415 - 保持顶层纯标准库

    rows = (
        db.query(
            IndexDaily.index_code,
            IndexDaily.trade_date,
            IndexDaily.close,
            IndexDaily.source,
            IndexDaily.price_mode,
        )
        .order_by(IndexDaily.index_code.asc(), IndexDaily.trade_date.asc())
        .all()
    )
    by: Dict[str, List[tuple]] = defaultdict(list)
    for code, d, close, source, mode in rows:
        by[code].append((_day_str(d), close, source, mode))
    return by


def scan(by: Dict[str, List[tuple]], threshold: float = DEFAULT_THRESHOLD) -> Dict[str, List[dict]]:
    """按 `(source, price_mode)` 分段扫描异常点、断档与跨源切换点。"""
    findings: Dict[str, List[dict]] = {'outliers': [], 'gaps': [], 'switches': []}
    for code, pts in by.items():
        prev = None
        for d, close, source, mode in pts:
            try:
                cur = float(close) if close is not None else None
            except (TypeError, ValueError):
                cur = None
            if cur is None or cur <= 0:
                prev = None
                continue
            if prev is not None:
                _check_pair(code, _day_str(d), cur, source, mode, prev, threshold, findings)
            prev = (_day_str(d), cur, source, mode)
    findings['outliers'].sort(key=lambda x: -abs(x['ret_pct']))
    findings['gaps'].sort(key=lambda x: -x['days'])
    findings['switches'].sort(key=lambda x: (x['index_code'], x['date']))
    return findings


def _check_pair(
    code: str,
    d: str,
    cur: float,
    source: Optional[str],
    mode: Optional[str],
    prev: Tuple[str, float, Optional[str], Optional[str]],
    threshold: float,
    findings: Dict[str, List[dict]],
) -> None:
    """检查相邻两行：先判是否同一把尺子，再判单日收益与断档。"""
    prev_d, prev_close, prev_source, prev_mode = prev
    if (source, mode) != (prev_source, prev_mode):
        findings['switches'].append(
            {
                'index_code': code,
                'date': d,
                'from': f'{prev_source}/{prev_mode}',
                'to': f'{source}/{mode}',
                'prev_close': prev_close,
                'close': cur,
            }
        )
        return
    r = cur / prev_close - 1
    if abs(r) > threshold:
        findings['outliers'].append(
            {
                'index_code': code,
                'date': d,
                'ret_pct': round(r * 100, 2),
                'prev_date': prev_d,
                'prev_close': prev_close,
                'close': cur,
                'source': source,
                'price_mode': mode,
            }
        )
    gap = (dt.date.fromisoformat(d[:10]) - dt.date.fromisoformat(prev_d[:10])).days
    if gap > MAX_GAP_DAYS:
        findings['gaps'].append(
            {
                'index_code': code,
                'from': prev_d,
                'to': d,
                'days': gap,
                'source': source,
                'price_mode': mode,
            }
        )


def exempt(item: dict) -> bool:
    """是否命中白名单。"""
    return (item['index_code'], item['date'][:10]) in WHITELIST


def run_check_and_record(db, *, commit: bool = True) -> Dict[str, Any]:
    """跑一次巡检并只往 `sync_logs` 写审计行（本地巡检通道的唯一写）。

    命中未豁免异常点或跨源切换点即 `flagged`：`local_checks` 按「非 success」打
    warning，让它出现在日志与 `--status` 里，而不是静默放过新脏点。
    """
    from app.models.sync_log import insert_audit_row  # noqa: PLC0415 - 同 `_load_points`

    by = load_points(db)
    findings = scan(by)
    unexempt = [x for x in findings['outliers'] if not exempt(x)]
    stats = {
        'index_count': len(by),
        'row_count': sum(len(v) for v in by.values()),
        'outliers': len(findings['outliers']),
        'unexempt': len(unexempt),
        'exempted': len(findings['outliers']) - len(unexempt),
        'gaps': len(findings['gaps']),
        'switches': len(findings['switches']),
        'unexempt_samples': unexempt[:SUMMARY_LIMIT],
        'switch_samples': findings['switches'][:SUMMARY_LIMIT],
    }
    status = STATUS_FLAGGED if (unexempt or findings['switches']) else STATUS_OK
    insert_audit_row(db, job_name=JOB_NAME, status=status, stats=stats)
    if commit:
        db.commit()
    return {'status': status, 'stats': stats}
