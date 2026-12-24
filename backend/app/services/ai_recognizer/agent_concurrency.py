# -*- coding: utf-8 -*-
"""账本精灵的用户级在途并发上限与同会话互斥（#3949 / CNB #1937）。

当前后端是单实例部署（与 ``guards`` / ``cancellation`` 同一条硬约束），故用
进程内线程安全计数实现；入口 acquire、正常结束/异常/客户端断开 finally release。
多实例升级路径：把 ``_ACTIVE`` / ``_SESSION_OWNER`` 换成 Redis/DB 原子计数，
调用点（``acquire`` / ``TurnLease.release``）不变。
"""

import itertools
import os
import threading
from typing import Optional

from app.core.exceptions import ErrorCode, SBException

DEFAULT_MAX_CONCURRENT_TURNS = 2

_LOCK = threading.Lock()
_ACTIVE: dict[int, set[int]] = {}
_SESSION_OWNER: dict[tuple[int, str], int] = {}
_LEASE_IDS = itertools.count(1)


def max_concurrent_turns() -> int:
    try:
        return max(1, int(os.getenv('AGENT_MAX_CONCURRENT_TURNS', str(DEFAULT_MAX_CONCURRENT_TURNS))))
    except ValueError:
        return DEFAULT_MAX_CONCURRENT_TURNS


def _reject(message: str) -> None:
    raise SBException(
        code=ErrorCode.RATE_LIMIT_EXCEEDED.code,
        message=message,
        status_code=ErrorCode.RATE_LIMIT_EXCEEDED.http_status,
    )


class TurnLease:
    """一次在途轮次的占位凭据；``release`` 幂等（finally / 断连重复调用只释放一次）。"""

    __slots__ = ('user_id', 'session_id', 'turn_id', '_lease_id', '_released')

    def __init__(self, user_id: int, session_id: Optional[str], turn_id: Optional[str], lease_id: int):
        self.user_id = user_id
        self.session_id = session_id
        self.turn_id = turn_id
        self._lease_id = lease_id
        self._released = False

    def release(self) -> None:
        with _LOCK:
            if self._released:
                return
            self._released = True
            active = _ACTIVE.get(self.user_id)
            if active is not None:
                active.discard(self._lease_id)
                if not active:
                    _ACTIVE.pop(self.user_id, None)
            if self.session_id:
                key = (self.user_id, self.session_id)
                if _SESSION_OWNER.get(key) == self._lease_id:
                    _SESSION_OWNER.pop(key, None)


def acquire(user_id: int, session_id: Optional[str] = None, *, turn_id: Optional[str] = None) -> TurnLease:
    """占一个用户级在途名额；同会话重复请求 / 用户并发超限均抛 429。"""
    with _LOCK:
        if session_id and (user_id, session_id) in _SESSION_OWNER:
            _reject('当前会话正在回答中，请等待本轮完成或停止后再试')
        active = _ACTIVE.setdefault(user_id, set())
        limit = max_concurrent_turns()
        if len(active) >= limit:
            _reject(f'同时进行的对话过多（最多 {limit} 路），请等待已有回答完成后再试')
        lease_id = next(_LEASE_IDS)
        active.add(lease_id)
        if session_id:
            _SESSION_OWNER[(user_id, session_id)] = lease_id
        return TurnLease(user_id, session_id, turn_id, lease_id)


class LeaseStream:
    """包装 SSE 生成器：正常读尽 / close / 未开始即释放都会归还轮次名额。"""

    def __init__(self, stream, lease: TurnLease):
        self._stream = stream
        self._lease = lease

    def __iter__(self):
        return self

    def __next__(self):
        try:
            return next(self._stream)
        except StopIteration:
            self.close()
            raise
        except BaseException:
            self.close()
            raise

    def close(self):
        try:
            close = getattr(self._stream, 'close', None)
            if close:
                close()
        finally:
            self._lease.release()

    def __del__(self):
        self._lease.release()


def reset() -> None:
    """清空进程内状态（测试夹具用）。"""
    with _LOCK:
        _ACTIVE.clear()
        _SESSION_OWNER.clear()
