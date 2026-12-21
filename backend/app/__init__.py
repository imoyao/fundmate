# -*- coding: utf-8 -*-
# Author : imoyao
# Date : 2026/5/8 21:08
# File : __init__.py.py

import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from loguru import logger

# 导入形态对齐：本包内全部使用 `from app.xxx` 顶级绝对导入，要求顶级包名
# 必须是 app（标准启动：cwd=backend + flask --app app.main:app，见 AGENTS.md）。
# 若以 backend.app 等子包形态被导入（如 --app backend.app.main、IDE 运行配置
# Working Directory 指向仓库根），此处把运行环境自动对齐标准形态：
#   1. backend 目录注入 sys.path；
#   2. 把本模块别名注册为顶级 'app'——sys.modules 两个键指向**同一个**
#      包对象，后续 `from app.xxx` 命中同一份包，不会产生双份 Base/engine
#      的状态分裂（这正是不能简单「import 重载自愈」的原因）；
#   3. chdir 到 backend 并加载 backend/.env（对齐 sqlite 相对路径与环境变量）。
# 标准形态（__name__ == 'app'）整块短路，零开销。
if __name__ != 'app':
    _BACKEND_DIR = str(Path(__file__).resolve().parent.parent)
    if _BACKEND_DIR not in sys.path:
        sys.path.insert(0, _BACKEND_DIR)
    sys.modules['app'] = sys.modules[__name__]
    os.chdir(_BACKEND_DIR)
    load_dotenv(os.path.join(_BACKEND_DIR, '.env'))
    logging.getLogger(__name__).warning(
        'app 包以子包形态（%s）被导入，已自动对齐标准形态（sys.path/cwd/.env）。'
        '建议改用标准启动：cd backend && pdm run flask --app app.main:app run --debug',
        __name__,
    )

# 全库 Date 列的写入口约束（2026-12-11）：早于任何模型定义注册，把原生
# Column(Date) 统一换成 TolerantDate——ORM / Core insert / bulk 三条写入路径
# 都经 bind processor，读侧同时兼容存量时间戳脏行。逐列换类型拦不住下次复发。
# 规则与「不回退今天」的理由见 app/core/date_column_guard.py 模块 docstring。
from app.core.date_column_guard import install_date_column_guard  # noqa: E402

install_date_column_guard()

# 全局请求补丁：进程启动时让所有 akshare/requests 调用自动走「浏览器头 + 连接复用 + 重试」会话，
# 缓解东方财富按 IP 限流/临时封导致的 RemoteDisconnected（详见 app/core/requests_patch.py；根因仍待退出代理后 diag 验收）。
from app.core.requests_patch import install_requests_patch  # noqa: E402

install_requests_patch()

# 全局 V8 守卫（#1566）：akshare 有多个接口每次调用都新建 `py_mini_racer.MiniRacer()`，
# 而 V8 的 isolate 创建（`mr_init_context`）不是线程安全的——探市页 / 投资概览页用
# `ThreadPoolExecutor(max_workers=6)` 并发取 20 个资产（其中 5 个走新浪指数），
# 多线程同时构造就会命中 V8 的 `CHECK(!IsConfigurablePoolInitialized())`，
# 以 Fast Fail 硬杀整个后端进程（exit 0xC0000409，Python 层 try/except 完全无效）。
# 这里把构造串行化并预热，详见 app/core/v8_guard.py。
from app.core.v8_guard import install_v8_guard  # noqa: E402

install_v8_guard()

# akshare 全局限速配置（request_interval=3 / use_thread=False）已下沉到
# app.core.akshare_lazy.get_akshare()，在首次真正使用 akshare 时才加载并应用，
# 避免应用启动期就 import akshare（约 3s），从而加快 flask reloader 的重载速度。


class InterceptHandler(logging.Handler):
    """将标准库 logging 日志转发到 loguru"""

    def emit(self, record: logging.LogRecord) -> None:
        # 获取 loguru 对应的日志级别，如果找不到则直接使用数字级别
        try:
            level = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno
        # 将异常信息、调用栈等附加信息一并传递
        logger.opt(depth=6, exception=record.exc_info).log(level, record.getMessage())


# 挂载拦截器：把第三方库（werkzeug/urllib3/akshare 等）经 stdlib logging 产生的日志
# 统一接入 loguru，避免与业务日志分家。此前 InterceptHandler 仅定义未挂载，属历史遗漏。
# force=True 覆盖可能存在的默认 root handler；进程启动时执行一次，重复 import 幂等。
logging.basicConfig(handlers=[InterceptHandler()], level=0, force=True)

# 第三方库定向降噪（#1467）：level=0 意味着「一条都不拦」，而 APScheduler 的调度主循环
# **每秒**打一条 DEBUG（"Looking for jobs to run"）——本机常驻调度一开就是刷屏，会把真正
# 有信息量的业务日志淹掉。故把它降到 WARNING（保留「任务执行失败」这类有用的行）。
# 放在这里而不是调度器模块里：按 AGENTS.md，`import logging` 只允许出现在本文件，
# 且「第三方日志怎么处理」本就归此处统一管辖。
logging.getLogger('apscheduler').setLevel(logging.WARNING)

# pdfminer / pdfplumber 必须一起降噪（#3910）：pdfminer 的 `psparser` 在 DEBUG 级**逐 token**
# 打日志（`nexttoken` / `add_results` / `nextobject`，一个 token 三行）。实测一份 14 页支付宝
# 对账单产生 34 万行、占当日日志 97.8%，并把「静音下 11.8 秒」的解析拖成 30 分钟不返回——
# 日志 I/O 成了主成本，用户侧表现为导入超时挂死。故整族降到 WARNING。
logging.getLogger('pdfminer').setLevel(logging.WARNING)
logging.getLogger('pdfplumber').setLevel(logging.WARNING)

# 文件日志落盘（#1551）：默认写 backend/logs/fundmate_YYYY-MM-DD.log，每日轮转、
# 保留 7 天，同时**保留** stderr 输出（不 logger.remove()）。
# 挂在这里而不是各入口脚本：Flask dev server / `pdm run sync` / `scheduler-daemon`
# / `invoke grab.*` 都要经过 `import app`，一处生效即全覆盖。
# 关掉用 LOG_ENABLED=0（CI 或临时排查），详见 app/core/logging_config.py。
from app.core.logging_config import setup_file_logging  # noqa: E402

setup_file_logging()

# 收益日历物化快照的失效钩子（#1926）：`before_flush` 事件把「谁被改了」翻译成
# 「哪些快照行该作废」。挂在这里而不是各写入口，与上文两条 install 同源——
# 写流水/持仓的入口有十余处，逐个打补丁漏一处就是静默错数字（#1812 的
# `asset_snapshots` 正是这么烂掉的），事件则「无论怎么绕都会经过」。
# 失效规则见 app/services/pnl/pnl_snapshot_store.py 模块 docstring。
from app.services.pnl.pnl_snapshot_store import install_invalidation  # noqa: E402

install_invalidation()
