# -*- coding: utf-8 -*-
"""基金净值解析：「某一天到底有没有净值」的唯一答法。

## 为什么要有这一层

记账 / 导入 / 对账各写一份「查库 → 打接口 → 没查到怎么办」，必然分叉；而这条链上
犯过的错都很贵：

1. **把「没查到」编成一个价格**（历史实现：占位价取不到就 `price = 1.0`）。
   债基净值在 1.1~1.4 区间，1.0 看起来就像一个正常净值，于是整链静默成功，
   用户拿到 `1000 元 → 1000 份`（真实约 849 份），1.0 还被写成持仓成本，
   全程没有一条报错。**「找不到」不是「净值是 1 元」**，本模块永不编数：
   解析不出就返回 `None`，由调用方决定是拒绝、还是让用户手填。
2. **只认精确日期**。净值只在交易日发布：周末、节假日、盘中未发布、新发基金，
   精确匹配一律 miss，而「≤ 该日的最近一条」就在库里（或一次窗口请求就能取到）。
   记账反复报「净值拉不出来」，绝大多数是这个口径造成的。

## 解析顺序（命中即返回）

| 步 | 来源 | `exact` | 代价 |
|---|---|---|---|
| 1 | `daily_worth` 精确命中 | True | 一次点查 |
| 2 | `daily_worth` `date <= target` 最近一条 | False | 一次点查 |
| 3 | 远程 lsjz 窗口 `[target - min(10, ...), target]`（仅 `allow_remote`） | 看命中日 | 一次 GET |

`exact=False` 的值是**占位/参考价**，不是该日的官方净值——调用方必须把它当
「近似」对待（记账侧据此标 `pending_nav` 等官方值回填）。

## 落库口径

`persist=True` 时把远程命中的记录写回 `daily_worth`，**`unit_nav` 与 `acc_nav` 分别取
`DWJZ` / `LJJZ`**（不共用同一个值），并且**只写 `nav_date < 今天(上海)`**——沿用 #824 的
「T 日不回填」：当日净值尚未成立，提前落库会让后续「今日净值」判断全部失真。

默认 `persist=False`：买入写入路径已经在用户事务里，不能因为一次参考净值的落库
失败把整笔记账带崩；该路径只读不写，落库交给每日同步与只读端点。

## 已知边界

- 远程只有一个源（东财 lsjz）。源的契约漂移见 #1133；本模块不吞异常，
  失败返回 `None` 并留 warning，由调用方给出可操作提示。
- 窗口只看 `remote_window_days` 天内：太久远的 missed 净值应该走 `fund_nav` 全量同步
  （一次 pingzhongdata 拿全历史），不在实时链路上补。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import List, Optional

import requests
from loguru import logger
from sqlalchemy.orm import Session

from app.core.symbol_utils import strip_exchange_prefix
from app.core.time_utils import now_shanghai
from app.domains.funds.models import DailyWorth

#: lsjz 历史净值接口（东财公开）。契约与 `adapters/xalpha_adapter.py` 同一份：
#: 参数必须 camelCase（`fundCode` / `startDate` / `endDate`）、日期带横线；
#: Referer 必须是 fund 域（quote 域被 WAF 拒）。放在本模块而不是加进
#: `XalphaAdapter`，是因为该文件已在 `guard_service_size.py` 的冻结基线内
#: （只减不增），而这里只多一个「区间取数」的窄职责。
_LSJZ_API_URL = 'https://api.fund.eastmoney.com/f10/lsjz'
_EM_REFERER = 'https://fund.eastmoney.com/{code}.html'

#: 远程窗口默认回看天数。10 天覆盖春节 / 国庆假期（最长连续休市 9 天），
#: 同时保持「一次请求、50 条以内」，不触发源分页。
DEFAULT_REMOTE_WINDOW_DAYS = 10


@dataclass(frozen=True, slots=True)
class ResolvedNav:
    """一次净值解析的结果。`exact=False` 表示这是 ≤ 目标日的最近一条（占位语义）。"""

    unit_nav: Decimal
    nav_date: date
    exact: bool
    source: str
    acc_nav: Optional[Decimal] = None


def _as_date(value) -> Optional[date]:
    """宽松日期解析（date / datetime / ISO 串前 10 位）；解析不了返回 None。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value)[:10], '%Y-%m-%d').date()
    except (TypeError, ValueError):
        return None


def _decimal_or_none(raw) -> Optional[Decimal]:
    if raw is None or raw == '':
        return None
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, ValueError):
        return None
    return value if value > 0 else None


def _from_db(db: Session, code: str, target: date) -> Optional[ResolvedNav]:
    """先精确、再 ≤target 最近一条。两道都只读 `daily_worth`。"""
    try:
        exact_row = (
            db.query(DailyWorth.unit_nav, DailyWorth.acc_nav, DailyWorth.date)
            .filter(DailyWorth.fund_code == code, DailyWorth.date == target, DailyWorth.unit_nav.isnot(None))
            .first()
        )
        if exact_row is not None and exact_row[0] is not None and float(exact_row[0]) > 0:
            return ResolvedNav(
                unit_nav=Decimal(str(exact_row[0])),
                nav_date=exact_row[2] or target,
                exact=True,
                source='db',
                acc_nav=_decimal_or_none(exact_row[1]),
            )
        row = (
            db.query(DailyWorth.unit_nav, DailyWorth.acc_nav, DailyWorth.date)
            .filter(DailyWorth.fund_code == code, DailyWorth.date <= target, DailyWorth.unit_nav.isnot(None))
            .order_by(DailyWorth.date.desc())
            .first()
        )
    except Exception:
        logger.exception('净值解析：查询 daily_worth 失败 code={} target={}', code, target)
        return None
    if row is None or row[0] is None or float(row[0]) <= 0:
        return None
    return ResolvedNav(
        unit_nav=Decimal(str(row[0])),
        nav_date=row[2] or target,
        exact=(row[2] == target),
        source='db',
        acc_nav=_decimal_or_none(row[1]),
    )


def fetch_nav_between(fund_code: str, start_date: date, end_date: date) -> List[dict]:
    """区间单位净值（一次 lsjz 请求，≤50 条），按日期升序返回。

    返回 ``[{date: date, unit_nav: float, acc_nav: Optional[float]}]``；取不到返回 ``[]``。

    **货基返回 ``[]``，绝不返回 1.0**：`XalphaAdapter.fetch_fund_nav_by_date` 对
    ``Data.SYType == '每万份收益'`` 直接给 1.0，那是货基专有的「单位净值恒 1 元」
    常识；把它当通用回落，等于把「这只基金没有单位净值」伪装成一个价格，
    正是 006717 事故的另一副面孔。故本函数对货基只如实说「没有」。

    ``acc_nav`` 取 ``LJJZ``：单位净值与累计净值是两列，不能互相顶替
    （历史实现 `FundService._persist_navs` 把两者写成同一个值，口径是脏的）。
    """
    try:
        resp = requests.get(
            _LSJZ_API_URL,
            params={
                'fundCode': fund_code,
                'pageIndex': 1,
                'pageSize': 50,
                'startDate': start_date.strftime('%Y-%m-%d'),
                'endDate': end_date.strftime('%Y-%m-%d'),
            },
            headers={'Referer': _EM_REFERER.format(code=fund_code)},
            timeout=10,
        )
        resp.raise_for_status()
        data_payload = (resp.json() or {}).get('Data')
        if not isinstance(data_payload, dict):
            return []
        if data_payload.get('SYType') == '每万份收益':
            return []  # 货基没有单位净值：不编 1.0
        out: List[dict] = []
        for record in data_payload.get('LSJZList') or []:
            raw_day = str(record.get('FSRQ') or '')[:10]
            try:
                day = datetime.strptime(raw_day, '%Y-%m-%d').date()
            except ValueError:
                continue
            try:
                nav = float(record.get('DWJZ') or 0)
            except (TypeError, ValueError):
                continue
            if nav <= 0:
                continue
            try:
                acc = float(record.get('LJJZ') or 0)
            except (TypeError, ValueError):
                acc = 0.0
            out.append({'date': day, 'unit_nav': nav, 'acc_nav': acc if acc > 0 else None})
        out.sort(key=lambda item: item['date'])
        return out
    except Exception as e:  # 网络 / 契约漂移都不该冒泡成 500
        logger.warning('净值解析：lsjz 区间取数失败 code={}: {}', fund_code, e)
        return []


def _fetch_remote_window(code: str, target: date, window_days: int) -> List[dict]:
    """远程窗口取数（模块级、可 monkeypatch：测试禁止触网）。失败返回 []。"""
    return fetch_nav_between(code, target - timedelta(days=max(int(window_days), 0)), target)


def _from_remote(code: str, target: date, window_days: int) -> Optional[ResolvedNav]:
    records = [
        r
        for r in _fetch_remote_window(code, target, window_days)
        if isinstance(r, dict) and r.get('date') and r.get('unit_nav') is not None and r['date'] <= target
    ]
    if not records:
        return None
    row = max(records, key=lambda r: r['date'])
    return ResolvedNav(
        unit_nav=Decimal(str(row['unit_nav'])),
        nav_date=row['date'],
        exact=(row['date'] == target),
        source='remote',
        acc_nav=_decimal_or_none(row.get('acc_nav')),
    )


def _persist(db: Session, code: str, resolved: ResolvedNav) -> None:
    """把远程命中写回 `daily_worth`（幂等 upsert）；失败只告警，不影响返回值。"""
    if resolved.source != 'remote':
        return
    if resolved.nav_date >= now_shanghai().date():
        # T 日不回填（#824）：当日净值尚未发布，提前落库会污染「今日净值」判定
        return
    try:
        with db.begin_nested():
            row = (
                db.query(DailyWorth).filter(DailyWorth.fund_code == code, DailyWorth.date == resolved.nav_date).first()
            )
            if row is None:
                db.add(
                    DailyWorth(
                        fund_code=code,
                        date=resolved.nav_date,
                        unit_nav=resolved.unit_nav,
                        acc_nav=resolved.acc_nav if resolved.acc_nav is not None else resolved.unit_nav,
                    )
                )
            else:
                row.unit_nav = resolved.unit_nav
                if resolved.acc_nav is not None:
                    row.acc_nav = resolved.acc_nav
            db.flush()
    except Exception:
        logger.warning(
            '净值解析：写回 daily_worth 失败 code={} date={}（已忽略，不影响本次解析）',
            code,
            resolved.nav_date,
        )


def resolve_unit_nav(
    db: Session,
    fund_code: str,
    target_date,
    *,
    allow_remote: bool = True,
    remote_window_days: int = DEFAULT_REMOTE_WINDOW_DAYS,
    persist: bool = False,
) -> Optional[ResolvedNav]:
    """解析 `fund_code` 在 `target_date`（当日或之前最近）的单位净值。

    返回 `None` 表示**确实没有可用净值**（本地与远程都没有）。调用方**不得**把
    `None` 换成一个编造的价格，见模块 docstring。
    """
    code = strip_exchange_prefix(fund_code or '')
    target = _as_date(target_date)
    if not code or target is None:
        return None

    hit = _from_db(db, code, target)
    if hit is not None:
        return hit
    if not allow_remote:
        return None

    remote = _from_remote(code, target, remote_window_days)
    if remote is not None and persist:
        _persist(db, code, remote)
    return remote


def resolve_nav_payload(db: Session, fund_code: str, target: date) -> dict:
    """端点载荷（`GET /api/funds/<code>/nav/resolve/` 的响应体，视图只 `jsonify`）。

    取不到时 ``data: None`` 并说明「本地与数据源都没有」——**绝不填一个价格**。
    """
    resolved = resolve_unit_nav(db, fund_code, target, persist=True)
    if resolved is None:
        return {'data': None, 'message': '无可用净值（本地与数据源都没有）'}
    return {
        'data': {
            'fund_code': fund_code,
            'unit_nav': float(resolved.unit_nav),
            'nav_date': resolved.nav_date.isoformat(),
            'exact': resolved.exact,
            'source': resolved.source,
        },
        'message': 'ok',
    }


def apply_nav_pending(
    db: Session,
    data: dict,
    asset_type: str,
    symbol: str,
    qty: float,
    price: float,
    amount: float,
    shares_manual: bool = False,
) -> tuple[float, float, bool]:
    """「净值缺失先记账」的定价与暂算份额：定出占位价（或官方价）、回写 `data`。

    占位价一律来自 :func:`resolve_unit_nav`（库内精确 → 库内 ≤nav_date 最近一条 →
    一次远程窗口）。**没有任何 1.0 兜底**：历史实现
    ``price = float(placeholder) if placeholder else 1.0`` 把「一格净值都没有」伪装成
    「净值是 1 元」，债基（1.1~1.4）看起来完全正常，于是 1000 元被算成 1000 份、
    1.0 还被写成持仓成本，全程无报错（2026-12-21 的 006717 事故）。
    「找不到」不是「净值是 1 元」——解析不出就抛错，让用户填净值或份额。

    远程只发**一次**窗口请求（默认 10 天），不预拉全量历史：用户可能根本不提交，
    补几千条历史是 `async_backfill` / `fund_nav` 的事，不该压在记账请求上。

    返回 ``(price, qty, nav_pending)``；`money_fund` 净值恒为 1.0、不标 pending（#1233）。
    """
    if asset_type == 'money_fund':
        # 货基净值恒为 1.0（#1233）：不存在"待发布"，直接定值、无需回填
        price = 1.0
        nav_pending = False
    else:
        nav_date = data.get('nav_date') or data.get('trade_date')
        resolved = resolve_unit_nav(db, symbol, nav_date)
        if resolved is None:
            raise ValueError(
                f'未取到 {symbol} 在 {nav_date} 及其之前 {DEFAULT_REMOTE_WINDOW_DAYS} 天内的净值'
                '（本地与数据源都没有），无法暂算份额：'
                '请手动填写净值（填写后份额会自动反算），或先填写份额再保存'
            )
        price = float(resolved.unit_nav)
        # 精确命中（官方值已在库 / 源给出当日净值）⇒ 无需回填；占位值才等官方值
        nav_pending = not resolved.exact
    data['avg_price'] = price
    if not shares_manual or qty <= 0:
        net_yuan = float(amount or 0) - float(data.get('fee', 0) or 0)
        if net_yuan <= 0:
            raise ValueError('买入金额需大于手续费，净值缺失时才能暂算份额')
        qty = round(net_yuan / price, 4)
        data['quantity'] = qty
    return price, qty, nav_pending


__all__ = [
    'ResolvedNav',
    'resolve_unit_nav',
    'fetch_nav_between',
    'apply_nav_pending',
    'resolve_nav_payload',
    'DEFAULT_REMOTE_WINDOW_DAYS',
]
