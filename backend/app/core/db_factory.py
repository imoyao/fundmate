# -*- coding: utf-8 -*-
"""数据库连接工厂（多环境 / 多域引擎）。

设计背景（issue #1028 + #894）：
- 前/后端 env 按模式拆分后，后端需要按 APP_ENV 自动切换运行库，避免手动适配。
- 数据库分层（方案 B）：
    * 本地开发：本地 SQLite 运行库（开发用）。
    * 生产运行库：Turso（生产应用读写，市场域/非敏感数据）。
    * 用户核心账本：Supabase Postgres（独立权威库，与运行库各自独立）。
    * Neon：同步 Supabase 数据作灾备/一键切换 —— 延后，此处仅预留接入点。
- 本模块产出「应用运行库」与「用户库」两套独立 engine；业务层后续可按数据域
  经 get_engine(domain) 选库。当前 database.py 的默认 engine 指向应用运行库，
  所有既有调用方（SessionLocal / get_db / init_db）零改动。

切换信号：APP_ENV = development | staging | production，与前端 VITE_APP_ENV 对齐；
FLASK_DEBUG 仅控制调试器，不再混用作环境开关。
"""

from __future__ import annotations

import os
import re
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional, Tuple

from loguru import logger
from sqlalchemy import Engine, create_engine, event, make_url
from sqlalchemy.orm import sessionmaker

# --------------------------------------------------------------------------- #
# 数据域标识：应用运行库 vs 用户核心账本库
# --------------------------------------------------------------------------- #
DOMAIN_APP = 'app'  # 应用运行库（市场域/非敏感数据：净值、指数、温度计、自选种子等）
DOMAIN_USER = 'user'  # 用户核心账本库（Supabase，隐私数据，独立权威）

# 域的「引擎来源」语义别名：market 域对应 DOMAIN_APP 引擎，user 域对应 DOMAIN_USER 引擎。
# 文档与代码统一用 'market' / 'user' 描述数据归属，用 DOMAIN_APP / DOMAIN_USER 描述引擎。
DOMAIN_MARKET = 'market'

_DEFAULT_APP_DB = 'sqlite:///./invest.db'
# development 缺省库：与 app 同文件——本地（含全新克隆、无 .env）只有一个 invest.db，
# 既有数据零迁移。历史曾为独立 `invest.dev.db`，导致无 .env 的克隆另建一个空库、
# 看不到 invest.db 里的存量数据；统一为 invest.db 后该坑消除。
_DEFAULT_DEV_DB = 'sqlite:///./invest.db'


#: 参与「应用运行库」解析的环境变量（按环境不同取其一，见 DatabaseConfig.for_app）。
#: 用于回答两个问题：**解析出的目标是不是「无配置的 cwd 缺省」**，以及
#: **配了变量却在 development 下被忽略**（#2344 实测事故就栽在后者）。
APP_DB_ENV_VARS = (
    'TURSO_DATABASE_URL',
    'STAGING_DATABASE_URL',
    'DATABASE_URL',
    'DEV_DATABASE_URL',
)


def app_database_configured_vars(env: str | None = None) -> list[str]:
    """当前**生效**的 App Env 下，哪些运行库环境变量被配置了（按解析顺序）。

    用途：让「我明明配了库，程序却连到了别处」这类事故在**启动时**就能被看见，
    而不是等某个统计口径偶然暴露（#2344：`DEV_DATABASE_URL` 在 APP_ENV 未设时被
    静默忽略，CLI 连到了 cwd 下的空库，还报 success）。
    """
    env = env or get_app_env()
    if env == 'development':
        candidates = ('DEV_DATABASE_URL',)
    elif env == 'staging':
        candidates = ('STAGING_DATABASE_URL', 'DATABASE_URL')
    else:
        candidates = ('TURSO_DATABASE_URL', 'DATABASE_URL')
    return [name for name in candidates if os.getenv(name)]


def app_database_source_var(env: str | None = None) -> str | None:
    """**实际生效**（解析命中）的库变量名；一个都没配返回 ``None``。

    与 :func:`app_database_configured_vars` 的区别很要紧：production 下
    ``TURSO_DATABASE_URL or DATABASE_URL`` 两者都参与，但只有排在前面的那个生效。
    「配了」不等于「生效」——报告里必须说出赢的那个，否则排查会被带偏。
    """
    configured = app_database_configured_vars(env)
    return configured[0] if configured else None


def ignored_app_db_env_vars(env: str | None = None) -> list[str]:
    """被配置了但在当前 App Env 下**不参与解析**的运行库变量（会被静默忽略的那些）。"""
    env = env or get_app_env()
    participating = set(app_database_configured_vars(env))
    return [name for name in APP_DB_ENV_VARS if os.getenv(name) and name not in participating]


def app_database_url(env: str | None = None) -> str:
    """应用运行库（market 域）URL 的**唯一**解析入口。

    任何需要「当前连的是哪个库」的地方——legacy 符号、CLI 启动日志、备份路径推断、
    测试——都必须走这里。此前 `database.SQLALCHEMY_DATABASE_URL` 自己读了一遍
    `DATABASE_URL`，与引擎真实解析**并行且不一致**（引擎在 development 下压根不看
    `DATABASE_URL`），于是读那个符号的人可能拿到一个根本没在用的库（#2344）。
    """
    return DatabaseConfig.for_app(env or get_app_env()).url


def _development_user_url() -> str:
    """development 下 user 域 URL：显式配置 DEV_USER_DATABASE_URL 优先（独立库，
    本地双库模拟）；未配置时与 market 域同库（DEV_DATABASE_URL，缺省 invest.db）——
    「默认放一起，显式配第二个库才分开」。"""
    return os.getenv('DEV_USER_DATABASE_URL') or os.getenv('DEV_DATABASE_URL') or _DEFAULT_DEV_DB


def turso_auth_token(url: str) -> str | None:
    """取出 Turso 连接串里的 ``authToken``；没有（或为空串）返回 ``None``。

    为什么值得单独一个函数：缺 token 的 Turso 连接串**必然连不上**，
    而服务端的反应是 308 / 401 这类**看不出「压根没配 token」**的状态码——
    排查时极易被带偏。#1490 实测：每日调度连续 25 天全红，根因就是仓库 secret
    里的连接串只有 host、没有 authToken；而当时的诊断文案写的是
    「host 被服务端重定向（旧地址 / 区域变更）」，把排查引到了错误方向，
    白白绕了一圈（上游同族：dependabot 坏锁那次的「空 ≠ 没拿到」）。
    """
    parsed = urllib.parse.urlparse(url)
    qp = urllib.parse.parse_qs(parsed.query)
    token = qp.get('authToken') or qp.get('auth_token')
    if not token or not token[0]:
        return None
    return token[0]


#: 本机地址：本地 sqld 走明文 http 是正常用法，不该被强制 https。
_LOCAL_HOSTS = ('localhost', '127.0.0.1', '::1', '0.0.0.0')


def _needs_secure_transport(scheme: str, netloc: str) -> bool:
    """Turso **云端**连接是否必须走 https。

    为什么必须显式 secure=true：`sqlalchemy-libsql` 0.2.0 的方言默认
    ``secure=False``，连接串里没有 ``secure=true`` 时，客户端会用**明文 http**
    去连 Turso；而 Turso 边缘对明文请求一律回 **308 Permanent Redirect**
    （Location 指向同路径的 https），客户端不自动跟随 ⇒ 每次连接都失败。

    #1490 实测：每日调度自 2026-09-04 起 **25 次全红、零成功**，报错是
    ``Hrana: api error: status=308 Permanent Redirect, body=Redirecting``——
    看上去像「host 被服务端重定向」（原诊断文案正是这么写的，把排查带偏了），
    实际只差一个 ``secure=true``。实测对照：
    ``http://<host>/v3/pipeline`` → 308 → ``https://<host>/v3/pipeline`` → 200。

    本机 sqld（localhost/127.0.0.1）走明文 http 是正常用法，不在此列。
    """
    host = netloc.split('@')[-1].split(':')[0].lower()
    if host in _LOCAL_HOSTS:
        return False
    if scheme in ('turso', 'libsql'):
        return True
    return host.endswith('.turso.io')


def redact_db_url(url: str) -> str:
    """把连接串里的 token 参数打码——给日志用。

    token 出现在日志里就等于泄露：它同时是数据库凭证与（历史上）可读数据的钥匙。
    """
    return re.sub(r'(auth[Tt]oken)=[^&\s]+', r'\1=***', url)


# ── Supabase 直连 → pooler 端点改写（#2460 / #2462）────────────────────────
#
# 事实（实测，非推断）：Supabase 新项目的**直连**端点 `db.<ref>.supabase.co:5432`
# 只给 IPv6；GitHub Actions runner 没有 IPv6 出口 ⇒ libpq 报
# `Network is unreachable`，每日调度从 2026-09 起整轮跑不起来（#1490）。
# pooler（Supavisor）端点有 A 记录，且**用同一份 DB 密码**（用户名改为
# `postgres.<ref>`），因此不需要改 secret、更不需要把密码写进仓库——
# 只要给出端点，本模块就地改写 URL。
#
# 实测（2026-10-22，12 个候选端点逐个连、用**故意错误的**密码区分
# 「租户不在该 region」与「租户在、仅密码错」）：
#   只有 `aws-1-ap-southeast-1.pooler.supabase.com` 返回
#   `password authentication failed`（= 租户存在），其余 `aws-0-*` / `aws-1-*`
#   一律 `tenant/user postgres.<ref> not found`。#2462 卡面「13 个 region 全查不到
#   该租户」的结论是**错的**——它只试了 `aws-0-` 前缀，而本项目在 `aws-1-`。
#
# 端口：5432 = session 模式（连接与后端一一绑定，语义最接近直连），
# 6543 = transaction 模式（每条语句可能换后端连接）。本仓是一次性批处理、
# 短事务、无 LISTEN/临时表（已全仓 grep 核实），故默认 **5432 session**，
# 少一层语义差异；需要压缩连接数时用 `SUPABASE_POOLER_PORT=6543` 覆盖。
_SUPABASE_DIRECT_SUFFIX = '.supabase.co'
_SUPABASE_DIRECT_PREFIX = 'db.'
POOLER_HOST_ENV = 'SUPABASE_POOLER_HOST'
POOLER_PORT_ENV = 'SUPABASE_POOLER_PORT'
POOLER_DEFAULT_PORT = 5432


def rewrite_supabase_direct_to_pooler(
    url: str,
    pooler_host: str | None = None,
    pooler_port: int | str | None = None,
) -> str:
    """把 Supabase **直连**串改写为 **pooler** 串；不满足条件时原样返回。

    触发条件（三条全中才改写，避免误伤其它库）：

    1. host 形如 `db.<ref>.supabase.co`（直连端点）；已经是 pooler 的串**幂等**不动；
    2. 给出了 pooler 端点：参数优先，其次环境变量 `SUPABASE_POOLER_HOST`；
    3. 端口：参数 → `SUPABASE_POOLER_PORT` → 默认 5432（session 模式）。

    改写内容：host → pooler 端点、端口 → pooler 端口、**用户名** → `postgres.<ref>`
    （pooler 要求租户限定用户名）；**密码、库名、scheme 与全部 query 参数原样保留**。

    为什么用环境变量而不是把端点写死：同一份代码要能在「有 IPv6 的本机直连」与
    「无 IPv6 出口的 CI 走 pooler」两种环境下都正确，端点属于**部署事实**而非代码事实
    （将来迁 region、换库都会变）。
    """
    if not url:
        return url

    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or '').lower()
    if not (host.startswith(_SUPABASE_DIRECT_PREFIX) and host.endswith(_SUPABASE_DIRECT_SUFFIX)):
        return url

    target_host = (pooler_host if pooler_host is not None else os.getenv(POOLER_HOST_ENV, '')).strip()
    if not target_host:
        return url

    raw_port = pooler_port if pooler_port is not None else os.getenv(POOLER_PORT_ENV, '')
    port = POOLER_DEFAULT_PORT
    if str(raw_port).strip():
        try:
            port = int(str(raw_port).strip())
        except ValueError:
            logger.warning(f'{POOLER_PORT_ENV}={raw_port!r} 不是合法端口，回退 {POOLER_DEFAULT_PORT}（session 模式）')

    ref = host[len(_SUPABASE_DIRECT_PREFIX) : -len(_SUPABASE_DIRECT_SUFFIX)]
    user = f'postgres.{ref}'
    # 密码按**原始百分号编码**原样搬运：`urlparse().password` 在 3.12 返回的仍是编码后的
    # 文本，若再 quote 一次会二次编码（`p%40ss` → `p%2540ss`），连库时报密码错，
    # 而报错点离真因极远。故这里只改 user 段，密码段一个字节都不碰。
    netloc = parsed.netloc
    at = netloc.rfind('@')
    userinfo = netloc[:at] if at >= 0 else ''
    raw_password = userinfo.split(':', 1)[1] if ':' in userinfo else None
    if raw_password is not None:
        netloc = f'{user}:{raw_password}@{target_host}:{port}'
    else:
        netloc = f'{user}@{target_host}:{port}'

    rewritten = urllib.parse.urlunparse(
        (parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, parsed.fragment)
    )
    logger.info(f'Supabase 直连端点 IPv6-only，已改写为 pooler：{host} → {target_host}:{port}（#2460）')
    return rewritten


def normalized_app_db_url_preview(env: str | None = None) -> str:
    """归一后的 market 域连接串（token 已打码）——给启动日志看「实际会用哪条 URL 连」。

    #1490：这条日志的价值是让「实际连的是 http 还是 https」一眼可见——
    明文 http 连 Turso 会被服务端 308 跳 https 而失败（见 _needs_secure_transport）。
    """
    url = DatabaseConfig.for_app(env).url
    normalized, _ = _normalize_db_url(url)
    return redact_db_url(normalized)


def _normalize_db_url(url: str) -> tuple[str, Dict]:
    """把 Turso / libSQL 连接串归一为 sqlalchemy-libsql 可解析的 scheme。

    sqlalchemy-libsql 注册的方言是 `libsql` / `sqlite+libsql`，**不**认识裸
    `turso://`、`libsql://` 乃至 `https://*.turso.io`——后者曾导致生产
    `init_db()` 报 `NoSuchModuleError: sqlalchemy.dialects:turso`
    （数据刷新 #7 / #1467）。

    统一重写为 `sqlite+libsql://`，并把 Turso 下发的 `authToken` 从 query
    提取到 connect_args（libsql 驱动要求以 connect arg 传入，而非 URL query）。

    另补一条 **`secure=true`**（#1490）：方言默认 `secure=False` 会让客户端
    走明文 http，Turso 边缘回 308 跳 https ⇒ 每天必挂。Turso 云端一律强制 https；
    本机 sqld 不动；URL 里显式写了 `secure=` 的按它说的算。

    对 SQLite / Postgres 等非 Turso URL 原样返回，connect_args 为空字典。
    本函数幂等：已是 `sqlite+libsql://` 的 URL 只补 `secure`（若缺），其余透传。
    """
    extra_connect_args: Dict = {}
    parsed = urllib.parse.urlparse(url)
    scheme = parsed.scheme.lower()
    original_url = url

    # 判定是否 Turso / libSQL 连接（裸 turso://、libsql://、或 https://*.turso.io）
    is_turso = scheme in ('turso', 'libsql') or (scheme == 'https' and 'turso' in parsed.netloc.lower())
    # 已归一过的 sqlite+libsql://：幂等路径，只允许补 secure
    is_normalized = scheme == 'sqlite+libsql' and bool(parsed.netloc)
    if not (is_turso or is_normalized):
        return url, extra_connect_args

    qp = urllib.parse.parse_qs(parsed.query)
    host_part = parsed.netloc + parsed.path

    if is_normalized:
        if 'secure' not in qp and _needs_secure_transport(scheme, parsed.netloc):
            qp['secure'] = ['true']
            return 'sqlite+libsql://' + host_part + '?' + urllib.parse.urlencode(qp, doseq=True), extra_connect_args
        return url, extra_connect_args

    # scheme 归一为 sqlalchemy-libsql 认识的 `sqlite+libsql://`
    url = 'sqlite+libsql://' + host_part
    # 提取 authToken 到 connect_args，避免 URL 上残留（libsql 要求 connect arg）
    token = turso_auth_token(original_url)
    if token:
        extra_connect_args['auth_token'] = token
    # 非认证参数（如 region=...）一律保留：#1491 评审——原实现只在存在 authToken 时
    # 才把剩余 query 拼回，无 token 的 URL 上其余查询参数会被整体丢弃
    remaining = {k: v for k, v in qp.items() if k not in ('authToken', 'auth_token')}
    if 'secure' not in remaining and _needs_secure_transport(scheme, parsed.netloc):
        remaining['secure'] = ['true']
    if remaining:
        url += '?' + urllib.parse.urlencode(remaining, doseq=True)
    return url, extra_connect_args


# ── Supabase 项目一致性自检（#2764）─────────────────────────────────────────
#
# Auth（GoTrue）与 user 域数据库是**两个独立环境变量**：`SUPABASE_URL` 决定 JWT
# 验签用哪个项目的 JWKS，`SUPABASE_DATABASE_URL` 决定 users / ledgers 落在哪个项目。
# 配成不同项目时系统**不会报任何错**——验签通过、写库也成功，只是「认证主体在这个
# 项目、业务映射在另一个项目」：#2764 里「同一个邮箱两条 users 记录、跨项目混住」
# 就是这么来的。前端侧已有两道守卫（入库 env 完整性 / dev 与 prod 的 ref 不得相同），
# 后端此前一道都没有。这里补上：启动时比对两边的 project ref，不一致直接拒绝启动。


def supabase_project_ref(url: str) -> Optional[str]:
    """从 Supabase 的连接串 / 项目 URL 里抽出 project ref；抽不出返回 ``None``（不猜）。

    三种真实形态（都在本仓出现过）：
    - 项目 URL：``https://<ref>.supabase.co``（`SUPABASE_URL`，前端 VITE 同名变量）；
    - 直连串：``postgresql://postgres:pwd@db.<ref>.supabase.co:5432/postgres``；
    - pooler 串：``postgresql://postgres.<ref>:pwd@aws-1-xxx.pooler.supabase.com:5432/postgres``
      —— host 里没有 ref，但用户名固定是 ``postgres.<ref>``。

    非 Supabase 的 PG（Neon 灾备等）返回 ``None``：调用方据此跳过自检，而不是误报。
    """
    if not url:
        return None
    try:
        parsed = make_url(url)
    except Exception:  # noqa: BLE001 - 形态不认识就不判定，交给调用方降级
        return None

    host = (parsed.host or '').strip().lower()
    username = (parsed.username or '').strip()

    if host.endswith('.pooler.supabase.com'):
        prefix = 'postgres.'
        if username.startswith(prefix):
            ref = username[len(prefix) :].strip()
            return ref or None
        return None

    if not host.endswith(_SUPABASE_DIRECT_SUFFIX):
        return None
    label = host[: -len(_SUPABASE_DIRECT_SUFFIX)]
    if label.startswith(_SUPABASE_DIRECT_PREFIX):
        label = label[len(_SUPABASE_DIRECT_PREFIX) :]
    return label or None


def validate_supabase_project_alignment() -> Optional[str]:
    """启动自检：``SUPABASE_URL``（Auth）与 ``SUPABASE_DATABASE_URL``（user 域库）必须同项目。

    返回一致的 project ref（供日志）；两边不一致时抛 ``RuntimeError``（fail fast）。

    刻意不判定的情况（返回 ``None``，不报错）：
    - 只配了其中一个 —— 本地单库 / 只开 Auth 都属正常，没有可比对象；
    - 有一侧不是 Supabase（Neon 灾备换连接串，见 db-data-domain.md §7）——
      抽不出 ref 就不猜，只打一条 WARNING 说明「本次跳过」。
    """
    auth_url = (os.getenv('SUPABASE_URL') or '').strip()
    db_url = (os.getenv('SUPABASE_DATABASE_URL') or '').strip()
    if not auth_url or not db_url:
        return None

    auth_ref = supabase_project_ref(auth_url)
    db_ref = supabase_project_ref(db_url)
    if not auth_ref or not db_ref:
        logger.warning(
            'Supabase 项目一致性自检跳过：连接串里抽不出 project ref（auth={} db={}）；'
            '若 user 域用的是 Neon 等非 Supabase PG，这是预期行为',
            bool(auth_ref),
            bool(db_ref),
        )
        return None

    if auth_ref != db_ref:
        raise RuntimeError(
            'SUPABASE_URL 与 SUPABASE_DATABASE_URL 指向不同的 Supabase 项目：'
            f'auth={auth_ref} / db={db_ref}。\n'
            '这会让「认证主体」与「users 映射表」分居两个项目：登录能过、写库也成功，'
            '但用户名解析会读到另一个项目的账号（#2764 的跨项目幽灵行就是这么来的）。'
            '请把两者改成同一个项目，或确认这是你有意为之（改完再启动）。'
        )

    logger.info('Supabase 项目一致性自检通过：{}', auth_ref)
    return auth_ref


# SQLite(pysqlite) 专有的 connect_args：只有本地文件/内存库接受。
# libSQL(Turso) 与 psycopg2 的 DBAPI 签名不接受 `timeout`，无条件注入会在建连时
# TypeError（#1519）——见 _sqlite_connect_args 与 build() 的兜底闸门。
_SQLITE_ONLY_CONNECT_ARGS = ('check_same_thread', 'timeout')


def _is_local_sqlite(url: str) -> bool:
    """URL 是否指向**本地** SQLite（文件 / 内存），而非远端 libSQL（Turso）。

    `sqlite://`、`sqlite+pysqlite://` 是本地；`sqlite+libsql://`（含由
    `turso://` / `libsql://` / `https://*.turso.io` 归一而来）是远端。
    """
    scheme = urllib.parse.urlparse(url).scheme.lower()
    return scheme in ('sqlite', 'sqlite+pysqlite')


def _sqlite_connect_args(url: str) -> Dict:
    """按 URL 方言给 connect_args：只有本地 SQLite 才需要 SQLite 专有参数。

    为什么必须按方言判断（#1519 / #1514）：`check_same_thread`、`timeout` 是
    **pysqlite 专有**关键字。历史上 app 域在 staging / production 分支无条件注入它们，
    而这两个环境默认指向 Turso（`sqlite+libsql://`）；libSQL 的
    `libsql_experimental.connect()` 不接受 `timeout`，于是**建立连接时**抛
    `TypeError: connect() got an unexpected keyword argument 'timeout'`——
    CI 定时任务因此启动即崩，且报错点离真因很远。

    远端 libSQL 的认证参数（`auth_token`）由 `_normalize_db_url` 单独提供，不在此处。
    """
    if _is_local_sqlite(url):
        return {'check_same_thread': False, 'timeout': 30}
    return {}


def _needs_sqlite_pragmas(url: str) -> bool:
    """仅本地 SQLite（`sqlite://` 文件 / 内存）需要 WAL / 外键 PRAGMA。

    `sqlite+libsql://`（Turso 远端）不应应用本地 PRAGMA，否则会向远端发送
    其不支持的 PRAGMA 语句而失败。
    """
    return _is_local_sqlite(url)


# --------------------------------------------------------------------------- #
# 表 → 数据域归属注册表（单一事实来源，与 docs/dev/db-data-domain.md 同步）
# --------------------------------------------------------------------------- #
# 规则：每个 ORM 模型对应的 __tablename__ 必须在此登记，且只能归 market / user 之一。
# 未登记的表在 init_db 启动校验时直接 fail（防漏声明导致建错库 / 读错库）。
# 归属判定见 AGENTS.md「多引擎数据域约束」决策树。
#
# 边界先例（已固化，勿凭"公开=Turso"一刀切）：
#  - sales_institutions：公开名录但被 user 域 ledgers 外键引用 → 随 user 域，避反向跨域 FK。
#  - fund_companies：公司主数据，被 market 域表 (funds/managers) 外键引用 →
#    随 market 域。AMAC 基金管理人公示信息 enrich 进本表（2026-09-10 合并），
#    曾有独立的 fund_management_companies（user 域）——实测零读者/零外键/零接口，
#    已删除。注意别再把它登记回来。
#  - managers / fund_managers / manager_tenures（#2239）：被 market 域 funds 外键引用、
#    同源同写方（SyncJob）→ 随 market 域，拆不同域会制造跨域 FK 与跨域事务。
DATA_DOMAIN_REGISTRY: Dict[str, str] = {
    # ── market 域（Turso）：公开、读多写少、无限膨胀的市场数据 ──
    'funds': DOMAIN_MARKET,
    'fund_companies': DOMAIN_MARKET,
    'fund_varieties': DOMAIN_MARKET,
    'fund_types': DOMAIN_MARKET,
    'fund_sales_orgs': DOMAIN_MARKET,  # 基金维度销售机构（funds 域内）
    'managers': DOMAIN_MARKET,  # 基金管理人（被 funds 引用）
    'fund_managers': DOMAIN_MARKET,  # 基金-经理关联（被 funds 引用）
    'manager_tenures': DOMAIN_MARKET,  # 基金-经理任期分段（#2239 从 fund_managers 拆出）
    # 经理职业生涯身份层（#4197）：自然人 / 公司级任职段 / 历任基金明细 / 同名候选与裁决留痕。
    # 均无 user_id/family_id，被 market 域 managers 关联、同源同写方（SyncJob + 人工 CLI）⇒ market 域。
    'manager_persons': DOMAIN_MARKET,
    'manager_stints': DOMAIN_MARKET,
    'manager_fund_history': DOMAIN_MARKET,
    'manager_identity_candidates': DOMAIN_MARKET,
    'manager_identity_audits': DOMAIN_MARKET,
    'advisor_portfolios': DOMAIN_MARKET,  # 投顾/基金组合公开参照（且慢/蛋卷/中欧财富/天天基金）
    'index_constituents': DOMAIN_MARKET,  # 指数成分股（#1286 品种差异化维度：指数→成分）
    'index_catalog': DOMAIN_MARKET,  # 指数名录（#1286 聚合搜索可搜索的指数条目）
    'index_aliases': DOMAIN_MARKET,  # 指数名称别名（#3802 正常名称 / 常用叫法 → 唯一代码）
    'index_daily': DOMAIN_MARKET,  # 指数日线点位（#275 基准对比底座，万得全A 经韭圈儿公开接口）
    'index_valuations': DOMAIN_MARKET,  # 指数估值（#1285/#1394：市盈率/股息率，中证官方）
    'index_valuation_baselines': DOMAIN_MARKET,  # 指数估值分位基线（#1407：乐咕月频滚动 PE，近 5 年）
    'market_asset_daily': DOMAIN_MARKET,  # 探市大类资产日频快照（#1460 P1：20 资产，供读库组装）
    'market_asset_history': DOMAIN_MARKET,  # 探市大类资产日线历史（#1460 P2：按需回填的收盘价序列）
    'market_bond_yield_daily': DOMAIN_MARKET,  # 探市债券 10Y 收益率日频快照（#1460 P1）
    'channel_links': DOMAIN_MARKET,  # 跨渠道关联（#1285 §3.8：指数↔ETF / ETF↔联接）
    'advisor_holdings': DOMAIN_MARKET,  # 投顾组合当前基金级持仓（#1167）
    'advisor_industry_allocs': DOMAIN_MARKET,  # 投顾组合行业配置（#1167）
    'advisor_adjust_histories': DOMAIN_MARKET,  # 投顾组合历史调仓明细（#1167）
    'advisor_portfolio_navs': DOMAIN_MARKET,  # 投顾组合净值日序列（详情页走势图底数）
    'fund_holdings': DOMAIN_MARKET,  # 基金持仓明细（#870：报告期快照，前十大与全量并存）
    # 2026-12-18 ETF 数据连接器第一批落点：公开市场参考数据，无 family_id/user_id
    'etf_pcf_daily': DOMAIN_MARKET,  # ETF 申赎成份清单（华泰 PCF 17 字段，日频）
    'fund_dividends': DOMAIN_MARKET,  # 公开基金分红档案（易方达公告事实，非用户到账流水）
    # 2026-12-18 ETF 连接器第二批落点：公开市场参考数据，无 family_id/user_id
    'index_earning_forecast': DOMAIN_MARKET,  # 指数盈利预测（华泰 EPS/营收/净利，周频）
    'capital_flow_daily': DOMAIN_MARKET,  # ETF/指数资金流日频（华宝指数 + 南方 ETF）
    'fund_risk_metrics_ext': DOMAIN_MARKET,  # 第三方风险指标（华宝 Alpha/Beta/夏普，独立表避免污染自有快照）
    'fund_industry_allocs': DOMAIN_MARKET,  # 基金行业配置（#870：csrc/gics 双体系分区）
    'fund_style_exposures': DOMAIN_MARKET,  # 基金风格箱暴露（#2478：韭圈儿 8 分类，月度，公开无家庭字段）
    'convertible_bond_terms': DOMAIN_MARKET,  # 可转债条款（#1285/#1393：强赎/回售/转股）
    'convertible_bond_adjust_logs': DOMAIN_MARKET,  # 可转债下修历史（#2585：一对多事件流）
    'convertible_bond_adjust_coverages': DOMAIN_MARKET,  # 可转债下修回填覆盖（#1875：未回填 vs 确无下修）
    'daily_worth': DOMAIN_MARKET,  # 基金净值（最大体积表）
    'fund_valuation_daily': DOMAIN_MARKET,  # 场外基金收盘估值定格（#2141）
    'fund_risk_metrics': DOMAIN_MARKET,  # 基金风险指标派生投影（#167 榜单/详情页；公开净值派生，无家庭私有字段）
    # 基金池优选榜单快照：探市页只读的第三方榜单结果，公开数据、无家庭字段；
    # 与 fund_risk_metrics 同域同读者（探市/产品域），按 (board_key, fund_code, as_of) 幂等覆盖。
    'fund_leaderboard_snapshots': DOMAIN_MARKET,
    # 黑马经理候选池快照（#3718）：探市只读的预计算结果，公开市场数据、无家庭字段；
    # 与 fund_leaderboard_snapshots 同读者（探市），按 (mgr_id, as_of) 幂等覆盖。
    'blackhorse_candidates': DOMAIN_MARKET,
    # 黑马候选池每轮运行状态（2026-12-31）：分批写库 + 断点续跑 + 完成闸门；公开市场数据、无家庭字段。
    'blackhorse_candidate_runs': DOMAIN_MARKET,
    # 经理画像快照（基金详情页按需懒加载）：公开行情衍生、无家庭字段，与 managers 同域同读者。
    'manager_profile_cache': DOMAIN_MARKET,
    # 经理评分/画像快照与变更历史（2026-12-22 详情页「经理评分」区块）：公开市场参考数据、无家庭字段，同 managers 域。
    'manager_score': DOMAIN_MARKET,
    'manager_score_history': DOMAIN_MARKET,
    # 2026-12-27 经理评分批量预取（系统 Key 月度滚动）：抓取状态/游标 + 每日配额台账；
    # 均无 user_id/family_id，公开市场数据 ⇒ market 域。
    'manager_score_fetch_state': DOMAIN_MARKET,
    'provider_daily_usage': DOMAIN_MARKET,
    # 经理深度分析派生结果缓存（2026-12-23 付费功能 S3）：由公开行情+持仓算出的标量，
    # 无家庭字段，与 managers 同域同读者；只存结论不存原始序列（data-strategy §5）。
    'manager_analysis_cache': DOMAIN_MARKET,
    # 经理深度报告 LM 判断层叙事缓存（#4148）：按 (mgr_code, legs, fact_fingerprint,
    # prompt_version) 共享，无家庭字段，与事实缓存同域同读者、但缓存键独立。
    'manager_narrative_cache': DOMAIN_MARKET,
    # 经理深度报告热集动态表（#4150）：每周重算的公开市场派生，无家庭字段 ⇒ market 域。
    'manager_report_hotset': DOMAIN_MARKET,
    # 经理「说与做一致性」快照（2026-12-24 P2 #4037）：公开季报对账明细的窄结构投影（不含全文），
    # 无家庭字段，与 managers 同域同读者；按季报 TTL 失效（非 manager_analysis_cache 的指纹失效）。
    'manager_say_do_cache': DOMAIN_MARKET,
    # 基金季频规模与份额（2026-12-23 P1）：公开季报数据、无家庭字段，与 funds 同域；上游为天天基金 F10 gmbd，按目标池逐只回填。
    'fund_scale_history': DOMAIN_MARKET,
    'fund_holder_structure': DOMAIN_MARKET,
    'fund_profit_statement': DOMAIN_MARKET,
    'fund_periodic_report_metrics': DOMAIN_MARKET,
    # 跨平台外部 ID 解析缓存（2026-12-19）：平台+实体+名称→内码，公开无家庭字段，写入只来自真实 resolve。
    'external_id_mapping': DOMAIN_MARKET,
    'money_fund_daily_worth': DOMAIN_MARKET,  # 货基净值
    'purchase_rules': DOMAIN_MARKET,
    'redeem_rules': DOMAIN_MARKET,
    'fee_ratios': DOMAIN_MARKET,
    'etf_fee_rates': DOMAIN_MARKET,  # ETF 管理/托管费率缓存小表（#2333：双 HTML 源兜底，etf_compare 读）
    'price_history': DOMAIN_MARKET,  # 历史行情（最大体积表）
    'stock_valuations': DOMAIN_MARKET,  # 个股估值快照（#4035：PE/PB + 5 年分位，Wind 股票域）
    'securities': DOMAIN_MARKET,
    # 个股/可转债 → 行业映射（#1981）。随 securities 同域：公开证券主数据，
    # 无家庭私有字段，且 penetration 读它时要与 securities / price_history 同会话。
    'security_industry_maps': DOMAIN_MARKET,
    # 申购代码 → 上市代码 别名表（打新中签建仓用，#打新折叠器第二阶段）。随 securities
    # 同域：公开证券参考数据，无家庭私有字段，且解析落库时与 securities / positions 同会话。
    'security_code_aliases': DOMAIN_MARKET,
    'market_single_values': DOMAIN_MARKET,
    'market_composites': DOMAIN_MARKET,
    'market_multi_items': DOMAIN_MARKET,
    'sync_logs': DOMAIN_MARKET,  # 系统同步审计（随市场同步任务）
    'mcp_call_logs': DOMAIN_MARKET,  # MCP 调用审计（与 sync_logs 同域、同写方，S2 #2490）
    # 银行理财全市场产品目录（#3407 二期）：公开产品主数据、无家庭字段，且体积大（11.4 万行），
    # 与 funds/securities 同属「读多写少的公开市场目录」⇒ market 域。
    'bank_wealth_products': DOMAIN_MARKET,
    # ── user 域（Supabase）：含 family_id/user_id 的用户私有数据 ──
    'families': DOMAIN_USER,
    'users': DOMAIN_USER,
    'user_mcp_credentials': DOMAIN_USER,  # 用户 MCP 凭据（S5）：含 user_id + 密文，绝不落市场库
    'user_ima_target_kb': DOMAIN_USER,  # 用户自选 IMA 目标知识库（#4144）：按 user_id 隔离
    'connector_login_sessions': DOMAIN_USER,  # 扫码登录临时会话（含 user_id + 加密设备私钥）
    'connector_trade_cache': DOMAIN_USER,  # 连接器上游交易详情缓存（含 user_id + 个人交易明细）
    'mcp_oauth_states': DOMAIN_USER,  # OAuth 一次性 state（S5b）：含 user_id + 加密 verifier
    'mcp_oauth_clients': DOMAIN_USER,  # DCR 注册结果（服务级，provider 唯一；重启复用）
    'mcp_provider_tools': DOMAIN_USER,
    'mcp_providers': DOMAIN_USER,
    'mcp_provider_actions': DOMAIN_USER,  # 三张服务级 MCP 表（工具目录 / 服务信息 / 动作定义）
    'mcp_sync_audits': DOMAIN_USER,  # 数据同步审计（#3304；含 user_id，账户选择与置信度留痕）
    'mcp_account_links': DOMAIN_USER,  # 账户绑定（#3315 阶段②；含 user_id，上游账户 ↔ 本地账本）
    'mcp_sync_tasks': DOMAIN_USER,  # 异步同步任务（含 user_id；跨请求轮询读同一行）
    'manager_report_task': DOMAIN_USER,  # 异步报告生成任务（#4150；含 user_id/family_id）
    'manager_decision_card_access': DOMAIN_USER,  # 私人决策卡授权（#4157；与付费等级解耦）
    'manager_decision_card_audit': DOMAIN_USER,  # 私人决策卡审核留痕（#4157；append-only）
    'mcp_flow_preview_tasks': DOMAIN_USER,  # 异步流水预览任务（含 user_id；进度跨请求轮询）
    'family_members': DOMAIN_USER,  # 家庭成员档案（#1173，含 family_id；与 users 登录账号解耦）
    'user_preferences': DOMAIN_USER,  # 用户私有偏好键值（#1337，按 user_id，非 family）
    # 经理市值档人工认定（2026-12-23 S3.5）：**用户输入的判断**，不是可由上游重建的参考数据，
    # 故落 user 域、按 family_id 隔离（与 entitlements / watchlist 同口径）。
    # 不塞进 manager_analysis_cache：那张表按指纹失效，缓存一换用户输入就丢。
    'manager_cap_tier_overrides': DOMAIN_USER,
    'auth_audit': DOMAIN_USER,  # 身份类事件审计台账（D76 / #2780；Supabase 侧 auth.users 触发器同库写入）
    'ledgers': DOMAIN_USER,
    'portfolios': DOMAIN_USER,
    'positions': DOMAIN_USER,
    'transactions': DOMAIN_USER,
    'position_import_meta': DOMAIN_USER,  # 导入溯源（含 family_id）
    # 产品名称别名（#3643 补码记忆层）：导入 commit 写入的确认映射。系统级共享
    # （owner 裁定不绑用户），但写入方与消费方都在导入/交易链路 → 随 user 域。
    'product_name_aliases': DOMAIN_USER,
    # 导入侧观察值（基金→基金管理人原始证据，含 family_id）。含 family_id 故归 user 域：
    # 它记录「某家庭导入的样本里出现某基金」，属用户私有数据，不落共享市场库。
    # 消费方是 market 域 job（fund_company_backfill），按 AGENTS.md 规则 3「应用层两步法」
    # 读取（先取键列表再 in_ 批查），不做跨域 JOIN；funds.company_id 仍由 market 域独占写权。
    'fund_company_observations': DOMAIN_USER,
    'assets': DOMAIN_USER,  # 静态资产（含 family_id）
    'asset_value_events': DOMAIN_USER,  # 单资产值变动事件（D99/D100）：含 family_id，与 assets 同库同域
    'sales_institutions': DOMAIN_USER,  # 销售机构名录（被 ledgers 引用，随 user 域）
    'watchlist': DOMAIN_USER,
    'watchlist_groups': DOMAIN_USER,
    'watchlist_item_group': DOMAIN_USER,
    'watchlist_tag_defs': DOMAIN_USER,
    'watchlist_item_tags': DOMAIN_USER,
    'watchlist_alerts': DOMAIN_USER,
    'watchlist_alert_settings': DOMAIN_USER,
    # 事件提醒（#3982）：基金经理变更等「无阈值」提醒的默认开关与逐标的覆盖（与行情类分表）。
    'watchlist_event_settings': DOMAIN_USER,
    'watchlist_event_subscriptions': DOMAIN_USER,
    # 资产元数据（#3855）：标签/备注/分组/特别关注按业务键归属，持仓与自选共用一份
    'asset_metadata': DOMAIN_USER,
    'asset_metadata_groups': DOMAIN_USER,
    'asset_metadata_tags': DOMAIN_USER,
    'cleared_positions': DOMAIN_USER,
    'dividend_targets': DOMAIN_USER,  # 家庭股息目标（#872）：用户私有配置，一家庭一条
    'family_financial_plans': DOMAIN_USER,  # 家庭财务规划（晴雨表 v2）：含 family_id，一家庭一条
    'notifications': DOMAIN_USER,  # 站内通知（#2236）：含 family_id，家庭级消息盒
    'target_allocations': DOMAIN_USER,  # 目标配比（#2237）：含 family_id，用户自定的目标占比
    'strategy_signal_states': DOMAIN_USER,  # 策略状态快照（#2225 P1）：含 family_id，跃迁判定的唯一记忆
    'nt_signal_subscriptions': DOMAIN_USER,  # 国家队信号订阅：含 family_id，家庭级配置
    'asset_snapshots': DOMAIN_USER,
    'pnl_daily_snapshots': DOMAIN_USER,  # 收益日历逐日物化快照（#1926）：含 family_id
    'periodic_review_reports': DOMAIN_USER,  # 定期复盘报告快照（#875）：含 family_id，家庭/账户级
    'user_usage': DOMAIN_USER,
    'agent_session': DOMAIN_USER,  # 账本精灵会话（#1121 S2：状态/原文/轮次，含 user_id）
    'agent_trace': DOMAIN_USER,  # 账本精灵单轮决策 trace（#1736 S4：回放/评估，经 session_id 同族）
    'agent_memory': DOMAIN_USER,  # 账本精灵跨会话长期记忆（D149：偏好/约束，含 user_id）
    'agent_feedback': DOMAIN_USER,  # 账本精灵消息赞踩反馈（#3758 P1：二元 like/dislike，含 user_id）
    'user_llm_configs': DOMAIN_USER,  # 用户自定义 LLM 配置（BYOK：含 user_id + 加密 Key，绝不落市场库）
    'content_blob': DOMAIN_USER,  # 全局 SHA-256 内容池（#4082：可见性视图，非物理分库）
    'blob_acl': DOMAIN_USER,  # 私有 blob 的用户级读授权（#4082：含 user_id）
    # #4083：BYO 单目标写入授权与 research_material 主记录（断链预期态载体，均含 user_id）
    'user_storage_configs': DOMAIN_USER,  # 用户 R2/S3 scoped token 密文（Fernet，绝不落市场库）
    'research_material': DOMAIN_USER,  # 外部素材权威记录，原件可达性实时派生、撤销授权不级联删
    'research_snapshot': DOMAIN_USER,  # 认知快照 append-only（#4084：零存储状态列，撤销授权不级联删）
    # ── 统一对账框架三表（#1232 §8.1 / P1）──
    'discrepancies': DOMAIN_USER,  # 活跃对账差异（含 family_id）
    'reconciliation_runs': DOMAIN_USER,  # 对账运行记录
    'adjustment_logs': DOMAIN_USER,  # 对账审计日志（仅用户主动操作）
    'ghost_duplicate_ignores': DOMAIN_USER,  # 幽灵重复忽略（域 D；FamilyScopedMixin 含 family_id）
    'dividend_tax_acks': DOMAIN_USER,  # 红利税「确认无需记账」（域 E；FamilyScopedMixin 含 family_id）
    'bond_conversion_ignores': DOMAIN_USER,  # 转股候选「不是转股」忽略（#3644；FamilyScopedMixin 含 family_id）
    'entitlements': DOMAIN_USER,  # 家庭级 Pro 功能权益（含 family_id，随 user 域）
    'recurring_plans': DOMAIN_USER,  # 定投计划（#2138）：含 family_id、外键引 ledgers（同 user 域）
    'manager_report_snapshot': DOMAIN_USER,  # 经理深度报告交付快照（#4168/P3）：含 user_id / family_id
}

# 规划中但尚未建表的域归属（提前登记，防止模型落地时漏声明）。
# 用户操作审计表：含 user_id，按用户数增长，归 user 域，享 RLS，与原操作同引擎。
PENDING_DOMAIN_REGISTRY: Dict[str, str] = {
    'user_audit_log': DOMAIN_USER,
}


# 模型源码位置（仅供孤儿表二次判定用）：业务模型在 app/domains/<域>/models.py；
# 跨域 / 系统级模型在 app/models/ 下（现仅 sync_log，属**被承认的第二类**而非「例外」，
# 见 architecture.md §6「模型位置」）。
_MODEL_SOURCE_GLOBS = ('domains/*/models.py', 'models/*.py')


def _model_source_text() -> Optional[str]:
    """拼接模型源码文本（只读文件，不执行模块代码）。

    WHY：孤儿告警原本以 `metadata.tables` 为唯一判据，而它只含「本进程已 import」的模型——
    CLI / 定时任务只导入所需模型时，已登记且模型仍在的表会被误报成「模型未定义」（#1521）。
    这里改用源码文本做二次判定以区分两种情形；因为不 import，也就不会引入循环导入或
    导入期副作用（导入期建 engine 的教训见 #1513）。

    返回 None 表示无法读取（目录缺失等），调用方须按「未知」处理，
    不得据此断言模型已删除。
    """
    app_dir = Path(__file__).resolve().parents[1]
    chunks = []
    for pattern in _MODEL_SOURCE_GLOBS:
        for path in sorted(app_dir.glob(pattern)):
            try:
                chunks.append(path.read_text(encoding='utf-8'))
            except OSError:
                continue
    return '\n'.join(chunks) if chunks else None


def normalize_table_domain(table_name: str) -> Optional[str]:
    """查表名对应的数据域；未登记返回 None（供启动校验拦截）。"""
    return DATA_DOMAIN_REGISTRY.get(table_name)


def get_app_env() -> str:
    """解析运行环境，默认 production（安全侧）。"""
    env = (os.getenv('APP_ENV') or os.getenv('FLASK_ENV') or '').strip().lower()
    if env in ('development', 'dev', 'local'):
        return 'development'
    if env in ('staging', 'stage', 'test'):
        return 'staging'
    return 'production'


def resolve_app_db(env: Optional[str] = None) -> Tuple[str, str]:
    """解析 market 域运行库 URL，并报告它由哪个环境变量决定（#2344）。

    与 :meth:`DatabaseConfig.for_app` 同一套优先级（本函数是它的「可解释」镜像），
    但额外返回来源变量名——2026-10-18 事故里，使用者在 worktree 设了
    ``DEV_DATABASE_URL``，却因 ``APP_ENV`` 缺省为 production 被静默忽略，
    CLI 连到 cwd 相对的 ``./invest.db`` 空库，批量同步跑成「0 只处理」还报
    success。没有「来源」信息时，这类错配在日志里完全不可见。

    返回 ``(url, source)``：``source`` 为环境变量名；命中内置缺省时为 ``'default'``。
    """
    env = env or get_app_env()
    if env == 'development':
        url = os.getenv('DEV_DATABASE_URL')
        return (url, 'DEV_DATABASE_URL') if url else (_DEFAULT_DEV_DB, 'default')
    if env == 'staging':
        url = os.getenv('STAGING_DATABASE_URL')
        if url:
            return url, 'STAGING_DATABASE_URL'
        url = os.getenv('DATABASE_URL')
        return (url, 'DATABASE_URL') if url else (_DEFAULT_APP_DB, 'default')
    # production：TURSO_DATABASE_URL 优先，回退 DATABASE_URL（与 for_app 一致）
    url = os.getenv('TURSO_DATABASE_URL')
    if url:
        return url, 'TURSO_DATABASE_URL'
    url = os.getenv('DATABASE_URL')
    return (url, 'DATABASE_URL') if url else (_DEFAULT_APP_DB, 'default')


def app_db_startup_check(*, strict: bool) -> Optional[str]:
    """CLI 启动期：打印 market 域运行库解析结果，并守卫「连到不存在的库」（#2344）。

    两件事：

    1. **启动即打印**：当前连的是哪个库（URL + 决定它的环境变量 + APP_ENV），
       让「连错库」在日志首行即可见，而不是等统计口径偶然暴露；
    2. **分级守卫**：解析出的 SQLite 文件库不存在时——
       - 显式配置了数据库（source != 'default'）但文件不存在：**直接报错**（配置错误，
         非 fresh clone 场景，不应静默新建空库）；
       - ``strict=True``（显式 ``--targets`` / ``--target-file`` / ``--snapshot`` 的批量修复场景）
         且 source == 'default'：返回**错误消息**（调用方应退出）；
       - ``strict=False`` 且 source == 'default'（fresh clone 首跑）：返回**告警消息**
         （调用方记 WARNING 后继续）：fresh clone 首跑本就要就地建库，不能误伤。

    返回 None 表示放行。Turso / Postgres 等非本地文件库无法判存在性，直接放行。
    """
    env = get_app_env()
    url, source = resolve_app_db(env)
    logger.info(f'[DB] APP_ENV={env}，market 域运行库: {url}（解析来源: {source}）')
    if not str(url).startswith('sqlite'):
        return None
    try:
        database = make_url(str(url)).database
    except Exception:  # noqa: BLE001 - URL 解析失败不阻断启动，按放行处理
        return None
    if not database or database == ':memory:':
        return None
    db_path = Path(database)
    if db_path.exists():
        return None
    resolved = db_path.resolve()
    # 显式配置了数据库（source != 'default'）但文件不存在：配置错误，直接报错
    if source != 'default':
        return (
            f'配置的运行库文件不存在（空库）：{resolved}（解析来源: {source}）。'
            '配置的数据库文件不存在，请检查 APP_ENV / DEV_DATABASE_URL / DATABASE_URL / STAGING_DATABASE_URL / '
            'TURSO_DATABASE_URL / DATABASE_URL 后重试。'
        )
    # source == 'default'：fresh clone 场景，按 strict 分级
    if strict:
        return (
            f'配置的运行库文件不存在（空库）：{resolved}（解析来源: {source}）。'
            '对着不存在的库跑显式目标同步/快照导出，只会静默新建空库后全部跳过（#2344 事故形态）；'
            '如本意是连既有库，请检查 APP_ENV / DEV_DATABASE_URL / DATABASE_URL 后重试。'
        )
    return (
        f'运行库目标文件不存在，将就地新建空库: {resolved}（解析来源: {source}）。'
        '若你本意是连既有库（如在 worktree / 非 backend 目录下运行），'
        '请检查 APP_ENV / DEV_DATABASE_URL / DATABASE_URL（#2344）。'
    )


@dataclass
class DatabaseConfig:
    """单一 engine 的连接配置。

    未来接入 Neon 灾备时，可在此扩展（如 standby_url / failover 策略），
    不必改动工厂主流程。
    """

    name: str  # 数据域：DOMAIN_APP / DOMAIN_USER
    url: str  # SQLAlchemy URL（或待构建的 URL 参数）
    connect_args: Dict = field(default_factory=dict)
    pool_pre_ping: bool = True
    echo: bool = False

    @classmethod
    def for_app(cls, env: str) -> 'DatabaseConfig':
        """应用运行库配置：dev 用本地 SQLite，prod 用 Turso（可回退 DATABASE_URL）。"""
        if env == 'development':
            url = os.getenv('DEV_DATABASE_URL', _DEFAULT_DEV_DB)
            return cls(name=DOMAIN_APP, url=url, connect_args=_sqlite_connect_args(url), pool_pre_ping=False)

        if env == 'staging':
            url = os.getenv('STAGING_DATABASE_URL') or os.getenv('DATABASE_URL', _DEFAULT_APP_DB)
            return cls(name=DOMAIN_APP, url=url, connect_args=_sqlite_connect_args(url), pool_pre_ping=False)

        # production：优先 Turso 运行库，回退到通用 DATABASE_URL（便于过渡期）
        url = os.getenv('TURSO_DATABASE_URL') or os.getenv('DATABASE_URL', _DEFAULT_APP_DB)
        # 方言决定 connect_args：Turso(libSQL) 不认识 SQLite 专有的 timeout（#1519）
        return cls(name=DOMAIN_APP, url=url, connect_args=_sqlite_connect_args(url), pool_pre_ping=True)

    @classmethod
    def for_user(cls, env: str) -> 'DatabaseConfig':
        """用户核心账本库配置：Supabase Postgres（独立）。

        优先级（「默认同库，显式配第二个库才分开」）：
        1. 显式配置 SUPABASE_DATABASE_URL → 真 Supabase（生产 / 最终验证）。
           注：development 下需同时设 DEV_FORCE_SUPABASE=1 才走本分支（见实现），
           否则仍按第 2 条本地回退。
           注：直连端点 `db.<ref>.supabase.co` 是 **IPv6-only**；若同时配置了
           `SUPABASE_POOLER_HOST`，本方法会把 URL 就地改写为 pooler（IPv4）端点
           —— 见 `rewrite_supabase_direct_to_pooler()`（#2460 / #2462）。
        2. development 且未走真库：显式配置 DEV_USER_DATABASE_URL → 独立
           本地文件（本地双库模拟）；否则与 market 域共用 DEV_DATABASE_URL 同库
           （默认单库，本地既有 invest.db 数据立即可见，零迁移）。
        3. 其余环境（staging/production）未配 Supabase → 回退 USER_DATABASE_URL
           （缺省与 DATABASE_URL 同库）。

        设计要点：本方法永不返回 None（除非显式 force_none），因此 user 会话
        入口不再因「未配 Supabase」而抛错——这是单库/双库统一可用的关键。
        """
        if env == 'development' and not os.getenv('DEV_FORCE_SUPABASE'):
            url = _development_user_url()
            return cls(name=DOMAIN_USER, url=url, connect_args=_sqlite_connect_args(url), pool_pre_ping=False)
        url = os.getenv('SUPABASE_DATABASE_URL')
        if url:
            # 直连端点（db.<ref>.supabase.co:5432）是 IPv6-only，无 IPv6 出口的环境
            # （CI runner 即此形态）连不上 ⇒ 配了 pooler 端点就就地改写（#2460 / #2462）。
            # 未配 `SUPABASE_POOLER_HOST` 时零行为变化（本机有 IPv6 时直连仍可用）。
            url = rewrite_supabase_direct_to_pooler(url)
            # Postgres 不需要 SQLite 专用 connect_args
            return cls(name=DOMAIN_USER, url=url, connect_args={}, pool_pre_ping=True)

        # 本地回退：development 未走 Supabase 时默认与 market 同库（防再次
        # 「默认拆开导致本地既有数据不可见」）；prod/staging 回退到通用 DATABASE_URL 同库
        if env == 'development':
            fallback = _development_user_url()
        else:
            fallback = os.getenv('USER_DATABASE_URL', _DEFAULT_APP_DB)
        return cls(
            name=DOMAIN_USER,
            url=fallback,
            connect_args=_sqlite_connect_args(fallback),
            pool_pre_ping=False,
        )


def _apply_sqlite_pragmas(engine: Engine) -> None:
    """SQLite 专用 PRAGMA：WAL 提升并发、开启外键约束（兜底防悬空引用）。"""

    @event.listens_for(engine, 'connect')
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute('PRAGMA journal_mode=WAL;')
        cursor.execute('PRAGMA foreign_keys=ON;')
        cursor.close()


def _apply_sqlite_write_begin(engine: Engine) -> None:
    """本地 SQLite：让**写事务一开始就拿写锁**（``BEGIN IMMEDIATE``），消除 WAL 下
    「读快照升写锁」的瞬时 ``database is locked``。

    ## 现象（2026-11-09 实测，日志 `backend/logs/fundmate_2026-11-09.log`）

    dev 单库（market 与 user 域同一个 ``invest.db``）+ 进程内调度 + 导入期间派发的
    ``services/common/async_backfill`` 回填线程共写一个文件时，**导入确认会随机整批失败**：

        sqlite3.OperationalError: database is locked
        [SQL: DELETE FROM pnl_daily_snapshots WHERE pnl_daily_snapshots.family_id = ?]

    调用链固定在 ``importer.orchestrator_commit.commit`` 的逐条
    ``with self.db.begin_nested()`` 内：SAVEPOINT → 去重 / 查持仓等 SELECT → 首次写
    （该 DELETE 来自 ``pnl_snapshot_store._before_flush``）。

    ## 机制（为什么 busy_timeout 救不了）

    WAL 下事务一旦**读过**就持有快照；期间别的连接提交了写，SQLite 无法把这个读快照
    升级成写锁，直接返回 ``SQLITE_BUSY_SNAPSHOT``（消息同样是 ``database is locked``）
    ——**busy handler 不被调用**，``timeout=30`` 形同虚设。实测（``timeout=30``）：
    SAVEPOINT → SELECT → 他人 commit → DELETE，0.001s 即失败；改成 IMMEDIATE 开始后，
    同样的并发变成「排队等锁」，由 busy_timeout 正常兜住。

    ## 两段各自负责什么（缺一不可）

    1. ``isolation_level='IMMEDIATE'``：pysqlite 的隐式 BEGIN 由 DEFERRED 改为
       IMMEDIATE。凡以 DML 开头的事务，一开始就排队拿写锁，顺带消掉「BEGIN 与首条
       写语句之间被人插队」的窗口。
    2. ``savepoint`` 事件补 ``BEGIN IMMEDIATE``：``session.begin_nested()`` 在**没有**
       DBAPI 事务时是直接发 ``SAVEPOINT`` 的（不触发 pysqlite 的隐式 BEGIN），而 SQLite
       对 SAVEPOINT 自己起的是 **DEFERRED** 事务——正是导入逐条处理那条路径，第 1 段
       管不到。该事件在 SAVEPOINT 语句发出**之前**触发（见
       ``Connection._savepoint_impl``），此刻补 BEGIN IMMEDIATE，整条 SAVEPOINT 事务
       就都持写锁。

    ## 刻意不做的

    - **不动读路径**：SELECT 仍不 BEGIN，只读请求之间照旧并发，不因本改动被串行化。
    - **不碰 DDL / PRAGMA**：``PRAGMA``、``CREATE/DROP/ALTER`` 都不是 DML，不触发隐式
      BEGIN；``migrations.py`` 的 ``PRAGMA foreign_keys=OFF`` 仍在事务外生效（在事务内
      执行该 PRAGMA 是静默 no-op，会毁掉重建表流程，这条必须守住）。
    - **不适用于 Turso / Postgres**：只挂本地 SQLite（调用点见 ``build()``）。

    ## 代价

    写者被串行化到「同一时刻一个写事务」——这本就是 SQLite 的单写者模型，改动只是把
    「事后撞锁」换成「事前排队」。因此**事务里不要放网络调用**：持锁时间等于事务时长，
    长事务会把别的写者堵到 timeout。
    """

    @event.listens_for(engine, 'connect')
    def set_immediate_isolation(dbapi_connection, connection_record):
        # pysqlite 只在**隐式 BEGIN** 时读这个值（DML 前的 BEGIN 由它发出），
        # 故 SELECT / PRAGMA / DDL 依旧不进事务，读并发与迁移语义都不受影响。
        dbapi_connection.isolation_level = 'IMMEDIATE'

    @event.listens_for(engine, 'savepoint')
    def begin_write_before_savepoint(conn, name):
        """SAVEPOINT 之前补 BEGIN IMMEDIATE（此时 SQLAlchemy 的 BEGIN 是逻辑的，DBAPI 还没有事务）。"""
        dbapi_connection = conn.connection.dbapi_connection
        if not getattr(dbapi_connection, 'in_transaction', False):
            conn.exec_driver_sql('BEGIN IMMEDIATE')


class DatabaseFactory:
    """按数据域构建并缓存 engine 的工厂。

    用法：
        engine = DatabaseFactory.create(DOMAIN_APP)         # 应用运行库
        user_engine = DatabaseFactory.create(DOMAIN_USER)   # 用户库（未配置则返回 None）
    或经 database.get_engine(domain) 取已缓存实例。
    """

    _engines: Dict[str, Optional[Engine]] = {}

    @classmethod
    def build(cls, domain: str, env: Optional[str] = None) -> Engine:
        """构建指定数据域的 engine（不缓存，供测试 mock）。

        user 域在未配置 SUPABASE_DATABASE_URL 时自动回退本地 SQLite 文件，
        因此本方法对任一域都保证返回可用引擎（永不返回 None）。
        """
        env = env or get_app_env()
        if domain == DOMAIN_USER:
            cfg = DatabaseConfig.for_user(env)
        else:
            cfg = DatabaseConfig.for_app(env)

        assert cfg is not None, f'数据域 {domain} 无法解析连接配置'

        url, extra_connect_args = _normalize_db_url(cfg.url)
        connect_args = {**cfg.connect_args, **extra_connect_args}
        # 兜底闸门（#1519）：方言不是本地 SQLite 时，剔除 SQLite 专有 connect_args。
        # 配置层（for_app / for_user）已按方言取值，此处再拦一道，防止将来新增分支
        # 又无条件注入 `timeout` / `check_same_thread`——它们只有 pysqlite 接受，
        # 传给 libSQL / psycopg2 会在**建立连接时**抛 TypeError，报错点离真因极远。
        if not _is_local_sqlite(url):
            leaked = [k for k in _SQLITE_ONLY_CONNECT_ARGS if k in connect_args]
            if leaked:
                for k in leaked:
                    connect_args.pop(k, None)
                logger.warning(
                    '方言 {} 不支持 SQLite 专有 connect_args {}，已剔除（#1519）',
                    url.split('://', 1)[0],
                    leaked,
                )
        engine = create_engine(
            url,
            connect_args=connect_args,
            pool_pre_ping=cfg.pool_pre_ping,
            echo=cfg.echo,
        )
        # 仅本地 SQLite 需要 PRAGMA（按 URL 判断，避免 libsql / Postgres 误用）
        if _needs_sqlite_pragmas(url):
            _apply_sqlite_pragmas(engine)
            # 写事务以 BEGIN IMMEDIATE 开始：否则 WAL 下「读快照升写锁」会立即
            # 返回 database is locked，busy_timeout 不生效（见该函数 docstring）。
            _apply_sqlite_write_begin(engine)
        return engine

    @classmethod
    def create(cls, domain: str, env: Optional[str] = None) -> Engine:
        """取（或构建并缓存）指定数据域的 engine。

        任一域都保证返回可用引擎：user 域未配 Supabase 时自动回退本地 SQLite，
        因此本地开发 / 测试零配置即可双库模拟。

        **同一份库只保留一个 engine**（见 :meth:`_reuse_engine_for_same_url`）：
        两个 engine 指向同一个 SQLite 文件时，一个 Session 会为两个域各占用一条连接，
        而它们争的是同一把文件写锁——`BEGIN IMMEDIATE` 下这是**自锁**（2026-11-09
        导入确认在 `BEGIN IMMEDIATE` 上等满 30s 报 locked 即此形态）。
        """
        if domain not in cls._engines:
            engine = cls.build(domain, env)
            shared = cls._reuse_engine_for_same_url(engine, domain)
            if shared is not None:
                engine.dispose()  # 尚未建连，换成已有那个即可
                engine = shared
            cls._engines[domain] = engine
        return cls._engines[domain]

    @classmethod
    def _reuse_engine_for_same_url(cls, engine: Engine, domain: str) -> Optional[Engine]:
        """已有 engine 与本 engine 指向同一 URL 时返回它（否则 ``None``）。

        为什么按 URL 而不是按域：本地单库模式下 ``DatabaseConfig.for_app`` 与
        ``for_user`` 都解析到 ``sqlite:///./invest.db``——物理上就是同一个库。
        分别建两个 engine 只会让「同一逻辑事务」横跨两条连接：写入端持有写锁、
        另一端就再也拿不到（SQLite 的写锁是**按文件**的，不认线程），等满
        ``busy_timeout`` 后报 ``database is locked``。复用同一个 engine 后，
        Session 按 engine 取连接 ⇒ 一个事务只有一条连接，`BEGIN IMMEDIATE` 的
        「一开始就拿写锁」才是安全的。

        生产不受影响：Turso（market）与 Supabase（user）URL 不同，仍各自一个 engine。
        非 Engine 对象（测试里用哨兵 mock ``create_engine`` 的场景）一律跳过。
        """
        if not isinstance(engine, Engine):
            return None
        url = str(engine.url)
        for other_domain, other in cls._engines.items():
            if other is None or other is engine or not isinstance(other, Engine):
                continue
            if str(other.url) != url:
                continue
            logger.info(
                '域 {} 与已缓存的 {} 解析到同一数据库 {}，复用同一 engine（避免同一事务跨连接争写锁）',
                domain,
                other_domain,
                url,
            )
            return other
        return None

    @classmethod
    def reset(cls) -> None:
        """清空缓存（测试用）。"""
        cls._engines.clear()

    @classmethod
    def tables_by_domain(cls, metadata) -> Dict[str, list]:
        """按数据域把 metadata 中的表分组。

        返回 {'market': [Table...], 'user': [Table...]}。
        校验：凡 metadata 中的表必须已在 DATA_DOMAIN_REGISTRY 登记，否则抛 ValueError
        （防漏声明导致建错库 / 读错库）。

        注意：本方法**不**判断注册表孤儿项——metadata 只含本进程已 import 的模型，
        在这里判孤儿会把「未导入」误报成「模型已删除」，孤儿判定见
        `classify_registry_orphans()` / `validate_domain_labels()`（#1521）。
        """
        from sqlalchemy import MetaData

        if metadata is None:
            metadata = MetaData()
        result = {DOMAIN_MARKET: [], DOMAIN_USER: []}
        registry_keys = set(DATA_DOMAIN_REGISTRY)
        model_tables = set(metadata.tables.keys())

        # 1) 模型表必须全部登记；未登记的立即 fail
        unregistered = sorted(model_tables - registry_keys)
        if unregistered:
            raise ValueError(
                '以下表未在 DATA_DOMAIN_REGISTRY 声明数据域，禁止建库（防建错库）：'
                f' {unregistered}。请在 db_factory.DATA_DOMAIN_REGISTRY 补登记，'
                '判定规则见 AGENTS.md「多引擎数据域约束」。'
            )

        for table in metadata.tables.values():
            domain = DATA_DOMAIN_REGISTRY[table.name]
            result[domain].append(table)
        return result

    @classmethod
    def classify_registry_orphans(cls, metadata, source_text: Optional[str] = None) -> Tuple[list, list]:
        """把「已登记但不在 metadata 中」的表分成两类。

        返回 `(not_imported, missing_in_source)`：
        - `not_imported`：源码里能找到该表名的定义 → 只是本进程没 import，属正常现象；
        - `missing_in_source`：源码里也找不到 → 疑似模型已删除（注册表 / 文档漂移），需处理。

        `source_text` 无法取得（None）时全部归入 `not_imported`：宁可不报，也不把
        「没读到源码」错报成「模型已删除」——后者会把排查引向完全错误的方向（#1521）。
        """
        registry_keys = set(DATA_DOMAIN_REGISTRY)
        model_tables = set(metadata.tables.keys()) if metadata is not None else set()
        orphan = sorted(registry_keys - model_tables - set(PENDING_DOMAIN_REGISTRY))
        if not orphan:
            return [], []

        if source_text is None:
            source_text = _model_source_text()
        if source_text is None:
            return orphan, []

        declared = [name for name in orphan if f"'{name}'" in source_text or f'"{name}"' in source_text]
        missing = [name for name in orphan if name not in declared]
        return declared, missing

    @classmethod
    def validate_domain_labels(cls, metadata) -> None:
        """启动期断言：每个表都已声明合法数据域（供 init_db 调用）。

        除致命校验（漏登记）外，额外检查注册表孤儿项。孤儿分两类、措辞分开（#1521）：
        本进程未 import 的表只记 info（CLI / 定时任务只导入所需模型属正常，旧版把它
        报成「模型未定义」曾误导排查），只有源码里也找不到的才记 warning。
        """
        grouped = cls.tables_by_domain(metadata)
        not_imported, missing = cls.classify_registry_orphans(metadata)

        if not_imported:
            logger.info(
                '以下表已登记、源码中也有模型定义，但本进程未 import（共 {} 张）：{}。'
                '这不是错误——CLI / 定时任务只导入所需模型属正常现象，无需处理。',
                len(not_imported),
                not_imported,
            )
        if missing:
            logger.warning(
                'DATA_DOMAIN_REGISTRY 存在孤儿表（已登记但源码中找不到定义，疑为模型已删除）：{}。'
                '请同步 db_factory.DATA_DOMAIN_REGISTRY 与 docs/dev/db-data-domain.md；'
                '排查：rg -n "{}" backend/app/domains backend/app/models --glob "*.py"',
                missing,
                '|'.join(missing),
            )
        return grouped


def market_session_factory() -> sessionmaker:
    """market 域会话工厂（Turso / 开发期本地 SQLite 替身）。

    业务层读取市场数据（净值/行情/温度/基金资料）必须且只能经此入口，
    禁止与 user 域会话混用。引擎未配置时抛 RuntimeError（开发期必须配置 APP 库）。
    """
    eng = DatabaseFactory.create(DOMAIN_APP)
    if eng is None:
        raise RuntimeError('market 域引擎未配置，无法创建会话（检查 APP_ENV / DATABASE_URL）。')
    return sessionmaker(autocommit=False, autoflush=False, bind=eng)


def user_session_factory() -> sessionmaker:
    """user 域会话工厂（Supabase / 本地 SQLite 回退）。

    业务层读写用户账本（账户/持仓/交易/自选/审计）必须且只能经此入口，
    禁止与 market 域会话混用。

    单库/双库统一可用：
    - 配置了 SUPABASE_DATABASE_URL → 真 Supabase（最终验证 / 生产）。
    - 未配置 → development 下**默认与 market 域同库**（DEV_DATABASE_URL，缺省
      invest.db，即本地单库）；只有显式配 DEV_USER_DATABASE_URL 才落到独立文件
      （如 invest.user.dev.db，本地双库模拟）。业务代码无需任何分支判断。
    """
    eng = DatabaseFactory.create(DOMAIN_USER)
    return sessionmaker(autocommit=False, autoflush=False, bind=eng)
