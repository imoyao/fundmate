# -*- coding: utf-8 -*-
"""可转债下修历史的**逐目标扫描**（#2585 / #1875）：把「一只转债抓一次」的
分桶与覆盖结论收在一处。

## 为什么独立成模块

`services/sync/jobs/bond_adjust_log_job.py` 被 ``scripts/guard_service_size.py``
的 BASELINE 冻结（只减不增）。而 #1875 要给这只 job 加「每只目标写一条覆盖
结论」（把「未回填」与「确无下修」分开，D68 的已知限制）——往 ``_fetch_data``
里加会同时顶破 `lines` 与 `max_func` 两个维度。故把「逐目标抓取 → 分桶 →
明细行 → 覆盖结论」整体下沉到这里，job 只留循环与统计汇总。

## 分桶口径（五个桶必须加总等于目标数，见 job 模块 docstring）

| 桶 | 判据 | 覆盖 status |
|---|---|---|
| ``not_bond`` | 目标不是 11x / 12x 转债 | 不写（不归本 job 管） |
| ``failed`` | 抓取 / 解析抛错 | ``failed``（结论不可信） |
| ``no_records`` | 源侧「暂无数据」（空列表） | ``no_records``（确无下修） |
| ``no_adjust`` | 源侧有行但无一条**已生效** | ``no_adjust``（同上） |
| ``with_records`` | 有已生效下修 | ``with_records`` |

覆盖结论 **只在真的抓到了结论时写**：``not_bond`` 不写（它不是转债），
``failed`` 写「失败」（与「没抓过」是两回事——前者结论不可信、后者是没取过）。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from loguru import logger

from app.core.symbol_utils import EXCHANGE_PREFIXES
from app.services.adapters.jsl_bond_adjust_adapter import ROW_ADJUSTED, ROW_PENDING, SOURCE

#: 参与比较 / 落库的字段（唯一键 `symbol` + `shareholder_meeting_date` 单独处理）
VALUE_FIELDS = (
    'bond_code',
    'name',
    'convert_price_before',
    'convert_price_after',
    'effective_date',
    'adjust_floor_price',
    'source',
)


def bare_bond_code(target: str) -> Optional[str]:
    """目标池条目 → 转债 6 位码；非转债返回 ``None``。

    可转债代码空间有确定性惯例（沪 11xxxx / 深 12xxxx），先剥交易所前缀再按前缀判。
    不用 `get_normalizer()`：它按 A 股前缀推断市场，会把 113050（沪市转债）判成 SZ
    （`convertible_bond_job._bond_symbol` 踩过，故那里也是手写映射）。
    """
    s = (target or '').strip().upper()
    for prefix in EXCHANGE_PREFIXES:
        if s.startswith(prefix):
            s = s[len(prefix) :]
            break
    s = s.split('.')[0]
    if len(s) == 6 and s.isdigit() and (s.startswith('11') or s.startswith('12')):
        return s
    return None


def symbol_of(bond_code: str) -> str:
    """6 位转债码 → 标准 symbol（11x → SH，12x → SZ）。"""
    return f'SH{bond_code}' if bond_code.startswith('11') else f'SZ{bond_code}'


def scan_one(adapter, target: str) -> Dict[str, Any]:
    """抓一只转债的下修史并分类；返回该目标的结论与应落库的明细行。

    Returns:
        ``{bucket, symbol, bond_code, rows, pending_rows, error}``：
        - ``bucket`` ∈ ``not_bond`` / ``failed`` / ``no_records`` / ``no_adjust`` /
          ``with_records``（覆盖结论 == bucket，除 ``not_bond`` 外）；
        - ``rows`` 只含**已生效**下修（预估与合并行不落库）；
        - ``pending_rows`` 是「源侧有行但未生效」的条数（不静默）。
    """
    bond_code = bare_bond_code(target)
    if bond_code is None:
        return {'bucket': 'not_bond', 'symbol': None, 'bond_code': None, 'rows': [], 'pending_rows': 0, 'error': None}

    symbol = symbol_of(bond_code)
    base: Dict[str, Any] = {
        'bucket': 'failed',
        'symbol': symbol,
        'bond_code': bond_code,
        'rows': [],
        'pending_rows': 0,
        'error': None,
    }
    try:
        items = adapter.fetch_adjust_logs(bond_code)
    except Exception as exc:  # noqa: BLE001 - 单只失败不拖垮整批（计入 errors 显性上报）
        base['error'] = f'{target}: {exc}'
        logger.warning(f'下修历史抓取失败 {target}: {exc}')
        return base

    if not items:
        return {**base, 'bucket': 'no_records'}

    # 只有**已生效**下修算历史事件：预估（未生效）与合并行（未通过/取消/
    # 无需调整/退市）都不是发生过的事实，落库会把「下修次数」写虚。
    adjusted = [it for it in items if it.get('kind') == ROW_ADJUSTED]
    pending = sum(1 for it in items if it.get('kind') == ROW_PENDING)
    if pending:
        # 不落库，但条数必须可见：否则「源侧有 3 行、库里 1 行」无从对账
        logger.debug(f'{target}: {pending} 条下修预估未生效，跳过落库')
    if not adjusted:
        return {**base, 'bucket': 'no_adjust', 'pending_rows': pending}

    return {
        **base,
        'bucket': 'with_records',
        'pending_rows': pending,
        'rows': [
            {
                'symbol': symbol,
                'bond_code': bond_code,
                **{k: it.get(k) for k in VALUE_FIELDS if k != 'bond_code'},
                'shareholder_meeting_date': it.get('shareholder_meeting_date'),
                'source': SOURCE,
            }
            for it in adjusted
        ],
    }


def coverage_outcome(scan: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """扫描结论 → 覆盖标记的写入 payload；``not_bond`` 返回 ``None``（不写）。

    ``failed`` 也写：失败 = 「我们没拿到」，与「从未抓过」不是同一件事，读侧要分开。
    """
    bucket = scan.get('bucket')
    if bucket == 'not_bond' or not scan.get('symbol'):
        return None
    out: Dict[str, Any] = {'status': bucket, 'bond_code': scan.get('bond_code')}
    if bucket == 'with_records':
        out['detail_rows'] = len(scan.get('rows') or [])
    return out


def scan_targets(adapter, targets: List[str], stats: Dict[str, Any]) -> tuple:
    """扫一批目标：就地累加 ``stats`` 分桶，返回 ``(rows, outcomes)``。

    ``rows`` 是应落库的明细行；``outcomes`` 传给
    ``bond_adjust_coverage.record_coverage_batch``。
    """
    rows: List[Dict[str, Any]] = []
    outcomes: Dict[str, Dict[str, Any]] = {}
    for target in targets:
        scan = scan_one(adapter, target)
        bucket = scan['bucket']
        stats[bucket] = stats.get(bucket, 0) + 1
        if scan['pending_rows']:
            stats['pending_rows'] = stats.get('pending_rows', 0) + scan['pending_rows']
        if scan['error']:
            stats.setdefault('errors', []).append(scan['error'])
        rows.extend(scan['rows'])
        payload = coverage_outcome(scan)
        if payload is not None:
            outcomes[scan['symbol']] = payload
    return rows, outcomes
