<!--
  账本详情页的「数据同步」区块（D140）。

  ## 为什么要在这里再放一个同步入口

  原来同步只有一条路：数据连接页 → 卡片 → 详情抽屉 → 对账页。用户在看某个账户的
  持仓/流水时，想「跟上游对一下」的念头恰恰发生在这里，却要被送到另一个页面重新
  选账户与账本——那正是这次要消灭的绕路。

  ## 为什么只对「已绑定」的账本渲染

  未绑定就没有 provider / 上游账户 id，任何「同步」按钮都无从下手；在每本账上都挂
  一个「去关联」入口，等于把连接页的推广铺满全站。绑定后的入口才是有意义的入口。

  ## 只读契约

  「立即同步」跑的是**对账**（后端 `wrote=false`）：只读上游、在同步记录上留一条
  「上游这么说」的声明，不改本账本的流水与持仓。写数据仍然必须走「同步流水」
  → 勾选 → 提交。
-->
<template>
  <div v-if="bound" class="ledger-sync">
    <SectionHeader id="nav-sync" title="数据同步" :info="INFO">
      <template #action>
        <div class="ledger-sync__actions">
          <el-button
            size="small"
            :loading="running"
            :disabled="running"
            data-action="sync-now"
            @click="syncNow"
          >
            立即同步
          </el-button>
          <el-button size="small" plain @click="goReconcile">
            查看对账结果
          </el-button>
          <el-button size="small" text @click="goImport">同步流水</el-button>
        </div>
      </template>
    </SectionHeader>

    <CardBlock>
      <div class="ledger-sync__source">
        <span class="ledger-sync__provider">{{ data?.provider_name }}</span>
        <el-tag size="small" type="info" round>
          {{ data?.group_label || data?.link?.group }}
        </el-tag>
        <span class="ledger-sync__account">{{
          data?.link?.upstream_account_id
        }}</span>
        <span class="ledger-sync__arrow" aria-hidden="true">→</span>
        <span class="ledger-sync__target">本账本</span>
        <span class="ledger-sync__time">上次同步：{{ lastSyncText }}</span>
      </div>

      <p v-if="errorText" class="ledger-sync__error">
        {{ errorText }}
        <el-button
          v-if="authFailed"
          size="small"
          link
          type="primary"
          @click="goConnections"
        >
          去重新授权
        </el-button>
      </p>

      <div v-if="metrics.length" class="ledger-sync__metrics">
        <div
          v-for="metric in metrics"
          :key="metric.key"
          class="ledger-sync__metric"
          :data-metric="metric.key"
        >
          <span class="ledger-sync__label">{{ metric.label }}</span>
          <MoneyDisplay
            :value="metric.value"
            size="sm"
            :show-sign="metric.signed === true"
          />
        </div>
      </div>
      <p v-else class="ledger-sync__empty">
        还没有同步过。点「立即同步」会从上游拉一次账户汇总与持仓，并把上游的说法
        记进同步记录。
      </p>

      <p v-if="changeText" class="ledger-sync__change">{{ changeText }}</p>

      <div class="ledger-sync__caps">
        <span class="ledger-sync__caps-title">可同步数据</span>
        <span
          v-for="cap in caps.ready"
          :key="cap.key"
          class="ledger-sync__cap"
          :title="cap.detail"
        >
          <IconifyIconOffline icon="ep:circle-check-filled" />
          {{ cap.label }}
        </span>
        <span
          v-for="cap in caps.planned"
          :key="cap.key"
          class="ledger-sync__cap is-planned"
          :title="`${cap.detail}（待接入）`"
        >
          {{ cap.label }} · 待接入
        </span>
      </div>

      <p class="ledger-sync__foot">
        同步只读取上游数据，不会改写本账本的流水与持仓；上游报的总资产随每次同步
        留痕，用来解释「上游总资产」与「本地持仓市值」之间的差。
      </p>
    </CardBlock>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import SectionHeader from "@/components/SectionHeader/index.vue";
import CardBlock from "@/components/CardBlock/index.vue";
import MoneyDisplay from "@/components/MoneyDisplay/index.vue";
import { fetchLedgerSync, type McpLedgerSync } from "@/api/mcp";
import { errorMessageOf } from "@/utils/errorMessage";
import { isMcpAuthError } from "@/views/mcp-connections/mcpServices";
import {
  SyncTaskError,
  useMcpSyncTask
} from "@/views/asset/investment/mcp-reconcile/useMcpSyncTask";
import { entryToQuery } from "@/views/asset/investment/mcpSyncEntry";
import {
  buildSyncMetrics,
  changeTextOf,
  formatSyncMoment,
  splitCapabilities
} from "../ledgerSyncModel";

defineOptions({ name: "LedgerSyncCard" });

const props = defineProps<{
  /** 账本 id；非有限数字时整块不渲染（与页面其他区块同一判据） */
  ledgerId: number | null;
}>();

const INFO =
  "同步只读取上游数据，不改本账本；账户总资产来自上游汇总，与本地流水累加的持仓市值口径不同，所以两者有差额是正常的。";

const router = useRouter();
const data = ref<McpLedgerSync | null>(null);
const running = ref(false);
const errorText = ref("");
const authFailed = ref(false);

const bound = computed(() => data.value?.bound === true);
const statement = computed(() => data.value?.statement ?? null);
const metrics = computed(() => buildSyncMetrics(statement.value));
const caps = computed(() => splitCapabilities(data.value?.capabilities ?? []));
const lastSyncText = computed(() => {
  const at = statement.value?.as_of ?? null;
  return at ? formatSyncMoment(at) : "还没有同步过";
});
const changeText = computed(() => changeTextOf(data.value?.change ?? null));

const { run, stop } = useMcpSyncTask(() => data.value?.link?.provider ?? "");

async function load(): Promise<void> {
  if (!props.ledgerId) {
    data.value = null;
    return;
  }
  try {
    data.value = (await fetchLedgerSync(props.ledgerId)).data;
  } catch {
    // 概况是旁路信息：取不到就整块不渲染，不在账本页弹错（账本本身可能仍然正常）
    data.value = null;
  }
}

async function syncNow(): Promise<void> {
  const target = data.value;
  const link = target?.link;
  if (!target || !link || running.value) return;
  running.value = true;
  errorText.value = "";
  authFailed.value = false;
  try {
    const result = await run({
      accounts: [{ group: link.group, id: link.upstream_account_id }],
      ledger_id: target.ledger.id
    });
    await load();
    // 低置信不是失败：上游与本地差异大（多发生在首次同步或绑错账本），
    // 提示去看对账结果，而不是用绿色成功把人骗过去
    if (result.confidence === "low") {
      ElMessage.warning("已同步，但上下游差异较大，建议查看对账结果");
    } else {
      ElMessage.success("已同步上游账户汇总");
    }
  } catch (error) {
    if (error instanceof SyncTaskError && error.kind === "cancelled") return;
    authFailed.value = isMcpAuthError(error);
    errorText.value = authFailed.value
      ? "连接授权已失效，需要重新授权后再同步。"
      : errorMessageOf(error) || "同步失败，请稍后重试";
  } finally {
    running.value = false;
  }
}

/** 把同一组参数带给对账页 / 流水页，避免用户在新页面重选账户与账本 */
function queryOf(): Record<string, string> | null {
  const current = data.value;
  const link = current?.link;
  if (!current || !link) return null;
  return entryToQuery({
    provider: link.provider,
    account: { group: link.group, id: link.upstream_account_id },
    accountName: "",
    ledgerId: current.ledger.id
  });
}

function goReconcile(): void {
  const query = queryOf();
  if (query) void router.push({ path: "/investment/mcp-reconcile", query });
}

function goImport(): void {
  const query = queryOf();
  if (query) void router.push({ path: "/investment/mcp-import", query });
}

function goConnections(): void {
  void router.push("/settings/mcp-connections");
}

onMounted(load);
watch(() => props.ledgerId, load);
// 离开就停轮询：任务在后端继续，结果不会丢（同对账页的处理）
onBeforeUnmount(stop);
</script>

<style scoped>
.ledger-sync__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}

.ledger-sync__source {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.ledger-sync__provider {
  font-weight: 600;
  color: var(--text-primary);
}

.ledger-sync__account {
  font-variant-numeric: tabular-nums;
}

.ledger-sync__arrow {
  color: var(--text-tertiary-ink);
}

.ledger-sync__time {
  margin-left: auto;
  color: var(--text-tertiary-ink);
}

.ledger-sync__error {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  color: var(--color-warning-ink);
}

.ledger-sync__metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(132px, 1fr));
  gap: var(--space-3);
  padding-top: var(--space-3);
  margin-top: var(--space-3);
  border-top: 1px solid var(--border-light);
}

.ledger-sync__metric {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  min-width: 0;
}

.ledger-sync__label {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.ledger-sync__empty,
.ledger-sync__change,
.ledger-sync__foot {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.ledger-sync__change {
  color: var(--text-secondary);
}

.ledger-sync__caps {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  padding-top: var(--space-3);
  margin-top: var(--space-3);
  border-top: 1px solid var(--border-light);
}

.ledger-sync__caps-title {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.ledger-sync__cap {
  display: inline-flex;
  gap: 4px;
  align-items: center;
  padding: 2px 8px;
  font-size: var(--text-label);
  color: var(--color-success-ink);
  background-color: var(--bg-subtle);
  border-radius: 10px;
}

.ledger-sync__cap.is-planned {
  color: var(--text-tertiary-ink);
}
</style>
