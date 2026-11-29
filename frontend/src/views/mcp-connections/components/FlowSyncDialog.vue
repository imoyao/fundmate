<!--
  流水同步（#3326）：上游成交流水 → 预览行 → 用户勾选 → 落库。

  与「开始对账」的关系：对账只回答「持仓对不对」（不写库），这里才写库。所以
  本对话框永远先给预览、默认只勾「新增」的行 —— 重复行与错误行默认不勾，
  用户要自己确认才导。三种状态的定义与后端一致：

  - 新增（可勾）：上游有，本地没有；
  - 重复（默认不勾）：本地已有同一笔（同指纹，或手工录过的同标的同日同方向近似金额）；
  - 错误（不可勾）：上游操作名未登记映射 / 日期或代码不可解析。

  期初建仓是同一个通道的另一种模式：新账本没有流水时，用上游持仓生成一笔
  `deposit`（份额与成本等于上游，日期取对账日），不是伪造一笔「今天买入」。

  本文件只负责「拉取 → 分页 → 勾选 → 提交」这条链路，表格渲染交给
  FlowPreviewTable（400 行门禁）。
-->
<template>
  <el-dialog
    :model-value="visible"
    title="同步流水"
    width="960px"
    @update:model-value="onVisibleChange"
  >
    <div class="flow-bar">
      <el-radio-group v-model="mode" size="small">
        <el-radio-button value="history">历史流水</el-radio-button>
        <el-radio-button value="opening">期初建仓</el-radio-button>
      </el-radio-group>
      <el-date-picker
        v-if="mode === 'history'"
        v-model="range"
        type="daterange"
        size="small"
        value-format="YYYY-MM-DD"
        start-placeholder="开始日期"
        end-placeholder="结束日期"
        class="flow-range"
      />
      <el-button size="small" :loading="loading" @click="load">
        {{ preview ? "重新拉取" : "拉取流水" }}
      </el-button>
    </div>

    <p class="flow-tip">
      {{ tip }}
    </p>

    <div v-if="preview" class="flow-summary">
      <span>上游 {{ preview.counts.total }} 笔</span>
      <span class="is-new">新增 {{ preview.counts.new }}</span>
      <span class="is-dup">本地已有 {{ preview.counts.duplicate }}</span>
      <span v-if="preview.counts.error" class="is-err">
        无法导入 {{ preview.counts.error }}
      </span>
      <span class="flow-target">→ {{ preview.ledger.name }}</span>
    </div>

    <FlowPreviewTable
      v-if="preview"
      :rows="pageRows"
      :checked="checked"
      @toggle="toggleRow"
      @toggle-page="togglePage"
    />

    <el-pagination
      v-if="pageCount > 1"
      v-model:current-page="page"
      :page-size="PAGE_SIZE"
      :total="preview?.rows.length ?? 0"
      layout="prev, pager, next"
      small
      class="flow-pager"
    />

    <template #footer>
      <el-button @click="close">关闭</el-button>
      <el-button
        type="primary"
        :disabled="!checkedRows.length"
        :loading="committing"
        @click="commit"
      >
        导入 {{ checkedRows.length }} 笔
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import {
  commitMcpFlows,
  previewMcpFlows,
  type McpFlowPreview
} from "@/api/mcp";
import { errorMessageOf } from "@/utils/errorMessage";
import { isMcpAuthError } from "../mcpServices";
import type { FlowTarget, KeyedFlowRow } from "../mcpFlowTypes";
import {
  defaultCheckedKeys,
  keyFlowRows,
  pickedRows,
  togglePageKeys,
  toggleRowKey
} from "../mcpFlowSelection";
import FlowPreviewTable from "./FlowPreviewTable.vue";

defineOptions({ name: "McpFlowSyncDialog" });

const props = defineProps<{
  visible: boolean;
  provider: string;
  account: FlowTarget["account"];
  ledgerId: number;
}>();

const emit = defineEmits<{
  "update:visible": [value: boolean];
  /** 落库完成：父层要刷新持仓/流水（与对账不同，这次账本真的变了） */
  imported: [count: number];
  "auth-error": [provider: string];
}>();

const PAGE_SIZE = 50;

const mode = ref<"history" | "opening">("history");
const range = ref<[string, string] | null>(null);
const loading = ref(false);
const committing = ref(false);
const preview = ref<McpFlowPreview | null>(null);
const checked = ref<Set<string>>(new Set());
const page = ref(1);

const tip = computed(() =>
  mode.value === "opening"
    ? "按期初建仓写入：份额与成本取上游持仓，日期取今天。用于「这个账本还没有任何流水」的场景；已有流水的账本请用历史流水，否则会重复建仓。"
    : "上游成交流水按笔导入。标「本地已有」的是本地已存在同一笔（重复导入会多记，默认不勾）；标「无法导入」的是没见过的操作名或解析不了的日期，需要人工处理。"
);

const keyedRows = computed(() => keyFlowRows(preview.value?.rows ?? []));

const pageRows = computed(() =>
  keyedRows.value.slice((page.value - 1) * PAGE_SIZE, page.value * PAGE_SIZE)
);

const pageCount = computed(() => Math.ceil(keyedRows.value.length / PAGE_SIZE));

const checkedRows = computed(() => pickedRows(keyedRows.value, checked.value));

watch(
  () => props.visible,
  visible => {
    if (!visible) return;
    preview.value = null;
    checked.value = new Set();
    page.value = 1;
  }
);

/** 拉取后重算默认勾选：只勾「新增」，重复行与错误行都留给用户自己确认 */
function resetSelection(rows: McpFlowPreview["rows"]): void {
  checked.value = defaultCheckedKeys(rows);
  page.value = 1;
}

async function load(): Promise<void> {
  loading.value = true;
  try {
    const response = await previewMcpFlows(props.provider, {
      account: { group: props.account.group, id: props.account.id },
      account_name: props.account.name ?? "",
      ledger_id: props.ledgerId,
      mode: mode.value,
      start: range.value?.[0],
      end: range.value?.[1]
    });
    preview.value = response.data;
    resetSelection(response.data?.rows ?? []);
    if (!response.data?.rows.length) {
      ElMessage.info("这段时间没有拉到流水");
    }
  } catch (error) {
    if (isMcpAuthError(error)) emit("auth-error", props.provider);
    ElMessage.error(errorMessageOf(error) || "流水拉取失败，请稍后重试");
  } finally {
    loading.value = false;
  }
}

function toggleRow(row: KeyedFlowRow): void {
  checked.value = toggleRowKey(checked.value, row);
}

/** 本页全选：只影响本页可勾的行，跨页已选的保持 */
function togglePage(value: boolean): void {
  checked.value = togglePageKeys(checked.value, pageRows.value, value);
}

async function commit(): Promise<void> {
  const rows = checkedRows.value;
  if (!rows.length) return;
  committing.value = true;
  try {
    const response = await commitMcpFlows(props.provider, rows);
    const { imported, skipped } = response.data;
    ElMessage.success(
      skipped
        ? `已导入 ${imported} 笔，跳过 ${skipped} 笔（本地已有或重复提交）`
        : `已导入 ${imported} 笔`
    );
    emit("imported", imported);
    // 导入后立刻重拉一次：勾选状态要按新的「本地已有」重算，否则同一批能被点两次
    await load();
  } catch (error) {
    if (isMcpAuthError(error)) emit("auth-error", props.provider);
    ElMessage.error(errorMessageOf(error) || "导入失败，请稍后重试");
  } finally {
    committing.value = false;
  }
}

function onVisibleChange(value: boolean): void {
  if (!value) close();
}

function close(): void {
  emit("update:visible", false);
}
</script>

<style scoped>
.flow-bar {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  margin-bottom: var(--space-2);
}

.flow-range {
  width: 240px;
}

.flow-tip {
  margin: 0 0 var(--space-3);
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-secondary-ink);
}

.flow-summary {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-bottom: var(--space-2);
  font-size: var(--text-label);
  color: var(--text-secondary-ink);
}

.flow-summary .is-new {
  color: var(--color-success);
}

.flow-summary .is-dup {
  color: var(--text-secondary-ink);
}

.flow-summary .is-err {
  color: var(--color-danger);
}

.flow-target {
  margin-left: auto;
}

.flow-pager {
  justify-content: flex-end;
  margin-top: var(--space-2);
}
</style>
