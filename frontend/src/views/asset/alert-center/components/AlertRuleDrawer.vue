<!--
  单只标的的规则抽屉（源 CNB #1877，P1「设置从内联展开改成抽屉」）。

  用户原话：「设置这块……现在是下拉去配置的……完全可以把这个做成一个抽屉」
  「和自选页面的那个子的空间进行一个相当于共用了」。

  为什么是抽屉而不是内联展开：规则表单有 7 类阈值（到价×2 / 幅度×3 / 持有收益率×2），
  内联展开会把一张卡撑到 400px+ 高、列表就扫不动了；抽屉让列表保持稳定，
  且与自选速览抽屉（`ProductDrawer`）同一套容器语言（右侧、`destroy-on-close`、
  关闭入口只留右上角 ×，见 design.md）。

  宽度 560px 是「字段组」档（`--drawer-width` 720px 留给带表格的详情抽屉）；
  抽屉里不放业务状态：行数据由页面传进来，保存后页面重拉 overview（单一取数口）。
-->
<script setup lang="ts">
import { computed } from "vue";
import type {
  WatchlistAlertOverviewRow,
  WatchlistAlertType
} from "@/api/watchlistAlerts";
import { formatPrice } from "@/utils/pricePrecision";
import AlertRuleEditor from "./AlertRuleEditor.vue";
import type { AlertRulePrefill } from "../composables/useAlertRuleEditor";
import { identityOf } from "../alertCenterModel";
import type { AlertRuleDraft } from "../alertCenterModel";

defineOptions({ name: "AlertRuleDrawer" });

const props = withDefaults(
  defineProps<{
    modelValue: boolean;
    /** 当前在设的标的；为 null 时不渲染表单（关闭动画期间也安全） */
    row: WatchlistAlertOverviewRow | null;
    saving?: boolean;
    /** 队列位置（「添加预警」多选后逐只设阈值时用）：0 基下标 */
    index?: number;
    /** 队列总长：>1 时抽屉头显示「第 2 / 3 只」与「下一只」 */
    total?: number;
    /** 允许删单条规则（详情页入口用：那里没有规则列表承载删除动作） */
    manageable?: boolean;
    /** 详情页快捷标签预填：打开时应用对应字段 */
    prefill?: AlertRulePrefill | null;
  }>(),
  {
    saving: false,
    index: 0,
    total: 1,
    manageable: false,
    prefill: null
  }
);

const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "save", payload: AlertRuleDraft[]): void;
  (e: "delete-type", alertType: WatchlistAlertType): void;
  (e: "next"): void;
}>();

const visible = computed({
  get: () => props.modelValue,
  set: (v: boolean) => emit("update:modelValue", v)
});

const identity = computed(() =>
  identityOf(
    props.row?.item ?? { symbol: "", name: null, asset_type: null, venue: null }
  )
);

const quoteText = computed(() => {
  const row = props.row;
  if (!row) return "";
  if (!row.has_quote) return "该品类没有行情数据";
  const q = row.quote;
  if (q.latest == null) return "暂无行情";
  const asOf = q.as_of ? ` · 截至 ${q.as_of}` : "";
  return `现价 ${formatPrice(q.latest, (row.item.asset_type ?? "").toLowerCase())}${asOf}`;
});

const hasNext = computed(() => props.index + 1 < props.total);
</script>

<template>
  <el-drawer
    v-model="visible"
    size="560px"
    direction="rtl"
    append-to-body
    destroy-on-close
    class="alert-rule-drawer"
  >
    <template #header>
      <div class="ard-head">
        <h2 class="ard-head__name">{{ identity.name }}</h2>
        <p class="ard-head__meta">
          <span class="ard-head__code">{{ identity.code }}</span>
          <span v-if="quoteText" class="ard-head__quote"
            >· {{ quoteText }}</span
          >
          <span v-if="total > 1" class="ard-head__step"
            >· 第 {{ index + 1 }} / {{ total }} 只</span
          >
        </p>
      </div>
    </template>

    <AlertRuleEditor
      v-if="row"
      :row="row"
      :saving="saving"
      :show-quote="false"
      :manageable="manageable"
      :prefill="prefill"
      @save="emit('save', $event)"
      @delete-type="emit('delete-type', $event)"
    />

    <template v-if="hasNext" #footer>
      <el-button @click="emit('next')">
        下一只（还有 {{ total - index - 1 }} 只）
      </el-button>
    </template>
  </el-drawer>
</template>

<style scoped lang="scss">
.ard-head__name {
  margin: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-title);
  font-weight: 600;
  color: var(--text-primary);
  white-space: nowrap;
}

.ard-head__meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
  margin: var(--space-1) 0 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.ard-head__code {
  color: var(--text-tertiary-ink);
}
</style>
