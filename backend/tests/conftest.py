# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/5/10 23:00
# File : conftest.py
import os
import sqlite3
import tempfile
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool

# ── 测试环境数据库安全网（必须先于任何 app.* 导入执行）─────────────────────
# 背景（2026-10-28，test_product_resolve 全量跑红牵出）：测试文件若在 import 期
# 早绑定 ``from app.core.db_factory import market_session_factory``，conftest 的
# monkeypatch 对它无效，工厂调用会按环境变量解析并**落到真实 dev 库 invest.db**。
# 当日实锤：_isolate_product_rows 清理 funds '159857' 撞上真实 daily_worth 外键
# （该基金 2026-05-30 就在库里、挂 1376 条净值）——若非 FK 拦截，测试会把真实
# 基金和净值删掉；securities 里至今留着 2026-10-13 测试种下的目录行。
# 这里在 app 模块导入前把 dev 两个 URL 重定向到会话级临时空库：任何早绑定路径
# 最多写进这个一次性文件，永远碰不到真实数据。load_dotenv 默认 override=False，
# 先设的环境变量不会被 .env 覆盖；已正确打补丁的 app 夹具路径（显式指 tmp_path）
# 完全不受影响。
_TEST_GUARD_DIR = tempfile.mkdtemp(prefix='fundmate_test_db_guard_')
# ⚠️ 必须**无条件**钉成 development（不能 setdefault）：外部环境若已设
# APP_ENV=staging/production，DatabaseConfig 压根不看 DEV_DATABASE_URL，上面的
# guard.db 重定向会静默失效——测试直接写进 .env 里的真实库。2026-10-12~17
# 那批合成经理写进 invest.db（详情页出现「冻结经理/去重经理」）就是这么来的，
# 2026-12-02/17 连真实基金 name 都被覆盖成「测试基金」。测试进程必须自己锁死环境。
os.environ['APP_ENV'] = 'development'
os.environ['DEV_DATABASE_URL'] = f'sqlite:///{_TEST_GUARD_DIR}/guard.db'
os.environ.pop('DEV_USER_DATABASE_URL', None)
# 库文件必须先存在（DatabaseConfig 对「配置了但不存在」的文件会直接报错）
sqlite3.connect(f'{_TEST_GUARD_DIR}/guard.db').close()

import app.domains.assets.models  # noqa: E402,F401
import app.domains.families.models  # noqa: E402,F401
import app.domains.funds.models  # noqa: E402,F401
import app.domains.indices.models  # noqa: E402,F401
import app.domains.market.models  # noqa: E402,F401
import app.domains.positions.models  # noqa: E402,F401
import app.domains.price_history.models  # noqa: E402,F401
import app.domains.securities.models  # noqa: E402,F401
import app.domains.summary.models  # noqa: E402,F401
import app.domains.transactions.models  # noqa: E402,F401
import app.domains.users.models  # noqa: E402,F401
import app.domains.watchlist.models  # noqa: E402,F401

# 银行理财目录（#3407 二期）：无路由引用，只靠 create_all 建表 ⇒ 测试建库前必须显式导入
import app.models.bank_wealth_product  # noqa: E402,F401
from app.core.database import Base  # noqa: E402
from app.core.money import Money  # noqa: E402
from app.domains.assets.models import Asset  # noqa: E402
from app.domains.ledgers.models import Ledger  # noqa: E402
from app.domains.positions.models import Position  # noqa: E402
from app.domains.transactions.models import Transaction  # noqa: E402
from app.main import create_app  # noqa: E402


def _make_file_engine(db_path):
    """测试库引擎：**临时文件库**，连接与事务模型与生产同构（#1721）。

    为什么不用 StaticPool（全进程单连接，原实现）：B 会话 ``close()`` 归还连接时的
    reset（rollback）会把 A **未提交**的事务连带回滚——生产各 Session 走池中独立
    连接、只回滚自己的事务，此现象不可能发生。S2（PR #1716）实测假阳性：
    ``StaleDataError: UPDATE agent_session matched 0 row(s)``。

    三步探索（实测踩过，勿回退）：
    1. shared-cache 内存 URI（``?mode=memory&cache=shared``）：连接独立了，但
       shared-cache 是**表级锁**——A 未提交写持表锁时，B 读同表立即
       ``OperationalError: database table is locked``（不排队等；测试里
       "A 持未提交写 + B 读" 是常态）→ 弃用；
    2. 裸 ``file:`` URL 过不了 SQLAlchemy ``make_url`` 解析；
    3. URL 含 ``mode=memory`` 时方言判为内存库、默认 SingletonThreadPool（同线程
       复用同一连接，等于没改）；文件库方言默认 QueuePool，此处**显式**写出防漂移。

    故最终形态 = 每测试一个临时文件（``tmp_path``，天然隔离、用完即删）+ 显式
    QueuePool（每 Session 独立连接、独立事务）。

    为什么不设 WAL（对齐生产的第 4 个坑，实测）：引擎创建后立刻
    ``PRAGMA journal_mode=WAL`` 会给**每个用例 ×2 引擎**多出一次文件打开（全量
    3800+ 次），47 分钟全量实测偶发 2 例 ``unable to open database file`` 直接
    ERROR at setup；而本测试单进程串行，DELETE journal 与 WAL 的锁并发差异为零，
    **连接/事务模型才是本卡要对齐的核心**——不值得为 WAL 买失败面。

    判据：``tests/core/test_session_connection_model.py`` 两个用例是本模型的回归保护，
    「他处 close 不得回滚我的未提交写」恒绿。
    """
    url = f'sqlite:///{db_path.as_posix()}'
    # 注意不在这里做任何额外文件操作（如 PRAGMA WAL）——见 docstring 第 4 坑：
    # 引擎创建保持惰性，首次查询才开文件，避免 setup 阶段偶发打开失败。
    return create_engine(url, connect_args={'check_same_thread': False, 'timeout': 5}, poolclass=QueuePool)


# ---- #1722 模板库机制（均匀慢根治：每测试省全套 DDL + init_db 重活）----
# 机制本体（指纹、模板目录、原子发布）已抽到 tests/_template_cache.py：
#   * 首个进 app fixture 的测试建「完成态模板」，后续测试 copyfile 秒级落地并跳过 init_db；
#   * 抽出去的动机是 #2986——「多 worker 并发写坏共享模板」只能靠并发复现来验，
#     而留在本文件里时 import 一次就会重跑下面的环境改写，测试自身带副作用。
from tests._template_cache import copy_template_into as _copy_template_into  # noqa: E402
from tests._template_cache import save_template as _save_template  # noqa: E402


def _prepare_db_env(monkeypatch, tmp_path):
    """准备隔离的双库引擎与工厂重定向（不含 create_app / seed）。

    从 ``app`` fixture 拆出的原因（CI 慢归因 2026-12-11）：setup 占测试耗时 71%，
    其中 ``create_app()`` 独占 79%（~0.43s/例）；而 services 下 4990 个测试函数里
    仅 221 用 client、58 用 app，绝大多数纯业务用例根本不需要 Flask app。
    拆开后 ``db`` / ``clean_db`` 只依赖本函数，跳过 app 构建。
    """
    from_template = _copy_template_into(tmp_path)
    test_engine = _make_file_engine(tmp_path / '_fixture_app.db')
    TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    monkeypatch.setattr('app.core.database.engine', test_engine)
    monkeypatch.setattr('app.core.database.user_engine', test_engine)
    # 不再替换 SessionLocal maker：改为重定向引擎，使所有（含导入期早绑定的）SessionLocal()
    # 调用经 _engine_for 解析到内存库，从而删除 conftest 的「模块名清单」式补丁（见 #1608）。
    # 域路由在**查询期**经 _engine_for 取当前引擎（#1608：不再缓存引擎），
    # 故上面重定向即生效，不需要任何「让缓存失效」的调用（旧实现的
    # reset_routing_binds() 已随引擎缓存一并删除）。

    # 双库架构支持：reconciliation 等 user 域表经 user_session 访问。
    # 测试需把 user_session 与 get_db(SessionLocal) 指向同一内存库，保证测试数据可见；
    # market 域会话保持独立内存库，满足「user/market 分库」断言（test_db_data_domain）。
    market_engine = _make_file_engine(tmp_path / '_fixture_market.db')
    TestMarketSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=market_engine)
    import app.core.db_factory as _db_factory

    monkeypatch.setattr(_db_factory, 'user_session_factory', lambda: TestSessionLocal)
    monkeypatch.setattr(_db_factory, 'market_session_factory', lambda: TestMarketSessionLocal)

    # ── 早绑定安全网（2026-10-28）────────────────────────────────────────
    # ``monkeypatch.setattr`` 只对「调用期经模块属性解析」的代码生效；任何在
    # import 期早绑定的调用方（``from app.core.db_factory import
    # market_session_factory``）拿到的仍是原函数 → DatabaseFactory.create() →
    # 真实库。这类调用方不止测试文件，**应用代码也有**（如 products/views.py
    # 的 25 处工厂调用）。这里直接预置工厂的引擎缓存，让早绑定路径落到与
    # monkeypatch 同一对 tmp 引擎上，测试彻底密闭：
    # - DOMAIN_APP / DOMAIN_MARKET → market_engine（与 market_session_factory 一致）
    # - DOMAIN_USER → test_engine（与 get_db / user_session_factory 一致）
    # 生产语义不变：development 单库下 market 域本来就与 app 同库（见
    # market_session_factory 的 create(DOMAIN_APP)），这里只是把同一映射搬进测试。
    from app.core.db_factory import DOMAIN_APP, DOMAIN_MARKET, DOMAIN_USER, DatabaseFactory

    monkeypatch.setattr(
        DatabaseFactory,
        '_engines',
        {DOMAIN_APP: market_engine, DOMAIN_MARKET: market_engine, DOMAIN_USER: test_engine},
    )

    if from_template:
        # #1722：模板已是 create_all + init_db（10+ migrations x2 引擎 + seed）完成态，
        # 跳过 init_db 重活（#1608 引擎为查询期解析，patch 此名即可）。
        monkeypatch.setattr('app.main.init_db', lambda: None)
    else:
        Base.metadata.create_all(bind=test_engine)
        Base.metadata.create_all(bind=market_engine)
        # 首测试建模板时 seed 仍要跑（模板须含默认家庭/用户）——但不必构建 Flask app。
        from app.core.database import init_db
        from app.domains.users.seed import seed_default_identity
        from app.services.mcp.provider_catalog import seed_provider_catalog

        init_db()
        seed_default_identity()
        seed_provider_catalog()
        # 完成态即模板——必须在测试体写入任何业务数据之前，先 dispose 断开连接。
        test_engine.dispose()
        market_engine.dispose()
        _save_template(tmp_path)
    return test_engine, market_engine


@pytest.fixture
def db_env(monkeypatch, tmp_path):
    """隔离的双库环境（引擎 + 工厂重定向 + 模板），**不构建 Flask app**。

    供 db / clean_db 使用：纯业务用例不碰路由，付 app 构建成本是纯浪费。
    """
    test_engine, market_engine = _prepare_db_env(monkeypatch, tmp_path)
    yield test_engine, market_engine
    # #1721：归还文件库全部连接（文件由 tmp_path 统一清理）。
    test_engine.dispose()
    market_engine.dispose()


@pytest.fixture
def app(db_env):
    """Flask app —— 只有真正需要 client / 路由的用例才付这份成本。"""
    _app = create_app()
    _app.config['TESTING'] = True
    yield _app


@pytest.fixture
def client(app):
    """提供测试客户端"""
    with app.test_client() as client:
        yield client


@pytest.fixture
def db(db_env):
    """提供测试专用数据库会话（已绑定隔离库，无需 Flask app）"""
    from app.core.database import SessionLocal  # 延迟导入，确保使用 patched 版本

    session = SessionLocal()
    yield session
    session.close()


@pytest.fixture(autouse=True)
def _disable_async_backfill(monkeypatch):
    """禁用创建自选/持仓时触发的异步回填后台线程（2026-09-09）。

    trigger_backfill 起 daemon 线程跑 akshare/xalpha 适配器：既在测试里发真实
    网络请求（偶发超时/flaky），又绕过内存库直接写开发库——测试里本就不该跑。

    **只需 patch 源头一处**（#1608）：消费方（watchlist_service / position_service /
    importer.orchestrator_commit）一律以 ``async_backfill.trigger_backfill(...)`` 运行时
    取属性调用，不再 from-import 早绑定，因此不再需要维护「模块名清单」。

    ## 名录补录线程（2026-11-12，CI 实测）

    导入 confirm 成功后会调 ``securities_catalog.trigger_catalog_backfill_async()`` 起
    daemon 线程补 ``securities`` 名录。它**不是**上面那个 seam：``import_entry`` 是
    ``from ... import trigger_catalog_backfill_async`` 早绑定，patch 源头对它无效——
    于是每次导入确认都在用例进程里真起一个联网线程，而这个线程经 ``get_db()`` 拿到的
    是本用例的 ``_fixture_app.db``（``app.core.database.engine`` 已被 ``app`` 夹具重定向）。

    **后果是可复现的 CI 红灯**：``securities_backfill`` job 先写一行（拿 RESERVED 写锁）
    再去发网络请求，期间不提交；同进程的主请求随后 flush ``UPDATE positions``，
    报 ``database is locked``。实测两次连续红在
    ``tests/domains/test_importers.py::TestStandardCSVParse::test_sell_with_existing_position``
    （confirm 后 500）。

    **不是「等满 5s 超时」**：请求级会话先 SELECT 过（持 SHARED），此时把 SHARED 升级成
    RESERVED 会**立即**拿到 ``SQLITE_BUSY``——SQLite 的锁升级死锁预防，``busy_timeout``
    根本不参与（CI 日志里 flush 失败距请求开始只有 6ms）。两种形态都存在：对面持未提交
    写且我方**没先读**才会等满 timeout。机制钉子见
    ``tests/test_db_locked_retry.py::test_lock_upgrade_fails_fast_when_peer_holds_reserved``。

    故这里 patch **调用点的那个名字**（早绑定只有一处调用，见 grep 结果），而不是
    ``securities_catalog`` 模块属性——后者会被 ``tests/services/test_securities_catalog.py``
    自己接管（它要断言触发/去重语义），互相打架。
    """
    monkeypatch.setattr('app.services.common.async_backfill.trigger_backfill', lambda *a, **k: None)
    monkeypatch.setattr('app.services.importer.import_entry.trigger_catalog_backfill_async', lambda *a, **k: None)
    # 行业映射补录线程（2026-11-22）：函数定义在 `import_entry`（R6 分层约束），
    # patch 线程主体 `_run_industry_map_backfill`（真正联网的部分）而非触发器——这样
    # `commit_import_rows` 调触发器时只会起一个 no-op 线程、不联网；而
    # `test_industry_map_refresh.py` 里测触发器语义的用例拿到的仍是原函数、不被覆盖。
    monkeypatch.setattr('app.services.importer.import_entry._run_industry_map_backfill', lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _isolate_cache_file_dir(tmp_path, monkeypatch):
    """把缓存文件层重定向到用例私有目录（#1531 / #1537）。

    `app/core/cache.py` 的文件层默认落 `tempfile.gettempdir()/fundmate_cache`——
    该目录**跨进程共享、无清理**：残留的 pkl 会在 ttl 内被下一个进程直接命中，于是
    「上一轮跑过什么」决定本轮结果（#1531 现象：ttl 内重跑 test_cache 必失败，真失败
    与污染失败的报错外观完全一致）。此处统一隔离；显式传 `file_dir=` 的用例不受影响。

    **覆盖范围**（#1537）：本夹具靠 env 生效，凡是**调用期**读 `CACHE_FILE_DIR` 的实现
    都被覆盖——`CacheService` 与温度计 fetchers 现已共用 `resolve_cache_file_dir()`，
    两条落盘路径一并纳入（见 `tests/services/thermometer/test_fetchers_cache.py`）。
    反之，任何把该 env 固化成模块级常量的实现都绕得过去：cache.py 曾是 import 期常量、
    fetchers 曾硬编码全局临时目录，各自漏过一次。新增文件缓存请一律走
    `resolve_cache_file_dir()`，不要另立目录解析。

    **补充（#1539）**：温度计的三处**分目录**缓存（`baostock_pb` / `em_industry_hist` /
    `fundfof_crowding`）也已收口到 `resolve_cache_subdir()`，同样纳入本夹具覆盖
    （见 `tests/services/thermometer/test_cache_dirs.py`）。它们原先各自在测试里
    monkeypatch 模块常量，属「新增一处缓存就要记得补一条 patch」的约定式隔离，现已取消。
    """
    monkeypatch.setenv('CACHE_FILE_DIR', str(tmp_path / 'fundmate_cache'))


@pytest.fixture(autouse=True)
def clean_db(db_env):
    """重置进程级状态（限流计数）；DB 隔离由 db_env 的 tmp_path 私有库保证。

    历史：本夹具曾在 teardown 逐表 DELETE（95 张表 × 全量用例，CI 实测 ~0.14s/次）。
    2026-12-11 实测确认这段清理是冗余的：

    - db_env 每例独占 tmp_path，两份库文件（_fixture_app.db / _fixture_market.db）
      从模板复制而来，用例结束随 tmp_path 一起丢弃 —— teardown 清的是「本例马上要
      被删掉的数据」，下例拿到的是全新副本；
    - 跨用例污染探针实测：前例写入哨兵行、后例读同表，禁用 DELETE 后两例均通过
      （app 域与 market 域各测一遍），证明隔离不依赖这段清理；
    - 反而是误伤面：`test_hot_codes_dual_domain.py` 曾踩到它删掉测试自己 patch 的
      「全局可见 user 表」，导致该测试 teardown 报 no such table。

    注意 **不要** 顺手删掉本夹具：ratelimit 是进程级状态，不随库隔离而重置 ——
    `/api/auth/resolve/` 每例都打同一 IP，累计到阈值会让后续用例莫名 429。
    """
    from app.core import ratelimit

    ratelimit.reset_all()
    yield


# -------------------- 测试辅助 fixtures --------------------
def _ensure_ledger(db, name, ledger_type='bank', family_id=1):
    ledger = db.query(Ledger).filter_by(name=name, family_id=family_id).first()
    if not ledger:
        ledger = Ledger(name=name, ledger_type=ledger_type, family_id=family_id)
        db.add(ledger)
        db.flush()
    return ledger.id


@pytest.fixture
def make_position(db):
    def _make(**kwargs):
        if 'family_id' not in kwargs:
            kwargs['family_id'] = 1
        if 'ledger_id' not in kwargs and 'account_name' in kwargs:
            kwargs['ledger_id'] = _ensure_ledger(db, kwargs['account_name'], family_id=kwargs['family_id'])
        if 'quantity' in kwargs:
            kwargs['quantity'] = Money.shares_to_min_unit(kwargs['quantity'])
        if 'avg_price' in kwargs:
            kwargs['avg_price'] = Money.yuan_to_price_units(kwargs['avg_price'])
        if 'current_price' in kwargs:
            kwargs['current_price'] = Money.yuan_to_price_units(kwargs['current_price'])
        pos = Position(**kwargs)
        db.add(pos)
        db.commit()
        return pos

    return _make


@pytest.fixture
def seed_cash_row(db):
    """在家庭 1 种一行 0 余额现金资产（D98 现金腿的「已录入」信号）。

    D98 起 `net_worth = Σ持仓市值 + 现金余额`，且 **没有现金行时 `rate` / `range_rate`
    必须回 None**（缺数据不造分母，`net_worth-caliber.md` §5）。很多既有用例只造了
    持仓与净值、断言的却是「收益率 = 10%」——它们假定的是旧口径（根本没现金这一项）。
    本 fixture 补一行 0 余额（**不改变分母数值**），让这些用例回到「现金已知且为 0」
    的语义，而不是把它们的断言改松成 None。
    """

    def _seed(amount: float = 0.0, start_date: date | None = None, ledger_id: int | None = None):
        from app.core.asset_types import MAJOR_CATEGORY_CASH
        from app.domains.assets.models import Asset

        exists = (
            db.query(Asset)
            .filter(
                Asset.family_id == 1,
                Asset.major_category == MAJOR_CATEGORY_CASH,
                Asset.ledger_id.is_(None),
            )
            .first()
        )
        if exists:
            return exists
        asset = Asset(
            family_id=1,
            ledger_id=ledger_id,
            major_category=MAJOR_CATEGORY_CASH,
            name='测试现金',
            amount=Money.yuan_to_cents(amount),
            currency='CNY',
            status='active',
            start_date=start_date or date(2020, 1, 1),
        )
        db.add(asset)
        db.commit()
        return asset

    return _seed


@pytest.fixture
def make_asset(db):
    def _make(**kwargs):
        if 'family_id' not in kwargs:
            kwargs['family_id'] = 1
        if 'ledger_id' not in kwargs and 'account_name' in kwargs:
            kwargs['ledger_id'] = _ensure_ledger(db, kwargs['account_name'], family_id=kwargs['family_id'])
        if 'amount' in kwargs:
            kwargs['amount'] = Money.yuan_to_cents(kwargs['amount'])
        asset = Asset(**kwargs)
        db.add(asset)
        db.commit()
        return asset

    return _make


@pytest.fixture
def make_transaction(db):
    """
    生成一条交易记录 (Transaction) 的 Fixture。
    自动处理金额、价格、数量的分/最小单位转换。
    """

    def _make_transaction(
        position_id: int,
        ledger_id: int,
        txn_type: str = 'buy',
        quantity: float = 100.0,
        price: float = 1.0,
        amount: float = None,
        confirm_date: date = None,  # 确认日，用 date 类型
        trade_date: datetime = None,  # 🔥 交易日期，统一改成 datetime 类型
        account_name: str = None,
        position_name: str = '测试持仓',
        symbol: str = '000001',
        allow_null_trade_date: bool = False,  # 允许 trade_date 存 NULL（契约测试：缺失回退 confirm_date）
        **kwargs,
    ):
        # 兜底日期
        from datetime import datetime

        if trade_date is None and not allow_null_trade_date:
            # ✅ 保证存入数据库的是带时间的 datetime 对象
            trade_date = datetime.now()
        if confirm_date is None:
            confirm_date = (trade_date or datetime.now()).date()  # 从 datetime 中提取 date

        if amount is None:
            amount = quantity * price

        # asset_type 缺省从持仓继承（D193）：流水的 `symbol_norm`（身份键）由
        # `symbol_identity(symbol, asset_type)` 算出，asset_type 为空会降级成
        # `NO_VENUE:{字面量}`、与持仓的身份对不上——生产写入侧本来就有义务传准
        # （`_fill_transaction_symbol_norm` 缺它要告警），夹具这里对齐真实形态。
        if 'asset_type' not in kwargs and position_id:
            _pos = db.get(Position, position_id)
            if _pos is not None and _pos.asset_type:
                kwargs['asset_type'] = _pos.asset_type

        txn = Transaction(
            position_id=position_id,
            ledger_id=ledger_id,
            family_id=1,
            txn_type=txn_type,
            symbol=symbol,
            position_name=position_name,
            account_name=account_name or '测试账户',
            quantity=Money.shares_to_min_unit(quantity),
            price=Money.yuan_to_price_units(price),
            amount=Money.yuan_to_cents(amount),
            confirm_date=confirm_date,
            trade_date=trade_date,
            status='success',
            **kwargs,
        )
        db.add(txn)
        db.flush()
        return txn

    return _make_transaction
