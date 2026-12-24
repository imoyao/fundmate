---
name: right-business-people-price
version: "1.0.0"
description: >-
  投资三要素优先级总纲：对的生意 > 对的人 > 对的价格，用于逐层排查。
kind: knowledge
risk_tier: low
triggers: ["投资三要素", "对的生意", "好公司好价格", "right business"]
invocation: both
requires_tools: []
allowed_tools: []
composes: []
data_scope: none
body_max_tokens: 2500
runtime: none
entrypoint: null
status: enabled
availability: builtin
entitlement: null
publisher: fundmate
source:
  repo: kangarooking/duan-yongping-skill
  commit: 4498bed1e6e161a00de3c2adf37f42901d0da50c
  path: business-logic/right-business-people-price/SKILL.md
  license: MIT
---
# 投资三要素：对的生意、对的人、对的价格

## 适用场景
需要从整体框架评估一个投资标的、比较多个标的的优先级，或理清「好公司但价格偏高」这类纠结时使用。本框架只提供评估顺序与检查项，不输出操作结论。

## 三要素与优先级
1. 对的生意（最重要）：商业模式，能否长期产生大量净现金流；判断标准是差异化、护城河、定价能力。
2. 对的人（第二重要）：企业文化与管理层，核心看本分、诚信、消费者导向；好的文化在好的生意里才能充分发挥。
3. 对的价格（相对不重要）：时间会降低价格的重要性；只要不是极端贵，好生意 + 好管理层可以长期跟踪观察。
- 思维前提：把上市公司当作非上市公司来看待，去掉股价波动噪音，只看企业本身。

## 自查清单
1. 先看生意：用商业模式检查清单（差异化 → 护城河 → 定价能力）判断；商业模式不过关 → 停止后续评估。
2. 再看人：评估企业文化与管理层是否诚信、是否以消费者为导向；发现诚信或价值观严重问题 → 停止后续评估。
3. 最后看价格：用未来现金流思维做毛估估，不需要精确；关注是否处于极端高估区间。
4. 输出：三个维度各自的明确判断 + 仍存疑的维度 + 需要补充验证的信息。

## 边界（不适用）
- 短线交易 / 投机：时间尺度不匹配。
- 纯套利机会：不需要三要素框架。
- 债券、期货等非股权类资产：逻辑不同。

## 常见误区
- 只看价格不看生意：被便宜价格吸引而忽略商业模式。
- 跳过生意直接看人：因为喜欢管理层而忽略商业模式。
- 追求完美时机：三要素大致满足后仍无限等待。

## 免责声明
本 Skill 仅提供分析框架，不构成投资建议，不预测收益，不给出任何买卖结论；涉及具体持仓或标的时，仅结合工具返回数据做事实陈述。
