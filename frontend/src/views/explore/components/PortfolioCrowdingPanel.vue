<!-- frontend/src/views/explore/components/PortfolioCrowdingPanel.vue -->
<!--
  「我的持仓拥挤度」明细面板（CNB `#37` / GitHub #967）。

  矩阵卡只给一个加权分位与覆盖率；这里给逐行业明细 + 集中度 + 未覆盖清单。
  口径纪律与后端 portfolio_crowding.py 一一对应：
  - 拥挤度只显示**当前主口径**那一列（综合拥挤度 / 成交额占比分位各一次选一次），
    不把两把尺子并排摆着让人读错；
  - 缺数据画 `—`，**不画成 0%**（0 分位是真实的「极冷」读数）；
  - 覆盖率（已映射 / 有拥挤度）与未覆盖原因原样透出，不给「穿透率」一个孤立数字。
-->
<template>
  <CardBlock class="portfolio-crowding">
    <div class="pc-head">
      <h3 class="pc-title">我的持仓拥挤度</h3>
      <span v-if="data?.as_of" class="pc-date">数据 {{ data.as_of }}</span>
    </div>

    <p v-if="!data" class="pc-empty">
      登录后按你的真实持仓现算（匿名 / 无持仓时没有读数）。
    </p>

    <template v-else>
      <div class="pc-summary">
        <div class="pc-stat">
          <span class="pc-stat__label">加权拥挤度</span>
          <span class="pc-stat__value">
            {{
              data.crowding?.value != null
                ? data.crowding.value.toFixed(1)
                : "—"
            }}
          </span>
          <span v-if="data.crowding?.basis_label" class="pc-stat__note">
            口径：{{ data.crowding.basis_label }}
          </span>
        </div>
        <div class="pc-stat">
          <span class="pc-stat__label">行业集中度</span>
          <span class="pc-stat__value">
            {{ data.concentration ? data.concentration.hhi.toFixed(3) : "—" }}
          </span>
          <span v-if="data.concentration" class="pc-stat__note">
            最高 {{ data.concentration.top_industry }}
            {{ (data.concentration.top_share * 100).toFixed(1) }}%
          </span>
        </div>
        <div class="pc-stat">
          <span class="pc-stat__label">已映射</span>
          <span class="pc-stat__value">
            {{ (data.mapped_ratio * 100).toFixed(1) }}%
          </span>
          <span class="pc-stat__note">
            有拥挤度
            {{ ((data.crowding?.covered_ratio ?? 0) * 100).toFixed(1) }}%
          </span>
        </div>
      </div>

      <p v-if="data.crowding?.note" class="pc-note">
        {{ data.crowding.note }}
      </p>

      <ul v-if="data.industries.length" class="pc-industries">
        <li
          v-for="industry in data.industries"
          :key="industry.code"
          class="pc-industry"
        >
          <span class="pc-industry__name">{{ industry.name }}</span>
          <span class="pc-industry__share">
            {{ (industry.share * 100).toFixed(1) }}%
          </span>
          <CrowdingMetricCell :value="industry.crowding" />
        </li>
      </ul>
      <p v-else class="pc-empty">没有可归到申万一级行业（sw1）的持仓。</p>

      <div v-if="data.gaps.length" class="pc-gaps">
        <span class="pc-gaps__title"
          >未覆盖 {{ data.gaps.length }} 项（不是 0，是算不到）</span
        >
        <ul>
          <li v-for="gap in data.gaps.slice(0, GAP_LIMIT)" :key="gap.symbol">
            {{ gap.name || gap.symbol }} · {{ gap.reason_label }} ·
            {{ gap.value_cny.toFixed(2) }} 元
          </li>
        </ul>
      </div>

      <p v-for="(note, i) in data.notes" :key="i" class="pc-note">
        {{ note }}
      </p>
    </template>
  </CardBlock>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import {
  getPortfolioCrowding,
  type PortfolioCrowding
} from "@/api/thermometers";
import CrowdingMetricCell from "./detail/CrowdingMetricCell.vue";

const GAP_LIMIT = 8;

const data = ref<PortfolioCrowding | null>(null);

onMounted(async () => {
  try {
    const res = await getPortfolioCrowding();
    data.value = res.data ?? null;
  } catch (error) {
    console.warn("获取持仓拥挤度失败:", error);
  }
});
</script>

<style lang="scss" scoped>
.portfolio-crowding {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.pc-head {
  display: flex;
  gap: 8px;
  align-items: baseline;
  justify-content: space-between;
}

.pc-title {
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.pc-date {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.pc-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
}

.pc-stat {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.pc-stat__label {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.pc-stat__value {
  font-family: var(--font-mono);
  font-size: var(--text-body);
  color: var(--text-primary);
}

.pc-industries {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 0;
  margin: 0;
  list-style: none;
}

.pc-industry {
  display: grid;
  grid-template-columns: 1fr 64px 140px;
  gap: 8px;
  align-items: center;
  font-size: var(--text-label);
}

.pc-industry__name {
  color: var(--text-primary);
}

.pc-industry__share {
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
  text-align: right;
}

.pc-stat__note,
.pc-note,
.pc-empty,
.pc-gaps__title {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.pc-gaps ul {
  padding-left: 16px;
  margin: 4px 0 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
}
</style>
