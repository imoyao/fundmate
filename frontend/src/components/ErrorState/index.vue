<!--
  ErrorState · 通用错误态 / 空态块

  收敛全仓「加载失败 / 无数据」两种整块态：错误态给「重试」，空态不给
  （没有可重试的动作）。两态共用同一套居中排版，只允许图标与重试按钮不同。
  历史背景：此前叫 `AggregationStateBlock`，语义绑死在聚合视图；#3857 把它
  提升为全仓通用件，聚合页与组合 / 盘点 / 快捷账户 / 产品详情四处失败态共用。

  判据（design.md · 健壮 / Voice「错误提示=描述问题+给下一步」）：
  - message 必须描述问题，hint 给出下一步；禁止把错误态写成空态。
  - 全部语义令牌，暗色自动生效；不硬编码颜色。
  - 错误态的重试按钮 type=primary plain（与聚合页既有观感一致）。
-->
<script setup lang="ts">
import { computed } from "vue";
import { IconifyIconOffline } from "@/components/ReIcon";

defineOptions({ name: "ErrorState" });

const props = withDefaults(
  defineProps<{
    /** error = 请求失败（带重试）；empty = 确实无数据 */
    kind?: "error" | "empty";
    /** 描述问题（必填） */
    message: string;
    /** 下一步指引（可选） */
    hint?: string;
  }>(),
  { kind: "empty", hint: "" }
);

const emit = defineEmits<{ retry: [] }>();

const icon = computed(() => (props.kind === "error" ? "ep:warning" : "ep:box"));
</script>

<template>
  <div class="error-state">
    <IconifyIconOffline :icon="icon" class="error-state__icon" />
    <p class="error-state__text">{{ message }}</p>
    <p v-if="hint" class="error-state__hint">{{ hint }}</p>
    <el-button
      v-if="kind === 'error'"
      type="primary"
      plain
      @click="emit('retry')"
    >
      重试
    </el-button>
  </div>
</template>

<style scoped>
.error-state {
  display: flex;
  flex-direction: column;
  gap: 12px;
  align-items: center;
  padding: 60px 20px;
  text-align: center;
}

.error-state__icon {
  font-size: var(--text-display-lg);
  opacity: 0.3;
}

.error-state__text {
  font-size: var(--text-body);
  color: var(--text-secondary);
}

.error-state__hint {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
