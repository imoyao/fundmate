# -*- coding: utf-8 -*-
"""金牛银行理财全市场目录搜索（#3407 / #3410）。

## 为什么需要它

一期的搜索源只查 ``positions`` 表（用户自己录过的产品，见
:mod:`app.services.bank_wealth_search`）。首次录入时用户手里只有产品名，没有登记编码
—— 而 ``symbol`` 必须是登记编码（D121 身份键），于是「不知道编码就记不了账」。
本模块补上这一段：按产品名向金牛要全市场候选，选中即带出编码。

## 上游实测（2026-12-03，``www.jnami.cn/bank-product-query``）

``query_product`` 的 ``product_name`` 支持模糊匹配，返回 50+ 字段，**字段名是中文**：

=========================  ====================================  ==========================
记账需要                    上游字段                               实测样例
=========================  ====================================  ==========================
symbol（身份键）            ``产品登记编码``                       ``C3209321000192``
名称                       ``产品名称``                           ``嘉善农商银行"善嘉·天天利"3号…``
到期日                     ``产品到期日``                         ``20220104``（可 null）
状态                       ``产品状态(在售、存续、终止等)``         ``已到期`` / ``存续``
发行机构                   ``产品发行机构名称``                   ``浙江嘉善农村商业银行股份有限公司``
风险等级                   ``产品风险等级``                       ``中低``
金牛代码                   ``金牛代码``                           ``80031586``（整数）
=========================  ====================================  ==========================

⚠️ 登记编码**不是只有 ``Z`` 开头**：实测 ``C`` 开头同样存在（``C3209321000192``）。
D121 只要求「银登中心登记编码」，没有约定前缀，落库归一化靠 ``symbol_identity``，
不要在这里补前缀。

⚠️ **同一登记编码可能对应多个份额类别**（实测 2026-12-03）::

    Z7001620000047  金牛 80039020  招银理财…002号…C款   运行期
    Z7001620000047  金牛 80039021  招银理财…002号…A款   运行期
    Z7001620000047  金牛 80039022  招银理财…002号…B款   运行期

``产品登记编码`` 按「产品」登记，份额类别（A/B/C 款）只体现在名称与 ``金牛代码`` 上。
故 D121「登记编码即唯一身份」这条在**份额类别维度上不成立**：这三条落库都是同一个
``symbol``、会合并成一条持仓。本模块按 ``code`` 去重（保留排序后最活跃的那条），
避免用户在下拉里看到三条编码一模一样、选哪条结果都相同的候选；**不擅自改 symbol 口径**
—— 那是 D121 级的决策，需要 owner 裁定（已记为 #3407 的已知风险）。

⚠️ ``产品到期日`` 的哨兵值：开放式产品用 ``2099-12-31`` 表示「无固定期限」，
直接落库会让「距到期 N 天」变成两万多天。故年份 ≥ ``_MATURITY_SENTINEL_YEAR`` 的
一律转 ``None``，原始值留在 ``extra['maturity_raw']`` 以便追溯。

## 三条纪律

1. **编码为空的产品一律丢弃**：``symbol`` 是身份键，空串会让所有无编码产品合并成
   一条持仓 —— 正是 D121 要避开的形态（宁可少一个候选，也不能静默合并两笔钱）。
2. **不按状态过滤，只如实带出**：补记历史时「已到期」正是用户要找的产品。状态进
   ``extra`` 由前端展示；排序上只把「存续 / 在售」提前，**不丢弃**其余。
3. **不传 ``capability``**：搜索在请求事务内同步发生，``record_call`` 会写
   ``mcp_call_logs`` —— 请求级事务跨网络调用会把写锁占满（#3135 同族教训）。审计走
   日志，不落库。

## 为什么不做单飞

``fund_service._external_fund_list`` 的单飞是必需的（一次 3MB / 14s）。这里单次
0.1 分、返回几十 KB，前端又有 300ms 防抖，并发重复最多 2~3 次（0.3 分）—— 为它引入
per-key 锁的复杂度不划算。只做 TTL 缓存 + 失败负缓存。
"""

import json
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import requests
from loguru import logger

from app.core.constants import USER_AGENT
from app.services.mcp import get_provider
from app.services.mcp.credentials import DataScope, is_configured, resolve_token

PROVIDER = 'jnami'
TOOL = 'query_product'

#: 搜索专用超时：比 ``DEFAULT_REQUEST_TIMEOUT``（15s）短 —— 搜索是交互链路，
#: 宁可少几个候选也不能把下拉框卡住 15 秒（失败走负缓存，60s 内不再重试）。
SEARCH_TIMEOUT = 6

#: 上游单次返回条数（按次计费 0.1 分，与条数无关 ⇒ 多取一些再本地排序不吃亏）
UPSTREAM_LIMIT = 20
#: 给前端的候选条数上限（与 ``asset_search._PER_PROVIDER_LIMIT`` 同量级）
RESULT_LIMIT = 10

_CACHE_TTL = 24 * 3600
_FAIL_TTL = 60
_CACHE_MAX = 500

#: 「已结束」的状态前缀：只用于排序靠后，**不用于过滤**（纪律 2）。
#: 用黑名单而不是白名单：上游状态枚举未公开，实测出现过「运行期」——白名单
#: （存续/在售/开放）会把它误判成非活跃，把正常产品排到已到期之后。
_INACTIVE_STATUS_PREFIXES = ('已到期', '终止', '已终止', '提前终止')

#: 到期日哨兵：开放式产品用 ``2099-12-31`` 表示「无固定期限」。
#: 理财没有 2090 年后到期的真实产品，故 >= 该年份一律视为无固定期限。
_MATURITY_SENTINEL_YEAR = 2090

_cache: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
_fail_ts = 0.0
_lock = threading.Lock()
_transport: Optional[Any] = None


def reset_state() -> None:
    """清空缓存与传输层单例（测试用；生产不调用）。"""
    global _fail_ts, _transport
    with _lock:
        _cache.clear()
        _fail_ts = 0.0
        _transport = None


def is_available() -> bool:
    """金牛凭据是否已配置（未配置时本搜索源静默缺席，不是故障）。"""
    return is_configured(PROVIDER)


def search_catalog_provider(db: Any, q: str) -> List[Dict[str, Any]]:
    """聚合搜索 Provider 入口（``(db, q) -> list``，与其它源同契约）。

    准入判据比 ``_search_funds`` 的 akshare 兜底宽：外部源一次只花 0.1 分，不必像
    3MB/14s 那样严格。**只在「本地基金已命中」时跳过** —— 那时用户在搜基金，不是理财。
    本地理财已命中**不**跳过：用户可能想看全市场同名产品，而本地只有他自己录过的那几只。
    """
    if not is_available():
        return []
    if _local_fund_hit(db, q):
        return []
    return search_catalog(q)


def _local_fund_hit(db: Any, q: str) -> bool:
    """本地 funds 是否已有命中。

    直接复用 :meth:`FundService.search_funds` 并把 ``external_gate`` 钉成恒 ``False``：
    只查本地表、绝不触发 akshare 全量拉取，同时避免「另写一份等价的 LIKE 查询」
    —— 判据与实际搜索若分两处实现必然漂移。
    """
    try:
        from app.services.fund_service import FundService

        return bool(FundService.search_funds(db, q, external_gate=lambda: False))
    except Exception as e:  # noqa: BLE001 - 判据失败按「未命中」放行（宁可多花 0.1 分）
        logger.warning(f'理财目录准入判据失败（按未命中处理）: {e}')
        return False


def search_catalog(keyword: str) -> List[Dict[str, Any]]:
    """按产品名 / 登记编码搜全市场理财，返回聚合搜索的统一信封。

    Args:
        keyword: 用户输入。走上游 ``keyword`` 参数 —— 它同时尝试匹配金牛代码、产品代码、
            产品登记编码（精确）与产品名称（模糊），因此「输名字」和「贴编码」都覆盖，
            不需要在本地判断用户输的是哪一种。

    Returns:
        信封 ``{code, name, asset_type, market, venue, extra}``；``code`` 为产品登记编码。
        不可用 / 上游失败 / 零命中一律返回 ``[]``（单源失败不阻断整体搜索）。
    """
    kw = (keyword or '').strip()
    if len(kw) < 2:
        # 单字符搜索命中面过宽（「利」「鑫」能匹配上万只），既费额度也没用
        return []

    cached = _read_cache(kw)
    if cached is not None:
        return cached

    rows = _fetch(kw)
    if rows is None:
        return []

    candidates = [c for c in (_to_candidate(r) for r in rows) if c is not None]
    # 先排序再按 code 去重：同登记编码的多个份额类别只保留「最活跃」那条的名称，
    # 避免下拉里出现三条编码相同、选哪条结果都一样的候选（见模块 docstring 实测）。
    candidates.sort(key=_sort_key)
    deduped: List[Dict[str, Any]] = []
    seen: set = set()
    for item in candidates:
        if item['code'] in seen:
            continue
        seen.add(item['code'])
        deduped.append(item)
    result = deduped[:RESULT_LIMIT]

    _write_cache(kw, result)
    return result


def _sort_key(item: Dict[str, Any]) -> int:
    """已结束的排后，其余保持上游相对顺序（``sorted`` 稳定）。"""
    status = str(item.get('extra', {}).get('status') or '')
    return 1 if status.startswith(_INACTIVE_STATUS_PREFIXES) else 0


def _to_candidate(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """上游一行 → 聚合搜索信封；登记编码为空返回 ``None``（纪律 1）。"""
    if not isinstance(row, dict):
        return None
    code = str(row.get('产品登记编码') or '').strip().upper()
    if not code:
        return None
    name = str(row.get('产品名称') or '').strip() or code
    return {
        'code': code,
        'name': name,
        'asset_type': 'bank_wealth',
        # 理财在银行渠道销售、不在交易所撮合，无市场与场所归属（core/venues 的 NO_VENUE）
        'market': '',
        'venue': '',
        'extra': {
            'status': str(row.get('产品状态(在售、存续、终止等)') or '').strip(),
            'issuer': str(row.get('产品发行机构名称') or '').strip(),
            'risk': str(row.get('产品风险等级') or '').strip(),
            'maturity_date': _normalize_date(row.get('产品到期日')),
            # 原始值留档：哨兵值（2099-12-31）被转 None 后仍可追溯上游到底给了什么
            'maturity_raw': str(row.get('产品到期日') or '').strip() or None,
            'invest_type': str(row.get('投资类型') or '').strip(),
            # 供后续 query_product_nav 取净值（J4），不在本期消费
            'jnami_id': row.get('金牛代码'),
        },
    }


def _normalize_date(value: Any) -> Optional[str]:
    """``20220104`` → ``2022-01-04``；无法识别或为哨兵值返回 ``None``（不猜）。"""
    text = str(value or '').strip()
    if len(text) != 8 or not text.isdigit():
        return None
    if int(text[:4]) >= _MATURITY_SENTINEL_YEAR:
        # 2099-12-31 = 「无固定期限」，不是真实到期日（见模块 docstring）
        return None
    return f'{text[:4]}-{text[4:6]}-{text[6:]}'


def _fetch(keyword: str) -> Optional[List[Dict[str, Any]]]:
    """打一次上游；失败返回 ``None`` 并记负缓存（不抛给聚合搜索）。"""
    global _fail_ts
    now = time.time()
    with _lock:
        if _fail_ts and now - _fail_ts < _FAIL_TTL:
            return None

    args = {
        'keyword': keyword,
        # 只要要素，不要净值序列：候选列表用不上，且净值走 query_product_nav 更细
        'include_performance': False,
        'limit': UPSTREAM_LIMIT,
    }
    try:
        text = _get_transport().call_tool(TOOL, args, token=_token())
        payload = json.loads(text)
    except Exception as e:  # noqa: BLE001 - 外部源任何异常只降级不阻断（与聚合搜索同语义）
        with _lock:
            _fail_ts = time.time()
        logger.warning(f'银行理财目录搜索失败（负缓存 {_FAIL_TTL}s）: {e}')
        return None

    rows = payload.get('产品列表') if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        with _lock:
            _fail_ts = time.time()
        logger.warning(f'银行理财目录搜索返回结构异常（负缓存 {_FAIL_TTL}s）: {str(payload)[:200]}')
        return None
    return rows


def _token() -> str:
    return resolve_token(PROVIDER, DataScope.PUBLIC_MARKET)


def _get_transport() -> Any:
    """传输层单例（握手只做一次，靠 ``transport`` 自己的 token 指纹校验换 key 重握）。"""
    global _transport
    with _lock:
        if _transport is not None:
            return _transport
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
            return session.post(provider.base_url(), json=payload, headers=headers, timeout=SEARCH_TIMEOUT)

        _transport = provider.build_transport(post)
        return _transport


def _read_cache(keyword: str) -> Optional[List[Dict[str, Any]]]:
    with _lock:
        hit = _cache.get(keyword)
        if hit is None:
            return None
        ts, data = hit
        if time.time() - ts > _CACHE_TTL:
            _cache.pop(keyword, None)
            return None
        return data


def _write_cache(keyword: str, data: List[Dict[str, Any]]) -> None:
    with _lock:
        if len(_cache) >= _CACHE_MAX:
            # 简单淘汰：丢掉最早写入的一批（搜索关键词没有访问频次统计，LRU 不值当）
            for key in list(_cache)[: _CACHE_MAX // 5]:
                _cache.pop(key, None)
        _cache[keyword] = (time.time(), data)
