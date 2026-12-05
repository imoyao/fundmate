# -*- coding: utf-8 -*-
"""叙事小节的**增量**切分（块级 SSE 的源头）。

为什么要增量切分：模型一次性吐出整段叙事时，「结论先行」只体现在**文本顺序**上，
用户要等整段收完才看到第一句。要让结论块先到，就得边收增量边切段——收到下一个
【标记】时，说明上一节已经完整，可以先推给前端。

与 ``narrative_blocks.parse_narrative_blocks`` 的分工：
- **这里**（流式侧）：按增量切出「已完整的小节」，用来看时机；
- **那里**（收尾侧）：拿完整文本做权威解析，并拼上行级表格块。
两者共用同一份标记表（``narrative_blocks.SECTION_MARKERS``），口径不各写一遍。

两个坑：
1. **标记会跨增量边界**：模型可能把「【结」和「论】」分两次吐。只认**完整**标记，
   半个标记必须留在缓冲里等下一段——认半个会切出错误的节。
2. **最后一节要等流结束**：只有看到下一个标记才知道上一节结束，故最后一节由
   ``flush()`` 产出（流结束时调用）。
"""

from typing import List, Optional, Tuple

from app.services.ai_recognizer.narrative_blocks import SECTION_MARKERS

# 块类型：与 parse_narrative_blocks 的产出类型同名（前端按 type 渲染）
BLOCK_SUMMARY = 'summary'
BLOCK_TEXT = 'text'
BLOCK_RISK = 'risk'


def block_type(marker: Optional[str]) -> str:
    """小节标记 → 块类型。未知标记与标记前的前导文本都当普通文本块。"""
    if marker == '【结论】':
        return BLOCK_SUMMARY
    if marker == '【风险提示】':
        return BLOCK_RISK
    return BLOCK_TEXT


class SectionSplitter:
    """把增量文本切成小节：``feed`` 吐已完整的节，``flush`` 吐最后一节。

    用法（与叙事轮的流式调用配套）::

        splitter = SectionSplitter()
        for piece in stream:
            for marker, text in splitter.feed(piece):
                push(block_type(marker), text)
        for marker, text in splitter.flush():
            push(block_type(marker), text)
    """

    def __init__(self) -> None:
        self._buf = ''  # 尚未归节的文本（含半个标记）
        self._cur_marker: Optional[str] = None  # 当前节的标记
        self._cur_text = ''  # 当前节已收到的正文

    def feed(self, chunk: str) -> List[Tuple[Optional[str], str]]:
        """喂一段增量，返回**本次可以定稿**的小节列表 [(标记, 正文)]。

        定稿 = 看到了下一个标记（或流结束）。故这里的返回可能为空——那说明这一段
        还没凑够一节。
        """
        if not chunk:
            return []
        self._buf += chunk
        out: List[Tuple[Optional[str], str]] = []
        while True:
            found = self._find_marker(self._buf)
            if found is None:
                break
            pos, marker = found
            self._cur_text += self._buf[:pos]
            self._buf = self._buf[pos + len(marker) :]
            # 遇到新标记 ⇒ 上一节到此为止（首轮 _cur_marker 为 None = 标记前的前导）
            out.append((self._cur_marker, self._cur_text))
            self._cur_marker = marker
            self._cur_text = ''
        return [(m, t) for m, t in out if t.strip() or m]

    def flush(self) -> List[Tuple[Optional[str], str]]:
        """流结束：吐出最后一节（含标记前的残留文本）。"""
        if self._buf:
            self._cur_text += self._buf
            self._buf = ''
        if not self._cur_text.strip() and self._cur_marker is None:
            return []
        out = [(self._cur_marker, self._cur_text)]
        self._cur_marker = None
        self._cur_text = ''
        return out

    @staticmethod
    def _find_marker(buf: str) -> Optional[Tuple[int, str]]:
        """在缓冲里找**最早**的完整标记，返回 (位置, 标记)；没有则 None。

        只认完整标记：半个「【结」不算——认了会把小节切错（见模块注释的坑 1）。
        """
        best: Optional[Tuple[int, str]] = None
        for marker in SECTION_MARKERS:
            pos = buf.find(marker)
            if pos >= 0 and (best is None or pos < best[0]):
                best = (pos, marker)
        return best
