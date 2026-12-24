<script setup lang="ts">
/**
 * 错误行补录提示条（设计 docs/design/error-row-prefill.md §5）。
 *
 * 视觉壳走全站共享 `SoftBanner`（#2716 / docs/spec/soft-banner.md）——
 * 不自绘 flex+border+radius：守卫 guard_soft_banner 会拦「自绘柔性提示条壳」。
 * 本组件只负责业务内容：上游操作名 / 错误原因 / 请核对 / 清除按钮。
 *
 * variant=info → SoftBanner 自动给 role="status"（礼貌播报，不打断）。
 * 「请核对」短语用 warning-ink 强调，不整条染黄（用户读成「有错」会不敢用）。
 */
import SoftBanner from "@/components/SoftBanner/index.vue";
import type { ErrorRowPrefill } from "@/views/asset/investment/mcp-import/components/errorPrefill";
import { filledFieldCount } from "@/views/asset/investment/mcp-import/components/errorPrefill";

defineProps<{ data: ErrorRowPrefill }>();
const emit = defineEmits<{ clear: [] }>();
</script>

<template>
  <SoftBanner class="error-prefill-banner" variant="info" icon="ep:import">
    <template v-if="data.source === 'reconcile'">
      <p class="epb-title">从对账中心补记买入流水</p>
      <p class="epb-hint">
        已带出账户与产品，<strong>填写金额和日期后提交即可</strong>
      </p>
    </template>
    <template v-else>
      <p class="epb-title">
        从连接器补录<span v-if="data.opName">：{{ data.opName }}</span>
      </p>
      <p v-if="data.error" class="epb-reason">{{ data.error }}</p>
      <p class="epb-hint">
        已填 {{ filledFieldCount(data) }} 项上游数据，
        <strong>请逐项核对后再记账</strong>；操作类型请自行选择
      </p>
    </template>
    <el-button plain class="epb-clear" @click="emit('clear')">
      清除预填
    </el-button>
  </SoftBanner>
</template>

<style scoped>
.epb-title {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.epb-reason {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
  overflow-wrap: anywhere;
}

.epb-hint {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.epb-hint strong {
  font-weight: 600;
  color: var(--color-warning-ink);
}
</style>
