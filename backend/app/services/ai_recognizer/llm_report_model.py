# -*- coding: utf-8 -*-
"""基金经理研究报告（LM 判断层）专用模型档（2026-12-28 测试阶段）。

单独成文件而不是加进 `llm.py`：`llm.py` 在 services 体量基线里**只减不增**（冻结），
新增模型档按新文件走 `NEW_FILE_LIMITS`；同时把「只影响报告叙事生成」的范围钉在这一处。
"""

import os

from app.services.ai_recognizer import llm

# 2026-12-28 测试阶段切到 doubao-seed-2-2-turbo-261215；只影响报告叙事生成
# （manager_narrative_generate.invoke_and_parse），与 OCR 视觉档（ARK_MODEL）、对话 Agent 档
# （ARK_MODEL_AGENT）解耦；用户 BYOK / 免费档仍优先于此档。
# 回滚：env 置空值（`ARK_MODEL_MANAGER_REPORT=`）即 `or ARK_MODEL` 回落 OCR 档（旧行为），
# 或改回 doubao-seed-2-1-lite-260915。
# 实测（2026-12-28）：模型可用；支持 thinking=disabled（reasoning_tokens=0，1.4s 返回合法 JSON）。
ARK_MODEL_MANAGER_REPORT = (
    os.getenv('ARK_MODEL_MANAGER_REPORT', 'doubao-seed-2-2-turbo-261215').strip() or llm.ARK_MODEL
)
