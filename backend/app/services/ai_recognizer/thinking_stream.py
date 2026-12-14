# -*- coding: utf-8 -*-
"""叙事轮的**思考流**：把推理增量切成句子，逐句过输出护栏后外发（#3518）。

为什么按句推、不按字推
----------------------
1. 输出护栏（``safety.output_filter``）是**句级**的——它按 ``。！？；`` 切句、逐句
   匹配规则并替换命中句。逐字外发等于把未过护栏的文本直接给用户，"建议买入"
   这类规则就从思考通道漏过去了（合规事故，与正文同一把尺子）。
2. 思考不参与块结构：``【结论】``/``【明细】``/``【风险提示】`` 的切分仍由
   ``narrative_stream.SectionSplitter`` 负责，本模块只管"一句一句往外递"。

体感上句级延迟 ≈ 一次模型增量（思考本身按句生成），比"等整节定稿"快得多，
又不必为逐字改前端渲染契约。

为什么切句正则不复用 ``output_filter._split_sentences``
--------------------------------------------------------
那个文件冻结在 217 行（``guard_service_size`` 的 BASELINE，只减不增），把私有函数
提升为公开要动基线。故此处按**同一口径**重写一条，并用
``tests/services/ai_recognizer/test_thinking_stream.py`` 钉住——两处必须同时改。

长度上限
--------
开思考的模型会一次想几万 token（glm 历史记录 37k），全量外发会把前端 DOM 打爆。
超过 ``MAX_CHARS`` 后停止外发（面板保留前段并等待正文），只记一次日志——
"思考没显示完"比"页面卡死"代价小得多。
"""

import re
from typing import Callable

from loguru import logger

from app.services.ai_recognizer import safety

# 句末标点（含换行）：与 output_filter 的切句口径一致
_SENTENCE_END = re.compile(r'(?<=[。！？；!?;\n])')

# 单轮思考外发的字符上限（见模块注释：防止 37k token 的推理把 DOM 打爆）
MAX_CHARS = 12000

# 块类型：与叙事小节（summary / text / risk）并列，但**不是**叙事小节——
# 前端据它把内容分流到折叠的思考面板，不参与正文排版（chat_stream 转成
# ``event: thinking``，见该模块事件表）。
BLOCK_TYPE = 'thinking'


class ThinkingStream:
    """把 reasoning 增量累积成句子，逐句过护栏后回调。

    用法（叙事轮）::

        stream = ThinkingStream(push_thinking)
        with llm_stream.reasoning_sink(stream.feed):
            narrative = llm_call(on_delta=...)
        stream.flush()  # 末句没有句末标点时要补推
    """

    def __init__(self, on_sentence: Callable[[str], None], *, max_chars: int = MAX_CHARS) -> None:
        self._push = on_sentence
        self._max_chars = max_chars
        self._buf = ''
        self._sent = 0
        self._truncated = False

    def feed(self, piece: str) -> None:
        """喂一段推理增量，凑齐的句子立刻推出去。"""
        if not piece or self._truncated:
            return
        self._buf += piece
        while True:
            parts = _SENTENCE_END.split(self._buf, maxsplit=1)
            if len(parts) < 2:
                break
            sentence, self._buf = parts
            self._emit(sentence)

    def flush(self) -> None:
        """流结束：末句可能没有句末标点，补推一次。"""
        sentence, self._buf = self._buf, ''
        if sentence.strip():
            self._emit(sentence)

    def _emit(self, sentence: str) -> None:
        if not sentence.strip() or self._truncated:
            return
        # 句级护栏：与叙事正文同一套规则（跨句规则由整篇护栏兜底，见 narrative_runner）
        filtered = safety.filter_output(sentence, used_tools=True)
        text = filtered.sanitized if filtered.blocked else sentence
        if filtered.blocked:
            logger.warning('[agent.thinking] 思考句命中规则 {}，已替换', filtered.hit_rules)
        if self._sent + len(text) > self._max_chars:
            self._truncated = True
            logger.warning(
                '[agent.thinking] 思考外发达上限 {} 字符，后续不再推送（本轮正文不受影响）',
                self._max_chars,
            )
            return
        self._sent += len(text)
        self._push(text)
