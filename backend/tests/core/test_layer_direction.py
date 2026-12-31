# -*- coding: utf-8 -*-
"""后端分层依赖方向测试（#1607；R8/R9 为 M28 步骤6 #4278 增补）。

分层规则（`docs/spec/decisions.md` 2026-09-19 行 D24、`architecture.md` §6）：

    core ← domains.{models,schemas} ← services ← domains.{views}

本文件把九条**非法边**（R1~R9）钉进 pytest，与 `scripts/guard_layer_direction.py`
共用同一份判定逻辑（按路径加载脚本，不重复实现）——本地跑 `pytest` 即可发现回潮，
不必等 CI 守卫。

参数化用例覆盖「每条规则都能报错」的**灵敏度**（防「永远返回空」的假绿）、
**合法边**的反向保护（防守卫收得过紧把正常写法判红），以及 R5 冻结基线的边界
（已登记的既有边放行、同源的其它反向边仍须报错）。

R8（common 不得依赖单域服务包）与 R9（跨包只走 public 出口）的基线/包索引细节
（`__init__.py` 重导出、伪子模块、陈旧基线、`--freeze`）由
`scripts/tests/test_guard_layer_direction_packages.py`（unittest，进 `scripts_test` job）覆盖。
"""

import importlib.util
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]
_APP_DIR = _REPO_ROOT / 'backend' / 'app'
_GUARD_PATH = _REPO_ROOT / 'scripts' / 'guard_layer_direction.py'


def _load_guard():
    """按路径加载仓库根的守卫脚本（复用其判定逻辑，避免两处规则漂移）。"""
    spec = importlib.util.spec_from_file_location('guard_layer_direction', _GUARD_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_layer_direction_has_no_violations():
    """真实 app 目录 R1~R4 全绿（跨域 views 互引已于 #1607 批次 2 归零）。"""
    guard = _load_guard()
    violations = guard.scan_app(_APP_DIR)
    assert violations == [], '发现违反分层方向的 import：\n' + '\n'.join(violations)


# (探针相对路径, 源码, 期望命中的规则号或 None=应放行)
_PROBES = [
    # ── R1：core 反向依赖领域层 ──
    ('core/probe_src.py', 'from app.domains.users.models import User\n', 'R1'),
    ('core/probe_src.py', 'import app.models.sync_log\n', 'R1'),
    ('core/probe_src.py', "import importlib\nimportlib.import_module('app.domains.families.models')\n", 'R1'),
    # ── R1（2026-11-21 增补）：core 在**导入期**反向依赖 services ──
    # 源缺陷：core/entitlements.py 顶层 import services.entitlement_check，守卫 R1 只拦 domains/models ⇒ 全绿
    ('core/probe_src.py', 'from app.services.entitlements.check import PRO_FEATURES\n', 'R1'),
    ('core/probe_src.py', 'import app.services.alerts\n', 'R1'),
    ('core/probe_src.py', "import importlib\nimportlib.import_module('app.services.alerts')\n", 'R1'),
    # 类体同样在导入期执行，不得被当成「延迟导入」放行
    ('core/probe_src.py', 'class Holder:\n    from app.services.alerts import x\n', 'R1'),
    # ── R2：services 依赖 domains.views ──
    (
        'services/probe_src.py',
        'from app.domains.positions.views import enrich_position_dict\n',
        'R2',
    ),
    ('services/probe_src.py', 'import app.domains.importers.e_account_views\n', 'R2'),
    # ── R3：domains 的 models / schemas 反向依赖 services ──
    ('domains/positions/models.py', 'from app.services.position_valuation import market_value_cents\n', 'R3'),
    ('domains/positions/schemas.py', 'import app.services.position_service\n', 'R3'),
    # ── R4：跨域引用对方 views ──
    ('domains/ledgers/views.py', 'from app.domains.positions.views import enrich_position_dict\n', 'R4'),
    ('domains/ledgers/views.py', 'import app.domains.importers.e_account_views\n', 'R4'),
    # ── R5：services 顶层共享件反向依赖家族包（#1607 批次 3 上提后新增） ──
    ('services/adapters/probe.py', 'from app.services.sync.company_resolver import x\n', 'R5'),
    ('services/common/job_base.py', 'from app.services.thermometer.fetchers import y\n', 'R5'),
    ('services/common/import_records.py', 'import app.services.importer.orchestrator_parse\n', 'R5'),
    # ── R6：领域服务反向依赖编排 / 注册层（#1607 批次 5 新增） ──
    ('services/fund_service.py', 'from app.services.sync.orchestrator import DataSyncOrchestrator\n', 'R6'),
    ('services/thermometer/service.py', 'from app.services.importer.orchestrator import ImportOrchestrator\n', 'R6'),
    ('services/position_service.py', 'from app.services.thermometer.jobs import TemperatureJob\n', 'R6'),
    # ── R7：MCP 接入层反向依赖业务适配器 / 家族包（#2488，MCP S1） ──
    ('services/mcp/providers/probe.py', 'from app.services.adapters.qieman_fetcher import QiemanFetcher\n', 'R7'),
    ('services/mcp/transport.py', 'from app.services.adapters.fetcher_base import SingleValueFetcher\n', 'R7'),
    ('services/mcp/providers/probe.py', 'from app.services.thermometer.constants import X\n', 'R7'),
    # ── R8：services/common 不得依赖单域服务包（M28 步骤6，#4278） ──
    ('services/common/probe_src.py', 'from app.services.fund.fund_utils import normalize_fund_code\n', 'R8'),
    ('services/common/probe_src.py', 'import app.services.position.position_valuation\n', 'R8'),
    # 允许清单按「源模块 → 目标模块」精确匹配：换一个 common 模块引同一目标仍须报错
    ('services/common/probe_src.py', 'from app.services.position.position_valuation import market_value_cents\n', 'R8'),
    # ── R9：跨包不得直连内部模块，只走 public 出口（M28 步骤6，#4278） ──
    ('services/fund/probe_src.py', 'from app.services.position.position_valuation import market_value_cents\n', 'R9'),
    ('services/adapters/probe_src.py', 'import app.services.fund.fund_utils\n', 'R9'),
    # ── 合法边（反向保护）：以下写法必须放行 ──
    ('domains/ledgers/views.py', 'from app.services.common.position_presenter import enrich_position_dict\n', None),
    ('domains/positions/views.py', 'from app.domains.positions.schemas import PositionOut\n', None),
    ('services/probe_src.py', 'from app.domains.positions.models import Position\n', None),
    ('domains/positions/models.py', 'from app.core.database import Base\n', None),
    ('domains/assets/views.py', 'from app.domains.ledgers.models import Ledger\n', None),
    ('core/probe_src.py', 'from app.core.money import Money\n', None),
    # R1 的延迟导入例外（反向保护）：函数体内的 core → services 不参与模块导入链，
    # 属已登记的安全写法（app/core/migrations.py:1452,2047 就是这种形态），必须放行。
    (
        'core/probe_src.py',
        'def backfill():\n    from app.services.fund_utils import normalize_fund_code\n'
        '    return normalize_fund_code\n',
        None,
    ),
    (
        'core/probe_src.py',
        "def backfill():\n    import importlib\n    return importlib.import_module('app.services.alerts')\n",
        None,
    ),
    # 家族包依赖共享件（正确方向）与同包内互引必须放行
    # （路径取真实存量模块：R9 只放行基线内的跨包内部 import）
    (
        'services/sync/company_resolver.py',
        'from app.services.adapters.eastmoney_adapter import fetch_fund_company_list\n',
        None,
    ),
    ('services/sync/jobs/dividend_split_job.py', 'from app.services.common.job_base import SyncJob\n', None),
    # R6 合法边：job / scheduler 属**编排侧**，可依赖编排层与其它领域的服务
    (
        'services/sync/jobs/dividend_split_job.py',
        'from app.services.importer.orchestrator import ImportOrchestrator\n',
        None,
    ),
    ('services/thermometer/jobs.py', 'from app.services.thermometer.service import TemperatureService\n', None),
    ('services/bias/job.py', 'from app.services.thermometer.service import TemperatureService\n', None),
    # 领域服务之间互引与「领域服务 → 共享件」不受 R6 约束
    ('services/fund_service.py', 'from app.services.position_service import PositionService\n', None),
    ('services/fund/fund_service.py', 'from app.services.adapters.akshare_adapter import AkshareAdapter\n', None),
    # R7 合法边（反向保护）：MCP 层依赖 core / 自身子包、以及 adapters → mcp 都是正确方向
    ('services/mcp/transport.py', 'from app.core.constants import DEFAULT_REQUEST_TIMEOUT\n', None),
    ('services/mcp/providers/qieman.py', 'from app.services.mcp.base import McpProvider\n', None),
    ('services/mcp/registry.py', 'from app.services.mcp.providers import qieman\n', None),
    ('services/adapters/qieman_fetcher.py', 'from app.services.mcp import McpTransport, get_provider\n', None),
    ('services/thermometer/jobs.py', 'from app.services.mcp import get_provider\n', None),
    ('services/adapters/probe.py', 'from app.services.adapters.base import DataSourceAdapter\n', None),
    ('services/adapters/probe.py', 'from app.domains.funds.models import FundCompany\n', None),
    # 批次 4 后：adapters 反向依赖 thermometer 已消除 → 该写法现在应报 R5（冻结基线已清空）
    (
        'services/adapters/qieman_advisor_adapter.py',
        'from app.services.thermometer.fetchers import QiemanFetcher\n',
        'R5',
    ),
    # 但同一源的**其它**反向边仍须报错（冻结基线不构成"该文件豁免"）
    (
        'services/adapters/qieman_advisor_adapter.py',
        'from app.services.sync.orchestrator import DataSyncOrchestrator\n',
        'R5',
    ),
    # ── R8 合法边：common → 平台包自由，common → 单域服务包仅限 R8_ALLOWLIST 精确对 ──
    ('services/common/async_backfill.py', 'from app.services.adapters.akshare_adapter import AkshareAdapter\n', None),
    (
        'services/common/position_presenter.py',
        'from app.services.position.position_valuation import market_value_cents\n',
        None,
    ),
    # ── R9 合法边：`api.py` 是公开出口；同包内部 import 不受限 ──
    ('services/fund/probe_src.py', 'from app.services.pnl.api import build_daily_pnl_series\n', None),
    ('services/fund/probe_src.py', 'from app.services.fund.fund_utils import normalize_fund_code\n', None),
    (
        'services/common/async_backfill.py',
        'import importlib\nimportlib.import_module("app.services.common.scope")\n',
        None,
    ),
]


@pytest.mark.parametrize('rel_path, source, expect_rule', _PROBES)
def test_guard_rule_sensitivity(tmp_path, rel_path, source, expect_rule):
    """每条规则都能报错（expect_rule 非空），合法边不被误伤（expect_rule 为空）。"""
    guard = _load_guard()
    app_dir = tmp_path / 'app'
    probe = app_dir / rel_path
    probe.parent.mkdir(parents=True, exist_ok=True)
    probe.write_text(source, encoding='utf-8')

    violations = guard.scan_app(app_dir)
    if expect_rule is None:
        assert violations == [], f'合法边被误判：{violations}'
    else:
        assert len(violations) == 1, f'期望命中 1 条 {expect_rule}，实得 {violations}'
        assert expect_rule in violations[0]
