# -*- coding: utf-8 -*-
"""通知候选批内去重（`emit_many` 的批内幂等兜底）。

`emit_many` 只按 DB 已有 `dedup_key` 过滤时，同一批 candidates 里的重复键会一起
`add_all` + `flush` 撞 `uq_notification_family_dedup`。这里按「同键只留先出现的一条」
过滤，与「同标的同规则一天至多一条」的幂等语义一致。
"""

from __future__ import annotations

from typing import Any, Iterable, Sequence


def dedupe_fresh(sendable: Sequence[dict[str, Any]], existing: Iterable[str]) -> list[dict[str, Any]]:
    """过滤 DB 已有键，并对批内重复 `dedup_key` 只保留先出现的一条。"""
    seen = set(existing)
    fresh: list[dict[str, Any]] = []
    for candidate in sendable:
        key = candidate['dedup_key']
        if key in seen:
            continue
        seen.add(key)
        fresh.append(candidate)
    return fresh
