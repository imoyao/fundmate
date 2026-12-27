<!-- 名词卡片（#4167，design.md §5.1）：专业名词首次出现给白话解释，4 列栅格。 -->
<template>
  <div class="rgloss">
    <div v-for="item in TERMS" :key="item.term" class="rgloss__card">
      <b>{{ item.term }}</b>
      {{ item.plain }}
    </div>
  </div>
</template>

<script setup lang="ts">
defineOptions({ name: "ReportGlossary" });

const TERMS = [
  {
    term: "比较基准",
    plain:
      "用来回答「不请这位经理、直接买什么会怎样」的参照组合。本页基准按本基金交易日对齐，不补 0。"
  },
  {
    term: "年化 α",
    plain:
      "扣掉市场、成长价值和大小盘三个因子能解释的部分后，剩下的年化超额。它是历史统计，不等于未来能力。"
  },
  {
    term: "t 值",
    plain:
      "衡量 α 是否可能只是运气。一般 t < 2 时，样本不足以把能力和随机波动分开。"
  },
  {
    term: "最大回撤",
    plain:
      "从历史高点跌到随后低点的最深幅度，回答「最难受的时候要忍多少」，不等于未来最大亏损。"
  },
  {
    term: "滚动一年超额",
    plain:
      "每个交易日往前数 252 个交易日，算这段窗口相对基准的累计超额，用来看超额是否稳定。"
  },
  {
    term: "因子暴露 β",
    plain:
      "组合收益对市场、成长价值、小盘大盘三种风格的敏感度。β 越高，风格顺风逆风时被放大得越明显。"
  },
  {
    term: "风格象限",
    plain:
      "按市场涨跌与风格强弱切出的四种环境，格内是月均超额，必须与胜率一起读。"
  },
  {
    term: "收缩区间",
    plain:
      "对样本偏少的 α 做敏感性检验得到的区间。区间跨 0 表示与运气无法区分，不参与结论判定。"
  }
];
</script>

<style lang="scss" scoped>
@use "@/style/breakpoints" as bp;

.rgloss {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-2);
}

.rgloss__card {
  padding: var(--space-3);
  font-size: var(--text-label);
  line-height: 1.65;
  color: var(--text-secondary);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-xs);
}

.rgloss__card b {
  display: block;
  margin-bottom: 2px;
  font-size: var(--text-small);
  color: var(--text-primary);
}

@include bp.below("lg") {
  .rgloss {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
