# -*- coding: utf-8 -*-
"""可转债资料聚合（#1875 · 详情页「条款与强赎」卡 + 「下修历史」表）。

## 回答的问题

可转债的决策核心是**条款博弈 + 正股联动**。此前详情页只有骨架（识别卡 / 持仓 /
走势 / 交易 / 集思录外链卡），而**条款博弈的时间序列**没有承载位：

- ``convertible_bond_terms`` 的 ``redeem_clause``（强赎条款原文）**有列没出口**；
- ``convertible_bond_adjust_logs`` 的下修历史（股东大会日 / 下修前后转股价 /
  下修底价 / 生效日）在库里，但只有自选列表的下修三列（次数 / 最近日 / 底价），
  看不出「历史上改过几次、每次幅度多少」。

故按 #1968 的同一硬规则「拼不出首屏就在本卡内补端点」：一次取完**条款快照 +
下修历史 rows + 区间行情统计**，前端不拼第二次请求。

## 「未回填」与「确无下修」必须分开（D68 的已知限制）

下修历史 job 是**手动回填型、按目标池**逐只抓取（``bond_adjust_log_job``）。
一只债在 ``convertible_bond_adjust_logs`` 里没有行，有两种含义：

1. **job 根本没抓过它**（未回填）——可能有下修史，只是我们还没取；
2. **抓过、源侧答复「暂无数据」**（确无下修）。

两者在明细表里都是空集。本服务读 ``convertible_bond_adjust_coverages``（job
每只目标写一行结论）把两态分开：``adjust.coverage`` 为 ``None`` 即「未回填」，
``no_records`` / ``no_adjust`` 即「确无下修」，``with_records`` 即有记录，
``failed`` 即「抓取失败，结论不可信」。

## 两个「有列没数据」的字段：不读、不下发

- ``put_convert_price``（回售触发价）：全仓 grep 只有模型定义，**从未写入**；
- ``change_pct``（当日涨跌幅）：模型有列，但 job 没有给它赋过值。

两者若照下发就恒为 ``null``，前端只能画一排「—」，读起来像「我们算不出」——
故本服务**不读这两列**（不是返回 null），前端也不展示。（要用回来得先补写入源。）

## 诚实降级

字段缺失一律 ``None``，前端降级为「—」（设计 §6），**不编 0**。
下修历史无记录时 ``rows`` 是空数组 ``[]``（不是 ``None``）——空集是事实，
「取不到」才用状态字段表达。
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.domains.securities.models import (
    ConvertibleBondAdjustCoverage,
    ConvertibleBondAdjustLog,
    ConvertibleBondTerm,
)
from app.services.stock.stock_profile import _quote_stats

#: 裸 6 位转债码（11xxxx 沪 / 12xxxx 深，同 ``bond_adjust_log_job._bare_bond_code``）
_BARE_BOND_RE = re.compile(r'^\d{6}$')
#: 交易所后缀形态（``113050.SH``）
_SUFFIX_RE = re.compile(r'^(\d{6})\.(SH|SZ)$')
#: 交易所前缀形态（``SH113050``）
_PREFIXED_RE = re.compile(r'^(SH|SZ)(\d{6})$')

#: 覆盖状态枚举（job 写入的同名分桶；``None`` = 从未抓过，即「未回填」）
COVERAGE_WITH_RECORDS = 'with_records'
COVERAGE_NO_RECORDS = 'no_records'
COVERAGE_NO_ADJUST = 'no_adjust'
COVERAGE_FAILED = 'failed'

#: 区间行情统计窗口（交易日），与 ``stock_profile.DEFAULT_WINDOW`` 同口径
DEFAULT_WINDOW = 60


def normalize_bond_symbol(symbol: str) -> str:
    """入参 → 标准转债 symbol（``SH113050`` / ``SZ128013``）。

    详情页路径段可能是裸 6 位码（用户手输 ``/bond/113050``，resolve 靠入口提示
    判成 bond，``product.symbol`` 就是裸码），也可能是 ``113050.SH`` 形态；
    而条款表按 ``SH113050`` 存（``convertible_bond_job._bond_symbol``）。
    三种入口都要能读，故此处归一，**不信任入口形态**。

    **只做形态归一，不判「这是不是一只真转债」**：``113999``（库里没有）应走
    404「不存在」而不是 400「入参非法」——两者混起来，前端会把「这只债未收录」
    显示成「你输入错了」。市场段按代码空间惯例补（11x → SH，12x → SZ），
    与入参上写的前缀无关（``sh128013`` 这种写反的也能读）。

    Raises:
        ValueError: 入参为空或形态不合法（既非 6 位数字也非 ``SH/SZ`` + 6 位 / 6 位 + ``.SH|.SZ``）。
    """
    raw = (symbol or '').strip().upper()
    if not raw:
        raise ValueError('缺少可转债代码')
    suffix = _SUFFIX_RE.match(raw)
    prefixed = _PREFIXED_RE.match(raw)
    bare = suffix.group(1) if suffix else prefixed.group(2) if prefixed else raw
    if not _BARE_BOND_RE.match(bare):
        raise ValueError(f'无法识别的可转债代码：{symbol}')
    return f'SH{bare}' if bare.startswith('11') else f'SZ{bare}'


def _to_float(value: Any) -> Optional[float]:
    """``Decimal`` / 数值 → float；缺失返回 None（**不编 0**）。"""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _terms_snapshot(term: ConvertibleBondTerm) -> Dict[str, Any]:
    """条款快照（``convertible_bond_terms`` 的一行）。

    刻意**不读** ``put_convert_price`` / ``change_pct``（有列没写入源，见模块
    docstring）——下发只会让前端恒显示「—」。
    """
    return {
        'symbol': term.symbol,
        'bond_code': term.bond_code,
        'name': term.name,
        'stock_symbol': term.stock_symbol,
        'stock_name': term.stock_name,
        # 现价取条款快照（集思录强赎源每日落库）；行情细节看下方 ``quote``
        'price': _to_float(term.price),
        'convert_price': _to_float(term.convert_price),
        'convert_value': _to_float(term.convert_value),
        'premium_rate': _to_float(term.premium_rate),
        'force_redeem_price': _to_float(term.force_redeem_price),
        'redeem_trigger_ratio': _to_float(term.redeem_trigger_ratio),
        'redeem_count': term.redeem_count,
        'redeem_required': term.redeem_required,
        'redeem_status': term.redeem_status or None,
        'redeem_clause': term.redeem_clause or None,
        'rating': term.rating or None,
        'maturity_date': term.maturity_date.isoformat() if term.maturity_date else None,
        'issue_size': _to_float(term.issue_size),
        'remain_size': _to_float(term.remain_size),
        'stock_pb': _to_float(term.stock_pb),
        'ytm': _to_float(term.ytm),
    }


def _adjust_block(db: Session, symbol: str) -> Dict[str, Any]:
    """下修历史 rows（**按股东大会日倒序**）+ 回填覆盖状态。

    ``rows`` 无记录时返回空数组（不是 None）；``coverage`` 是「未回填（None）」
    与「确无下修（no_records / no_adjust）」的区分标志——D68 的已知限制靠它解开。
    """
    logs = (
        db.query(ConvertibleBondAdjustLog)
        .filter(ConvertibleBondAdjustLog.symbol == symbol)
        .order_by(ConvertibleBondAdjustLog.shareholder_meeting_date.desc())
        .all()
    )
    rows = [
        {
            'shareholder_meeting_date': row.shareholder_meeting_date.isoformat()
            if row.shareholder_meeting_date
            else None,
            'convert_price_before': _to_float(row.convert_price_before),
            'convert_price_after': _to_float(row.convert_price_after),
            'adjust_floor_price': _to_float(row.adjust_floor_price),
            'effective_date': row.effective_date.isoformat() if row.effective_date else None,
        }
        for row in logs
    ]
    cov = db.query(ConvertibleBondAdjustCoverage).filter(ConvertibleBondAdjustCoverage.symbol == symbol).first()
    return {
        'rows': rows,
        'coverage': cov.status if cov is not None else None,
        'checked_at': cov.checked_at.isoformat() if cov is not None and cov.checked_at else None,
    }


def build_bond_profile(
    db: Session,
    symbol: str,
    window: int = DEFAULT_WINDOW,
) -> Optional[Dict[str, Any]]:
    """一次拼出单只可转债的条款快照 + 下修历史 + 区间行情统计。

    Args:
        db: **market 域**会话（三张转债表与 ``price_history`` 都在 market 域）。
        symbol: 可转债代码（裸 6 位码 / ``SH113050`` / ``113050.SH`` 均可）。
        window: 区间行情统计窗口（交易日）。

    Returns:
        资料 dict；**条款快照不存在时返回 None**（由调用方转 404）。

    Raises:
        ValueError: ``symbol`` 为空或无法识别为转债代码。
    """
    code = normalize_bond_symbol(symbol)
    term = db.query(ConvertibleBondTerm).filter(ConvertibleBondTerm.symbol == code).first()
    if term is None:
        return None
    quote = _quote_stats(db, code, window)
    return {
        **{k: v for k, v in _terms_snapshot(term).items() if k not in ('symbol', 'bond_code')},
        'window_days': window,
        'basis': '前复权收盘价 / 未复权高低',
        'quote': quote,
        'adjust': _adjust_block(db, code),
    }
