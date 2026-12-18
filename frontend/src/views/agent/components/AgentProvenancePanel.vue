<!--
  数据依据折叠面板（D175，2026-12-18）。

  为什么要有它：截图里看不出数字来自工具还是模型口述，也无法复核查了什么。
  后端在权威 turn 里下发 tool_calls + related_funds，这里只做展示——
  **不渲染工具返回值原文**（可能含账户/持仓隐私），也不把溯源塞进剪贴板。

  形态沿用 AgentThinkingPanel：默认折叠、真 button + aria-expanded，
  因为「过程」不该抢正文的视觉权重；需要复核的人点开。
  基金 chip 直接复用 productRoute 跳现有详情页，避免再造一套路由拼接。
-->
<template>
  <div class="prov">
    <button
      type="button"
      class="prov__toggle"
      :aria-expanded="open ? 'true' : 'false'"
      @click="toggle"
    >
      <el-icon class="prov__icon" :class="{ 'prov__icon--open': open }">
        <ArrowRight />
      </el-icon>
      <span>{{ open ? "收起数据依据" : "查看数据依据" }}</span>
      <span class="prov__meta">{{ meta }}</span>
    </button>
    <div
      v-show="open"
      class="prov__body"
      role="region"
      aria-label="本轮数据依据"
    >
      <div v-if="value.tool_calls.length" class="prov__group">
        <p class="prov__label">查询记录</p>
        <ol class="prov__list">
          <li v-for="(call, i) in value.tool_calls" :key="i" class="prov__item">
            <span class="prov__tool">{{ call.name }}</span>
            <span v-if="paramText(call)" class="prov__params">{{
              paramText(call)
            }}</span>
            <span
              v-if="call.status && call.status !== 'result'"
              class="prov__status"
            >
              {{ call.status }}
            </span>
          </li>
        </ol>
      </div>
      <div v-if="value.related_funds.length" class="prov__group">
        <p class="prov__label">相关基金</p>
        <div class="prov__funds">
          <button
            v-for="code in value.related_funds"
            :key="code"
            type="button"
            class="prov__fund"
            :aria-label="`查看基金 ${code} 详情`"
            @click="goFund(code)"
          >
            {{ code }}
          </button>
        </div>
      </div>
      <p class="prov__note">未查到的字段不会补数；完整数据见基金详情页。</p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { useRouter } from "vue-router";
import { ArrowRight } from "@element-plus/icons-vue";
import type { AgentProvenance } from "@/api/agent";
import { productRoute } from "@/utils/productIdentity";

defineOptions({ name: "AgentProvenancePanel" });

const props = defineProps<{ value: AgentProvenance }>();
const router = useRouter();
const open = ref(false);

const meta = computed(() => `${props.value.tool_calls.length} 次查询`);

function toggle(): void {
  open.value = !open.value;
}

/** 脱敏后的参数压成一行；参数多时只露前 3 个，面板不抢正文篇幅 */
function paramText(call: AgentProvenance["tool_calls"][number]): string {
  return Object.entries(call.params)
    .slice(0, 3)
    .map(([key, val]) => `${key}=${val}`)
    .join(" · ");
}

function goFund(code: string): void {
  const route = productRoute({ assetType: "fund", symbol: code });
  if (route) void router.push(route);
}
</script>

<style lang="scss" scoped>
.prov {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  width: 100%;
  margin-bottom: var(--space-2);
}

.prov__toggle {
  display: inline-flex;
  gap: 6px;
  align-items: center;
  padding: 4px var(--space-2);
  font-size: var(--text-label);
  color: var(--text-tertiary);
  cursor: pointer;
  background-color: var(--bg-soft);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-pill);

  &:hover {
    color: var(--text-secondary);
    border-color: var(--border-default);
  }

  &:focus-visible {
    outline: var(--focus-ring);
    outline-offset: 2px;
  }
}

.prov__icon {
  transition: transform 0.15s ease;

  &--open {
    transform: rotate(90deg);
  }
}

.prov__meta {
  font-variant-numeric: tabular-nums;
}

.prov__body {
  box-sizing: border-box;
  width: 100%;
  padding: var(--space-2) var(--space-3);
  margin-top: var(--space-2);
  font-size: var(--text-small);
  line-height: 1.7;
  color: var(--text-tertiary);
  overflow-wrap: break-word;
  background-color: var(--bg-subtle);
  border-left: 2px solid var(--border-default);
  border-radius: var(--radius-md);
}

.prov__group + .prov__group {
  margin-top: var(--space-2);
}

.prov__label {
  margin: 0 0 2px;
  font-weight: 600;
  color: var(--text-secondary);
}

.prov__list {
  padding-left: 1.4em;
  margin: 0;
}

.prov__item {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.prov__tool {
  color: var(--text-secondary);
}

.prov__params,
.prov__status {
  font-variant-numeric: tabular-nums;
}

.prov__funds {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.prov__fund {
  padding: 2px var(--space-2);
  font-size: var(--text-small);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
  cursor: pointer;
  background-color: var(--bg-soft);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-pill);

  &:hover {
    color: var(--brand-ink);
    border-color: var(--border-default);
  }

  &:focus-visible {
    outline: var(--focus-ring);
    outline-offset: 2px;
  }
}

.prov__note {
  margin: var(--space-2) 0 0;
}
</style>
