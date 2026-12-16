# -*- coding: utf-8 -*-
"""用户偏好序列化 — 纯逻辑，独立于视图层（视图层厚度守卫，#1606）。

偏好行 → 响应体：value 由 JSON 文本还原为对象，updated_at 供合并策略比较。

updated_at 补回东八区时区再转 ISO 字符串：列在 SQLite 里是 naive 的 +08 墙钟，
若直接序列化会被 Flask 贴上 GMT 标签（云端时间戳虚增 8 小时，曾让前端
「最近修改时间取胜」合并恒偏向云端）。根因记录见 PreferenceOut 的 docstring。
"""

import json
from zoneinfo import ZoneInfo

from app.domains.users.models import UserPreference
from app.domains.users.schemas import PreferenceOut


def pref_to_dict(pref: UserPreference) -> dict:
    """偏好行 → 响应体 dict；updated_at 输出带 +08:00 偏移的 ISO 字符串。"""
    updated_at = pref.updated_at
    if updated_at is not None and updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=ZoneInfo('Asia/Shanghai'))
    return PreferenceOut(
        key=pref.key,
        value=json.loads(pref.value),
        updated_at=updated_at.isoformat() if updated_at else None,
    ).model_dump()
