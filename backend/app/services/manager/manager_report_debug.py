# -*- coding: utf-8 -*-
"""经理研究报告判断层「调试诊断」落盘（调试期可观测性）。

**WHY**：判断层走 LLM 生成 JSON 后要过机器质检（QC），QC 不过时按契约
「不缓存、不半渲染」——但这也把**现场证据一起丢了**：`result_json` 为 null、
叙事缓存不写、日志只记 `violations[:3]`，模型到底吐了什么、哪条红线挂了、
用的哪个模型/耗时多久，全部不可回溯。调试阶段必须先看得见中间产物才能定位
「究竟是提示词、模型稳定性还是契约的问题」，优化留到后期。

**做什么**：每次判断层生成（成功 / QC 失败 / 上游空正文 / LLM 异常）都落一份独立 JSON 诊断
文件到 ``logging_config.log_dir() / 'manager_report_debug'``，含：
- 上下文：task_id（若来自异步任务）、mgr_code、legs、fact_fingerprint、
  prompt_version、model、timestamp、elapsed_s；
- 现场：模型原文 ``raw``（QC 失败时最关键的证据）、完整 ``qc_violations``
  （不截断）、``error``、``status``（ok / qc_failed / empty_response / llm_error）、
  ``attempt``（带理由修订轮次，1 = 首轮、2 = 修订轮）。

**边界**：
- 与 ``logging_config`` 同口径：测试进程默认不落盘（避免污染仓库 + 占保留窗口），
  显式 ``MANAGER_REPORT_DEBUG=1`` 打开；``MANAGER_REPORT_DEBUG=0`` 强制关闭；
- 目录调用期解析（``logging_config.log_dir()``），测试可 monkeypatch ``LOG_DIR``；
- 落盘失败只打 warning，绝不改变主流程返回值或异常语义——诊断不能绊倒业务；
- 只保留最近 ``MAX_DIAGNOSTIC_FILES`` 份，防止调试期把磁盘写满。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from loguru import logger

from app.core import logging_config
from app.core.time_utils import now_shanghai

#: 诊断子目录名（挂在 log_dir() 下）
DEBUG_SUBDIR = 'manager_report_debug'
#: 最多保留的诊断文件份数（按 mtime，超出的最旧先删）
MAX_DIAGNOSTIC_FILES = 200
#: 控制开关环境变量：0/false 关闭、1/true 强制打开，缺省跟随「非测试进程」
DEBUG_ENV = 'MANAGER_REPORT_DEBUG'
_TRUTHY = {'1', 'true', 'yes', 'on'}
_FALSY = {'0', 'false', 'no', 'off'}


def debug_enabled() -> bool:
    """是否落盘诊断：显式开关优先，缺省「非 pytest 进程即开」。"""
    raw = os.getenv(DEBUG_ENV, '').strip().lower()
    if raw in _FALSY:
        return False
    if raw in _TRUTHY:
        return True
    return not logging_config._in_test_process()


def debug_dir() -> Path:
    """诊断目录：调用期解析（测试 monkeypatch ``LOG_DIR`` 生效）。"""
    return logging_config.log_dir() / DEBUG_SUBDIR


def _prune(directory: Path) -> None:
    """按 mtime 保留最近 N 份，避免调试期诊断文件无限增长。"""
    files = [p for p in directory.glob('*.json') if p.is_file()]
    if len(files) <= MAX_DIAGNOSTIC_FILES:
        return
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    for stale in files[MAX_DIAGNOSTIC_FILES:]:
        try:
            stale.unlink()
        except OSError:  # noqa: BLE001 - 清理失败不影响诊断写入
            pass


def dump_generation(
    *,
    mgr_code: str,
    legs: str,
    fact_fingerprint: str,
    prompt_version: str,
    status: str,
    raw: Optional[str] = None,
    qc_violations: Optional[List[str]] = None,
    error: Optional[str] = None,
    model: Optional[str] = None,
    task_id: Optional[int] = None,
    elapsed_s: Optional[float] = None,
    attempt: Optional[int] = None,
) -> Optional[Path]:
    """落一份判断层生成诊断；任何异常都降级为 warning，不改变主流程。

    ``status`` 取 ``ok`` / ``qc_failed`` / ``empty_response`` / ``llm_error``；``qc_violations`` 写完整列表
    （不再截断到 3 条），``raw`` 写模型返回的完整原文。返回落盘路径，关闭或被禁用时
    返回 None。
    """
    if not debug_enabled():
        return None
    directory = debug_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
        stamp = now_shanghai().strftime('%Y%m%d_%H%M%S_%f')
        safe_mgr = ''.join(c for c in (mgr_code or '') if c.isalnum() or c in ('-', '_'))[:40] or 'unknown'
        task_tag = f't{task_id}_' if task_id is not None else ''
        attempt_tag = f'a{attempt}_' if attempt is not None else ''
        path = directory / f'{stamp}_{task_tag}{attempt_tag}{safe_mgr}_{status}.json'
        payload: Dict[str, Any] = {
            'timestamp': now_shanghai().isoformat(),
            'status': status,
            'attempt': attempt,
            'task_id': task_id,
            'mgr_code': mgr_code,
            'legs': legs,
            'fact_fingerprint': fact_fingerprint,
            'prompt_version': prompt_version,
            'model': model,
            'elapsed_s': round(elapsed_s, 2) if elapsed_s is not None else None,
            'raw': raw,
            'qc_violations': qc_violations,
            'error': error,
        }
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, default=str),
            encoding='utf-8',
        )
        logger.info(
            f'[manager-report-debug] {status} task={task_id} mgr={mgr_code} '
            f'elapsed={payload["elapsed_s"]}s violations={len(qc_violations or [])} -> {path}'
        )
        _prune(directory)
        return path
    except Exception as exc:  # noqa: BLE001 - 诊断写入失败不得影响主流程
        logger.warning(f'[manager-report-debug] 诊断落盘失败（已忽略）：{exc}')
        return None


__all__ = ['DEBUG_ENV', 'DEBUG_SUBDIR', 'MAX_DIAGNOSTIC_FILES', 'debug_dir', 'debug_enabled', 'dump_generation']
