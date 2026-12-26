<!--
  产品详情页页头的「设提醒」入口（源 #3934；#3854 业务键提醒的第一个非提醒中心使用方）。

  ## 三件事

  1. **页头按钮**：已设几条写在按钮上（「设提醒 · 2」），一眼看出跟这个标的有过约定；
  2. **抽屉复用 `AlertRuleDrawer`**（2026-12-22 起，与提醒中心同一套容器与表单）：
     四类规则 + 持有收益率（仅有活跃持仓时可用），阈值校验 / 距现价文案 / 价格精度
     全在 `useAlertRuleEditor` 里，**不写第二套**；
  3. **读写走业务键 API**（`/api/alerts/`、`/api/alerts/target/`）——**不写自选记录**：
     用户在这里设提醒，自选里不该凭空多出一行（#3855 已把「停用持仓自动入自选」关掉，这里同理）。

  ## 为什么从弹窗改成抽屉

  提醒中心点「设置」开的是右侧 560px 抽屉；详情页此前是居中弹窗。两处做的是同一件事、
  渲染同一份字段，却两套壳：关闭语义、脏门禁、窄屏表现各写一遍（详情页的
  `--dialog-width-compact` 在窄屏会被挤成小方块，表单换行更碎）。现在两处都走
  `AlertRuleDrawer` —— 同构的最小代价是**少一套实现**，不是把两份刻意画得像。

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
  <template v-if="variant === 'chips'">
    <div v-if="row && row.has_quote" class="product-alert-presets">
      <span class="product-alert-presets__label">设提醒</span>
      <button
        v-for="preset in ALERT_QUICK_PRESETS"
        :key="preset.key"
        type="button"
        class="product-alert-presets__chip"
        :title="preset.hint"
        :aria-label="`设提醒：${preset.hint}`"
        @click="openWithPreset(preset)"
      >
        {{ preset.label }}
      </button>
    </div>
  </template>
  <el-button
    v-else-if="row && row.has_quote"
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

  <AlertRuleDrawer
    :model-value="visible"
    :row="row"
    :saving="saving"
    :prefill="prefill"
    manageable
    @update:model-value="onVisibleChange"
    @save="onSave"
    @delete-type="onDeleteType"
  />
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import AlertRuleDrawer from "@/views/asset/alert-center/components/AlertRuleDrawer.vue";
import type { AlertRulePrefill } from "@/views/asset/alert-center/composables/useAlertRuleEditor";
import {
  ALERT_QUICK_PRESETS,
  type AlertQuickPreset
} from "./alertQuickPresets";
import {
  ALERT_TYPE_LABELS,
  isFamilyAlertType,
  thresholdText,
  type AlertRuleDraft
} from "@/views/asset/alert-center/alertCenterModel";
import { saveAlertDrafts } from "@/views/asset/alert-center/alertRuleSave";
import {
  applyAlertBatch,
  getAlertTargetFor,
  type WatchlistAlertOverviewRow,
  type WatchlistAlertType
} from "@/api/watchlistAlerts";

defineOptions({ name: "ProductAlertButton" });

const props = withDefaults(
  defineProps<{
    symbol: string;
    market?: string | null;
    venue?: string | null;
    assetType?: string | null;
    displayName?: string | null;
    /** `button` = 页头入口；`chips` = 常用阈值快捷标签（详情页基金资料卡内） */
    variant?: "button" | "chips";
  }>(),
  { variant: "button" }
);

/** 单标的详情：`null` = 还没取到 / 取不到 ⇒ 不渲染入口 */
const row = ref<WatchlistAlertOverviewRow | null>(null);
const loading = ref(false);
const saving = ref(false);
const visible = ref(false);
const prefill = ref<AlertRulePrefill | null>(null);

const activeCount = computed(
  () => row.value?.rules.filter(rule => rule.is_active !== false).length ?? 0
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
  prefill.value = null;
  visible.value = true;
}

function openWithPreset(preset: AlertQuickPreset): void {
  prefill.value = {
    alertType: preset.alertType,
    threshold: preset.threshold
  };
  visible.value = true;
}

/** 抽屉关闭（含 Esc / 点遮罩）：`destroy-on-close` 会重建表单，脏状态随之作废 */
function onVisibleChange(value: boolean): void {
  visible.value = value;
}

async function onSave(drafts: AlertRuleDraft[]): Promise<void> {
  const current = row.value;
  if (!current || !drafts.length) return;
  saving.value = true;
  // 后端把「超配额」等业务原因写在 message 里（429 / error_code 3006）：
  // 一律显示「保存失败」会让用户以为是我们坏了，实际是免费 10 条用完了。
  let failureMessage = "";
  try {
    const result = await saveAlertDrafts({
      item: current.item,
      rules: current.rules,
      drafts,
      effective: current.effective,
      transport: {
        batch: operations =>
          applyAlertBatch(operations).then(
            () => true,
            (e: unknown) => {
              const err = e as { response?: { data?: { message?: string } } };
              failureMessage = err?.response?.data?.message || failureMessage;
              return false;
            }
          )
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

/**
 * 删除单条规则（详情页没有规则列表，删除入口挂在字段行尾）。
 *
 * 确认文案不承诺「家庭默认一定不会接管」：有自有规则生效时，页面拿不到家庭默认的
 * 已保存值（`effective` 被自有规则盖住）——所以幅度类只说「若家庭默认开启则沿用」，
 * 两种情况都成立，不编一个可能相反的具体阈值。
 */
async function onDeleteType(alertType: WatchlistAlertType): Promise<void> {
  const current = row.value;
  const rule = current?.rules.find(item => item.alert_type === alertType);
  if (!current || !rule) return;
  const assetType = (current.item.asset_type ?? "").toLowerCase();
  const line = thresholdText(alertType, rule.threshold_value, assetType);
  const message = isFamilyAlertType(alertType)
    ? `删除后不再单独提醒这只标的；若家庭默认开启，将沿用家庭默认继续提醒。`
    : `删除后不再提醒：${ALERT_TYPE_LABELS[alertType]} ${line}。`;
  try {
    await ElMessageBox.confirm(
      message,
      `删除「${ALERT_TYPE_LABELS[alertType]}」提醒`,
      {
        type: "warning",
        confirmButtonText: "删除",
        cancelButtonText: "取消"
      }
    );
  } catch {
    return;
  }
  saving.value = true;
  try {
    await applyAlertBatch([{ op: "delete", id: rule.id }]);
    await refresh();
    ElMessage.success("提醒已删除");
  } catch {
    ElMessage.error("操作失败，请稍后重试");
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
    prefill.value = null;
    void refresh();
  },
  { immediate: true }
);
</script>

<style scoped>
.product-alert-presets {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
}

.product-alert-presets__label {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.product-alert-presets__chip {
  padding: 2px var(--space-3);
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  line-height: 1.6;
  color: var(--brand-ink);
  cursor: pointer;
  background: var(--brand-100);
  border: 1px solid var(--brand-400);
  border-radius: var(--radius-pill);
  transition:
    background-color 150ms ease,
    border-color 150ms ease;
}

.product-alert-presets__chip:hover {
  background: var(--brand-200);
}

.product-alert-presets__chip:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}
</style>
