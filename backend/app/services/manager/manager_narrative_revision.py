# -*- coding: utf-8 -*-
"""QC 违规「带理由修订」提示构造（#4270）。

WHY：盲目把同一份提示词重发一次并不能提高通过率——模型没有拿到任何新信息来
避开上次的违规。``manager_narrative.parse_narrative`` 抛出的 ``NarrativeQCError``
携带逐条可执行理由（哪条 ``fact_ref`` 路径不存在、哪个词触发禁用、哪个数字未命中
事实包、哪处 schema 形态错），把它们连同首轮原文回传，才构成真正可收敛的
「生成 → 质检 → 带理由修订 → 再质检」闭环（Reflection）。

边界：
- 只反馈机器质检产出的具体 violations；空正文 / 服务不可用没有可反馈的理由，
  不在此层重试（``llm`` 层已有退避，提示层引导换源）。
- 原事实包与 ``fact_ref_path_hint`` 原样保留在修订请求开头，不裁事实、不改
  ``SYSTEM_PROMPT``、不放宽任何 QC 判据；修订轮仍跑完整 ``parse_narrative``。
- 最多 1 轮修订（``MAX_QC_ATTEMPTS=2``），避免长 JSON 场景陷入死循环与额度失控。
"""

from __future__ import annotations

from typing import List

#: 单任务最多调用模型的轮数：首轮 + 1 轮带理由修订
MAX_QC_ATTEMPTS = 2
#: 回传首轮原文的字符上限（防止异常超长输出把修订请求撑爆）
MAX_PREVIOUS_RAW_CHARS = 24000

_REVISION_HEADER = """

## 质检未通过：需要针对理由修订
### 上一轮输出原文（仅供定位，禁止照抄违规句）
"""

_REVISION_INSTRUCTION = """

### 违规理由（逐条对应，必须全部消除）
上一轮输出没有通过机器质检。请**逐条修正下列违规**，其余已合规的判断、字段与结构保持不变：
- **不得原样复制上一轮中触发违规的字句或路径**，须改写为合规等价表述；
- 不得新增事实包中不存在的数字、日期或 `fact_refs` 路径；
- 引用季报/年报原文须只摘连续片段并用 `<<VERBATIM>>...<</VERBATIM>>` 包住；标注区外不得引入禁用措辞、回避式表述或操作指令，禁止自拟措辞塞进标注区；
- 不得改动 `contract_version` / `prompt_version` / `mgr_code` / `legs` / `fact_fingerprint`；
- 只输出修订后的**完整单个 JSON 对象**，不要输出差异、补丁、解释文字或 Markdown 围栏。
"""


def build_revision_content(user_content: str, raw: str, violations: List[str]) -> str:
    """把首轮原文与逐条违规理由拼进修订请求；原事实包与路径索引原样置顶，理由置末。

    理由放在最后（近因位置）并要求不得照抄违规句，避免模型直接复制上一轮原文；
    ``violations`` 为空时不构造修订请求（调用方只在 QC 失败时调用本函数）。
    """
    reasons = '\n'.join(f'{index}. {item}' for index, item in enumerate(violations, 1))
    previous = (raw or '').strip()
    if len(previous) > MAX_PREVIOUS_RAW_CHARS:
        previous = previous[:MAX_PREVIOUS_RAW_CHARS] + '\n...（上一轮输出过长，已截断）'
    return user_content + _REVISION_HEADER + previous + _REVISION_INSTRUCTION + '\n' + reasons


__all__ = ['MAX_QC_ATTEMPTS', 'MAX_PREVIOUS_RAW_CHARS', 'build_revision_content']
