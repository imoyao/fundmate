<!--
  ProductNarrativeSection · 产品页「页内解读」（#1356，2026-12-27 用户拍板）。

  ## 与详情页已有数据、与「问这个」的分工
  - 详情页正文是 20+ 个确定性客观区块（「客观参考」徽标）；本卡是**按需触发**的一段
    跨区块关联解读，固定带「AI 生成 · 待核对」徽标，只依据本页客观数据，不预测/归因/
    买卖方向，结果不回写任何客观区块。
  - 自由追问走「继续追问」跳账本精灵页（复用 agentAskQuery），与解读共用同一套
    大模型额度；本卡不提供自由输入框。

  ## 覆盖品类
  基金 / 股票 / 指数 / ETF 全品类（后端 /api/products/narrative/ 同口径）。

  ## 样式约束
  flat CSS（无 &__ 嵌套），圆角按钮消费 var(--radius-button)，不覆写 .el-button。
-->
<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRouter } from "vue-router";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import {
  generateProductNarrative,
  type ProductNarrative
} from "@/api/products";
import { agentAskQuery } from "@/utils/agentAsk";
import type { AgentBlock } from "@/api/agent";

const props = defineProps<{
  symbol: string;
  assetType: "fund" | "stock" | "index" | "etf";
  name?: string;
}>();

const router = useRouter();

const loading = ref(false);
const failed = ref(false);
const narrative = ref<ProductNarrative | null>(null);

const textBlocks = computed(() =>
  (narrative.value?.blocks ?? []).filter(
    (b): b is Extract<AgentBlock, { type: "summary" | "text" | "risk" }> =>
      b.type !== "table"
  )
);
const tableBlocks = computed(() =>
  (narrative.value?.blocks ?? []).filter(
    (b): b is Extract<AgentBlock, { type: "table" }> => b.type === "table"
  )
);

async function generate() {
  if (!props.symbol || loading.value) return;
  loading.value = true;
  failed.value = false;
  narrative.value = null;
  try {
    const res = await generateProductNarrative({
      symbol: props.symbol,
      asset_type: props.assetType
    });
    narrative.value = res.data;
  } catch {
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

/** 换标的时清空上一只的解读，避免把 A 的解读留在 B 的页面上 */
watch(
  () => [props.symbol, props.assetType],
  () => {
    narrative.value = null;
    failed.value = false;
  }
);

function continueAsking() {
  router.push({
    name: "AgentChat",
    query: agentAskQuery({
      symbol: props.symbol,
      name: props.name || props.symbol,
      from: "detail",
      assetType: props.assetType
    })
  });
}
</script>

<template>
  <CardBlock class="product-narrative">
    <SectionHeader title="页内解读">
      <template #action>
        <el-button
          size="small"
          :loading="loading"
          class="product-narrative__trigger"
          @click="generate"
        >
          {{ narrative ? "重新解读" : "生成解读" }}
        </el-button>
      </template>
    </SectionHeader>

    <p v-if="!narrative && !loading && !failed" class="product-narrative__hint">
      仅依据本页已有数据做跨区块关联解读，不构成投资建议。
    </p>
    <p v-else-if="loading" class="product-narrative__hint">正在解读本页数据…</p>
    <p v-else-if="failed" class="product-narrative__hint">
      解读暂不可用，可稍后重试。
    </p>

    <template v-else-if="narrative">
      <div class="product-narrative__label">
        <span>{{ narrative.label }}</span>
        <span class="product-narrative__date">截至 {{ narrative.as_of }}</span>
      </div>

      <template v-if="textBlocks.length || tableBlocks.length">
        <template v-for="(b, i) in textBlocks" :key="'t' + i">
          <p
            class="product-narrative__block"
            :class="'product-narrative__block--' + b.type"
          >
            {{ b.text }}
          </p>
        </template>
        <div
          v-for="(b, i) in tableBlocks"
          :key="'table' + i"
          class="product-narrative__table-wrap"
        >
          <table class="detail-table detail-table--fixed">
            <thead>
              <tr>
                <th v-for="col in b.columns" :key="col.key" scope="col">
                  {{ col.label }}
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(row, ri) in b.rows" :key="ri">
                <td v-for="col in b.columns" :key="col.key">
                  {{ row[col.key] ?? "—" }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>
      <p v-else class="product-narrative__block">{{ narrative.content }}</p>

      <div class="product-narrative__footer">
        <span>由 AI 生成，仅供参考，不构成投资建议</span>
        <el-button
          size="small"
          text
          class="product-narrative__followup"
          @click="continueAsking"
        >
          继续追问 →
        </el-button>
      </div>
    </template>
  </CardBlock>
</template>

<style scoped>
.product-narrative__trigger {
  border-radius: var(--radius-button);
}

.product-narrative__hint {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.product-narrative__label {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: var(--space-3);
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--color-info-ink);
}

.product-narrative__date {
  font-weight: 400;
  color: var(--text-tertiary-ink);
}

.product-narrative__block {
  margin: 0 0 var(--space-2);
  font-size: var(--text-body);
  line-height: 1.7;
  color: var(--text-primary);
}

.product-narrative__block--summary {
  font-weight: 500;
}

.product-narrative__block--risk {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.product-narrative__table-wrap {
  margin-bottom: var(--space-2);
  overflow-x: auto;
}

.product-narrative__footer {
  display: flex;
  gap: var(--space-3);
  align-items: center;
  justify-content: space-between;
  padding-top: var(--space-2);
  margin-top: var(--space-3);
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
  border-top: 1px solid var(--border-subtle);
}

.product-narrative__followup {
  border-radius: var(--radius-button);
}
</style>
