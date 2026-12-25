# -*- coding: utf-8 -*-
"""用户级 LLM 选择作用域：全站统一「解析选择 → 防护闸 → 绑定上游」。

agent 对话 / OCR / 研究档案 AI 摘要等一切由用户触发的 LLM 调用统一经此入口，
使「有 BYOK 就用用户模型、未配置才走系统试用额度、BYO 失败不静默回落」成为
全站规则，而不是每个视图各写一遍。

为什么图片场景单独判能力：BYOK 配置的 ``supports_image=False``（纯文本模型），
而 OCR 截图必须走视觉档。此时直接显性报错，绝不静默回落系统 ARK——否则用户
以为数据只去自己的上游，实际却发到了系统模型。
"""

from contextlib import contextmanager
from typing import Iterator

from app.core.database import get_db
from app.core.exceptions import ErrorCode, SBException
from app.services.ai_recognizer import guards, llm_selection, llm_user_config


def resolve_user_selection(db, user_id: int, *, require_image: bool = False):
    """解析本轮选择；图片场景遇不支持图像的用户模型直接 fail-loud。"""
    selection = llm_user_config.resolve_selection(db, user_id)
    if require_image and not selection.is_system and not (selection.spec and selection.spec.supports_image):
        raise SBException(
            code=ErrorCode.INVALID_PARAMS.code,
            message='你配置的模型不支持图片识别，请在「AI 模型」设置中切换系统默认或配置支持图片的模型',
            status_code=400,
        )
    return selection


def assert_selection_available(user_id: int, selection) -> None:
    """按选择分流预算闸：BYOK / 免费档不烧系统 token 预算。"""
    guards.assert_available(user_id, check_budget=selection.is_system)


@contextmanager
def user_llm_scope(
    user_id: int,
    *,
    db=None,
    require_image: bool = False,
    allow_text: bool = False,
) -> Iterator[object]:
    """统一的调用作用域：解析 → 防护闸 → 绑定 provider。

    ``allow_text`` 仅给纯文本场景（OCR 文本识别 / 摘要）置位，让缺省档路由
    也读取用户覆盖；图片档永不置位（图片仍由 ``require_image`` 硬校验）。
    """
    if db is not None:
        selection = resolve_user_selection(db, user_id, require_image=require_image)
    else:
        with get_db() as owned_db:
            selection = resolve_user_selection(owned_db, user_id, require_image=require_image)
    assert_selection_available(user_id, selection)
    with llm_selection.bind_selection(selection, allow_text=allow_text):
        yield selection
