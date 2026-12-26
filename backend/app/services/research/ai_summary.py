# -*- coding: utf-8 -*-
"""研究档案结构化 AI 摘要（#4069 验收 3 / §9.10.2 反收藏夹隔离）。

- 结构化输出四要素：主旨 / 关键数据 / 口径是否写明 / 原文引用锚点；
- 统一走 ``user_llm_scope(allow_text=True)``：有 BYOK 默认用户模型，失败 fail-loud，
  不静默回落系统 Key；未配置才使用系统保守试用额度；
- 独立 ``feature='research_summary'`` 配额 10 次/日，不挤占 OCR 5 次/日；
- **只写 ``research_material.ai_summary``**，绝不创建或修改 ``research_snapshot``；
  前端对 ``ai_summary`` 固定展示「自动生成 · 待核对」徽章。
"""

from __future__ import annotations

import base64
import json
import re
from typing import Callable, Optional

from app.core import database
from app.core.exceptions import ErrorCode, SBException
from app.core.time_utils import today_shanghai
from app.domains.usage.models import UserUsage
from app.models.research_material import ResearchMaterial
from app.services.ai_recognizer import guards, llm, llm_user_scope
from app.services.research.parsers import MAX_EXTRACT_CHARS

SUMMARY_FEATURE = 'research_summary'
SUMMARY_DAILY_QUOTA = 10  # 与 guards._get_usage 的 research_summary 配额一致，不挤占 OCR 5 次/日
SUMMARY_LABEL = 'AI 生成 · 待核对'
NO_CONTENT_HINT = '素材没有可摘要的正文，请手工粘贴正文后再整理摘要'

SUMMARY_SYSTEM_PROMPT = (
    '你是研究档案的线索整理助手。只依据用户给出的素材正文输出结构化 JSON，'
    '不写投资判断、不给买卖建议、不补全正文以外的事实。\n'
    '严格输出 JSON 对象，字段如下：\n'
    '{"gist": "主旨，1-2 句话", "key_data": ["关键数据1", "关键数据2"], '
    '"caliber_stated": true 或 false, "anchors": ["原文引用锚点1", "原文引用锚点2"]}\n'
    'caliber_stated 表示正文是否明确写明统计口径 / 时间区间；'
    'anchors 必须是正文中真实出现的短句或数字片段，不得编造。'
)

IMAGE_OCR_PROMPT = '请忠实识别图片中的所有文字，按原文顺序输出，不要总结、不要补写、不要给投资建议。'


def _bad(message: str, status_code: int = 400) -> SBException:
    return SBException(code=ErrorCode.INVALID_PARAMS.value[0], message=message, status_code=status_code)


def _parse_structured(raw: str) -> dict:
    """容忍模型包裹 ```json / 前后说明；解析失败不静默编造，按原文降级。"""
    text = (raw or '').strip()
    match = re.search(r'\{[\s\S]*\}', text)
    if match:
        try:
            data = json.loads(match.group(0))
            if isinstance(data, dict):
                return {
                    'gist': str(data.get('gist') or '').strip(),
                    'key_data': [str(x).strip() for x in (data.get('key_data') or []) if str(x).strip()],
                    'caliber_stated': bool(data.get('caliber_stated')),
                    'anchors': [str(x).strip() for x in (data.get('anchors') or []) if str(x).strip()],
                }
        except (ValueError, TypeError):
            pass
    return {'gist': text[:500], 'key_data': [], 'caliber_stated': False, 'anchors': []}


def format_summary(structured: dict) -> str:
    """把结构化四要素渲染成可回看的中文摘要正文。"""
    gist = structured.get('gist') or '未能提炼主旨'
    key_data = structured.get('key_data') or []
    anchors = structured.get('anchors') or []
    caliber = '写明' if structured.get('caliber_stated') else '未写明'
    lines = [
        f'主旨：{gist}',
        '关键数据：' + ('；'.join(key_data) if key_data else '无'),
        f'口径是否写明：{caliber}',
        '原文引用锚点：' + ('；'.join(anchors) if anchors else '无'),
    ]
    return '\n'.join(lines)


def ocr_image_text(
    image_bytes: bytes,
    mime: str = 'image/jpeg',
    *,
    user_id: int,
    db=None,
    call_llm_fn: Optional[Callable] = None,
) -> str:
    """截图文字识别：走视觉档统一作用域，BYOK 不支持图片时显性报错。"""
    if not image_bytes:
        raise _bad('截图原件为空，请重新上传或手工粘贴正文')
    if len(image_bytes) > 5 * 1024 * 1024:
        raise _bad('图片超过 5MB 上限，请压缩后重试')
    invoke = call_llm_fn or llm.call_llm
    b64 = base64.b64encode(image_bytes).decode('ascii')
    content = [
        {'type': 'text', 'text': IMAGE_OCR_PROMPT},
        {'type': 'image_url', 'image_url': {'url': f'data:{mime};base64,{b64}'}},
    ]
    with llm_user_scope.user_llm_scope(user_id, db=db, require_image=True):
        raw = invoke(content, IMAGE_OCR_PROMPT, thinking='disabled')
    return (raw or '').strip()


def _ensure_quota_row(user_id: int) -> None:
    """预置摘要独立配额行（10 次/日），使 guards.consume_usage 按该行计次，不挤占 OCR 5 次/日。"""
    period = today_shanghai()
    with database.get_session() as usage_db:
        row = usage_db.query(UserUsage).filter_by(user_id=user_id, feature=SUMMARY_FEATURE, period_date=period).first()
        if row is None:
            usage_db.add(
                UserUsage(
                    user_id=user_id,
                    feature=SUMMARY_FEATURE,
                    period_date=period,
                    count=0,
                    quota=SUMMARY_DAILY_QUOTA,
                )
            )
            usage_db.commit()


def summarize_material(
    db,
    user_id: int,
    material_id: int,
    *,
    call_llm_fn: Optional[Callable] = None,
    image_bytes: Optional[bytes] = None,
) -> dict:
    """生成结构化摘要并只写 ``ai_summary``；失败返还配额并显性报错。"""
    row = db.query(ResearchMaterial).filter_by(id=material_id, user_id=user_id).first()
    if row is None:
        raise _bad('素材不存在', status_code=404)

    content = row.content or ''
    if row.source_type == 'image' and not content:
        if not image_bytes:
            raise _bad('截图需提供原件以识别文字，或手工粘贴正文')
        content = ocr_image_text(image_bytes, row.mime or 'image/jpeg', user_id=user_id, db=db, call_llm_fn=call_llm_fn)
        row.content = content
    if not content.strip():
        raise _bad(NO_CONTENT_HINT)

    invoke = call_llm_fn or llm.call_llm
    _ensure_quota_row(user_id)
    guards.consume_usage(user_id, feature=SUMMARY_FEATURE)
    prompt_content = [{'type': 'text', 'text': f'素材标题：{row.title or "无"}\n正文：\n{content[:MAX_EXTRACT_CHARS]}'}]
    try:
        with llm_user_scope.user_llm_scope(user_id, db=db, allow_text=True):
            raw = invoke(prompt_content, SUMMARY_SYSTEM_PROMPT, thinking='disabled')
    except Exception:
        guards.refund_usage(user_id, feature=SUMMARY_FEATURE)
        raise

    structured = _parse_structured(raw)
    summary = format_summary(structured)
    row.ai_summary = summary  # 只写 AI 摘要字段，不触碰 research_snapshot
    db.commit()
    return {
        'ai_summary': summary,
        'ai_summary_label': SUMMARY_LABEL,
        'summary_status': 'ok',
        'structured': structured,
    }
