// 只读高亮分段（#4167，对齐 IMA design.md §6）。
//
// 规则：按句切分，只高亮真正承载判断的一句（一段最多 1 处），不高亮纯数据复述、
// 方法说明与口径脚注。只读高亮部分应能拼出结论链，占正文约 10%–20%。
// 返回片段而非 HTML 字符串，由模板渲染 `<mark class="hl">`，杜绝 v-html 注入面。

export interface HighlightSegment {
  text: string;
  highlight: boolean;
}

const CONCLUSION_HINTS = [
  "跑赢",
  "跑输",
  "不显著",
  "显著",
  "区间跨 0",
  "与运气无法区分",
  "暂不跟踪",
  "观察",
  "值得跟踪",
  "失效",
  "仍待",
  "修复",
  "不足以"
];

const SKIP_HINTS = [
  "数据来源",
  "口径",
  "注：",
  "样本",
  "本报告计算",
  "起点 = 1"
];

export function splitHighlight(
  text: string | null | undefined
): HighlightSegment[] {
  const source = (text || "").trim();
  if (!source) return [];
  const sentences = source.match(/[^。；;]+[。；;]?/g) || [source];
  let picked = -1;
  for (let i = 0; i < sentences.length; i += 1) {
    const sentence = sentences[i];
    if (SKIP_HINTS.some(k => sentence.includes(k))) continue;
    if (CONCLUSION_HINTS.some(k => sentence.includes(k))) {
      picked = i;
      break;
    }
  }
  return sentences.map((part, index) => ({
    text: part,
    highlight: index === picked
  }));
}
