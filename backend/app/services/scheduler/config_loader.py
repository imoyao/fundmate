# -*- coding: utf-8 -*-
"""每日调度器：load_config（环境变量 -> DailySchedulerConfig）。"""

from __future__ import annotations

import os
from typing import List, Mapping, Optional

from loguru import logger

from app.core.jitter import resolve_jitter_seconds
from app.services.scheduler.local_checks import build_checks

from .defaults import DEFAULT_STARTUP_DELAY_SECONDS, DEFAULT_TIMEZONE
from .specs import (
    _JOB_TEMPLATES,
    DEFAULT_MCP_CATALOG_CRON,
    ENV_ENABLED,
    ENV_MCP_CATALOG_CRON,
    ENV_MCP_CATALOG_ENABLED,
    ENV_RUN_ON_START,
    ENV_SKIP_NON_TRADING_DAY,
    ENV_STARTUP_DELAY,
    ENV_TIMEZONE,
    DailyJobSpec,
    DailySchedulerConfig,
)


def _truthy(raw: Optional[str], default: bool) -> bool:
    """解析「开关型」环境变量：空/未设 → default；1/true/yes/on（大小写不敏感）→ True。"""
    if raw is None or raw.strip() == '':
        return default
    return raw.strip().lower() in ('1', 'true', 'yes', 'on')


def _int_or(raw: Optional[str], default: int) -> int:
    """解析整数环境变量；无法解析时回退默认值（不因配置笔误让调度停摆）。"""
    if raw is None or raw.strip() == '':
        return default
    try:
        return int(float(raw.strip()))
    except (TypeError, ValueError):
        logger.warning(f'[每日调度] 环境变量值 {raw!r} 不是整数，回退默认 {default}')
        return default


def load_config(env: Optional[Mapping[str, str]] = None) -> DailySchedulerConfig:
    """从环境变量装载调度配置。

    Args:
        env: 环境变量映射，默认取 `os.environ`（测试可注入 dict）。

    注意：抖动窗口固定复用 `SYNC_JITTER_SECONDS`（`app.core.jitter`），
    不另立一套「抓取礼仪」配置——外部 cron 与本机调度面对的是同一批数据源。
    """
    source: Mapping[str, str] = os.environ if env is None else env

    jobs: List[DailyJobSpec] = []
    for job_name, enabled_env, cron_env, default_cron, target_kind, description in _JOB_TEMPLATES:
        if not _truthy(source.get(enabled_env), True):
            continue
        jobs.append(
            DailyJobSpec(
                job_name=job_name,
                cron=(source.get(cron_env) or default_cron).strip(),
                target_kind=target_kind,
                description=description,
            )
        )

    return DailySchedulerConfig(
        enabled=_truthy(source.get(ENV_ENABLED), False),
        timezone=(source.get(ENV_TIMEZONE) or DEFAULT_TIMEZONE).strip(),
        jobs=tuple(jobs),
        jitter_seconds=resolve_jitter_seconds(),
        skip_non_trading_day=_truthy(source.get(ENV_SKIP_NON_TRADING_DAY), True),
        run_on_start=_truthy(source.get(ENV_RUN_ON_START), True),
        startup_delay_seconds=_int_or(source.get(ENV_STARTUP_DELAY), DEFAULT_STARTUP_DELAY_SECONDS),
        mcp_catalog_enabled=_truthy(source.get(ENV_MCP_CATALOG_ENABLED), True),
        mcp_catalog_cron=(source.get(ENV_MCP_CATALOG_CRON) or DEFAULT_MCP_CATALOG_CRON).strip(),
        checks=build_checks(source),
    )
