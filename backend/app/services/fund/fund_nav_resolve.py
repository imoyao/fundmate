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

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Dict, Iterable, List, Optional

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

#: 单次批量解析里允许发远程请求的标的上限。导入一份交割单常有几十只基金，
#: 逐只打源会被限流（东财按 IP 限速），故超出部分本次返回缺席、由调用方分批。
MAX_REMOTE_CODES = 20
#: 远程并发（与导入页无关：同一时刻最多这么多个在途请求）。
REMOTE_CONCURRENCY = 3

#: 「这个 (code, 日期, 口径) 取不到」的负缓存 TTL。批量导入会反复问同一批代码，
#: 不缓存就会每轮把源再打一遍——限流的成因往往正是这种重试。
MISS_TTL_SECONDS = 300.0

#: 解析口径：`exact` 只认当天；`at_or_before` 取当日或之前最近一条（占位语义）。
EXACT = 'exact'
AT_OR_BEFORE = 'at_or_before'
MODES = (EXACT, AT_OR_BEFORE)

_MISS_LOCK = threading.Lock()
_MISS_CACHE: Dict[tuple, float] = {}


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


def _pick_resolved(records: Optional[Iterable[dict]], target: date, mode: str, source: str) -> Optional[ResolvedNav]:
    """从一条记录的候选里挑出 `<= target` 的最近一条；`exact` 模式要求正好是当天。"""
    rows = [
        r
        for r in (records or [])
        if isinstance(r, dict) and r.get('date') and r.get('unit_nav') is not None and float(r['unit_nav']) > 0
    ]
    rows = [r for r in rows if r['date'] <= target]
    if not rows:
        return None
    row = max(rows, key=lambda r: r['date'])
    if mode == EXACT and row['date'] != target:
        return None
    return ResolvedNav(
        unit_nav=Decimal(str(row['unit_nav'])),
        nav_date=row['date'],
        exact=(row['date'] == target),
        source=source,
        acc_nav=_decimal_or_none(row.get('acc_nav')),
    )


def _db_hits(db: Session, codes: List[str], target: date, mode: str) -> Dict[str, ResolvedNav]:
    """库内命中（整批一次查询，不做 N+1）。"""
    if mode == EXACT:
        rows = (
            db.query(DailyWorth.fund_code, DailyWorth.unit_nav, DailyWorth.acc_nav, DailyWorth.date)
            .filter(DailyWorth.fund_code.in_(codes), DailyWorth.date == target)
            .all()
        )
        hits: Dict[str, ResolvedNav] = {}
        for code, unit, acc, day in rows:
            if unit is None or float(unit) <= 0:
                continue
            hits[code] = ResolvedNav(
                unit_nav=Decimal(str(unit)), nav_date=day, exact=True, source='db', acc_nav=_decimal_or_none(acc)
            )
        return hits

    # 函数级导入：`nav_service` 模块顶部就 import 了 `fund_service`，模块级导入会成环
    from app.services.nav_service import NavService  # noqa: PLC0415

    dated = NavService.get_navs_at_or_before(db, codes, target)
    return {
        code: ResolvedNav(
            unit_nav=Decimal(str(unit)),
            nav_date=day,
            exact=(day == target),
            source='db',
            acc_nav=_decimal_or_none(acc),
        )
        for code, (unit, acc, day) in dated.items()
        if unit is not None and unit > 0
    }


def _fetch_sina_latest(codes: List[str]) -> Dict[str, dict]:
    """新浪最新净值（模块级、可 monkeypatch：测试禁止触网）。失败返回 {}。"""
    from app.services.adapters.sina_fund_nav import fetch_latest_navs  # noqa: PLC0415

    return fetch_latest_navs(codes)


def _remote_hits(
    codes: List[str], target: date, mode: str, window_days: int, concurrency: int
) -> Dict[str, ResolvedNav]:
    """远程两段：东财窗口（逐只、并发、能回答指定日期）→ 新浪最新（一次请求、兜底）。

    两段都不编数：货基形状 / 未知代码 / 未来日期一律丢弃（见 D184 / D185）。
    """
    hits: Dict[str, ResolvedNav] = {}
    if not codes:
        return hits

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        futures = {pool.submit(_fetch_remote_window, code, target, window_days): code for code in codes}
        for fut in as_completed(futures):
            code = futures[fut]
            try:
                records = fut.result()
            except Exception as e:  # 单只失败不拖累整批
                logger.warning('净值解析：东财窗口失败 code={}: {}', code, e)
                continue
            hit = _pick_resolved(records, target, mode, 'eastmoney')
            if hit is not None:
                hits[code] = hit

    still = [code for code in codes if code not in hits]
    if not still:
        return hits
    try:
        latest = _fetch_sina_latest(still)
    except Exception as e:
        logger.warning('净值解析：新浪兜底失败 codes={}: {}', still[:5], e)
        return hits

    for code in still:
        row = latest.get(code)
        if not isinstance(row, dict):
            continue
        # 新浪字段名是 `nav_date`，统一成内部形状（`date`）再走同一条挑选逻辑
        hit = _pick_resolved(
            [{'date': row.get('nav_date'), 'unit_nav': row.get('unit_nav'), 'acc_nav': row.get('acc_nav')}],
            target,
            mode,
            'sina',
        )
        if hit is not None:
            hits[code] = hit
    return hits


def _is_fresh_miss(code: str, target: date, mode: str) -> bool:
    key = (code, target, mode)
    with _MISS_LOCK:
        ts = _MISS_CACHE.get(key)
        if ts is None:
            return False
        if time.monotonic() - ts > MISS_TTL_SECONDS:
            _MISS_CACHE.pop(key, None)
            return False
        return True


def _remember_misses(codes: Iterable[str], target: date, mode: str) -> None:
    now = time.monotonic()
    with _MISS_LOCK:
        for code in codes:
            _MISS_CACHE[(code, target, mode)] = now


def clear_miss_cache() -> None:
    """清空负缓存（测试与「手动重试」用）。"""
    with _MISS_LOCK:
        _MISS_CACHE.clear()


def _resolve_missing(
    missing: List[str], target: date, mode: str, window_days: int, max_remote: int, concurrency: int
) -> tuple[Dict[str, ResolvedNav], List[str]]:
    """对库内缺席的代码发远程；返回 (命中, 本次真正发过请求的代码)。"""
    if not missing:
        return {}, []
    candidates = [code for code in missing if not _is_fresh_miss(code, target, mode)]
    if not candidates:
        return {}, []
    attempted = candidates[:max_remote]
    hits = _remote_hits(attempted, target, mode, window_days, concurrency)
    return hits, attempted


def resolve_unit_nav_batch(
    db: Session,
    codes: List[str],
    target_date,
    *,
    mode: str = AT_OR_BEFORE,
    allow_remote: bool = True,
    window_days: int = DEFAULT_REMOTE_WINDOW_DAYS,
    max_remote: int = MAX_REMOTE_CODES,
    concurrency: int = REMOTE_CONCURRENCY,
    persist: bool = False,
) -> Dict[str, ResolvedNav]:
    """批量解析净值（库内 → 东财窗口 → 新浪最新），返回 `{code: ResolvedNav}`。

    - `mode=EXACT`：只认目标日当天（导入按交割单日期对账用这个口径）；
      `mode=AT_OR_BEFORE`：取当日或之前最近一条（记账占位与「净值排查」用这个口径）；
    - 每只最多一次东财窗口请求（≤`window_days` 天），整批最多对 `max_remote` 只发请求；
    - 东财取不到再走**新浪最新一条**（一次请求覆盖整批）——它是第二源，只有「最新」，
      故只在 `nav_date <= target` 时才采用（未来净值不得泄漏）；
    - `persist=True` 时把远程命中回写 `daily_worth`（`nav_date < 今天`，T 日不回填 #824）。
    """
    if mode not in MODES:
        raise ValueError(f'非法 mode: {mode!r}，应为 {" / ".join(MODES)} 之一')
    normalized = [strip_exchange_prefix(code or '') for code in codes or []]
    normalized = [code for code in dict.fromkeys(normalized) if code]
    target = _as_date(target_date)
    if not normalized or target is None:
        return {}

    hits = _db_hits(db, normalized, target, mode)
    missing = [code for code in normalized if code not in hits]
    if not missing or not allow_remote:
        return hits

    remote, attempted = _resolve_missing(missing, target, mode, window_days, max_remote, concurrency)
    hits.update(remote)
    _remember_misses([code for code in attempted if code not in remote], target, mode)
    if persist:
        for code, resolved in remote.items():
            _persist(db, code, resolved)
    return hits


def resolve_unit_nav(
    db: Session,
    fund_code: str,
    target_date,
    *,
    allow_remote: bool = True,
    remote_window_days: int = DEFAULT_REMOTE_WINDOW_DAYS,
    persist: bool = False,
    mode: str = AT_OR_BEFORE,
) -> Optional[ResolvedNav]:
    """解析单只基金在 `target_date` 的净值（批量入口的单码封装）。

    返回 `None` 表示**确实没有可用净值**（本地与远程都没有）。调用方**不得**把
    `None` 换成一个编造的价格，见模块 docstring。
    """
    code = strip_exchange_prefix(fund_code or '')
    target = _as_date(target_date)
    if not code or target is None:
        return None
    return resolve_unit_nav_batch(
        db,
        [code],
        target,
        mode=mode,
        allow_remote=allow_remote,
        window_days=remote_window_days,
        max_remote=1,
        persist=persist,
    ).get(code)


def _payload_item(code: str, resolved: ResolvedNav) -> dict:
    return {
        'fund_code': code,
        'unit_nav': float(resolved.unit_nav),
        'nav_date': resolved.nav_date.isoformat(),
        'exact': resolved.exact,
        'source': resolved.source,
    }


def resolve_nav_payload(db: Session, fund_code: str, target: date) -> dict:
    """单码端点载荷（`GET /api/funds/<code>/nav/resolve/`）；取不到给 `data: None`。"""
    resolved = resolve_unit_nav(db, fund_code, target, persist=True)
    if resolved is None:
        return {'data': None, 'message': '无可用净值（本地与数据源都没有）'}
    return {'data': _payload_item(fund_code, resolved), 'message': 'ok'}


def resolve_nav_payload_batch(
    db: Session,
    codes: List[str],
    target: date,
    *,
    mode: str = AT_OR_BEFORE,
    window_days: int = DEFAULT_REMOTE_WINDOW_DAYS,
) -> dict:
    """批量端点载荷（`POST /api/funds/nav/resolve/`）：按入参顺序返回命中项。

    取不到的代码**不出现在结果里**（不编价格、也不返回 `unit_nav: null` 让人误读成 0）。
    """
    hits = resolve_unit_nav_batch(db, codes, target, mode=mode, window_days=window_days, persist=True)
    ordered = [strip_exchange_prefix(code) for code in codes]
    return {
        'data': [_payload_item(code, hits[code]) for code in ordered if code in hits],
        'message': 'ok',
    }


def _persist(db: Session, code: str, resolved: ResolvedNav) -> None:
    """把远程命中写回 `daily_worth`（幂等 upsert）；失败只告警，不影响返回值。"""
    if resolved.source == 'db':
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
                        acc_nav=resolved.acc_nav,  # 没有真实累计净值就留 NULL——不拿 unit 顶替（同 D185 口径）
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
    'resolve_nav_payload_batch',
    'resolve_unit_nav_batch',
    'clear_miss_cache',
    'DEFAULT_REMOTE_WINDOW_DAYS',
    'MAX_REMOTE_CODES',
    'EXACT',
    'AT_OR_BEFORE',
]
