# -*- coding: utf-8 -*-
# app/services/fund/fund_profile_on_demand.py
"""基金基础行的**按需建档**（榜单未关注基金首访 · L3 懒加载）。

## 为什么需要它（与 fund_nav_on_demand 的分工）

榜单里的基金大量**不在本地 `funds` 表**（用户没关注、没记过持仓，历史同步也没覆盖到）。
路由 `/fund/021179` 的前端已解析出 code，后端 `resolve_product()` 靠 hint 兜底能回 200，
页面外壳不白屏；但三个详情页接口——`fund-profile` / `fund-performance` /
`fund-holdings-detail`——第一行都是 ``db.query(Fund).filter(fund_code==code).first()``，
查不到就返回 None，视图转 404，前端各区块 catch 后显示空态。于是「榜单点进去没数据」。

本模块只补这一块缺口：**首访时若 `funds` 表没有该 code，就单只抓一次公开资料、建一条
基础行**（fund_code / name / full_name / fund_type_id / company_id，拿到多少写多少），
让那三个接口不再因「无 funds 行」而 404。允许首访稍慢（一次单只 HTTP），但不能空页。

**边界（重要，别越界）**：只建基础行。净值曲线、业绩指标、行业配置 / 持仓明细、风格箱
仍各自走既有链路：

- 净值历史：`fund_nav_on_demand` → `async_backfill` 后台补 `daily_worth`；
- 基金公司：`build_fund_profile` 里的 `ensure_fund_company` 按需补 `company_id`
  （本模块若已从详情拿到公司名会顺手经唯一写入口建行，拿不到就留 None 交给它）；
- 持仓 / 风格 / 评级：各自的同步 Job，首访无数据是可接受的「空态」，不是 404。

因此本模块**不写 daily_worth、不写持仓、不写风格**，也不改 `resolve_product()` 的 hint
行为——修的是「funds 行不存在」这个根因，不是加一个假装成功的后门：抓不到就静默降级，
那三个接口仍会如实地 404（诚实降级好过编造一行假数据）。

## 健壮性（每条都有代价，不是口号）

1. **零开销快路径**：已有行直接 `False`，只一次主键查询，不触网、不上锁。
2. **进程内串行锁**：SQLite 只有一个写者，且同一 code 双击 / 多端同时打开会重复抓同一份
   外部数据。回填低频（每只基金生命周期通常一次），串行的代价可接受。
3. **负缓存**：抓不到 / 写库失败的 code 进 `CacheService` 文件层 30 分钟负缓存（L1 内存
   LRU + L2 文件，跨进程 / 跨重启生效），避免「每次冷开都白等一次超时」；成功的已落库，
   下次走快路径，无需进负缓存。
4. **全局节流**：任意两次外部抓取至少间隔 `_MIN_FETCH_INTERVAL` 秒，防「遍历全市场」把
   公开源打爆。与 `fund_nav_on_demand` 不同，这里**等待而非跳过**——那条链路是后台、
   最好是尽力而为；本链路是同步首访，跳过就等于让这只基金 404，违背本模块的初衷。
5. **限时**：外部 HTTP 抓放在独立守护线程里，主线程最多等 `_FETCH_TIMEOUT_SECONDS` 秒，
   超时即视为抓取失败并降级；不会无限等，也不会因单个卡住的请求阻塞后续基金。
6. **失败静默**：任何异常都不外抛（绝不把「查不到」变成 500），按既有空态 / 404 降级。
7. **一键关停**：`FUND_PROFILE_ON_DEMAND_ENABLED=0/false/no/off` 即停，沿用
   `fund_nav_on_demand` / `fundfof_crowding` 的 `_TRUTHY_OFF` 白名单体例——空值 / 乱值
   不改变默认（默认开），避免误设空串意外关停整条链路。

## 合规

取数口是 `AkshareAdapter.fetch_fund_detail`（`ak.fund_info_ths`，天天基金**公开**资料页，
项目既有授权来源），不绕过任何鉴权。工程手法照
`docs/working-notes/external-source-policy-2026-09-30.md`：单只按需取、TTL 缓存、
全局节流、可一键关停、失败静默。公司行一律经 `get_or_create_fund_company` 唯一写入口，
类型映射一律经 `FundTypeResolver`，本模块不自建第二套解析标准。
"""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any, Dict, Optional

from loguru import logger
from sqlalchemy.orm import Session

from app.core.cache import CacheService

# 开关取值白名单（照 fund_nav_on_demand / fundfof_crowding 体例）：空值/乱值都按「开启」处理
_TRUTHY_OFF = {'0', 'false', 'no', 'off'}

# 外部抓取硬超时（秒）：用户接受首访稍慢，但不能无限等；超时即降级为「没抓到」。
_FETCH_TIMEOUT_SECONDS = 5.0
# 负缓存存活时长（秒）：30 分钟，与 fund_company_backfill / fund_nav_on_demand 同口径——
# 够用户刷新、切页都不重复打源，又不至于让「刚被源补上」的基金长期留白。
_MISS_TTL_SECONDS = 30 * 60
# 全局节流：任意两次外部抓取最小间隔（秒）。见模块 docstring 第 4 条「等待而非跳过」。
_MIN_FETCH_INTERVAL = 1.0

# 文件层负缓存（L1 内存 LRU + L2 文件，跨进程 / 跨重启生效）。
# 键按 code 分散、自带 TTL，没有批量清空接口（测试注入独立实例即可，见单测）。
_cache = CacheService(namespace='fund_profile_on_demand')

# 回填段（外部请求 + 建行 + 写库）串行锁，见模块 docstring 第 2 条。
_LOCK = threading.Lock()
# 上一次外部抓取的 monotonic 时刻；None = 本进程尚未抓过（不用 0.0 当默认值——
# monotonic() 是进程启动后的秒数，进程刚起时只有几百秒，0.0 会被当成「刚抓过」）。
_last_fetch_at: Optional[float] = None

# 详情里真正能拿来建行的字段；全都空 = 源没给有效资料（按失败处理进负缓存）。
_DETAIL_VALUE_KEYS = (
    'fund_full_name',
    'fund_type_raw',
    'company_name',
    'create_time',
    'benchmark',
    'risk_level',
    'manager_names',
)


def enabled() -> bool:
    """按需建档开关：默认开启，显式置 0/false/no/off 即关停。"""
    return os.getenv('FUND_PROFILE_ON_DEMAND_ENABLED', '1').strip().lower() not in _TRUTHY_OFF


def reset_state() -> None:
    """清进程内状态（测试与需强制重试的场景用）。

    文件层负缓存的键按 code 分散、自带 TTL，由测试注入独立 ``CacheService`` 实例隔离，
    这里不代劳（为测试专造一个批量清空接口反而是负担）。
    """
    global _last_fetch_at
    with _LOCK:
        _last_fetch_at = None


def _fetch_fund_detail(code: str) -> Dict[str, Any]:
    """单只取数 seam（放在模块级，便于单测 monkeypatch，不打真实网络）。"""
    from app.services.adapters.akshare_adapter import AkshareAdapter

    return AkshareAdapter().fetch_fund_detail(code)


def _fetch_with_timeout(code: str) -> Dict[str, Any]:
    """在独立线程里抓取，主线程硬等至多 `_FETCH_TIMEOUT_SECONDS` 秒。

    为什么用线程而不是给 requests 传 timeout：取数口 ``fetch_fund_detail`` 不接受 timeout
    参数，底层走全局 requests_patch（默认 30s + 重试）；这里给一个墙钟上限，超时即降级。
    工作线程是 ``shutdown(wait=False)`` 后自生自灭（底层 HTTP 仍有自己的超时，不会永久挂住），
    不会拖住已超时的请求；且整段调用被 ``_LOCK`` 串行化，同一时刻最多一个抓取线程。
    """
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f'fund-profile-ondemand-{code}')
    try:
        future = pool.submit(_fetch_fund_detail, code)
        return future.result(timeout=_FETCH_TIMEOUT_SECONDS)
    except FutureTimeout:
        logger.warning(f'按需建行：抓取基金 {code} 基础信息超时（>{_FETCH_TIMEOUT_SECONDS}s），静默降级')
        return {}
    finally:
        pool.shutdown(wait=False)


def _miss_key(code: str) -> str:
    return f'base_row_miss:{code}'


def _remember_miss(code: str) -> None:
    """记一次失败到负缓存（不让一次网络抖动固化成永久留白——只缓存 TTL，不写库）。"""
    try:
        _cache.set(_miss_key(code), '1', ttl=_MISS_TTL_SECONDS)
    except Exception as e:  # 缓存层故障不该影响主流程
        logger.warning(f'按需建行：写负缓存失败 fund {code}: {e}')


def _usable_detail(detail: Dict[str, Any]) -> bool:
    return bool(detail) and any(detail.get(key) for key in _DETAIL_VALUE_KEYS)


def _fund_exists(db: Session, code: str) -> bool:
    from app.domains.funds.models import Fund

    return db.query(Fund.fund_code).filter(Fund.fund_code == code).first() is not None


def _create_base_row(db: Session, code: str) -> bool:
    """（调用方已持 `_LOCK`）单只抓取 → 建行落库；抓不到 / 写失败静默降级。

    从 `ensure_fund_base_row` 拆出，让主函数只做路径判定（已有行 / 负缓存 / 关停 /
    锁内复查 / 节流），本函数专管「抓取 + 建行」这一段 IO 与写事务——职责单一，
    圈复杂度也才压得进 services 层新文件的上限。
    """
    from app.domains.funds.models import Fund
    from app.services.sync.company_resolver import get_or_create_fund_company
    from app.services.sync.fund_type_resolution import FundTypeResolver

    try:
        detail = _fetch_with_timeout(code)
    except Exception as e:  # 取数口任何异常都不外抛
        logger.warning(f'按需建行：抓取基金 {code} 基础信息失败: {e}')
        detail = {}

    if not _usable_detail(detail):
        _remember_miss(code)
        return False

    try:
        full_name = detail.get('fund_full_name') or None
        benchmark = detail.get('benchmark') or None
        fund = Fund(
            fund_code=code,
            # name 列 NOT NULL：详情口只给全称，拿全称顶上；连全称都没有就用 code 兜底。
            name=(full_name or code)[:80],
            full_name=full_name[:100] if full_name else None,
            risk_level=detail.get('risk_level'),
            benchmark=benchmark[:200] if benchmark else None,
            create_time=detail.get('create_time'),
        )

        # 基金类型映射：文本 -> canonical ID 一律复用 FundTypeResolver（与 enrich / type job 同源）
        raw_type = detail.get('fund_type_raw')
        if raw_type:
            type_id, variety_id = FundTypeResolver(db).resolve(raw_type, detail.get('fund_variety_raw'))
            fund.fund_type_id = type_id
            fund.fund_variety_id = variety_id

        # 基金公司：唯一写入口，拿不到 / 解析失败就留 None 交给 build_fund_profile 的回填
        company_name = detail.get('company_name')
        if company_name:
            try:
                fund.company_id = get_or_create_fund_company(db, company_name)
            except Exception as e:
                logger.warning(f'按需建行：基金 {code} 公司「{company_name}」解析失败，留空: {e}')

        db.add(fund)
        db.flush()  # autoflush=False：先 flush 让新行与外键关系在本事务内可见
        db.commit()
    except Exception:
        db.rollback()  # 失败一律回滚整段，不留「类型建好了、基金没建上」的半成品
        logger.warning(f'按需建行：基金 {code} 写库失败，已回滚', exc_info=True)
        _remember_miss(code)
        return False

    logger.info(f'按需建行：新建基金 {code} 基础行（full_name={full_name}）')
    return True


def ensure_fund_base_row(db: Session, fund_code: str) -> bool:
    """确保该 code 在 `funds` 表有基础行，返回**是否新建了行**。

    三条路径，从便宜到贵：

    1. **已有行** → 一次主键查询即返回 ``False``，零外部请求（绝大多数基金与二次访问）；
    2. **命中负缓存** → 立即返回 ``False``，不再打外部源（防「每次冷开都白等超时」）；
    3. **单只抓取并建行** → 交给 `_create_base_row`（取公开详情 → 类型 / 公司经既有写入口
       解析 → 写 ``funds`` 行并提交）；抓不到 / 写库失败一律静默降级 ``False`` + 负缓存。

    ``False`` 只表示「本函数没有新建行」，**不是错误**：可能是已有行、被关停、命中负缓存、
    抓取失败或源确实没有这只基金。调用方无需区分，照常走后续 build_* 流程即可。

    **建行会 commit**（在 `_create_base_row` 里）：建行要跨请求存活就必须落库，调用方持有的
    正是 market 域会话。注意 SessionLocal ``autoflush=False``（项目已知坑）：新建行要读回 id /
    让外键关系可见，必须先 ``db.flush()`` 再读，最后 ``db.commit()``。失败一律 ``rollback()``。
    """
    global _last_fetch_at

    code = (fund_code or '').strip()
    if not code or not enabled():
        return False
    if _fund_exists(db, code):  # 路径 1：已有行，零开销
        return False
    if _cache.get(_miss_key(code)) is not None:  # 路径 2：负缓存
        return False

    with _LOCK:  # 路径 3：串行化
        # 抢锁期间可能已被另一个请求建好（双击 / 多端同时打开），复查一次。
        if _fund_exists(db, code):
            return False
        if _cache.get(_miss_key(code)) is not None:
            return False

        # 全局节流：等待而非跳过（见模块 docstring 第 4 条）。
        now = time.monotonic()
        if _last_fetch_at is not None:
            remaining = _MIN_FETCH_INTERVAL - (now - _last_fetch_at)
            if remaining > 0:
                time.sleep(remaining)
        _last_fetch_at = time.monotonic()

        return _create_base_row(db, code)


def safe_ensure_fund_base_row(db: Session, code: str, *, enabled: bool = True) -> None:
    """build_* 共用的静默入口：集中 try/except，避免每个 service 各写一遍。

    `enabled=False` 时纯跳过（fund_profile 的 `allow_backfill=False` 只读契约）。
    """
    if not enabled:
        return
    try:
        ensure_fund_base_row(db, code)
    except Exception as e:  # noqa: BLE001 - 读路径绝不能因按需建档失败而 500
        logger.warning(f'按需建档失败 fund {code}: {e}')
