# -*- coding: utf-8 -*-
"""用户级在途并发上限 / 同会话互斥 / 免费额度原子消费（#3949 / CNB #1937）。"""

from concurrent.futures import ThreadPoolExecutor

import pytest

from app.core.exceptions import ErrorCode, SBException
from app.services.ai_recognizer import agent_concurrency, llm_free_quota


@pytest.fixture(autouse=True)
def _clean_concurrency(monkeypatch):
    agent_concurrency.reset()
    yield
    agent_concurrency.reset()


def test_same_session_rejected_and_released():
    lease = agent_concurrency.acquire(1, 's-same', turn_id='t1')
    with pytest.raises(SBException) as err:
        agent_concurrency.acquire(1, 's-same', turn_id='t2')
    assert err.value.code == ErrorCode.RATE_LIMIT_EXCEEDED.code
    assert err.value.status_code == 429
    lease.release()
    lease.release()  # 幂等
    another = agent_concurrency.acquire(1, 's-same', turn_id='t3')
    another.release()


def test_user_concurrency_limit_cross_session(monkeypatch):
    monkeypatch.setenv('AGENT_MAX_CONCURRENT_TURNS', '1')
    lease = agent_concurrency.acquire(1, 's-a')
    with pytest.raises(SBException) as err:
        agent_concurrency.acquire(1, 's-b')
    assert err.value.status_code == 429
    # 另一个用户不受影响
    other = agent_concurrency.acquire(2, 's-b')
    other.release()
    lease.release()
    ok = agent_concurrency.acquire(1, 's-b')
    ok.release()


def test_lease_stream_releases_on_close_before_start_and_on_error():
    lease = agent_concurrency.acquire(1, 's-stream')
    stream = agent_concurrency.LeaseStream(iter(['a', 'b']), lease)
    stream.close()
    lease2 = agent_concurrency.acquire(1, 's-stream')

    def boom():
        yield 'x'
        raise RuntimeError('boom')

    wrapped = agent_concurrency.LeaseStream(boom(), lease2)
    assert next(wrapped) == 'x'
    with pytest.raises(RuntimeError):
        next(wrapped)
    # 异常已释放：同会话可重新占位
    lease3 = agent_concurrency.acquire(1, 's-stream')
    lease3.release()


def test_free_quota_concurrent_consume_never_oversells(db, monkeypatch):
    monkeypatch.setenv('AGENT_FREE_DAILY_LIMIT', '5')

    def one(_):
        try:
            llm_free_quota.consume_free_quota(1)
            return True
        except SBException as err:
            assert err.code == ErrorCode.USAGE_LIMIT_EXCEEDED.code
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(one, range(16)))
    assert sum(1 for ok in results if ok) == 5
    status = llm_free_quota.free_quota_status(1)
    assert status['used'] == 5
    assert status['remaining'] == 0
