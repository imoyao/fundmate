# -*- coding: utf-8 -*-
# Auther : imoyao
# Date : 2026/5/7 21:19
# File : main.py
"""应用入口，使用工厂模式创建 APIFlask 实例."""

from dotenv import load_dotenv

load_dotenv()  # 必须在导入其他模块之前加载

import os  # noqa: E402

from apiflask import APIFlask  # noqa: E402
from flask import jsonify  # noqa: E402
from flask_cors import CORS  # noqa: E402
from loguru import logger  # noqa: E402
from werkzeug.exceptions import HTTPException  # noqa: E402
from werkzeug.serving import BaseWSGIServer  # noqa: E402

# 银行理财产品目录（#3407 二期）：无路由引用它，只靠 create_all 建表 ⇒ 必须显式导入
import app.models.bank_wealth_product  # noqa: F401, E402
from app.core.auth import auth_before_request, register_user_identity  # noqa: E402
from app.core.database import init_db, teardown_request_session  # noqa: E402
from app.core.db_factory import validate_supabase_project_alignment  # noqa: E402
from app.core.exceptions import ErrorCode, SBException  # noqa: E402
from app.core.instance_guard import enforce_web_instance_or_exit  # noqa: E402
from app.domains.agent.llm_config_views import llm_config_bp  # noqa: E402
from app.domains.agent.views import agent_bp  # noqa: E402
from app.domains.asset_metadata.models import AssetMetadata  # noqa: F401, E402  # 资产元数据（#3855）随 init_db 建表
from app.domains.asset_metadata.views import bp as asset_metadata_bp  # noqa: E402
from app.domains.assets.views import bp as assets_bp  # noqa: E402
from app.domains.auth.views import auth_bp  # noqa: E402
from app.domains.cash_like.views import bp as cash_like_bp  # noqa: E402
from app.domains.dividends.views import dividends_bp  # noqa: E402
from app.domains.families.member_views import member_bp  # noqa: E402
from app.domains.families.views import families_bp  # noqa: E402
from app.domains.feedlog.views import feedlog_bp  # noqa: E402
from app.domains.financial_plan.views import financial_plan_bp  # noqa: E402
from app.domains.funds.advisor_comparison_views import advisor_comparison_bp  # noqa: E402
from app.domains.funds.advisor_style_views import advisor_style_bp  # noqa: E402
from app.domains.funds.fund_compare_views import fund_compare_bp  # noqa: E402
from app.domains.funds.overlap_views import overlap_bp  # noqa: E402
from app.domains.funds.portfolio_checks_views import portfolio_checks_bp  # noqa: E402
from app.domains.funds.source_concentration_views import source_concentration_bp  # noqa: E402
from app.domains.funds.views import bp as funds_bp  # noqa: E402
from app.domains.health import bp as health_bp  # noqa: E402
from app.domains.importers.alias_views import bp as importers_alias_bp  # noqa: E402
from app.domains.importers.duplicate_check_views import bp as importers_duplicate_check_bp  # noqa: E402
from app.domains.importers.e_account_views import e_account_bp  # noqa: E402
from app.domains.importers.guess_views import bp as importers_guess_bp  # noqa: E402
from app.domains.importers.sell_gap_views import bp as importers_sell_gap_bp  # noqa: E402
from app.domains.importers.views import importers_bp  # noqa: E402
from app.domains.indices import models  # noqa: F401, E402  # 确保 index_constituents 表随 init_db 建表
from app.domains.insight.views import insight_bp  # noqa: E402
from app.domains.ledgers.views import ledgers_bp  # noqa: E402
from app.domains.market.views import market_bp  # noqa: E402
from app.domains.mcp.catalog_views import mcp_catalog_bp  # noqa: E402
from app.domains.mcp.connector_views import mcp_connector_bp  # noqa: E402
from app.domains.mcp.flow_views import mcp_flow_bp  # noqa: E402
from app.domains.mcp.views import mcp_bp  # noqa: E402
from app.domains.national_team.models import NtSignalSubscription  # noqa: F401, E402  # 订阅表随 init_db 建表
from app.domains.national_team.signal_views import nt_signal_bp  # noqa: E402
from app.domains.notification.views import notification_bp  # noqa: E402
from app.domains.ocr.views import ocr_bp  # noqa: E402
from app.domains.performance.views import bp as performance_bp  # noqa: E402
from app.domains.portfolios.views import portfolios_bp  # noqa: E402
from app.domains.positions.bond_convert_views import bp as bond_convert_bp  # noqa: E402
from app.domains.positions.recompute_views import bp as positions_recompute_bp  # noqa: E402
from app.domains.positions.settle_views import bp as positions_settle_bp  # noqa: E402
from app.domains.positions.transfer_views import bp as positions_transfer_bp  # noqa: E402
from app.domains.positions.views import bp as positions_bp  # noqa: E402
from app.domains.products.bond_profile_views import bp as products_bond_profile_bp  # noqa: E402
from app.domains.products.compare_views import compare_bp  # noqa: E402
from app.domains.products.fund_checkup_views import fund_checkup_bp  # noqa: E402
from app.domains.products.fund_diagnosis_views import fund_diagnosis_bp  # noqa: E402
from app.domains.products.fund_evidence_views import fund_evidence_bp  # noqa: E402
from app.domains.products.index_catalog_views import bp as products_index_catalog_bp  # noqa: E402
from app.domains.products.index_signals_views import index_signals_bp  # noqa: E402
from app.domains.products.manager_career_views import manager_career_bp  # noqa: E402
from app.domains.products.manager_compare_views import manager_compare_bp  # noqa: E402
from app.domains.products.manager_decision_card_views import manager_decision_card_bp  # noqa: E402
from app.domains.products.manager_narrative_views import manager_narrative_bp  # noqa: E402
from app.domains.products.manager_report_html_views import manager_report_html_bp  # noqa: E402
from app.domains.products.manager_report_snapshot_views import manager_report_snapshot_bp  # noqa: E402
from app.domains.products.manager_report_task_views import manager_report_task_bp  # noqa: E402
from app.domains.products.manager_report_views import manager_report_bp  # noqa: E402
from app.domains.products.narrative_views import product_narrative_bp  # noqa: E402
from app.domains.products.views import bp as products_bp  # noqa: E402
from app.domains.reconciliation.bond_conversion_views import bp as reconciliation_bond_conversion_bp  # noqa: E402
from app.domains.reconciliation.freshness_views import bp as reconciliation_freshness_bp  # noqa: E402
from app.domains.reconciliation.integrity_views import bp as reconciliation_integrity_bp  # noqa: E402
from app.domains.reconciliation.views import bp as reconciliation_bp  # noqa: E402
from app.domains.recurring.views import recurring_bp  # noqa: E402
from app.domains.research.ima_views import ima_bp  # noqa: E402
from app.domains.research.views import research_bp  # noqa: E402
from app.domains.search.views import bp as search_bp  # noqa: E402
from app.domains.securities.views import bp as securities_bp  # noqa: E402
from app.domains.stocks.models import StockValuation  # noqa: F401, E402  # 个股估值快照（#4035）随 init_db 建表
from app.domains.stocks.views import bp as stocks_bp  # noqa: E402
from app.domains.storage.views import storage_bp  # noqa: E402
from app.domains.strategy.allocation.views import allocation_bp  # noqa: E402
from app.domains.strategy.engine.views import strategy_engine_bp  # noqa: E402
from app.domains.summary.views import bp as summary_bp  # noqa: E402
from app.domains.temperature.thermometer_views import thermometers_bp  # noqa: E402
from app.domains.temperature.views import thermometer_bp  # noqa: E402
from app.domains.transactions.views import bp as transactions_bp  # noqa: E402
from app.domains.usage.views import usage_bp  # noqa: E402
from app.domains.users.auth_audit import capture as capture_auth_audit  # noqa: E402
from app.domains.users.auth_audit import flush as flush_auth_audit  # noqa: E402
from app.domains.users.identity import UserIdentity  # noqa: E402
from app.domains.users.seed import seed_default_identity  # noqa: E402
from app.domains.users.views import users_bp  # noqa: E402
from app.domains.utils.asset_operations_views import bp as meta_bp  # noqa: E402
from app.domains.utils.views import utils_bp  # noqa: E402
from app.domains.watchlist.alert_views import family_alert_bp, watchlist_alert_bp  # noqa: E402
from app.domains.watchlist.import_views import watchlist_import_bp  # noqa: E402
from app.domains.watchlist.views import watchlist_bp  # noqa: E402
from app.models.connector_login_session import ConnectorLoginSession  # noqa: F401, E402  # 扫码登录会话随 init_db 建表
from app.models.connector_trade_cache import ConnectorTradeCache  # noqa: F401, E402  # 连接器详情缓存随 init_db 建表
from app.models.content_blob import BlobAcl, ContentBlob  # noqa: F401, E402  # 全局内容池与私有读 ACL 随 init_db 建表
from app.models.manager_decision_card_access import (  # noqa: F401, E402  # 私人决策卡授权随 init_db 建表
    ManagerDecisionCardAccess,
)
from app.models.manager_decision_card_audit import (  # noqa: F401, E402  # 授权审核留痕随 init_db 建表
    ManagerDecisionCardAudit,
)
from app.models.manager_narrative_cache import ManagerNarrativeCache  # noqa: F401, E402  # 叙事缓存随 init_db 建表
from app.models.manager_report_hotset import ManagerReportHotset  # noqa: F401, E402  # 热集动态表随 init_db 建表
from app.models.manager_report_snapshot import ManagerReportSnapshot  # noqa: F401, E402  # 报告快照随 init_db 建表
from app.models.manager_report_task import ManagerReportTask  # noqa: F401, E402  # 异步报告任务随 init_db 建表
from app.models.mcp_call_log import McpCallLog  # noqa: F401, E402  # 确保 mcp_call_logs 表随 init_db 建表
from app.models.mcp_flow_preview_task import McpFlowPreviewTask  # noqa: F401, E402  # 异步流水预览任务随 init_db 建表
from app.models.mcp_oauth_client import McpOAuthClient  # noqa: F401, E402  # DCR 注册结果随 init_db 建表
from app.models.mcp_oauth_state import McpOAuthState  # noqa: F401, E402  # OAuth 一次性 state 随 init_db 建表
from app.models.mcp_provider import McpProvider  # noqa: F401, E402  # 服务基本信息随 init_db 建表
from app.models.mcp_provider_action import McpProviderAction  # noqa: F401, E402  # 动作定义随 init_db 建表
from app.models.mcp_sync_task import McpSyncTask  # noqa: F401, E402  # 异步同步任务随 init_db 建表
from app.models.research_material import ResearchMaterial  # noqa: F401, E402  # 研究档案素材主记录随 init_db 建表
from app.models.research_snapshot import ResearchSnapshot  # noqa: F401, E402  # 认知快照 append-only 随 init_db 建表
from app.models.sync_log import SyncLog  # noqa: F401, E402  # 确保 sync_logs 表随 init_db 建表
from app.models.user_ima_target_kb import (  # noqa: F401, E402  # 用户自选 IMA 目标库（#4144）随 init_db 建表
    UserImaTargetKb,
)
from app.models.user_mcp_credential import UserMcpCredential  # noqa: F401, E402  # 用户 MCP 凭据（S5）随 init_db 建表
from app.models.user_storage_config import UserStorageConfig  # noqa: F401, E402  # BYO 存储授权随 init_db 建表
from app.services.mcp.provider_catalog import seed_provider_catalog  # noqa: E402
from app.services.scheduler import start_daily_scheduler  # noqa: E402

# —— 关掉 werkzeug 开发服务器的地址复用（#1816，配合 #1809 单实例守门）——
# WHY：Windows 的 `SO_REUSEADDR` 语义与 POSIX 不同，**两个都带该选项的 socket 可以
# 同时监听同一 host:port**（本机实测：第二方 bind 成功、无任何报错）。而 werkzeug 的
# `BaseWSGIServer.allow_reuse_address = True` 是类属性硬编码——`run_simple()` 的签名里
# 早已没有这个参数，命令行也关不掉。后果是「重启后端」会静默变成「又多起一个实例」，
# 正是 #1809 里多个实例共享 SQLite 的入口。
#
# 置 False 后，第二个实例会在**重载父进程**的 `run_simple → server_bind` 拿到
# EADDRINUSE，由 werkzeug 打印 `Port <n> is in use by another program.` 并以退出码 1
# 终止（`werkzeug/serving.py` 的 `except OSError ... sys.exit(1)`）——**不 spawn 重载
# 子进程、不进守门、不进重载循环**，一次说清楚，不会再出现 `Restarting with stat` 刷屏。
#
# 安全性（本机 Python 3.12 / Windows 实测）：`reuse=False` 重绑刚释放的端口成功，
# 即便该端口上存在 TIME_WAIT 连接（`0.0.0.0` 监听与 `127.0.0.1` 上的 TIME_WAIT 不冲突），
# 故开发期反复重启不受影响；重载子进程走继承的 `WERKZEUG_SERVER_FD`，本来就不重新 bind。
BaseWSGIServer.allow_reuse_address = False


def create_app() -> APIFlask:
    """创建并配置 APIFlask 应用."""
    app = APIFlask(
        __name__,
        title='多多贝',
        version='0.1.0',
        docs_ui='swagger-ui',  # 启用 Swagger UI 文档
    )
    # DEBUG 读环境变量，默认关闭；开发用 `flask run --debug` 或 .env 设 FLASK_DEBUG=1
    app.config['DEBUG'] = os.getenv('FLASK_DEBUG', 'false').lower() in ('1', 'true', 'yes', 'on')
    app.config['PROPAGATE_EXCEPTIONS'] = True

    # Supabase 项目一致性自检（#2764）：`SUPABASE_URL`（Auth/JWKS）与
    # `SUPABASE_DATABASE_URL`（user 域库）必须是同一个项目。配错时系统不会自己报错——
    # 验签通过、写库也成功，只是「认证主体在 A 项目、users 映射在 B 项目」，
    # 表现为同一个邮箱两条 users 记录、用户名解析串到另一个项目。
    # 放在建表之前：配错就不该建表，更不该接流量。
    validate_supabase_project_alignment()

    # ✅ 启用 CORS，允许前端跨域访问
    # 默认收紧为本地前端 dev 地址；生产环境通过 CORS_ORIGINS 环境变量指定（逗号分隔）
    allowed_origins = os.getenv('CORS_ORIGINS', 'http://localhost:8848')
    # OAuth begin 下发浏览器绑定 cookie（HttpOnly）：跨源 app → api 必须允许凭据，
    # 否则浏览器不会存下这枚 cookie，回调的浏览器绑定校验会一律失败。
    if allowed_origins == '*':
        CORS(app, resources={r'/*': {'origins': '*'}}, supports_credentials=True)
    else:
        CORS(
            app,
            resources={r'/*': {'origins': allowed_origins.split(',')}},
            supports_credentials=True,
        )

    # 注册蓝图
    app.register_blueprint(health_bp)
    app.register_blueprint(positions_bp)
    app.register_blueprint(bond_convert_bp)
    # #3127「按流水重算份额」：单独蓝图，避免把手动重算入口塞回已顶满体量基线的 views.py
    app.register_blueprint(positions_recompute_bp)
    app.register_blueprint(positions_settle_bp)
    # 2026-12-04 转托管：同样单独蓝图，不把手动入口塞回已顶满体量基线的 views.py
    app.register_blueprint(positions_transfer_bp)
    app.register_blueprint(products_bp)
    app.register_blueprint(products_index_catalog_bp)
    app.register_blueprint(products_bond_profile_bp)
    app.register_blueprint(fund_checkup_bp)
    app.register_blueprint(fund_diagnosis_bp)
    app.register_blueprint(manager_compare_bp)
    app.register_blueprint(manager_report_bp)
    app.register_blueprint(manager_narrative_bp)
    app.register_blueprint(manager_report_task_bp)
    app.register_blueprint(manager_report_html_bp)
    app.register_blueprint(manager_report_snapshot_bp)
    app.register_blueprint(product_narrative_bp)
    app.register_blueprint(manager_decision_card_bp)
    app.register_blueprint(fund_evidence_bp)
    app.register_blueprint(manager_career_bp)
    app.register_blueprint(compare_bp)
    # #1944 指数衍生信号 / ETF 跟踪偏离：同样单独蓝图（views.py 顶在基线）
    app.register_blueprint(index_signals_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(assets_bp)
    app.register_blueprint(transactions_bp)
    app.register_blueprint(summary_bp)
    app.register_blueprint(cash_like_bp)
    app.register_blueprint(dividends_bp)
    app.register_blueprint(financial_plan_bp)
    app.register_blueprint(securities_bp)
    app.register_blueprint(stocks_bp)
    app.register_blueprint(search_bp)
    app.register_blueprint(funds_bp)
    app.register_blueprint(overlap_bp)
    app.register_blueprint(source_concentration_bp)
    app.register_blueprint(portfolio_checks_bp)
    app.register_blueprint(fund_compare_bp)
    app.register_blueprint(advisor_comparison_bp)
    app.register_blueprint(advisor_style_bp)
    app.register_blueprint(watchlist_bp)
    app.register_blueprint(watchlist_import_bp)
    app.register_blueprint(watchlist_alert_bp)
    # 提醒规则的业务键资源（#3854）：不再挂在 /api/watchlist 下（规则不依赖自选条目）
    app.register_blueprint(family_alert_bp)
    # 资产元数据（#3855）：标签/备注/分组/特别关注按业务键归属，持仓无自选行也能读写
    app.register_blueprint(asset_metadata_bp)
    app.register_blueprint(ocr_bp)
    app.register_blueprint(storage_bp)
    app.register_blueprint(research_bp)
    app.register_blueprint(ima_bp)
    app.register_blueprint(importers_bp)
    app.register_blueprint(importers_alias_bp)
    app.register_blueprint(importers_guess_bp)
    app.register_blueprint(importers_sell_gap_bp)
    app.register_blueprint(importers_duplicate_check_bp)
    app.register_blueprint(e_account_bp)
    app.register_blueprint(ledgers_bp)
    app.register_blueprint(market_bp)
    app.register_blueprint(notification_bp)
    app.register_blueprint(utils_bp)
    app.register_blueprint(meta_bp)
    app.register_blueprint(performance_bp)
    app.register_blueprint(portfolios_bp)
    app.register_blueprint(allocation_bp)
    app.register_blueprint(strategy_engine_bp)
    app.register_blueprint(insight_bp)
    app.register_blueprint(thermometer_bp)
    app.register_blueprint(thermometers_bp)
    app.register_blueprint(users_bp)
    app.register_blueprint(families_bp)
    app.register_blueprint(member_bp)
    app.register_blueprint(feedlog_bp)
    app.register_blueprint(reconciliation_bp)
    app.register_blueprint(reconciliation_bond_conversion_bp)
    app.register_blueprint(reconciliation_freshness_bp)
    app.register_blueprint(reconciliation_integrity_bp)
    app.register_blueprint(recurring_bp)
    app.register_blueprint(agent_bp)
    app.register_blueprint(llm_config_bp)
    app.register_blueprint(usage_bp)
    app.register_blueprint(mcp_bp)
    app.register_blueprint(mcp_catalog_bp)
    app.register_blueprint(mcp_connector_bp)
    app.register_blueprint(mcp_flow_bp)
    app.register_blueprint(nt_signal_bp)

    # 依赖注入（#1607）：core 不 import 领域层，用户身份读写（查用户 / JIT 建号 / 邮箱回写）
    # 实现在 domains.users.identity，由本组合根注入；漏注入时鉴权中间件会显式报错而非静默放行。
    register_user_identity(UserIdentity)

    # 鉴权中间件（D2/D4）：白名单外的所有请求需登录，身份注入 g 上下文
    app.before_request(auth_before_request)

    # 请求级会话收尾兜底（#1632）：`get_db()` 最外层通常已提交/关闭，
    # 这里兜底清理异常路径残留的请求级会话，避免连接泄漏。
    #
    # 认证端点流水（D76 / #2780）分两段接力：响应前只采集（`after_request`），
    # 落库放在会话收尾**之后**（`teardown_request`）。
    # **注册顺序是硬约束**：Flask 的 teardown 钩子按「后注册先执行」运行，所以
    # `flush_auth_audit` 必须写在 `teardown_request_session` 上面，才能排在它之后执行；
    # 反过来的话，写请求（`PATCH /api/users/me/`）尚未提交的事务还握着写锁，审计用的
    # 独立连接会等满 SQLite timeout 后 OperationalError——台账变成随机丢行。
    app.after_request(capture_auth_audit)
    app.teardown_request(flush_auth_audit)
    app.teardown_request(teardown_request_session)

    # 单实例守门（#1809）：同一 DB 只允许一个 web 实例，且**必须排在 init_db()/迁移之前**——
    # 否则第二个实例的启动迁移会在这个 SQLite 上长时间持写锁，把正常请求拖成
    # `database is locked`（2026-09-30「编辑账户保存失败」的成因）。
    enforce_web_instance_or_exit()

    # 初始化数据库：core 只建表结构，默认家庭/用户属 user 域业务数据，由域侧播种（#1607）。
    # 这里**刻意不按「是否重载父进程」跳过**：守门判据一旦误判（例如 `uvicorn --reload`
    # 的 argv 里同样有 `--reload`），库就会被永远跳过不建——代价远大于重复执行一次。
    # 父进程会不会绕过守门写库，由 `instance_guard` 的**探查**负责（见 #1816）：
    # 探不到锁就直接退出，根本走不到这里。
    with app.app_context():
        init_db()
        seed_default_identity()
        seed_provider_catalog()

    # 本机每日数据抓取（#1467）：自选/持仓净值 + 温度计，进程内按 cron 触发。
    # 仅在 SCHEDULER_ENABLED 打开、且当前不是测试/CI/重载父进程时启动；启动失败只记
    # 日志（调度是增强项，不是可用性前提，绝不能因此让应用起不来）。
    start_daily_scheduler(debug=app.debug)

    # 首次启动一次性提醒（#1720）：数据调度默认关闭，部署后首次启动显式提示运维，
    # 用标记文件保证「仅提示一次」（清理该文件即可重新提示，避免重载/重启刷屏）。
    if os.getenv('SCHEDULER_ENABLED', '').lower() not in ('1', 'true', 'yes', 'on'):
        _tip_flag = os.path.join(app.root_path, '..', 'data', '.first_launch_tip_done')
        try:
            if not os.path.exists(_tip_flag):
                app.logger.warning(
                    '[首启提醒] 数据调度(SCHEDULER_ENABLED)默认关闭，自选/持仓净值与温度计不会自动更新；'
                    '如需自动更新，请在 .env 设置 SCHEDULER_ENABLED=1 并常驻调度进程'
                    '（pdm run scheduler-daemon 或应用内启动）。详见 /api/health 状态页。'
                )
                os.makedirs(os.path.dirname(_tip_flag), exist_ok=True)
                with open(_tip_flag, 'w', encoding='utf-8') as _f:
                    _f.write('1')
        except Exception:  # 标记文件写入失败绝不应阻断启动
            pass

    # 注册全局异常处理器（统一 {data, message, error_code} 信封）。
    # 必须在 create_app() 内部注册，否则测试 fixture 直接调用 create_app()
    # 得到的 app 不会挂载处理器，导致错误契约在测试环境失效。
    register_error_handlers(app)

    return app


# HTTP 状态码 → 业务错误码 映射，用于把 abort() 抛出的 HTTPException
# 统一收敛到 SPEC 的 {data, message, error_code} 信封，避免框架默认响应绕过契约。
_HTTP_STATUS_TO_ERROR_CODE = {
    400: ErrorCode.INVALID_PARAMS,
    401: ErrorCode.UNAUTHORIZED,
    403: ErrorCode.FORBIDDEN,
    404: ErrorCode.RESOURCE_NOT_FOUND,
    409: ErrorCode.DUPLICATE_ENTRY,
    422: ErrorCode.INVALID_PARAMS,
    500: ErrorCode.INTERNAL_ERROR,
    503: ErrorCode.DATA_SOURCE_ERROR,
    504: ErrorCode.DATA_SOURCE_TIMEOUT,
}


def register_error_handlers(app: APIFlask):
    """注册全局异常处理器。

    所有异常统一返回 {data, message, error_code} 信封，满足 SPEC 错误契约。
    abort() 抛出的 werkzeug HTTPException（400/404/409/500 等）也在此统一处理，
    不再依赖框架默认的 HTML 页面或裸 JSON 响应。
    APIFlask 的输入校验错误属于 HTTPError（非 HTTPException），由框架自带处理器
    返回 422 JSON（同样带 message 字段），此处不重复处理。
    """

    @app.errorhandler(SBException)
    def handle_app_exception(e: SBException):
        """处理自定义业务异常。"""
        response = {
            'data': e.detail if e.detail else None,
            'message': e.message,
            'error_code': e.code,
        }
        return jsonify(response), e.status_code

    @app.errorhandler(ValueError)
    def handle_value_error(e: ValueError):
        """处理参数校验错误（如 Service 层抛出的 ValueError）。"""
        response = {
            'data': None,
            'message': str(e),
            'error_code': ErrorCode.INVALID_PARAMS.code,
        }
        return jsonify(response), 400

    @app.errorhandler(HTTPException)
    def handle_http_exception(e: HTTPException):
        """统一处理 abort() 抛出的 HTTP 异常，返回信封。"""
        error_code = _HTTP_STATUS_TO_ERROR_CODE.get(e.code, ErrorCode.OPERATION_FAILED)
        message = e.description if e.description else error_code.msg
        response = {
            'data': None,
            'message': message,
            'error_code': error_code.code,
        }
        return jsonify(response), e.code

    @app.errorhandler(Exception)
    def handle_unexpected(e: Exception):
        """兜底：未预期的未知异常，避免泄露堆栈、统一 500 信封。"""
        logger.opt(exception=True).error('未捕获的系统异常')
        response = {
            'data': None,
            'message': ErrorCode.INTERNAL_ERROR.msg,
            'error_code': ErrorCode.INTERNAL_ERROR.code,
        }
        return jsonify(response), 500


app = create_app()
