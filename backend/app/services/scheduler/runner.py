# -*- coding: utf-8 -*-
"""每日调度器：同步 job 执行（独立线程/CLI 入口）。"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Optional

from loguru import logger

from app.core.database import get_db
from app.core.jitter import apply_jitter
from app.models.sync_log import SyncLog

from .specs import DailyJobSpec

# ── 执行 ────────────────────────────────────────────────────────────────


def _build_orchestrator(db):
    """惰性构造编排器。

    两重原因：① 应用启动路径不得加载 akshare（见模块头约束 3）；② 便于测试整体替换，
    避免单测里真的发网络请求。
    """
    from app.services.sync.orchestrator import DataSyncOrchestrator

    return DataSyncOrchestrator(db)


def last_success_date(job_name: str) -> Optional[date]:
    """该 job 最后一次**成功**同步的日期（无记录返回 None）。

    以 `sync_logs` 为准（编排器每跑完一个 job 都会写一行）。SQLite 侧
    `started_at` 存的是东八区墙钟时间的 naive datetime，取 `.date()` 即当地日期。
    """
    with get_db() as db:
        last = SyncLog.get_last_sync_time(db, job_name)
    return last.date() if last else None


def run_sync_job(spec: DailyJobSpec, jitter_seconds: int = 0) -> Dict[str, Any]:
    """跑一个编排器 job（供调度线程与 CLI 调用）。

    独立 DB 会话（`get_db()`），绝不复用任何请求上下文会话。异常在此收敛为结构化结果：
    后台线程里抛出的异常只会变成 APScheduler 的一行日志，调用方看不到失败原因。

    Returns:
        编排器的结果字典；失败时 `status='error'`。
    """
    if jitter_seconds > 0:
        # 抓取礼仪（#1400）：固定时刻触发对数据源是机器人指纹，开工前先随机延迟
        apply_jitter(jitter_seconds, label=f'每日调度 {spec.job_name}')

    try:
        with get_db() as db:
            orchestrator = _build_orchestrator(db)
            targets = None
            if spec.target_kind is not None:
                # 目标池统一由编排器解析（持仓 + 自选），与 `pdm run scheduler` 同源。
                # 空列表交给 job 自行处理：净值类 job 允许空数据，会正常记一条 success。
                # #1983：target_kind 可以是元组（fund_position 吃 fund + etf 两池）——
                # 按声明顺序拼接、去重保序。
                kinds = (spec.target_kind,) if isinstance(spec.target_kind, str) else spec.target_kind
                resolved = orchestrator.resolve_targets()
                targets = []
                for kind in kinds:
                    for code in resolved.get(kind, []):
                        if code not in targets:
                            targets.append(code)
            return orchestrator.run_job(spec.job_name, targets=targets)
    except Exception as exc:  # noqa: BLE001 - 调度线程必须兜住一切
        logger.exception(f'[每日调度] {spec.job_name} 执行异常：{exc}')
        return {'job_name': spec.job_name, 'status': 'error', 'error': str(exc)}


def run_mcp_catalog_refresh() -> Dict[str, Dict[str, str]]:
    """刷新 MCP 工具采样目录（agent 工具桥 B2；调度线程与 CLI 共用入口）。

    惰性导入：应用启动路径不得加载 MCP 传输链（同 `_build_orchestrator` 的惰性纪律）。
    """
    from app.services.mcp.connection_check import refresh_catalog

    return refresh_catalog()


def _run_mcp_catalog_refresh() -> None:
    """调度线程入口：结果收敛为日志（同 `_run_job` 的兜底纪律，不向线程外抛）。"""
    try:
        results = run_mcp_catalog_refresh()
    except Exception as exc:  # noqa: BLE001 - 调度线程必须兜住一切
        logger.exception(f'[每日调度] MCP 工具目录刷新异常：{exc}')
        return
    failed = {name: outcome for name, outcome in results.items() if 'error' in outcome}
    if failed:
        logger.warning(f'[每日调度] MCP 工具目录刷新完成（{len(failed)} 个域失败）：{results}')
    else:
        logger.info(f'[每日调度] MCP 工具目录刷新完成：{results}')
