# -*- coding: utf-8 -*-
"""银行理财目录的落库与本地检索（#3407 二期：把付费接口变成一次性成本）。

## 一句话

上游按次计费 ⇒ 每个关键词只许打一次，结果必须落库；之后所有搜索都是本地 SQL。

## 三条路径

============================  ======================  ====================================
路径                           触发                    上游调用
============================  ======================  ====================================
``search_local``              每次搜索（主路径）         **零次**（只读本地表）
``sync_keyword``              本地零命中时定向补一次      1 次宽表查询（落库后永久命中）
``ensure_detail``             用户选中某只产品时         1 次详情查询（该产品一生一次）
``sync_snapshot``             定时/CLI 全量刷新          约 92 次（11.4 万条 ÷ 1241 条/页）
============================  ======================  ====================================

## 为什么搜索时写库要「先结束读事务」

搜索 provider 在**请求事务内**被调用（``asset_search.SEARCH_PROVIDERS`` 契约是
``(db, q) -> list``）。若带着读事务去调上游（秒级网络往返），这段时间写锁状态由 SQLAlchemy
的隐式事务决定，同库其它写请求会撞 ``database is locked``（#3135 / #3326 同族教训）。

故 ``sync_keyword`` 的次序固定为：**commit 结束读事务 → 调上游 → 新事务写入 → commit 释放**。
写锁只占 upsert 的几十毫秒，不覆盖网络往返。

## 宽表与详情的分工

宽表（``query_wide_daily``）给身份、名称、机构、风险、期限与收益指标，**不给**到期日、
产品状态、业绩基准、产品代码 —— 这四项只有详情接口有。故：

- 搜索候选只依赖宽表列，永不因缺详情而不可用；
- 详情列由 ``ensure_detail`` 在用户选中时补，缺值以 ``detail_fetched_at`` 区分
  「没补过」与「上游确实没有」。

## 单位与哨兵

- ``业绩比较基准`` 是**百分点数值**（实测 ``0.9`` / ``1.9`` 对应描述里的 ``0.0090~0.0190``），
  原样落库，展示层按「%」拼接，**不在这里乘 100**（换算放错层会让两个地方各错一半）。
- ``产品到期日`` 的 ``2099-12-31`` 表示「无固定期限」，转 ``None``；原值留在 ``detail_json``。
- ``产品ID``（金牛代码）上游给的是整数，落库统一转 ``str`` —— ``positions.symbol`` 是字符串，
  两种类型混用会在等值比较上静默失配。
"""

import json
from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence

import requests
from loguru import logger
from sqlalchemy import or_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.constants import USER_AGENT
from app.core.time_utils import now_shanghai
from app.models.bank_wealth_product import DETAIL_COLUMNS, BankWealthProduct
from app.services.mcp import get_provider
from app.services.mcp.credentials import DataScope, is_configured, resolve_token

PROVIDER = 'jnami'
WIDE_TOOL = 'query_wide_daily'
DETAIL_TOOL = 'query_product'

#: 宽表单页条数。实测上限 2000 会被服务端按 900KB 预算收敛到约 1241 条（8 列裁剪时），
#: 故这里直接按 2000 请求、以响应里的 ``下一页offset`` 为准 —— 不要自己算 ``offset += limit``，
#: 那会跳页（服务端实际给的比请求的少）。
WIDE_PAGE_LIMIT = 2000

#: 目录同步要的列（裁剪能把单页条数拉高，直接省钱）
WIDE_FIELDS = [
    '产品ID',
    '产品登记编码',
    '产品名称',
    '发行机构',
    '机构类型',
    '运作模式',
    '募集方式',
    '投资类型一级',
    '投资类型二级',
    '期限类型',
    '风险等级',
    '币种',
    '存续余额(亿元)',
    '近1月年化收益率',
    '近3月年化收益率',
    '近6月年化收益率',
    '近1年年化收益率',
    '近2年年化收益率',
    '近1月最大回撤率',
    '近3月最大回撤率',
    '近6月最大回撤率',
    '近1年最大回撤率',
    '近2年最大回撤率',
]

#: 宽表列 → 表列（不在这里的进 ``metrics_json``）
_WIDE_MAP = {
    '产品ID': 'symbol',
    '产品登记编码': 'reg_code',
    '产品名称': 'name',
    '发行机构': 'issuer',
    '机构类型': 'issuer_type',
    '运作模式': 'operation_mode',
    '募集方式': 'raise_mode',
    '投资类型一级': 'invest_type',
    '投资类型二级': 'invest_type_sub',
    '期限类型': 'term_type',
    '风险等级': 'risk_level',
    '币种': 'currency',
    '存续余额(亿元)': 'balance_yi',
}

#: 收益/回撤指标：只进 JSON（记账不用，参考收益展示要用）
_METRIC_FIELDS = (
    '近1月年化收益率',
    '近3月年化收益率',
    '近6月年化收益率',
    '近1年年化收益率',
    '近2年年化收益率',
    '近1月最大回撤率',
    '近3月最大回撤率',
    '近6月最大回撤率',
    '近1年最大回撤率',
    '近2年最大回撤率',
)

#: 详情列 → 表列
_DETAIL_MAP = {
    '产品代码': 'product_code',
    '产品名称': 'name',
    '产品名称简称（新华）': 'short_name',
    '产品状态(在售、存续、终止等)': 'status',
    '产品成立日期': 'established_on',
    '产品到期日': 'maturity_date',
    '业绩比较基准下限': 'bench_low',
    '业绩比较基准上限': 'bench_high',
    '业绩基准描述': 'bench_desc',
    '产品最低持有期(或投资运作周期)带单位': 'min_holding',
    '开放周期': 'open_cycle',
    '最低认购金额（万元）': 'min_buy_wan',
    '产品销售对象（个人、机构）': 'sale_target',
    '产品发行机构名称': 'issuer',
    '产品风险等级': 'risk_level',
    '产品登记编码': 'reg_code',
}

#: 到期日哨兵：开放式产品用 2099-12-31 表示「无固定期限」。理财没有 2090 年后到期的
#: 真实产品，故 >= 该年份一律视为无固定期限（同 ``bank_wealth_catalog`` 口径）。
_MATURITY_SENTINEL_YEAR = 2090

#: 「已结束」状态前缀：只用于排序靠后，**不用于过滤**（补记历史时「已到期」正是要找的）。
#: 用黑名单而非白名单：上游枚举未公开，实测有「运行期」，白名单会把它误判成非活跃。
_INACTIVE_STATUS_PREFIXES = ('已到期', '终止', '已终止', '提前终止')

#: 单次搜索的候选上限（与 ``asset_search._PER_PROVIDER_LIMIT`` 同量级）
RESULT_LIMIT = 10
#: 定向补拉时向上游要的条数
KEYWORD_FETCH_LIMIT = 20

#: 交互链路超时：宁可少几个候选，也不把下拉框卡住 15 秒
SEARCH_TIMEOUT = 6
#: 全量同步超时：单页 1241 条要传输，6 秒不够
SYNC_TIMEOUT = 60


def is_available() -> bool:
    """金牛凭据是否已配置（未配置时目录能力静默缺席，不是故障）。"""
    return is_configured(PROVIDER)


def normalize_date(value: Any) -> Optional[date]:
    """``20220104`` / ``2022-01-04`` → ``date``；无法识别或哨兵值返回 ``None``（不猜）。"""
    text = str(value or '').strip()
    if not text:
        return None
    digits = text.replace('-', '')
    if len(digits) != 8 or not digits.isdigit():
        return None
    if int(digits[:4]) >= _MATURITY_SENTINEL_YEAR:
        return None
    try:
        return date(int(digits[:4]), int(digits[4:6]), int(digits[6:]))
    except ValueError:
        return None


# ── 本地检索 ─────────────────────────────────────────────────────────────


def search_local(db: Session, keyword: str, limit: int = RESULT_LIMIT) -> List[Dict[str, Any]]:
    """查本地目录，返回聚合搜索信封（``code`` = 金牛代码，份额级）。

    检索覆盖四列：产品名、金牛代码（精确）、登记编码（含 A/B/C 共享的产品级编码）、发行机构。
    覆盖登记编码是刻意的 —— 一期用户手里拿的是说明书上的登记编码，粘进来要能搜到。
    """
    kw = (keyword or '').strip()
    if len(kw) < 2:
        return []
    like = f'%{_escape_like(kw)}%'
    rows = (
        db.query(BankWealthProduct)
        .filter(
            or_(
                BankWealthProduct.name.like(like, escape='\\'),
                BankWealthProduct.reg_code.like(like, escape='\\'),
                BankWealthProduct.issuer.like(like, escape='\\'),
                BankWealthProduct.symbol == kw,
            )
        )
        # 存续余额大的（主流产品）排前面；未补详情的行没有 status，靠余额排序即可
        .order_by(BankWealthProduct.balance_yi.is_(None), BankWealthProduct.balance_yi.desc())
        .limit(limit)
        .all()
    )
    return [to_candidate(r) for r in rows]


def to_candidate(row: BankWealthProduct) -> Dict[str, Any]:
    """目录行 → 聚合搜索统一信封（``asset_search`` 的契约）。"""
    return {
        'code': row.symbol,
        'name': row.name,
        'asset_type': 'bank_wealth',
        # 理财在银行渠道销售、不在交易所撮合，无市场与场所归属（core/venues 的 NO_VENUE）
        'market': '',
        'venue': '',
        'extra': {
            'reg_code': row.reg_code,
            'status': row.status or '',
            'issuer': row.issuer or '',
            'risk_level': row.risk_level or '',
            'invest_type': row.invest_type or '',
            'term_type': row.term_type or '',
            'maturity_date': row.maturity_date.isoformat() if row.maturity_date else None,
            'detail_ready': row.detail_fetched_at is not None,
        },
    }


def get_by_symbol(db: Session, symbol: str) -> Optional[BankWealthProduct]:
    return db.query(BankWealthProduct).filter(BankWealthProduct.symbol == str(symbol).strip()).one_or_none()


# ── 落库 ─────────────────────────────────────────────────────────────────


def upsert_wide_rows(db: Session, rows: Sequence[Dict[str, Any]]) -> int:
    """宽表行 → 目录表（``ON CONFLICT(symbol) DO UPDATE``，只写目录列）。

    为什么不用 ``INSERT OR REPLACE``：那是删行再插 —— 会换主键、重置 ``created_at``，
    更致命的是把**详情列清空**（宽表没有这些字段），用户补过的到期日会凭空消失。
    故 set_ 只取 ``CATALOG_COLUMNS``，详情列原样保留。

    返回实际提交的行数（被丢弃的无编码行不计）。
    """
    values = [v for v in (_wide_row_to_values(r) for r in rows) if v is not None]
    if not values:
        return 0

    table_insert = pg_insert if db.get_bind().dialect.name == 'postgresql' else sqlite_insert
    stmt = table_insert(BankWealthProduct).values(values)
    update_cols = {c: getattr(stmt.excluded, c) for c in _WIDE_UPDATE_COLUMNS}
    db.execute(stmt.on_conflict_do_update(index_elements=['symbol'], set_=update_cols))
    db.commit()
    return len(values)


def upsert_detail(db: Session, values: Dict[str, Any]) -> bool:
    """详情 → 已存在的目录行（只更新详情列）。行不存在时先建最小行再补详情。"""
    symbol = str(values.get('symbol') or '').strip()
    if not symbol:
        return False
    row = get_by_symbol(db, symbol)
    if row is None:
        # 目录里没有（用户直接手填了编码）—— 建行，避免详情落空
        row = BankWealthProduct(symbol=symbol, name=str(values.get('name') or symbol))
        db.add(row)
    for col in DETAIL_COLUMNS:
        if col in values and values[col] is not None:
            setattr(row, col, values[col])
    row.detail_fetched_at = values.get('detail_fetched_at') or now_shanghai()
    db.commit()
    return True


#: 宽表 upsert 允许覆盖的列（**不含**详情列与 created_at）
_WIDE_UPDATE_COLUMNS = (
    'reg_code',
    'name',
    'issuer',
    'issuer_type',
    'operation_mode',
    'raise_mode',
    'invest_type',
    'invest_type_sub',
    'term_type',
    'risk_level',
    'currency',
    'balance_yi',
    'metrics_json',
    'snapshot_date',
    'upstream_written_at',
    'synced_at',
)


def _wide_row_to_values(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """宽表一行 → 列字典；无金牛代码返回 ``None``（身份键为空会让所有产品并成一行）。"""
    if not isinstance(row, dict):
        return None
    symbol = str(row.get('产品ID') or '').strip()
    if not symbol:
        return None
    name = str(row.get('产品名称') or '').strip()
    if not name:
        return None

    values: Dict[str, Any] = {'symbol': symbol, 'name': name}
    for upstream_key, col in _WIDE_MAP.items():
        if upstream_key in ('产品ID', '产品名称'):
            continue
        raw = row.get(upstream_key)
        if col == 'balance_yi':
            values[col] = _to_float(raw)
        else:
            text = str(raw or '').strip()
            values[col] = text or None

    metrics = {k: _to_float(row.get(k)) for k in _METRIC_FIELDS if row.get(k) is not None}
    values['metrics_json'] = json.dumps(metrics, ensure_ascii=False) if metrics else None
    values['snapshot_date'] = normalize_date(row.get('统计日期'))
    values['upstream_written_at'] = str(row.get('写入时间') or '').strip() or None
    values['synced_at'] = now_shanghai()
    return values


def _detail_row_to_values(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """详情一行 → 列字典；金牛代码为空返回 ``None``。"""
    if not isinstance(row, dict):
        return None
    symbol = str(row.get('金牛代码') or '').strip()
    if not symbol:
        return None
    values: Dict[str, Any] = {'symbol': symbol}
    for upstream_key, col in _DETAIL_MAP.items():
        raw = row.get(upstream_key)
        if col in ('established_on', 'maturity_date'):
            values[col] = normalize_date(raw)
        elif col in ('bench_low', 'bench_high', 'min_buy_wan'):
            values[col] = _to_float(raw)
        else:
            text = str(raw or '').strip()
            values[col] = text or None
    values['detail_json'] = json.dumps(row, ensure_ascii=False)
    values['detail_fetched_at'] = now_shanghai()
    return values


def _to_float(value: Any) -> Optional[float]:
    """数值列宽容转换：上游混用 ``0.0709`` / ``"0.0709"`` / ``null``，非法值一律 ``None``。"""
    if value is None or value == '':
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _escape_like(text: str) -> str:
    """转义 LIKE 通配符：用户输入 ``50%`` 不该变成「50 后面任意」。"""
    return text.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')


# ── 上游调用 ─────────────────────────────────────────────────────────────


def fetch_wide_page(
    offset: int = 0,
    limit: int = WIDE_PAGE_LIMIT,
    keyword: Optional[str] = None,
    snapshot_date: Optional[str] = None,
    timeout: int = SYNC_TIMEOUT,
) -> Optional[Dict[str, Any]]:
    """拉一页宽表；失败返回 ``None``（调用方决定是否继续/重试）。"""
    args: Dict[str, Any] = {
        'limit': limit,
        'offset': offset,
        # 固定按 f_id 升序：分页必须稳定，默认按余额降序会让翻页漏行（余额会变）
        'order_by': 'f_id',
        'order_dir': 'asc',
        'fields': WIDE_FIELDS,
    }
    if keyword:
        args['product_name'] = keyword
    if snapshot_date:
        args['snapshot_date'] = snapshot_date
    return _call_tool(WIDE_TOOL, args, timeout)


def fetch_detail(symbol: str, timeout: int = SEARCH_TIMEOUT) -> Optional[Dict[str, Any]]:
    """按金牛代码取单只详情（``keyword`` 精确匹配金牛代码/产品代码/登记编码）。"""
    payload = _call_tool(
        DETAIL_TOOL,
        {'keyword': str(symbol), 'include_performance': False, 'limit': 5},
        timeout,
    )
    if not payload:
        return None
    rows = payload.get('产品列表')
    if not isinstance(rows, list):
        return None
    for row in rows:
        if isinstance(row, dict) and str(row.get('金牛代码') or '').strip() == str(symbol):
            return row
    return None


def _call_tool(tool: str, args: Dict[str, Any], timeout: int) -> Optional[Dict[str, Any]]:
    """调一次上游并解析；任何异常只降级为 ``None``（目录是可选增强，不能阻断搜索）。"""
    try:
        text = _get_transport(timeout).call_tool(tool, args, token=_token())
        payload = json.loads(text)
    except Exception as e:  # noqa: BLE001 - 外部源失败一律降级（与聚合搜索同语义）
        logger.warning(f'银行理财上游调用失败（{tool}）: {e}')
        return None
    return payload if isinstance(payload, dict) else None


def _token() -> str:
    return resolve_token(PROVIDER, DataScope.PUBLIC_MARKET)


def _get_transport(timeout: int) -> Any:
    """每次新建传输层（握手一次）。

    不做模块级单例：全量同步用 60s 超时、搜索用 6s，单例会把超时钉死在第一次调用的值上。
    握手本身是本地开销（一次 POST），相对 0.1 分/次的调用费可忽略。
    """
    provider = get_provider(PROVIDER)
    token = _token()
    session = requests.Session()

    def post(payload: dict, sid: Optional[str]) -> Any:
        headers: Dict[str, str] = {
            **provider.auth_headers(token),
            'Accept': 'application/json, text/event-stream',
            'Content-Type': 'application/json',
            'User-Agent': USER_AGENT,
        }
        if sid:
            headers['Mcp-Session-Id'] = sid
        return session.post(provider.base_url(), json=payload, headers=headers, timeout=timeout)

    transport = provider.build_transport(post)
    transport._ensure_session(token)
    return transport


# ── 同步编排 ─────────────────────────────────────────────────────────────


def sync_keyword(db: Session, keyword: str) -> int:
    """按关键词定向补拉并落库，返回落库行数。

    **调用前必须先结束读事务**（见模块 docstring「为什么搜索时写库要…」）。
    本函数自己不做 commit —— 事务边界归调用方，避免它在别人的事务里偷偷提交。
    """
    kw = (keyword or '').strip()
    if len(kw) < 2:
        return 0
    payload = fetch_wide_page(offset=0, limit=KEYWORD_FETCH_LIMIT, keyword=kw)
    if not payload:
        return 0
    rows = payload.get('记录')
    if not isinstance(rows, list):
        return 0
    return upsert_wide_rows(db, rows)


def sync_snapshot(
    db: Session,
    max_pages: int = 200,
    snapshot_date: Optional[str] = None,
) -> Dict[str, Any]:
    """全量刷新（分页拉完整个快照）。返回统计字典，供 CLI/定时任务打印。

    Args:
        max_pages: 安全上限，防止上游分页元信息异常时无限翻页（每页 0.1 分）。
        snapshot_date: 指定快照日（默认上游最新）。补历史用。

    翻页以响应里的 ``下一页offset`` 为准 —— 服务端会按 900KB 预算收敛单页条数，
    自己算 ``offset += limit`` 会跳页。
    """
    offset = 0
    pages = 0
    total_rows = 0
    total_expected: Optional[int] = None
    while pages < max_pages:
        payload = fetch_wide_page(offset=offset, limit=WIDE_PAGE_LIMIT, snapshot_date=snapshot_date)
        if not payload:
            break
        rows = payload.get('记录')
        if not isinstance(rows, list) or not rows:
            break
        total_rows += upsert_wide_rows(db, rows)
        pages += 1
        if total_expected is None:
            expected = payload.get('满足条件总数')
            total_expected = int(expected) if isinstance(expected, (int, float)) else None
        next_offset = payload.get('下一页offset')
        if not isinstance(next_offset, int) or next_offset <= offset:
            break
        offset = next_offset

    stats = {
        'pages': pages,
        'rows': total_rows,
        'expected': total_expected,
        'completed': total_expected is None or total_rows >= total_expected,
    }
    logger.info(f'银行理财目录同步完成: {stats}')
    return stats


def ensure_detail(db: Session, symbol: str) -> Optional[BankWealthProduct]:
    """补全某只产品的详情（已补过直接返回，不再计费）。

    详情列缺失时前端拿不到到期日 —— 一期「封闭式产品按到期日结算」依赖它，
    所以这一步是选中产品的必经路径，不是可选优化。
    """
    row = get_by_symbol(db, symbol)
    if row is not None and row.detail_fetched_at is not None:
        return row

    detail = fetch_detail(symbol)
    if detail is None:
        return row
    values = _detail_row_to_values(detail)
    if values is None:
        return row
    upsert_detail(db, values)
    return get_by_symbol(db, symbol)


def iter_rows(db: Session, batch: int = 1000) -> Iterable[BankWealthProduct]:
    """按 id 游标遍历目录（导出/校验用，避免一次载入 11 万行）。"""
    last_id = 0
    while True:
        rows = (
            db.query(BankWealthProduct)
            .filter(BankWealthProduct.id > last_id)
            .order_by(BankWealthProduct.id)
            .limit(batch)
            .all()
        )
        if not rows:
            return
        for row in rows:
            yield row
        last_id = rows[-1].id


def catalog_size(db: Session) -> int:
    return db.query(BankWealthProduct).count()


def last_synced_at(db: Session) -> Optional[datetime]:
    """目录最近一次落库时间（前端可据此提示「目录是几天前的」）。"""
    row = db.query(BankWealthProduct).order_by(BankWealthProduct.synced_at.desc()).first()
    return row.synced_at if row else None
