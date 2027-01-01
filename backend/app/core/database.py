# -*- coding: utf-8 -*-
"""数据库连接与基础仓储类."""

import os
import sys
from contextlib import contextmanager
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo

from loguru import logger
from sqlalchemy import Column, DateTime, Engine, Integer, func, inspect
from sqlalchemy import exc as sa_exc
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, declarative_base, sessionmaker
from sqlalchemy.sql import visitors
from sqlalchemy.sql.annotation import Annotated

from app.core.db_factory import (
    DATA_DOMAIN_REGISTRY,
    DOMAIN_APP,
    DOMAIN_USER,
    DatabaseFactory,
    app_database_configured_vars,
    app_database_source_var,
    app_database_url,
    get_app_env,
    ignored_app_db_env_vars,
)
from app.core.migrations import (
    migrate_account_name_snapshot,
    migrate_advisor_portfolio_metadata,
    migrate_advisor_portfolio_metrics,
    migrate_advisor_portfolio_perf_columns,
    migrate_advisor_portfolio_provenance,
    migrate_allocation_source_columns,
    migrate_asset_major_category_current_to_cash,
    migrate_blackhorse_health_columns,
    migrate_channel_link_indexes,
    migrate_conversion_in_leg_snapshot,
    migrate_convertible_bond_enhanced_columns,
    migrate_family_members_ownership,
    migrate_fee_unique_indexes,
    migrate_fund_equity_position_period,
    migrate_fund_managers_split_tenures,
    migrate_fund_rating_columns,
    migrate_fund_risk_metrics_period_returns,
    migrate_fund_style_columns,
    migrate_fund_valuation_official_columns,
    migrate_index_valuation_htbr_columns,
    migrate_pnl_snapshot_net_worth_nullable,
    migrate_portfolios_unique_name,
    migrate_positions_cleared_at,
    migrate_positions_money_fund_flag,
    migrate_positions_price_columns,
    migrate_positions_snapshot_anchor,
    migrate_positions_state_check_constraints,
    migrate_positions_symbol_norm,
    migrate_sales_institution_pinyin_full,
    migrate_transaction_covered_position,
    migrate_transaction_fee_breakdown,
    migrate_transaction_plan_id,
    migrate_transaction_symbol_from_position,
    migrate_transactions_symbol_norm,
    migrate_users_username_unique_lower,
)
from app.core.migrations_agent_messages import migrate_agent_session_schema
from app.core.migrations_bond_terms import migrate_convertible_bond_terms_dates
from app.core.migrations_ledgers import migrate_ledger_visibility
from app.core.migrations_manager_identity import migrate_manager_identity_columns
from app.core.migrations_mcp import (
    migrate_mcp_provider_tool_input_schema,
    migrate_mcp_sync_audit_ledger,
    migrate_mcp_sync_task_running_index,
    migrate_mcp_sync_task_started_at,
)
from app.core.migrations_mcp_ledger_sync import (
    migrate_mcp_account_snapshots_cleanup,
    migrate_mcp_sync_audit_statement,
)
from app.core.migrations_mcp_oauth_registry import migrate_mcp_oauth_client_redirect_uris
from app.core.migrations_mcp_sync_task import migrate_mcp_sync_task_drop_force
from app.core.migrations_operations import migrate_transaction_operation_columns
from app.core.migrations_portfolios import migrate_portfolio_risk_profile
from app.core.migrations_positions_market import migrate_positions_market_currency
from app.core.migrations_snapshots import migrate_asset_snapshots_portfolio_scope
from app.core.migrations_strategy_cleanup import migrate_strategy_domain_schema
from app.core.migrations_transactions import ensure_index as ensure_txn_import_hash_index
from app.core.migrations_watchlist import (
    migrate_watchlist_alert_indexes,
    migrate_watchlist_family_scoped_unique_key,
    migrate_watchlist_name_snapshot,
    migrate_watchlist_unique_key,
    migrate_watchlist_user_domain_columns,
    migrate_watchlist_venue_not_null,
)
from app.core.migrations_watchlist_sync import migrate_watchlist_sync_provenance

# 历史符号：指向引擎实际连接的库；不再自行读环境变量，避免与引擎解析漂移（#2344）。
SQLALCHEMY_DATABASE_URL = app_database_url()

# ⚠️ engine / user_engine **不再在导入期构造**（#1513）。
#
# 旧写法是模块级 `engine = DatabaseFactory.create(DOMAIN_APP)`——`create_engine()` 会
# 立刻解析方言并 import 对应 DBAPI，于是「缺一个域的驱动/连接串」被放大成「整个后端
# 不可导入」：CI 只想跑 market 域调度，却因 user 域缺 psycopg2 在 import 阶段崩溃，
# 且栈顶看着像「模型导入失败」，报错点离真因极远（#1434 / #1514）。
#
# 现改为 PEP 562 模块级 __getattr__ 惰性构造：首次访问 `database.engine` /
# `database.user_engine` 时才建引擎，对外名字与语义不变，conftest 的 monkeypatch
# 重定向照旧生效（setattr 会写进模块 __dict__，之后查找不再走 __getattr__）。
# 模块内部一律经 _engine_for(domain) 取值，不要直接写裸 `engine`。
#
# 域语义：
# - engine（DOMAIN_APP）：应用运行库（市场域/非敏感数据），按 APP_ENV 自动切换，
#   dev -> 本地 SQLite；prod -> Turso（回退 DATABASE_URL）。见 db_factory。
# - user_engine（DOMAIN_USER）：配了 SUPABASE_DATABASE_URL 即真 Supabase；
#   **development 默认与 market 同库**（DEV_DATABASE_URL，缺省 invest.db）——单库，
#   本地既有数据零迁移；只有显式配 DEV_USER_DATABASE_URL 才拆独立文件（双库模拟）。
#   prod/staging 未配 Supabase 时回退 USER_DATABASE_URL（缺省与 DATABASE_URL 同库）。


def _engine_for(domain: str) -> Engine:
    """取指定域的当前引擎（惰性，且尊重测试的 monkeypatch）。

    取值顺序：
    1. 模块属性 `engine` / `user_engine` —— conftest 会把它们重定向到内存库，必须优先；
       这里只读 `__dict__` 而不触发 `__getattr__`，避免「取值」反过来把引擎造出来；
    2. 否则走 `DatabaseFactory.create()`（内部有缓存，重复调用不重复建引擎）。
    """
    module = sys.modules[__name__]
    attr = 'user_engine' if domain == DOMAIN_USER else 'engine'
    eng = vars(module).get(attr)
    if eng is not None:
        return eng
    _log_database_targets_once(domain)
    return DatabaseFactory.create(domain)


#: 已打印过连接目标的域——避免每次取引擎都刷一遍（#2344）。
_LOGGED_TARGET_DOMAINS: set[str] = set()


def describe_database_targets() -> str:
    """「当前连的是哪个库」的可读报告（CLI 启动时打印，也被引擎首次创建时打印）。

    #2344 实测事故的教训：连错库时**没有任何提示**，作业报success 却什么都没做。
    解析口径只有一处（:func:`app_database_url`），这里只负责把结果讲清楚。
    """
    env = get_app_env()
    configured = app_database_configured_vars(env)
    winner = app_database_source_var(env)
    shadowed = [name for name in configured if name != winner]
    source = f'   ← 来自 {winner}' if winner else '   ← 未配置任何库变量，使用 cwd 缺省'
    if shadowed:
        source += f'（已配置但被覆盖、不生效: {"、".join(shadowed)}）'
    lines = [
        f'运行库目标（APP_ENV={env}）:',
        f'  market 域: {app_database_url(env)}{source}',
    ]
    ignored = ignored_app_db_env_vars(env)
    if ignored:
        lines.append(f'  ⚠️ 已配置但当前 APP_ENV 下**不参与解析**（会被静默忽略）: {"、".join(ignored)}')
    return '\n'.join(lines)


def check_database_target_ready() -> str | None:
    """运行库目标预检：返回错误信息；``None`` 表示通过。

    判据（#2344 实测事故）：**显式配置了库变量、但目标 SQLite 文件不存在** → 几乎
    一定是路径写错或连错了环境。此时若继续，SQLite 会**静默建一个空库**，于是作业
    报成功而实际什么都没做——这正是那次334 只「enriched 0 / errors 0」的成因。

    只有「配了变量且文件不存在」才拦；「什么都没配 + 文件不存在」是全新环境，交给
    ``init_db`` 建表，放行。
    """
    env = get_app_env()
    url = app_database_url(env)
    if not url.startswith('sqlite'):
        return None  # 远端库（Turso / Postgres）无法在本地判断存在性
    path = make_url(url).database
    configured = app_database_configured_vars(env)
    if configured and path and not os.path.exists(path):
        return (
            f'配置的运行库文件不存在: {path}（来自 {"、".join(configured)}）。拒绝继续——'
            f'否则 SQLite 会静默新建空库，作业会「成功」但什么都没做。'
            f'请修正路径，或去掉该环境变量让程序使用默认库并自行建表。'
        )
    return None


def _log_database_targets_once(domain: str) -> None:
    """首次为某域创建引擎时打印连接目标（#2344：连接目标必须看得见）。"""
    if domain in _LOGGED_TARGET_DOMAINS:
        return
    _LOGGED_TARGET_DOMAINS.add(domain)
    report = describe_database_targets()
    if ignored_app_db_env_vars():
        logger.warning(report)
    else:
        logger.info(report)


def __getattr__(name: str):
    """PEP 562：惰性构造 `engine` / `user_engine`（首次访问才 create_engine，见 #1513）。"""
    if name == 'engine':
        return DatabaseFactory.create(DOMAIN_APP)
    if name == 'user_engine':
        return DatabaseFactory.create(DOMAIN_USER)
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


# 按表路由的会话：单一 session 即可跨域查询（如持仓页同时读 positions + daily_worth），
# 每张表落到其数据域引擎（user 表→user_engine，market 表→engine）。
# 这是 #1085 的核心：业务层无需改动调用点，user 域数据自动路由到 user 引擎。
#
# **解析时机（#1608，对齐 D-2026-09-15 的「binds 下沉到首次路由时解析」）**：
# 不用 ``Session(binds=...)``，改为**查询期按语句解析**。原因是 SQLAlchemy 在
# ``Session.__init__`` 里就 ``for key, bind in binds.items()`` 把「表 → 引擎」**全量
# 物化**（2.0.52 源码实证）——注入 binds 的那一刻必然构造两个域的引擎，于是 #1513 为
# 「不限域入口不因缺驱动崩溃」做的惰性构造，会在**第一次 ``SessionLocal()``** 时被抵消
# （实测：user 域驱动缺 pg8000 时，只调一次 ``SessionLocal()`` 即 ModuleNotFoundError，
# 且被请求的域恰是 user）。改为查询期解析后，只有语句真正涉及 user 域表时才碰 user 引擎。
def _domain_for_statement(mapper, clause) -> Optional[str]:
    """判定语句涉及哪个数据域；无法判定时返回 ``None``（调用方按应用域兜底）。

    **查找顺序与 SQLAlchemy 2.0 ``Session.get_bind`` 对 ``binds`` 的查找逐条对齐**：
    先由 mapper 落到 ``persist_selectable``，再遍历 clause 里的表；命中的第一张
    **已登记模型表**决定域。只认 identity 属于 ``Base.metadata`` 的表——与旧实现
    「binds 以 Table 对象为键命中」等价，别的 MetaData 上的同名表不参与路由；
    ORM 实体 select 的 ``AnnotatedTable`` 注解包装先解包到底层 Table 再比对
    （否则 clause 路径全部落空、误回落应用域，见循环体内注释）。
    """
    if mapper is not None:
        try:
            inspected = inspect(mapper)
        except sa_exc.NoInspectionAvailable as err:
            # 与 SQLAlchemy 一致：不可映射的类显式报错，不静默回落默认 bind
            if isinstance(mapper, type):
                raise sa_exc.UnmappedClassError(mapper) from err
            raise
        if clause is None:
            clause = inspected.persist_selectable

    if clause is None:
        return None

    for obj in visitors.iterate(clause):
        name = getattr(obj, 'name', None)
        if not isinstance(name, str):
            continue
        table = Base.metadata.tables.get(name)
        if table is None:
            continue
        # identity 比对前先解注解包装：`select(Entity)` / `db.query(Entity)` 的 FROM
        # 节点是 `AnnotatedTable`（name/metadata 是从真表复制来的，真表挂在私有
        # `_Annotated__element` 上），与 Base.metadata 里的裸 Table **不是同一对象**，
        # 直接比 identity 必然落空 → 返回 None → 误回落 APP 引擎。dev 单库下 user/app
        # 是两条独立连接：flush 走 mapper 路径（正确落 user 引擎）写入的**未提交**行，
        # 在 refresh 的 SELECT（clause 路径、误落 app 连接）里读不到 →
        # `InvalidRequestError: Could not refresh instance` 500（2026-10-12 AI 批量
        # 导入自选 6 条全挂）。解包到底后仍须 is table，保住「同名异库表不参与路由」
        # 的原语义（`test_ad_hoc_table_with_same_name_is_not_routed`）。
        target = obj
        while isinstance(target, Annotated):
            inner = target._deannotate()  # values=None 分支直接返回底层元素
            if inner is target:
                break  # 防御：解不动就停，不无限循环
            target = inner
        if target is not table:
            continue
        domain = DATA_DOMAIN_REGISTRY.get(name)
        if domain is not None:
            return DOMAIN_USER if domain == DOMAIN_USER else DOMAIN_APP
    return None


class _RoutingSession(Session):
    """域路由 Session：bind 在**查询期**解析（见 :func:`_domain_for_statement`）。

    未命中任何已登记表（裸 ``text()`` 语句、ad-hoc 表）与无法判定时回落**应用域**，
    与旧实现「默认 bind = 应用引擎」一致。
    """

    def get_bind(self, mapper=None, *, clause=None, bind=None, **kw):
        if bind is None:
            bind = _engine_for(_domain_for_statement(mapper, clause) or DOMAIN_APP)
        return super().get_bind(mapper, clause=clause, bind=bind, **kw)


class _RoutingSessionMaker(sessionmaker):
    """sessionmaker 子类：**不注入 binds**（那会在开会话时全量构造两域引擎，见上文）。

    ``bind`` 仍惰性注入（#1513）：构造时不写死 bind，避免
    `SessionLocal = ...(bind=engine)` 在导入期就把引擎造出来；默认 bind 首次开 session
    时才解析，具体语句属于哪个域由 :class:`_RoutingSession` 逐句判定。
    """

    def __call__(self, **kw):
        kw.setdefault('bind', _engine_for(DOMAIN_APP))
        return super().__call__(**kw)


SessionLocal = _RoutingSessionMaker(class_=_RoutingSession, autocommit=False, autoflush=False)

Base = declarative_base()


class BaseRepository:
    """为所有模型提供基础数据库操作的混入类（#1609：只 flush，不 commit）。

    事务边界由调用方持有（视图 / 用例编排层 / ``with_db`` 请求级 unit-of-work）：
    本类只把变更刷进当前事务（``flush()``），提交 / 回滚由边界统一决定（conventions §2.13 方案 A）。
    """

    def save(self, db: Session):
        """保存实例到当前事务（flush，不提交）."""
        db.add(self)
        db.flush()
        db.refresh(self)
        return self

    def delete(self, db: Session):
        """从当前事务删除实例（flush，不提交）."""
        db.delete(self)
        db.flush()


class PrimaryKeyMixin:
    """为模型提供自增 id 主键"""

    id = Column(Integer, primary_key=True, autoincrement=True)


class FamilyScopedMixin:
    """家庭隔离列（D1 家庭共享层）。

    核心账本表（账户/持仓/交易/组合/自选/策略标签等）混入本类，
    按 `family_id` 归属家庭；默认家庭 1 兼容既有单用户数据。
    查询侧一律经 `app.core.auth.get_family_id()` 过滤，禁止绕过。
    """

    family_id = Column(
        Integer,
        nullable=False,
        default=1,
        index=True,
        comment='归属家庭 ID（家庭共享层隔离键）',
    )


class TimestampMixin:
    """为模型提供中国标准时间（东八区）的创建和更新时间戳"""

    created_at = Column(
        DateTime,
        default=lambda: datetime.now(ZoneInfo('Asia/Shanghai')),
        server_default=func.now(),  # 保持数据库层面也有默认值，若系统时区正确则一致
    )
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(ZoneInfo('Asia/Shanghai')),
        onupdate=lambda: datetime.now(ZoneInfo('Asia/Shanghai')),
        server_default=func.now(),
    )


def get_session() -> Session:
    """应用运行库会话（单一入口，#1608）。

    业务层一律经本函数开会话，不要在模块里 ``from app.core.database import SessionLocal``
    后直接 ``SessionLocal()``——统一入口便于测试重定向与未来会话生命周期治理（#1609）。
    ``SessionLocal`` 仍是底层路由工厂，仅供本函数与测试夹具使用。
    """
    return SessionLocal()


def _request_scope():
    """返回当前请求的 ``flask.g``（请求上下文）；非请求上下文返回 ``None``。

    只有请求上下文才启用「请求级单会话」（#1632）；job / CLI / scheduler 走各自独立会话。
    """
    try:
        from flask import g, has_request_context
    except Exception:  # pragma: no cover - flask 缺失时按非请求上下文处理
        return None
    return g if has_request_context() else None


# 请求级会话槽位（挂在 ``flask.g`` 上，彼此独立）：应用会话（#1632）、user / market 域会话（#1640）
_SESSION_SLOTS = ('_db_session', '_user_db_session', '_market_db_session')


@contextmanager
def _scoped_session(slot: str, factory):
    """请求级单会话的通用实现（#1632 应用会话；#1640 扩展到 user / market 域会话）。

    - **请求上下文**：按 ``slot`` 首次创建 Session，此后同一请求内**顺序或嵌套**进入都复用
      同一个 Session；提交 / 回滚由 :func:`teardown_request_session` 在请求结束时统一执行
      ——本函数不提交、不关闭。
    - **非请求上下文**（job / CLI / scheduler）：每次独立会话，只关闭；提交时机由调用方决定。
    - **槽位彼此独立**：``get_db()`` / ``user_session()`` / ``market_session()`` 在同一请求内
      是互不干扰的 Session，不会互相提交或回滚（各自回到自己的引擎 / 路由）。
    """
    scope = _request_scope()
    if scope is None:
        db = factory()
        try:
            yield db
        finally:
            db.close()
        return

    session = getattr(scope, slot, None)
    if session is None:
        session = factory()
        setattr(scope, slot, session)
    yield session


@contextmanager
def get_db():
    """应用运行库会话上下文（请求级单会话，事务边界在请求 teardown，#1632）。

    请求上下文：同一请求内**顺序或嵌套**的多次 ``get_db()`` 都复用同一个 Session，
    因此「一个请求一个事务」成立；提交 / 回滚由
    :func:`teardown_request_session` 在请求结束时统一执行，本函数不提交、不关闭。

    非请求上下文（job / CLI / scheduler）：保持原语义——每次独立会话、只关闭，
    提交时机由调用方自行决定。

    服务方法 / ``BaseRepository`` 内不应再 ``commit()``：它们只 ``flush()``
    （conventions §2.13 方案 A）。
    """
    with _scoped_session('_db_session', get_session) as db:
        yield db


def rollback_request_sessions() -> None:
    """回滚当前请求已持有的全部会话槽位（非请求上下文 / 无会话为空操作）。

    供 :func:`app.core.retry.retry_on_db_locked` 在重试前调用：WAL 下读快照
    升级写锁遇 ``database is locked`` 时，只有放弃旧快照、重开事务才能拿到
    新快照；不回滚则重跑视图仍在过期快照上失败。回滚失败不外抛——重试逻辑
    本身会再次报错，这里只需尽力清理。
    """
    scope = _request_scope()
    if scope is None:
        return
    for slot in _SESSION_SLOTS:
        session = getattr(scope, slot, None)
        if session is None:
            continue
        try:
            session.rollback()
        except Exception:  # noqa: BLE001 - 尽力清理，失败由重试路径自然暴露
            pass


def teardown_request_session(exc=None):
    """请求收尾：统一提交（成功）/ 回滚（异常）并关闭**全部**请求级会话（#1632 / #1640）。

    这是「一个请求一个事务」的**真正边界**：``get_db()`` / ``user_session()`` /
    ``market_session()`` 都只复用（不提交、不关闭），由本函数在请求结束时统一
    commit / rollback，保证同一请求内顺序 / 嵌套的多次会话获取都落在同一事务里
    （否则先后两个 ``with get_db()`` 块会在第一块退出时提前提交，并令首块对象
    detach+expire，触发 ``DetachedInstanceError``）。

    ``flask.g`` 上的三个槽位都会被收尾；任一会话提交失败都会被回滚并**在收尾完其余会话后**
    上抛（保证不留未关闭的连接）。非请求上下文（未挂 ``flask.g``）为空操作；无会话亦为空操作（幂等）。

    例外（错误遮蔽防护）：``exc is None`` 但 commit 抛 ``PendingRollbackError`` 时
    **不上抛**——说明请求内已有失败（如视图 flush 阶段遇 ``database is locked``），
    会话早已进入 needs-rollback，原始错误已由 Flask 错误处理器转成响应信封；此时
    再抛 PendingRollbackError 只会把真因盖掉（曾导致删除持仓 500 显示错乱）。只
    记 warning 并回滚清理。
    """
    scope = _request_scope()
    if scope is None:
        return

    pending: list[Session] = []
    for slot in _SESSION_SLOTS:
        session = getattr(scope, slot, None)
        if session is not None:
            setattr(scope, slot, None)
            pending.append(session)
    if not pending:
        return

    failure: Optional[BaseException] = None
    for session in pending:
        try:
            if exc is not None:
                session.rollback()
            else:
                session.commit()
        except sa_exc.PendingRollbackError:
            # 请求内已有失败，原始错误已由错误处理器响应；此处 commit 只是
            # 二次噪音，回滚清理即可，不得覆盖真因（见 docstring 例外说明）。
            logger.warning('teardown: 会话已处于 needs-rollback 状态，跳过提交并回滚（请求内已有更早的失败）')
            try:
                session.rollback()
            except Exception:  # pragma: no cover - 回滚都失败时无法再补救
                pass
        except Exception as err:  # noqa: BLE001 - 提交失败需先回滚，收尾其余会话后再上抛
            failure = failure or err
            try:
                session.rollback()
            except Exception:  # pragma: no cover - 回滚都失败时无法再补救
                pass
        finally:
            session.close()
    if failure is not None:
        raise failure


def get_engine(domain: str = DOMAIN_APP) -> Optional[Engine]:
    """按数据域取已缓存 engine（接缝：业务层后续按域路由）。

    - DOMAIN_APP：应用运行库（默认，市场域/非敏感数据）。
    - DOMAIN_USER：用户核心账本库。**永不返回 None**——未配 Supabase 时按
      development 回退（默认与 market 同库，显式配 DEV_USER_DATABASE_URL 才独立），
      其余环境回退 USER_DATABASE_URL。调用方无需判空。
    """
    return DatabaseFactory.create(domain)


def get_user_sessionmaker() -> sessionmaker:
    """用户库 SessionLocal（未配 Supabase 时本地回退，永不返回 None）。

    单库/双库统一可用：配置了 SUPABASE_DATABASE_URL 即真 Supabase；
    未配置则 development 下**默认与 market 同库**（缺省 invest.db，即单库），
    显式配 DEV_USER_DATABASE_URL 才落到独立文件（双库模拟）。调用方无需判断空值。
    """
    return sessionmaker(autocommit=False, autoflush=False, bind=_engine_for(DOMAIN_USER))


def _validate_schema(bind, metadata, label: str = 'app') -> None:
    """启动期数据库结构校验守卫（issue #1036）。

    背景：create_all 只增表不改表——模型加了字段而存量 DB 未跟上时，
    错误要等到第一条 SQL 触发才以晦涩的 OperationalError 暴露，排查成本高；
    #1020 约束降级等迁移批次落地前，更需要一道「模型 vs 库结构」显式比对兜底。

    规则（首版从轻，聚焦最高频漂移）：
    - DB 中已存在的表：逐列比对 ORM 定义，缺列即收集；
    - DB 中不存在的表：交给 create_all 补建，跳过不误报；
    - 列类型/索引/约束差异：SQLite 反射信息有限且历史库存在合理漂移，
      首版不做强校验（避免误报阻断启动），后续按需加严。

    任一缺列 → RuntimeError 一次性列出全部漂移 + 修复路径
    （dev 重建 DB 文件 / 生产补迁移脚本），不允许带病启动。
    """
    from sqlalchemy import inspect

    inspector = inspect(bind)
    existing_tables = set(inspector.get_table_names())
    drifts: list[str] = []

    for table in metadata.sorted_tables:
        if table.name not in existing_tables:
            continue  # 新表由 create_all 负责
        db_cols = {c['name'] for c in inspector.get_columns(table.name)}
        missing = [c.name for c in table.columns if c.name not in db_cols]
        if missing:
            drifts.append(f'  - 表 {table.name} 缺列: {", ".join(missing)}')

    if drifts:
        raise RuntimeError(
            f'[{label}] 数据库结构与模型不一致（{len(drifts)} 处漂移），拒绝启动：\n'
            + '\n'.join(drifts)
            + '\n修复路径：开发环境重建 DB 文件；生产环境补迁移脚本后再启动。'
            + '\n查看全貌：pdm run user-schema-report'
            '（只读：逐表列出缺列 / 库多列 / 主键形态 / 存量行数）。'
            + '\n注意：init_db 里的存量迁移只对 SQLite 生效，Postgres（Supabase）不会被自动补列（#2498）；'
            '「补非主键列」与「给存量表补主键（需重建表或加约束）」是两类活，后者先看行数再拍板。'
        )


def _migrate_market_schema(app_eng) -> None:
    """market 域存量迁移：`create_all` 之后的补列 / 补索引（**必须在结构校验之前**）。

    `create_all` 只建新表、不给存量表加列或加索引，而 `_validate_schema` 会因
    「模型有列、库没列」直接拒绝启动 —— 故这些迁移是启动路径的前置条件，不是可选项。
    """
    # 投顾组合指标列（#1392）：create_all 不替存量表加列，迁移须在结构校验前补齐，
    # 否则 _validate_schema 会因模型列多于库表而报错阻断启动
    migrate_advisor_portfolio_metrics(app_eng)
    # 投顾组合策展元数据列（#1468）：波动率/夏普/配置目标/产品类型，同上须先于结构校验
    migrate_advisor_portfolio_metadata(app_eng)
    # 投顾组合来历列（#1392）：source 来源标记 + extra 平台特有字段，同上须先于结构校验
    migrate_advisor_portfolio_provenance(app_eng)
    # 投顾详情页 P0（2026-10-29）：return_2y/3y + 8 个基准区间收益列，同上须先于结构校验
    migrate_advisor_portfolio_perf_columns(app_eng)
    # channel_links.to_symbol 索引（#1491 评审）：create_all 只建新表、不给存量表加索引
    migrate_channel_link_indexes(app_eng)
    # 费率三表唯一约束（2026-10-18）：同理只补存量；库里有重复行时迁移会 fail closed
    # 并指明清理命令（scripts/cleanup_fee_ratio_dupes.py），不静默跳过。
    migrate_fee_unique_indexes(app_eng)
    # funds.equity_position_period 列（#870）：create_all 不替存量表加列，同上须先于结构校验
    migrate_fund_equity_position_period(app_eng)
    # fund_valuation_daily 对照三列（#2142）：create_all 不替存量表加列，同上须先于结构校验
    migrate_fund_valuation_official_columns(app_eng)
    # fund_risk_metrics 区间收益三列（#2284）：同上，create_all 不替存量表加列；
    # 迁移只加列不回填，值由 job 按 bump 后的口径（v2）重算写入。
    migrate_fund_risk_metrics_period_returns(app_eng)
    # index_valuations 华泰估值增强十列（2026-12-18）：create_all 不替存量表加列，
    # 同上须先于结构校验；十列全可空，存量行留 NULL，由 job 逐日补齐。
    migrate_index_valuation_htbr_columns(app_eng)
    # fund_managers 拆分任期表（#2239）：本表属 **market** 域，故挂 market 引擎、
    # 且必须早于下面这行结构校验 —— 校验只查「模型有列、库没列」，而本次是
    # 「库多两列 + 缺唯一约束」，漏挂在库上不会报错，表会带着重复行一直跑下去。
    migrate_fund_managers_split_tenures(app_eng)
    # funds.dominant_style / style_period 列（#2478）：同上须先于结构校验；exposures 新表由 create_all 建。
    migrate_fund_style_columns(app_eng)
    # funds 晨星星级评级当期值三列（#1440）：create_all 不替存量表加列，
    # 同上须先于结构校验；解析契约与口径实证见 docs/dev/fund-rating-collection.md，
    # job 为 FundRatingSyncJob（orchestrator 第三梯队 + WEEKLY_JOBS）。
    migrate_fund_rating_columns(app_eng)
    # convertible_bond_terms 条款增强两列（#1400 / #2575）：正股 PB / YTM。
    # create_all 不替存量表加列，同上须先于结构校验；两列是当期快照值不回填，存量行留 NULL。
    migrate_convertible_bond_enhanced_columns(app_eng)
    migrate_convertible_bond_terms_dates(app_eng)
    # blackhorse_candidates 样本透明度/健康度列：只由季度预计算 job 写入，不回填伪值。
    migrate_blackhorse_health_columns(app_eng)
    # managers.person_id 身份层外键列（#4197）：create_all 只建新表、不给存量表加列，
    # 同上须先于结构校验；存量行故意留 NULL（同名候选待确认，不自动合并）。
    migrate_manager_identity_columns(app_eng)


def _migrate_user_schema(user_eng) -> None:
    """user 域存量迁移（`init_db` 单库路径）：补列 / 补索引 / 存量数据收编。

    与 `_migrate_user_schema_split` 的差异见两函数注释；两条路径的调用次序都**不可调**：
    `_validate_schema` 只看「模型有列、库没列」，漏跑的迁移不会报错，会带着旧结构一直跑下去。
    """
    # assets.major_category 归一 current→cash（#2136）：读侧已改回词表里的 'cash'，
    # 存量 'current' 行否则仍是隐形行（钱在库里、页面读不到）。只改数据不改结构、幂等。
    migrate_asset_major_category_current_to_cash(user_eng)
    migrate_sales_institution_pinyin_full(user_eng)
    # agent_session 行级存量：title 列（#1719）+ 稳定消息 id（#3760），同上须先于结构校验
    migrate_agent_session_schema(user_eng)
    # ledgers 可见性两列（#3246 / D125）：存量回填 shared，须先于结构校验
    migrate_ledger_visibility(user_eng)
    # assets/positions 配置目标来源标记（#3031 / G1）：create_all 不替存量表加列，
    # 须先于下面 _validate_schema，否则「模型有列、库没列」直接拒绝启动。
    migrate_allocation_source_columns(user_eng)
    # watchlist.name 快照列（#1508）+ 自选同步 provenance（S1）：create_all 不替存量表加列
    migrate_watchlist_name_snapshot(user_eng)
    migrate_watchlist_sync_provenance(user_eng)
    # mcp_provider_tools.input_schema（agent MCP 工具桥）：缺列挡结构校验，同上先于校验
    migrate_mcp_provider_tool_input_schema(user_eng)
    # mcp_sync_audits.ledger_id 落点列（#3315 阶段②）：同上须先于结构校验
    migrate_mcp_sync_audit_ledger(user_eng)
    # mcp_sync_audits 上游声明两列（D140）：账本页按账户取最近声明；存量行留 NULL
    migrate_mcp_sync_audit_statement(user_eng)
    # D140 初版建的旁路表（已被 D141 推翻）：空表删除，非空保留并报错（不静默销毁证据）
    migrate_mcp_account_snapshots_cleanup(user_eng)
    # mcp_sync_tasks.started_at（#3320 CAS 认领列）：NULL = 未认领，不回填
    migrate_mcp_sync_task_started_at(user_eng)
    # mcp_sync_tasks.force 删列（存量库那列还是 NOT NULL ⇒ 建任务必 500）
    migrate_mcp_sync_task_drop_force(user_eng)
    # mcp_sync_tasks 同账户 running 唯一索引：create_all 不给存量表建索引，缺它去重退回「先查后插」
    migrate_mcp_sync_task_running_index(user_eng)
    migrate_mcp_oauth_client_redirect_uris(user_eng)
    # positions.symbol_norm 归一身份列 + 唯一索引（#1662 后续）：同上须先于结构校验
    migrate_positions_symbol_norm(user_eng)
    # positions.is_money_fund 存量重算（#1661 收尾）：读写路径已修，历史标记不会自己变；
    # 与 symbol_norm 同处 user 域、同样须先于结构校验（幂等，名录不可达时保持原值）
    migrate_positions_money_fund_flag(user_eng)
    # positions 港股口径收敛（2026-12-15）：HK 前缀持仓 → CN_HK/HKD，写入侧已按
    # symbol 推导（此前写死 CN_A/CNY，HK03690 市值汇率失真）；幂等，先于结构校验
    migrate_positions_market_currency(user_eng)
    # positions.prev_close / price_date（#2007）：当日盈亏的基准列，同上须先于结构校验
    migrate_positions_price_columns(user_eng)
    # positions 快照锚点四列：quantity 从「真相源」降级为「派生值」的前置列。
    # 只加列 + 回填 snapshot_date，份额列留空（历史值已丢失，盲猜会改坏另一半账户）
    migrate_positions_snapshot_anchor(user_eng)
    # positions.cleared_at（#2343）：清仓不再删行，需要「何时清仓」作为周期下界。
    # 只加列不回填（历史清仓行已被删除，无可靠数据源），同上须先于结构校验。
    migrate_positions_cleared_at(user_eng)
    # positions 状态一致性 CHECK（#2875 切片 A）：cleared⇒零份额、锚点有份额必须有日期。
    # 必须排在 cleared_at 之后（约束引用该列）；存量 0 违反，只加结构不改数据。
    migrate_positions_state_check_constraints(user_eng)
    # positions / transactions 的 account_name 冗余快照空值回填：基金转换「转入腿」
    # 只传 ledger_id 漏传 account_name，存量行会留 NULL（按账户分组时 jsonify 崩）。
    # 只补数据、不动结构，故放在结构校验之前也无副作用。
    migrate_account_name_snapshot(user_eng)
    # 同一份 in_data dict 的 name / market 漏传（#2406）：存量行 name 按基金名录回填、
    # market 收编为契约值（'UNKNOWN' 系 presenter 旧变异落库的污染值，已修读函数写库）。
    migrate_conversion_in_leg_snapshot(user_eng)
    # transactions 费用拆分四列（#2137）：佣金/印花税/过户费等税费/其他费用，可空、
    # 只加列不回填（存量拆分事实已随合并丢失，总额 fee 反推不出四类各多少，宁空不猜）。
    migrate_transaction_fee_breakdown(user_eng)
    # transactions.plan_id（#2138）：定投计划与流水的关联列 + 索引，同上须先于结构校验
    migrate_transaction_plan_id(user_eng)
    # uq_txn_import_hash（D136 后续）：create_all 只给新表建索引，存量库必须显式补。
    # fail-closed——有冲突抛错让运维先跑清理脚本，不在启动路径静默删流水。
    ensure_txn_import_hash_index(user_eng)
    # transactions.covered_position_id（#3089）：孤儿流水「已由某持仓体现」的归置列（只加列不回填）。
    migrate_transaction_covered_position(user_eng)
    migrate_transaction_operation_columns(user_eng)
    # transactions.symbol_norm 归一身份列 + asset_type 回填（#1662 遗留项）：#1677 只给
    # positions 做了这件事，流水侧被漏掉，导致 `SZ001937` 与 `001937` 各算各的。
    # 与 positions 同因同法，须先于结构校验（模型已加列，库表不同步会拒绝启动）。
    migrate_transactions_symbol_norm(user_eng)
    # transactions.symbol 按持仓回填（#2855）：卖出/分红/拆分写路径曾漏带 symbol，
    # 挂了持仓却落 NULL ⇒ 按 symbol 匹配的读侧（产品详情交易记录 / 清仓周期）看不见
    # 这些行。真源 = position_id 指向的持仓；悬空的保持原样。幂等，依赖 symbol_norm 列。
    migrate_transaction_symbol_from_position(user_eng)
    # watchlist 三表补模型列（#2469）：生产 user 域（Supabase Postgres）上的
    # watchlist_groups / watchlist_item_tags 是旧结构，缺列会让 _validate_schema
    # 判「库结构与模型不一致」并**拒绝启动** → 每日调度（#1490）全线停摆。
    # 与既有 watchlist 迁移不同：这条**管 PG 侧**（生产 user 域就是 Postgres，
    # 而仓内既有迁移全是 SQLite-only —— 那正是漂移一直没人补上的原因）。
    migrate_watchlist_user_domain_columns(user_eng)
    # 家庭成员档案表 + 账户归属列（#1173）：建 family_members 表、给 ledgers 补
    # owner_member_id（只加列不回填——历史账户归属谁不可考，NULL=未归属/家庭共有）。
    migrate_family_members_ownership(user_eng)
    # pnl_daily_snapshots.net_worth_cents 解除 NOT NULL（#2733 C）：有持仓却一笔都
    # 取不到价的日子要能记 NULL，与「真归零」分开。SQLite 走整表重建、PG 走
    # ALTER COLUMN，两侧都在迁移函数里，幂等。
    migrate_pnl_snapshot_net_worth_nullable(user_eng)
    # asset_snapshots 组合维度（D135）：加列 + 重建唯一键（旧键下同日两个组合行会撞）
    migrate_asset_snapshots_portfolio_scope(user_eng)
    # 策略域结构（2026-11-30 配比作用域 + 2026-12-01 标签表 DROP，详见 cleanup 模块）
    migrate_strategy_domain_schema(user_eng)
    # portfolios.risk_profile（#1943 穿透股债暴露目标区间）：create_all 不替存量表加列，
    # 须先于结构校验；只加列不回填（风险偏好是用户自述项，NULL = 未设 → 数据不足）。
    migrate_portfolio_risk_profile(user_eng)
    # 组合名唯一（2026-10-30）：portfolios 建表以来无唯一约束，同家庭可有同名组合，
    # 而列表卡片标题就是组合名。建**部分**唯一索引（只约束未删除行，软删除后可复用名字），
    # 存量重名按「保留最早一条、其余加（2）（3）」去冲突并打 WARNING 留痕。
    migrate_portfolios_unique_name(user_eng)
    # 登录标识唯一（#2764）：users.username 建 lower(username) 唯一索引。此前只有
    # update_me 的应用层 409（且区分大小写），而 resolve 按 lower() 匹配取 id 最小那条
    # ⇒ 后注册的人能把先注册的人顶掉。存量重名时 fail closed（用户名是登录标识，
    # 不静默改名），迁移函数里给出重名清单与修复方式。
    migrate_users_username_unique_lower(user_eng)


def _migrate_user_schema_split(user_eng) -> None:
    """user 域存量迁移（`init_db_split` 双库路径）。

    与单库路径同口径，但不含 `migrate_transaction_covered_position` 与
    `migrate_portfolios_unique_name`（两者目前只在单库路径登记，属已知漂移，
    收敛前先保持现状以免改变双库模式的启动行为）。
    """
    # assets.major_category 归一 current→cash（#2136）：只改数据、幂等，同上须先于结构校验
    migrate_asset_major_category_current_to_cash(user_eng)
    migrate_sales_institution_pinyin_full(user_eng)
    # agent_session 行级存量：title 列（#1719）+ 稳定消息 id（#3760），同上须先于结构校验
    migrate_agent_session_schema(user_eng)
    # ledgers 可见性两列（#3246 / D125）：同上，须先于结构校验
    migrate_ledger_visibility(user_eng)
    # assets/positions 配置目标来源标记（#3031 / G1）：同上，须先于结构校验
    migrate_allocation_source_columns(user_eng)
    # portfolios.risk_profile（#1943）：与单库模式同口径，双库模式也必须补
    migrate_portfolio_risk_profile(user_eng)
    # watchlist.name 名称快照列（#1508）：同上，须先于结构校验
    migrate_watchlist_name_snapshot(user_eng)
    migrate_watchlist_sync_provenance(user_eng)
    # positions.symbol_norm 归一身份列 + 唯一索引（#1662 后续）：须先于结构校验
    migrate_positions_symbol_norm(user_eng)
    # positions.is_money_fund 存量重算（#1661 收尾）：同上，先于结构校验、幂等
    migrate_positions_money_fund_flag(user_eng)
    # positions 港股口径收敛：与单库模式同口径（见上方注释），双库模式也必须跑
    migrate_positions_market_currency(user_eng)
    # positions.prev_close / price_date（#2007）：当日盈亏基准列，同上须先于结构校验
    migrate_positions_price_columns(user_eng)
    # positions 快照锚点四列：只加列 + 回填 snapshot_date，份额列留空（见迁移 docstring）
    migrate_positions_snapshot_anchor(user_eng)
    # positions.cleared_at（#2343）：只加列不回填，幂等（见迁移 docstring）
    migrate_positions_cleared_at(user_eng)
    # positions 状态一致性 CHECK（#2875 切片 A）：与单库模式同口径，双库模式也必须加
    # （生产 user 域是 Postgres，SQLite 专用路径覆盖不到，故迁移自身双引擎）
    migrate_positions_state_check_constraints(user_eng)
    # account_name 冗余快照空值回填：与单库模式同口径，双库模式也必须收编存量行
    migrate_account_name_snapshot(user_eng)
    # 转入腿 name / market 漏传的存量收编（#2406），与单库模式同口径
    migrate_conversion_in_leg_snapshot(user_eng)
    # transactions 费用拆分四列（#2137）：与单库模式同口径，只加列不回填
    migrate_transaction_fee_breakdown(user_eng)
    # transactions.plan_id（#2138）：与单库模式同口径，双库模式也必须补
    migrate_transaction_plan_id(user_eng)
    # uq_txn_import_hash：与单库模式同口径，双库路径也必须补索引（fail-closed）
    ensure_txn_import_hash_index(user_eng)
    migrate_transaction_operation_columns(user_eng)
    # transactions.symbol_norm + asset_type 回填（#1662 遗留项）：与单库模式同口径
    migrate_transactions_symbol_norm(user_eng)
    # transactions.symbol 按持仓回填（#2855）：与单库模式同口径，幂等
    migrate_transaction_symbol_from_position(user_eng)
    # watchlist 三表补模型列（#2469）：双库模式也必须补（生产 user 域是 Postgres，旧结构挡结构校验）
    migrate_watchlist_user_domain_columns(user_eng)
    # 家庭成员档案表 + 账户归属列（#1173）：与单库模式同口径，双库模式也必须建
    migrate_family_members_ownership(user_eng)
    # net_worth_cents 解除 NOT NULL（#2733 C）：与单库模式同口径，双库模式也必须改
    migrate_pnl_snapshot_net_worth_nullable(user_eng)
    # asset_snapshots 组合维度（D135）：与单库模式同口径（PG 侧唯一键只能由迁移重建）
    migrate_asset_snapshots_portfolio_scope(user_eng)
    # 策略域结构（2026-11-30 配比作用域 + 2026-12-01 标签表）与单库模式同口径
    migrate_strategy_domain_schema(user_eng)
    # 登录标识唯一（#2764）：双库 user 引擎可能是 Supabase PG，索引由本迁移补。
    migrate_users_username_unique_lower(user_eng)
    # MCP 迁移与单库模式同口径：缺列会挡住结构校验，缺索引会让去重退回「先查后插」
    migrate_mcp_provider_tool_input_schema(user_eng)
    migrate_mcp_sync_audit_ledger(user_eng)
    migrate_mcp_sync_audit_statement(user_eng)
    migrate_mcp_account_snapshots_cleanup(user_eng)
    migrate_mcp_sync_task_started_at(user_eng)
    migrate_mcp_sync_task_drop_force(user_eng)
    migrate_mcp_sync_task_running_index(user_eng)
    migrate_mcp_oauth_client_redirect_uris(user_eng)


def _migrate_user_watchlist_keys(user_eng) -> None:
    """结构校验之后的 watchlist 唯一键回归基线（两条路径共用，幂等可重复跑）。"""
    # 存量库回归迁移（#1286 / #1362 评审 #3）：watchlist 唯一键 (symbol, venue)
    # → (symbol, market, venue) 防跨市场同码冲突。create_all 只增表不改表，旧库
    # 仍停留旧约束会静默失效，故启动期按 user 域自动执行，幂等可重复跑。
    # 先回填历史 NULL venue（否则唯一键对存量行失效），再迁唯一键；
    # 最后补 family_id（#1491 评审阻断项：唯一键不含 family_id 会让其他家庭再也无法关注同一标的）
    migrate_watchlist_venue_not_null(user_eng)
    migrate_watchlist_unique_key(user_eng)
    migrate_watchlist_family_scoped_unique_key(user_eng)
    # watchlist_alerts 唯一索引（2026-11-08 自选提醒启用）：死表转正，存量库需补
    # (item_id, alert_type) 唯一索引，否则并发 upsert 会插出重复规则 → 重复通知。
    migrate_watchlist_alert_indexes(user_eng)


def init_db():
    """创建所有表（按数据域分建）——只做「结构」，不写业务种子数据。

    双库就绪（#1085）：按数据域把表分别建到对应引擎——
    market 域 → engine（应用运行库），user 域 → user_engine（Supabase / 本地回退）。
    单库模式下两引擎指向同一库，等价于旧单库建表；双库模式下自然分离。

    边界（#1607）：core 是业务无关的基础设施层，**不 import 领域层**，故
    「默认家庭 1 + 默认用户 1」这类 user 域业务数据的播种已移到
    `app.domains.users.seed.seed_default_identity()`，由调用方（应用组合根 / CLI 入口）
    在建表之后自行调用。同理，表集合取决于**调用方已 import 的模型**：本函数不再代为
    导入顶层模型（`app.models.sync_log`），入口须自行保证模型注册齐全，否则缺表。
    """
    from sqlalchemy.schema import MetaData

    from app.core.db_factory import (
        DOMAIN_MARKET,
        DOMAIN_USER,
        DatabaseFactory,
    )

    DatabaseFactory.validate_domain_labels(Base.metadata)
    grouped = DatabaseFactory.tables_by_domain(Base.metadata)
    # 引擎在此才真正构造（#1513）：导入期不建，故只跑 market 域的入口不受 user 域驱动缺失牵连
    app_eng = _engine_for(DOMAIN_APP)
    user_eng = _engine_for(DOMAIN_USER)
    # market 域表 → 应用引擎
    market_meta = MetaData()
    for t in grouped[DOMAIN_MARKET]:
        t.to_metadata(market_meta)
    market_meta.create_all(bind=app_eng)
    _migrate_market_schema(app_eng)
    _validate_schema(app_eng, market_meta, label='market')
    # user 域表 → 用户引擎
    user_meta = MetaData()
    for t in grouped[DOMAIN_USER]:
        t.to_metadata(user_meta)
    user_meta.create_all(bind=user_eng)
    _migrate_user_schema(user_eng)
    _validate_schema(user_eng, user_meta, label='user')
    _migrate_user_watchlist_keys(user_eng)


def init_db_split():
    """双库模式：按数据域分别 create_all 到对应 engine（只做结构，不播种子）。

    - market 引擎必配（本地 dev 为 invest.db，生产为 Turso）。
    - user 引擎：配了 SUPABASE_DATABASE_URL 即 Supabase；本地 development 下
      显式配置 DEV_USER_DATABASE_URL 才是独立文件（本地双库模拟），未配置时
      与 market 共用同一本地库（默认单库，本地既有数据立即可见）。显式拆分时
      user 表才落到「与 market 不同的引擎」，域边界成立。

    启动校验保证"声明域 == 实际建到的 engine"，不一致直接 fail。
    注：用户库（Supabase）生产建表建议由 Supabase 迁移工具独立负责，此方法
    主要用于开发期本地双库验证 / CI 校验，不强制生产路径。本地需要模拟双库时，
    请先显式设置 DEV_USER_DATABASE_URL 再调用本方法。

    边界（#1607）：默认家庭 / 默认用户种子已移到
    `app.domains.users.seed.seed_default_identity()`，需要时由调用方在本方法之后调用。
    """
    from app.core.db_factory import (
        DOMAIN_APP,
        DOMAIN_MARKET,
        DOMAIN_USER,
        DatabaseFactory,
    )

    grouped = DatabaseFactory.tables_by_domain(Base.metadata)
    app_eng = DatabaseFactory.create(DOMAIN_APP)
    user_eng = DatabaseFactory.create(DOMAIN_USER)
    if app_eng is None:
        raise RuntimeError('market 域引擎未配置，init_db_split 终止。')
    # market 域表 → 应用引擎
    from sqlalchemy.schema import MetaData

    market_meta = MetaData()
    for t in grouped[DOMAIN_MARKET]:
        t.to_metadata(market_meta)
    market_meta.create_all(bind=app_eng)
    _migrate_market_schema(app_eng)
    _validate_schema(app_eng, market_meta, label='market')
    # user 域表 → 用户引擎（若已配置）
    if user_eng is not None:
        user_meta = MetaData()
        for t in grouped[DOMAIN_USER]:
            t.to_metadata(user_meta)
        user_meta.create_all(bind=user_eng)
        _migrate_user_schema_split(user_eng)
        _validate_schema(user_eng, user_meta, label='user')
        _migrate_user_watchlist_keys(user_eng)


def _new_market_session() -> Session:
    """market 域会话工厂（**晚绑定**：测试会 monkeypatch ``db_factory.market_session_factory``）。"""
    from app.core.db_factory import market_session_factory

    return market_session_factory()()


def _new_user_session() -> Session:
    """user 域会话工厂（**晚绑定**：测试会 monkeypatch ``db_factory.user_session_factory``）。"""
    from app.core.db_factory import user_session_factory

    return user_session_factory()()


@contextmanager
def market_session():
    """market 域会话上下文（读取净值 / 行情 / 温度 / 基金资料等；请求级单会话，#1640）。

    规则与 :func:`get_db` 一致：请求内顺序 / 嵌套进入复用同一 Session，提交 / 回滚由
    :func:`teardown_request_session` 统一执行（视图无需显式 ``commit()``）；
    非请求上下文每次独立会话、只关闭。

    注：当前仓库内**无调用方**（保留 API）；将来若在请求里经它写入，请依赖本请求级边界，
    不要再逐视图显式 ``commit()``。
    """
    with _scoped_session('_market_db_session', _new_market_session) as db:
        yield db


@contextmanager
def user_session():
    """user 域会话上下文（读写账户 / 持仓 / 交易 / 自选 / 审计等；请求级单会话，#1640）。

    规则与 :func:`get_db` 一致（即 #1632 的 user 域版本）：请求上下文内**顺序或嵌套**的多次
    ``user_session()`` 复用同一 Session，提交 / 回滚由 :func:`teardown_request_session` 统一执行
    —— 因此**视图层无需再显式 ``commit()``**；非请求上下文（job / CLI / scheduler）每次独立会话、
    只关闭，提交时机由调用方决定。

    历史教训（#1640）：本函数原先只 ``yield`` + ``close()``、**既不提交也不回滚**，导致使用它的视图
    必须逐个显式 ``commit()``，否则写入随连接关闭**静默丢失**（实测：把
    ``domains/reconciliation/views.py`` 的 commit 去掉后 6 个用例转红）。
    """
    with _scoped_session('_user_db_session', _new_user_session) as db:
        yield db


# 注：默认家庭 / 默认用户种子（原 `_seed_default_identity`）已移至
# `app.domains.users.seed.seed_default_identity()`——core 不 import 领域层（#1607），
# 「种子业务数据」属 user 域职责，由组合根在建表后调用。
