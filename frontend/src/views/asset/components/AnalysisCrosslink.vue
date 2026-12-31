<!--
  复盘页跨页指路条（#3840）。

  只做导航渲染，不取数、不下发作用域：
  - 资产总览 → /panorama（结构拆解在那边，#2150 删掉重复四块后的可见交代）
  - 策略配置 → /asset/strategies（无 query；复盘页无单一标的焦点，带 symbol 等于编造定位上下文）

  为什么不带深链参数：策略配置的 ?symbol=&strategy=（#3557）服务于「从一条具体消息跳到一条具体信号」。
  复盘页的下钻对象是「一段时间 / 一个账户 / 一个组合」，不是一只标的。入口只告诉用户去哪里、那边口径是什么。

  按钮走 28px 描边胶囊（design.md「小尺寸胶囊按钮」语言，同 RoadCardFooter .road-op）：
  --radius-pill + --border-default 描边 + hover 升品牌色，不用裸文字按钮（反馈「不像按钮、不统一」）。

  文案只做导航，不留解释句（2026-12-31，owner 反馈「太啰嗦、AI 味」；design.md「先删，再重排」）：
  「诊断是家庭级口径，配比可按组合切换」在策略配置页卡外注记里已写一遍（strategy-config.spec.ts 钉着），
  「结构区只放表现归因那几面」由区块标题自证——写在这里是同一句话入两次界面。
-->
<script setup lang="ts">
import { useRouter } from "vue-router";

const router = useRouter();

function goPanorama() {
  router.push("/panorama");
}

function goStrategies() {
  router.push("/asset/strategies");
}
</script>

<template>
  <p class="analysis-crosslink">
    大类构成、账户拆解
    <button type="button" class="crosslink-pill" @click="goPanorama">
      资产总览
    </button>
    <span class="crosslink-sep" aria-hidden="true">·</span>
    策略诊断、目标配比
    <button type="button" class="crosslink-pill" @click="goStrategies">
      策略配置
    </button>
  </p>
</template>

<style lang="scss" scoped>
.analysis-crosslink {
  display: flex;
  flex-wrap: wrap;
  gap: 2px;
  align-items: center;
  margin-top: calc(var(--space-section) * -1 + 8px);
  font-size: var(--el-font-size-small);
  color: var(--text-tertiary-ink);
}

.crosslink-sep {
  color: var(--text-tertiary);
}

/* 28px 描边胶囊：与 RoadCardFooter / FilterGroupActions 同一语言。
   裸文字按钮读不出「按钮」，被反馈「不像胶囊、和其他页面不统一」。 */
.crosslink-pill {
  display: inline-flex;
  gap: 4px;
  align-items: center;
  height: 28px;
  padding: 0 10px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  background-color: transparent;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
  transition:
    color 0.15s ease,
    background-color 0.15s ease,
    border-color 0.15s ease;

  &:hover {
    color: var(--brand-700);
    background: var(--brand-100);
    border-color: var(--brand-400);
  }

  &:focus-visible {
    outline: 2px solid var(--brand-700);
    outline-offset: 2px;
  }
}
</style>
