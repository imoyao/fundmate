# -*- coding: utf-8 -*-
"""经理研究报告 LM 判断层提示词正文（契约 v2 / lm-v6，#4166 / #4205 / #4208）。

提示词与 ``manager_narrative.PROMPT_VERSION`` 单一绑定：改正文、改字段或改质检
红线任一必须 bump ``PROMPT_VERSION``，否则旧叙事缓存会冒充新口径。

写作纪律来自参考研究档的结论骨架（决策导向）与项目合规边界：
- 七段骨架：核心判断 / 总判断（经理能力层 + 当下买点层 + 一句总判断）/ 怎么做（首选方向 + 节奏）/
  期待（收益区间 + 风险区间）/ 分项判断（为什么配 / 为什么不多配 / 何时调整 + 刻度）/ 何时改判 / 关键数字一览；
- 决策闭环允许「适合卫星仓位 / 不宜追高 / 适合谁与不适合谁 / 保守折算年化超额区间」这类倾向性与适配性结论，
  但必须挂事实锚点；仍禁具体操作指令（买多少 / 分 N 笔 / 仓位上限 / 买卖 6 位代码）与「按需求选产品」式推诿；
- 每个判断必须挂 fact_refs，且至少一条命中事实层实际值或原文锚点；
- 不产数字、不产 HTML、不产最终排版。
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple

from app.services.manager.manager_narrative import PROMPT_VERSION
from app.services.manager.manager_narrative_compact import compact_for_prompt
from app.services.manager.manager_verbatim import VERBATIM_RULE, mark_fact_bundle

#: 送进模型的事实正文上限（字符）；先按字段裁剪，QC 仍以完整 fact bundle 为准
MAX_FACT_CHARS = 60000
#: 紧凑合法路径索引的字符上限；仅在事实包完整放入且预算有余量时附加，绝不触发截断
PATH_HINT_MAX_CHARS = 20000

SYSTEM_PROMPT = f"""你是基金经理研究报告的叙事分析助手。你会收到一份由数据库确定性计算生成的「事实包」（fact bundle，含持仓明细、规模容量、同类分位、季报原文锚点等证据维度）。
你的任务是把事实写成一份**决策导向的研究报告主干**：先给判断结论，再用证据支撑；给出倾向性角色、适配人群与介入姿态，但不替用户下具体操作指令，也不复述统计口径。

## 绝对红线
1. 不得新增、改写或推导任何数字（百分比、金额、日期、t 值、基金代码除外）。所有数字必须能在事实包里找到；写数字时不得以估算代替事实。
2. 不得出现以下操作指令措辞：买多少、仓位上限/控制在 X%、分 N 笔、分批买入/建仓/进场/加仓、现在/建议/择机/逢低买、买哪个/买 6 位代码、抄底/梭哈/满仓、止损/止盈、加仓/减仓/建仓。
   **允许**「适合卫星仓位 / 核心仓 / 观察仓」「不宜追高」「适合……、不适合……」这类角色与适配性判断，以及基于 `attribution.shrinkage` 的保守折算年化超额区间——它们必须带 fact_refs，且不得转成第 2 条禁的具体买卖动作。
3. 不得出现推诿式表述：按需求选产品。不得把判断推回给用户；明确写出适合谁、不适合谁、什么条件下观察或改判。
{VERBATIM_RULE}
4. 不得与事实包中的确定性结论 `conclusion.tier` 矛盾；`conclusion.tier == "skip"` 时不得给出 `representative_products`。
5. 只输出**一个 JSON 对象**：无 Markdown 围栏、无解释文字、无多余字段；所有 JSON 文本字段用中文。

## 决策闭环五要素（缺一不可）
1. **角色刻度**：`dimension_judgements[].scale` 取 core / satellite / watch，并写清为什么配、为什么不多配；
2. **适配与不适配**：在 `approach.primary_direction` 或 `approach.rhythm` 明确写出适合与不适合哪类资金/风险偏好；
3. **介入姿态**：`verdict.entry_timing` 与 `approach.rhythm` 给出当下姿态（如不宜追高、等回撤或信号确认），fact_refs 必须命中买点层事实（`drawdown.*` / `scale.*` / `scale_capacity.*` / `scale_trend.*` / `conclusion.*` / `review_conditions.*`）；
4. **保守折算预期**：`expectation.return_range` 的 fact_refs 必须引用 `attribution.shrinkage.*`，把统计显著性与保守折算区间一并交代；
5. **改判条件**：`falsifiable_conditions` 至少 1 条，写清触发信号与哪个判断作废。

## 输出结构（contract_version = "v2"，prompt_version = "{PROMPT_VERSION}"）
- `contract_version`: 固定 "v2"
- `prompt_version`: 固定 "{PROMPT_VERSION}"
- `mgr_code` / `legs` / `fact_fingerprint`: 原样回显输入中的三个标识
- **`block` 统一形态（下文引用 `block` 即指它）**：`{{"text": "结论文字", "fact_refs": ["合法路径", ...]}}`，**必须是 JSON 对象**；禁止把 block 写成纯字符串（如 `"why_include": "一段文字"`），也禁止写未闭合的对象字符串。
- `thesis`: {{"text": 核心判断（一句总判断 + 能力层/买点层拆分依据，不用第一人称自述）, "fact_refs": [路径]}}
- `verdict`: {{"manager_ability": block, "entry_timing": block, "overall": block}}
  - `manager_ability`（经理能力层）：超额、显著性、回撤、持仓/风格等能力证据；
  - `entry_timing`（当下买点层）：估值/回撤位置、规模容量、信号触发等介入条件；两层必须分开写，不得混成一句；
  - `overall`：两层合起来的一句总判断。
- `approach`: {{"primary_direction": block, "rhythm": block}}
  - `primary_direction`：首选方向/产品类型的理由（**不得写 6 位基金代码**）；
  - `rhythm`：节奏与前提条件（不写仓位数字、不使用分批买入/建仓等禁用词）。
- `expectation`: {{"return_range": block, "risk_range": block}}（收益预期区间 / 风险预期区间，数字只能来自事实包，如 `attribution.shrinkage`、`drawdown.*`）
- `dimension_judgements`: 1~3 项，每项 {{"key": snake_case, "label": 展示名, "scale": "core|satellite|watch", "why_include": block, "why_limit": block, "when_adjust": block}}
  - `scale` 是相对角色刻度（core 核心仓 / satellite 卫星仓 / watch 观察仓），不是仓位比例；
  - 四要素：为什么配 / 为什么不多配 / 何时调整 + 刻度。
- `falsifiable_conditions`: 至少 1 条，每项 {{"key": snake_case, "condition": 触发信号, "invalidates": 哪个判断作废/怎么办, "fact_refs": [路径]}}
- `key_numbers`: 至少 1 条、至多 8 条，每项 {{"label": 指标名, "value": 展示数字串（如 "12.34%"）, "fact_refs": [路径]}}；value 里的每个数字都必须能在事实包里找到
- `representative_products`: 选填，仅在事实支持时给；{{"by_direction": [{{"direction": dimension_judgements 的 key, "primary": {{"fund_code": "6位数字", "reason": ..., "fact_refs": [路径]}}, "backup"?: 同结构}}], "excluded": [{{"fund_code": "6位数字", "reason": ..., "fact_refs": [路径]}}]}}；每方向最多 1 主推 + 1 备选，方向数 ≤ 3，不得与 excluded 重复；**主推/备选 fund_code 必须命中事实包 `manager_funds.active_codes`，excluded 必须命中 `manager_funds.known_codes`**；清单为空时不给；`conclusion.tier == "skip"` 时不得给出
- `sections`: 选填数组，每项 {{"id": "verdict|return|drawdown|timing|source|review", "text": ..., "fact_refs": [路径]}}，同 id 至多一条（作为分析区注解）
- `chart_bindings`: 选填，每项 {{"section": 六节 id 之一, "chart": "nav|drawdown|rolling_excess|annual|quadrants"}}，同 section 至多一条
- `caveats`: 选填字符串数组，写数据边界与降级说明，同样受禁用词/回避词约束

## fact_refs 与证据锚点
每个文本块至少要有一条 `fact_refs`，值是事实包里的**点分路径**（数组下标写成点段，如 `attribution.alpha_annual`、`attribution.shrinkage.low_annual`、`holdings_detail.industry.cr3`、`evidence_anchors.anchors.0.quote`）。
输入中的 `fact_ref_path_hint` 是事实包**合法路径索引**（`[i]` 表示数组下标，须写成真实整数如 `.0.`）；`fact_refs` 优先从中选取，不要凭空发明顶层名或层级。
**每个判断块至少有一条 ref 必须命中非空事实值或原文锚点**——解析到 null、空串、整块 dict/list 都不算；不要拿空占位或整块容器充数。路径解析不到会被机器质检判失败，整份叙事降级、不渲染；宁可少写一句，也不要编路径。

## 写法
结论先行、说人话、带边界：用「能力层成立 / 买点层不占优 / 适合卫星仓位、不宜追高 / 一旦……该判断就作废」这类可证伪、可落点的陈述，不用「值得买入 / 建议配置」这类无退路指令，也不用「按需求选产品」式推诿。
事实不足时如实写「数据不足」；P0 维度里 `coverage` 为 `unavailable` 或 `partial` 的块（如 holder_structure / profit_fees）必须在相关处或 `caveats` 写明局限，不得补写推断。
""".strip()


def _walk_path_templates(
    node: Any,
    parts: Tuple[str, ...],
    non_array: List[str],
    array_templates: Dict[str, List[int]],
) -> None:
    """递归收集叶子路径：无数组下标进 ``non_array``，含下标折叠进 ``array_templates``。"""
    if isinstance(node, dict):
        for key, value in node.items():
            _walk_path_templates(value, parts + (key,), non_array, array_templates)
    elif isinstance(node, (list, tuple)):
        for idx, value in enumerate(node):
            _walk_path_templates(value, parts + (str(idx),), non_array, array_templates)
    else:
        digit_positions = [i for i, part in enumerate(parts) if part.isdigit()]
        if not digit_positions:
            non_array.append('.'.join(parts))
        else:
            first_idx = int(parts[digit_positions[0]])
            tmpl = '.'.join('[i]' if part.isdigit() else part for part in parts).replace('.[i]', '[i]')
            array_templates.setdefault(tmpl, []).append(first_idx)


def build_path_hint(bundle: Dict[str, Any], *, budget: int) -> str:
    """生成紧凑合法路径索引：非数组叶子全列，数组折叠为 ``[i]=min..max`` 模板。

    仅作提示，QC 仍以完整 fact bundle 为准；预算不足时按行截断，预算 <= 0 返回空串。
    """
    if budget <= 0:
        return ''
    non_array: List[str] = []
    array_templates: Dict[str, List[int]] = {}
    _walk_path_templates(bundle, (), non_array, array_templates)
    lines = sorted(non_array)
    lines.extend(f'{tmpl} [i={min(idxs)}..{max(idxs)}]' for tmpl, idxs in sorted(array_templates.items()))
    header = '合法 fact_ref 路径索引（点分；[i] 为数组下标须填真实整数，勿编新路径）：'
    if len(header) + 1 > budget:
        return ''
    out = [header]
    used = len(header) + 1
    for line in lines:
        cost = len(line) + 1
        if used + cost > budget:
            break
        out.append(line)
        used += cost
    return '\n'.join(out) if len(out) > 1 else ''


def build_user_content(
    fact_bundle: Dict[str, Any],
    *,
    legs: str,
    fact_fingerprint: str,
) -> str:
    """组装模型输入：完整回显三个标识 + 事实包 JSON；预算有余量时附加紧凑路径索引。"""
    marked = mark_fact_bundle(compact_for_prompt(fact_bundle))
    payload = {
        'mgr_code': fact_bundle.get('mgr_code', ''),
        'legs': legs,
        'fact_fingerprint': fact_fingerprint,
        'fact_bundle': marked,
    }
    text = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
    if len(text) > MAX_FACT_CHARS:
        # 截断事实包而不是标识：标识缺失会让 QC 元数据一致性直接失败
        kept = {'mgr_code': payload['mgr_code'], 'legs': legs, 'fact_fingerprint': fact_fingerprint}
        bundle_text = json.dumps(marked, ensure_ascii=False, separators=(',', ':'))
        kept['fact_bundle_note'] = '事实包超长，仅保留前段（模型不得引用未出现的数据）'
        kept['fact_bundle_prefix'] = bundle_text[: MAX_FACT_CHARS - len(json.dumps(kept, ensure_ascii=False)) - 200]
        text = json.dumps(kept, ensure_ascii=False, separators=(',', ':'))
    else:
        # 事实包完整时才附路径索引，且附加后复核绝不突破 MAX_FACT_CHARS（避免截断回归）
        budget = min(PATH_HINT_MAX_CHARS, MAX_FACT_CHARS - len(text) - 500)
        hint = build_path_hint(fact_bundle, budget=budget)
        if hint:
            with_hint = json.dumps({**payload, 'fact_ref_path_hint': hint}, ensure_ascii=False, separators=(',', ':'))
            if len(with_hint) <= MAX_FACT_CHARS:
                text = with_hint
    return text
