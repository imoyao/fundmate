# -*- coding: utf-8 -*-
"""每日调度器：DailyScheduler 本体、模块级单例与运维观测。"""

from __future__ import annotations

import atexit
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional
from zoneinfo import ZoneInfo

from loguru import logger

from app.core.database import get_db
from app.core.file_lock import acquire_lock, release_lock
from app.core.jitter import random_gap
from app.core.trading_calendar import is_trading_day
from app.models.sync_log import SyncLog
from app.services.scheduler.local_checks import describe_checks, register_checks

from .config_loader import load_config
from .defaults import MISFIRE_GRACE_SECONDS
from .runner import _run_mcp_catalog_refresh, last_success_date, run_sync_job
from .specs import ENV_ENABLED, DailyJobSpec, DailySchedulerConfig
from .time_rules import (
    catch_up_targets,
    is_rest_day,
    runs_on_rest_day,
    should_start,
    today_fire_time,
)

# ── 调度器 ──────────────────────────────────────────────────────────────


class DailyScheduler:
    """进程内每日调度器（`BackgroundScheduler` 的薄封装）。

    只做三件事：单实例加锁、注册 cron 任务、把执行结果记进日志。状态（`sync_logs`）
    由编排器负责，本类不重复落库。
    """

    def __init__(self, config: DailySchedulerConfig):
        self.config = config
        self._scheduler = None
        self._lock_fd: Optional[int] = None
        self._started = False
        self._stopping = False
        self._exit_hook = None

    @property
    def running(self) -> bool:
        return bool(self._started and self._scheduler is not None and self._scheduler.running)

    def start(self) -> bool:
        """启动调度器；未拿到单实例锁时返回 False（属正常情况，不算失败）。"""
        if self.running:
            return True
        if not self._acquire_leader_lock():
            return False

        try:
            self._scheduler = self._build_scheduler()
            self._register_jobs(self._scheduler)
            self._stopping = False
            self._scheduler.start()
            self._started = True
            self._install_exit_hook()
        except Exception:
            # 启动失败必须还锁，否则「一次失败」会永久占住单实例名额直到进程退出
            self._release_leader_lock()
            raise

        self._log_plan()
        return True

    def shutdown(self, wait: bool = False) -> None:
        """停止调度器并释放单实例锁。"""
        self._stopping = True
        self._uninstall_exit_hook()
        if self._scheduler is not None:
            try:
                self._scheduler.shutdown(wait=wait)
            except Exception as exc:  # noqa: BLE001 - 关机路径不允许抛
                logger.warning(f'[每日调度] 关闭调度器时出错（已忽略）：{exc}')
        self._scheduler = None
        self._started = False
        self._release_leader_lock()

    # ── 内部 ──

    def _install_exit_hook(self) -> None:
        """挂「先于线程池关闭」的退出钩子，防解释器退出期向已关闭线程池提交任务。

        背景（2026-12-23 实机事故）：`flask run --debug` 的 stat 重载器改文件即 `sys.exit(3)`，
        而 BackgroundScheduler 是 daemon 线程、APScheduler 自身不注册退出钩子。解释器退出时
        `threading._shutdown()` 先跑 `_threading_atexits`（含 `concurrent.futures._python_exit`
        关池），**后**于普通 `atexit`；旧进程在关池后仍活着几分钟，`startup_catch_up` 到点
        触发即抛 `RuntimeError: cannot schedule new futures after shutdown`。
        在 `self._scheduler.start()`（已建好默认 ThreadPoolExecutor、已注册 `_python_exit`）
        之后调 `threading._register_atexit`：利用其 LIFO 顺序，我们的钩子先于关池执行。
        """
        if self._exit_hook is not None:
            return

        def _hook() -> None:
            try:
                self.shutdown(wait=False)
            except Exception:  # noqa: BLE001 - 解释器收尾阶段绝不再向外抛
                pass

        try:
            register = getattr(threading, '_register_atexit', None)
            if register is not None:
                register(_hook)
            else:  # pragma: no cover - 非 CPython 实现兜底
                atexit.register(_hook)
        except RuntimeError:
            # 解释器已置 _SHUTTING_DOWN，拒绝新注册；直接标记停止，不再跑新任务
            self._stopping = True
            return
        self._exit_hook = _hook

    def _uninstall_exit_hook(self) -> None:
        """摘除本实例的退出钩子，避免显式 shutdown 后钩子滞留引用旧实例。"""
        hook, self._exit_hook = self._exit_hook, None
        if hook is None:
            return
        atexits = getattr(threading, '_threading_atexits', None)
        if isinstance(atexits, list):
            # `threading._register_atexit` 用 `functools.partial(func)` 包装后追加
            atexits[:] = [c for c in atexits if getattr(c, 'func', c) is not hook]
        atexit.unregister(hook)

    def _acquire_leader_lock(self) -> bool:
        locked, fd = acquire_lock(self.config.lock_file)
        if not locked:
            logger.info(
                f'[每日调度] {self.config.lock_file.name} 已被其它进程持有，本进程不启动调度器'
                '（同一台机器只跑一份：应用内调度与 `pdm run scheduler-daemon` 二选一即可）'
            )
            return False
        self._lock_fd = fd
        return True

    def _release_leader_lock(self) -> None:
        release_lock(self._lock_fd)
        self._lock_fd = None

    def _build_scheduler(self):
        from apscheduler.schedulers.background import BackgroundScheduler

        return BackgroundScheduler(
            timezone=ZoneInfo(self.config.timezone),
            job_defaults={
                # 同一 job 不并发（净值同步本身也不幂等安全，重复跑纯属浪费请求）
                'max_instances': 1,
                # 错过触发时刻（休眠 / 正好在重启）合并成一次，而不是把错过的每次补跑
                'coalesce': True,
                'misfire_grace_time': MISFIRE_GRACE_SECONDS,
            },
        )

    def _register_jobs(self, scheduler) -> None:
        from apscheduler.triggers.cron import CronTrigger

        tzinfo = ZoneInfo(self.config.timezone)
        for spec in self.config.jobs:
            scheduler.add_job(
                self._run_job,
                trigger=CronTrigger.from_crontab(spec.cron, timezone=tzinfo),
                id=spec.job_name,
                name=f'每日 {spec.job_name}（{spec.description}）',
                args=[spec],
                replace_existing=True,
            )

        # 巡检的注册细节（cron / id / 为何不受休市跳过）在 `local_checks`：本模块只管起停。
        register_checks(scheduler, tzinfo, self.config.checks)

        if self.config.mcp_catalog_enabled:
            scheduler.add_job(
                _run_mcp_catalog_refresh,
                trigger=CronTrigger.from_crontab(self.config.mcp_catalog_cron, timezone=tzinfo),
                id='mcp_catalog',
                name=f'MCP 工具目录刷新（{self.config.mcp_catalog_cron}，agent 工具桥采样）',
                replace_existing=True,
            )

        if self.config.run_on_start:
            # 启动补跑：应用一起就开始更新（当天已过点却没成功时），而不是干等到明天
            run_date = datetime.now(tzinfo) + timedelta(seconds=self.config.startup_delay_seconds)
            scheduler.add_job(
                self._startup_catch_up,
                trigger='date',
                run_date=run_date,
                id='startup_catch_up',
                name='启动补跑（错过的当日任务）',
                replace_existing=True,
            )

    def _run_job(self, spec: DailyJobSpec) -> None:
        if self._stopping:
            return
        if self.config.skip_non_trading_day and is_rest_day():
            if not runs_on_rest_day(spec.job_name):
                logger.info(f'[每日调度] {spec.job_name} 跳过：今天休市（无新数据可抓）')
                return
            # 回补型照跑：补上一个交易日未发布的数据（#2016）；无缺口时是空跑
            logger.info(f'[每日调度] {spec.job_name} 休市日照跑（补上一个交易日的缺口）')

        logger.info(f'[每日调度] 开始 {spec.job_name}（{spec.description}）')
        result = run_sync_job(spec, jitter_seconds=self.config.jitter_seconds)
        status = result.get('status')
        if status == 'success':
            logger.info(f'[每日调度] {spec.job_name} 完成：{result.get("stats")}')
        else:
            logger.warning(f'[每日调度] {spec.job_name} 未成功：status={status} {result.get("error") or ""}')

    def _startup_catch_up(self) -> None:
        if self._stopping:
            return
        # 休市日不再整体跳过：回补型 job 仍要补上一个交易日的缺口（#2016）。
        # 「该补哪些」交给 catch_up_targets 按 runs_on_rest_day 过滤，此处不重复判断。
        now = datetime.now(ZoneInfo(self.config.timezone))
        last_dates = {spec.job_name: last_success_date(spec.job_name) for spec in self.config.jobs}
        due = catch_up_targets(self.config, now, last_dates)
        if not due:
            logger.info('[每日调度] 启动补跑：当日任务均已执行或尚未到点，无需补跑')
            return

        logger.info(f'[每日调度] 启动补跑：{due}（当日已过触发时刻但无成功记录）')
        by_name = {spec.job_name: spec for spec in self.config.jobs}
        for job_name in due:
            self._run_job(by_name[job_name])
            # 两个任务连打不同数据源，之间加随机间隔，避免形成突发请求
            random_gap(label='补跑任务间隔')

    def _log_plan(self) -> None:
        plan = '；'.join(f'{job.id} 下次 {getattr(job, "next_run_time", None)}' for job in self._scheduler.get_jobs())
        logger.info(
            f'[每日调度] 已启动（时区 {self.config.timezone}，抖动窗口 {self.config.jitter_seconds}s，'
            f'休市跳过={self.config.skip_non_trading_day}）：{plan}'
        )


# ── 模块级单例（应用内启动的唯一入口） ──────────────────────────────────

_scheduler: Optional['DailyScheduler'] = None
_scheduler_guard = threading.Lock()


def get_daily_scheduler() -> Optional[DailyScheduler]:
    """取当前进程的调度器实例（未启动返回 None）。"""
    return _scheduler


def start_daily_scheduler(
    config: Optional[DailySchedulerConfig] = None,
    debug: Optional[bool] = None,
) -> Optional[DailyScheduler]:
    """启动进程内每日调度（幂等）。

    Args:
        config: 配置，默认从环境变量装载。
        debug: 调用方的 debug 标记（Flask 传 `app.debug`），用于识别重载父进程；
            传 None 时回退读 `FLASK_DEBUG` 环境变量。

    Returns:
        运行中的调度器实例；未启用 / 不满足启动条件 / 启动失败均返回 None
        ——**调用方无需区分**，这是增强项而非可用性前提。
    """
    global _scheduler
    with _scheduler_guard:
        if _scheduler is not None and _scheduler.running:
            return _scheduler

        try:
            resolved = config or load_config()
            if not should_start(resolved, debug=debug):
                return None
            scheduler = DailyScheduler(resolved)
            if not scheduler.start():
                return None
        except Exception as exc:  # noqa: BLE001 - 调度启动失败绝不阻断应用启动
            logger.exception(f'[每日调度] 启动失败（不影响应用运行）：{exc}')
            return None

        _scheduler = scheduler
        return scheduler


def shutdown_daily_scheduler(wait: bool = False) -> None:
    """停止当前进程的调度器（应用退出时调用；未启动时是 no-op）。"""
    global _scheduler
    with _scheduler_guard:
        if _scheduler is None:
            return
        _scheduler.shutdown(wait=wait)
        _scheduler = None


# ── 运维观测 ────────────────────────────────────────────────────────────


def _is_lock_held(lock_file: Path) -> Optional[bool]:
    """锁文件当前是否被占用（True 占用 / False 空闲 / None 探测失败）。"""
    locked, fd = acquire_lock(lock_file)
    if not locked:
        return True
    release_lock(fd)
    return False


def describe_status(config: Optional[DailySchedulerConfig] = None) -> List[str]:
    """返回人可读的调度状态（`pdm run scheduler --status`）。

    只读：不动数据、不启调度，DB 不可读时降级为提示而不是抛错——「查状态」不应该
    比「跑任务」还脆。
    """
    resolved = config or load_config()
    tzinfo = ZoneInfo(resolved.timezone)
    now = datetime.now(tzinfo)

    held = _is_lock_held(resolved.lock_file)
    lock_state = {True: '运行中（单实例锁被占用）', False: '未运行（单实例锁空闲）', None: '未知（探测失败）'}[held]

    lines = [
        f'开关 {ENV_ENABLED}={resolved.enabled}（测试 / CI 进程会被强制跳过）',
        f'时区 {resolved.timezone}；抖动窗口 {resolved.jitter_seconds}s；'
        f'休市跳过 {resolved.skip_non_trading_day}；启动补跑 {resolved.run_on_start}'
        f'（延迟 {resolved.startup_delay_seconds}s）',
        f'单实例锁 {resolved.lock_file} → {lock_state}',
        f'当前时间 {now:%Y-%m-%d %H:%M:%S}（{"开盘日" if is_trading_day(now.date()) else "休市"}）',
    ]

    try:
        with get_db() as db:
            for spec in resolved.jobs:
                fire = today_fire_time(spec.cron, tzinfo, now)
                last = SyncLog.get_last_sync_time(db, spec.job_name)
                lines.append(
                    f'  · {spec.job_name:<12} cron={spec.cron:<12} '
                    f'今日触发={fire.strftime("%H:%M") if fire else "不触发"} '
                    f'上次成功={last.strftime("%Y-%m-%d %H:%M") if last else "无记录"}  {spec.description}'
                )
            lines.extend(describe_checks(db, resolved.checks, now))
    except Exception as exc:  # noqa: BLE001 - 只读命令，DB 不可用时降级提示
        lines.append(f'  · 读取 sync_logs 失败（数据库不可用？）：{exc}')

    if not resolved.jobs:
        lines.append('  · 没有任何启用的任务（检查 SCHEDULER_*_ENABLED）')
    return lines
