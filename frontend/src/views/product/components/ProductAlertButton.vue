<!--
  产品详情页页头的「设提醒」入口（源 #3934；#3854 业务键提醒的第一个非提醒中心使用方）。

  ## 三件事

  1. **页头按钮**：已设几条写在按钮上（「设提醒 · 2」），一眼看出跟这个标的有过约定；
  2. **弹窗复用 `AlertRuleEditor`**：四类规则 + 持有收益率（仅有活跃持仓时可用），
     阈值校验 / 距现价文案 / 价格精度全在 `useAlertRuleEditor` 里，**不写第二套**；
  3. **读写走业务键 API**（`/api/alerts/`、`/api/alerts/target/`）——**不写自选记录**：
     用户在这里设提醒，自选里不该凭空多出一行（#3855 已把「停用持仓自动入自选」关掉，这里同理）。

  ## 为什么按钮要等一次 target 详情才出现

  无行情品类（指数 / 经理 / 投顾组合）后端 `upsert_alert` 会 422 拒绝建规则。
  与其让用户点了才报错，不如**不渲染入口**。判据是后端下发的 `has_quote`
  （`services/alerts/quotes.has_quote`），前端**不抄一份品类清单**——那份清单
  改一次这里就漂一次，而它漂了不会让任何测试变红。

  ## 为什么挂载时就取一次，而不是点开才取

  按钮上要写「已设几条」，只能在挂载时知道。取不到（未登录 / 网络异常）就
  **整个控件不渲染**：给一个点下去必然报错的按钮，比没有入口更糟
  （与 `ProductWatchToggle` 的「未知态不渲染」同一取舍）。
-->
<template>
  <el-button
    v-if="row && row.has_quote"
    size="small"
    text
    class="product-alert-btn"
    :style="{
      color: activeCount ? 'var(--brand-ink)' : 'var(--text-secondary)'
    }"
    :loading="loading"
    @click="open"
  >
    <IconifyIconOffline icon="ep:bell" class="mr-1" />
    设提醒<template v-if="activeCount"> · {{ activeCount }}</template>
  </el-button>

  <el-dialog
    v-model="visible"
    :title="dialogTitle"
    :width="'var(--dialog-width-compact)'"
    append-to-body
  >
    <AlertRuleEditor v-if="row" :row="row" :saving="saving" @save="onSave" />
    <p v-if="row && !activeCount" class="product-alert-note">
      不加入自选也能设提醒。
    </p>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import AlertRuleEditor from "@/views/asset/alert-center/components/AlertRuleEditor.vue";
import type { AlertRuleDraft } from "@/views/asset/alert-center/alertCenterModel";
import { saveAlertDrafts } from "@/views/asset/alert-center/alertRuleSave";
import {
  getAlertTargetFor,
  patchAlert,
  upsertAlert,
  type WatchlistAlertOverviewRow
} from "@/api/watchlistAlerts";

defineOptions({ name: "ProductAlertButton" });

const props = defineProps<{
  symbol: string;
  market?: string | null;
  venue?: string | null;
  assetType?: string | null;
  displayName?: string | null;
}>();

/** 单标的详情：`null` = 还没取到 / 取不到 ⇒ 不渲染入口 */
const row = ref<WatchlistAlertOverviewRow | null>(null);
const loading = ref(false);
const saving = ref(false);
const visible = ref(false);

const activeCount = computed(
  () => row.value?.rules.filter(rule => rule.is_active !== false).length ?? 0
);

const dialogTitle = computed(() =>
  props.displayName ? `提醒 · ${props.displayName}` : "设置提醒"
);

async function refresh(): Promise<void> {
  const symbol = props.symbol;
  if (!symbol) {
    row.value = null;
    return;
  }
  loading.value = true;
  try {
    const { data } = await getAlertTargetFor({
      symbol,
      market: props.market ?? undefined,
      venue: props.venue ?? undefined,
      asset_type: props.assetType ?? undefined
    });
    // 慢响应：产品已切走，丢弃（与 ProductWatchToggle.loadItem 同一处理）
    if (symbol !== props.symbol) return;
    row.value = data;
  } catch {
    if (symbol === props.symbol) row.value = null;
  } finally {
    if (symbol === props.symbol) loading.value = false;
  }
}

function open(): void {
  visible.value = true;
}

async function onSave(drafts: AlertRuleDraft[]): Promise<void> {
  const current = row.value;
  if (!current || !drafts.length) return;
  saving.value = true;
  // 后端把「超配额」等业务原因写在 message 里（429 / error_code 3006）：
  // 一律显示「保存失败」会让用户以为是我们坏了，实际是免费 10 条用完了。
  let failureMessage = "";
  const toBool = (p: Promise<unknown>) =>
    p.then(
      () => true,
      (e: unknown) => {
        const err = e as { response?: { data?: { message?: string } } };
        failureMessage = err?.response?.data?.message || failureMessage;
        return false;
      }
    );
  try {
    const result = await saveAlertDrafts({
      item: current.item,
      rules: current.rules,
      drafts,
      effective: current.effective,
      transport: {
        upsert: (item, alertType, threshold, isActive, stepPct) =>
          toBool(
            upsertAlert({
              symbol: item.symbol,
              market: item.market ?? undefined,
              venue: item.venue ?? undefined,
              asset_type: item.asset_type ?? undefined,
              alert_type: alertType,
              threshold_value: threshold,
              is_active: isActive,
              ...(stepPct == null ? {} : { step_pct: stepPct })
            })
          ),
        setActive: (alertId, isActive) =>
          toBool(patchAlert(alertId, { is_active: isActive }))
      }
    });
    if (!result.ok) {
      ElMessage[result.failure === "invalid-threshold" ? "warning" : "error"](
        result.failure === "invalid-threshold"
          ? "请填写有效的阈值"
          : failureMessage || "保存失败，请稍后重试"
      );
      return;
    }
    await refresh();
    visible.value = false;
    ElMessage.success("提醒已保存");
  } finally {
    saving.value = false;
  }
}

// 立即取一次：按钮上的条数依赖它。同一路由下换标的（详情页 keep-alive）也要重取，
// 否则会拿上一个标的的规则渲染——而「已设 2 条」挂错标的是纯粹的假信息。
watch(
  () => [props.symbol, props.market, props.venue, props.assetType],
  () => {
    visible.value = false;
    void refresh();
  },
  { immediate: true }
);
</script>

<style scoped>
.product-alert-note {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
