<script setup lang="ts">
import { computed, toRef } from "vue";
import { useRouter } from "vue-router";
import DrawerSection from "@/components/ProductDrawer/DrawerSection.vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type { WatchlistItem } from "@/api/watchlist";
import { priceInputMeta } from "@/utils/pricePrecision";
import AlertRuleFields from "@/views/asset/alert-center/components/AlertRuleFields.vue";
import { useQuickViewAlert } from "./useQuickViewAlert";

/**
 * 「提醒」区块（速览抽屉内）：到价 / 单日跌幅 / 回撤三类规则，外加
 * **事件提醒**（基金经理变更，#3982）。
 *
 * 默认收起：折叠态只给生效口径摘要，点「调整」才展开输入控件；
 * 保存成功后收起并刷新摘要，避免表单常驻挤占 720px 抽屉的首屏。
 * 取数、校验、保存全部收在 `useQuickViewAlert`，这里只负责折叠态与渲染。
 *
 * 事件提醒与阈值规则分成两块渲染：前者只有一枚开关（改即存），后者是表单 + 保存。
 * 混在一起就会让「切了开关没点保存」被 `dirty` 当成未保存的阈值改动。
 */
defineOptions({ name: "QuickViewAlertSection" });

const props = defineProps<{
  item: WatchlistItem | null;
  /** 抽屉打开时是否自动展开（操作列「设置提醒」入口） */
  autoExpand?: boolean;
}>();
const router = useRouter();

const {
  loading,
  saving,
  detail,
  expanded,
  form,
  dirty,
  windowDays,
  latestText,
  highText,
  summaryText,
  eventTarget,
  eventSaving,
  eventActive,
  supportsEvents,
  toggleEvent,
  toggleExpanded,
  save
} = useQuickViewAlert(toRef(props, "item"), () => !!props.autoExpand);

/** 到价输入框精度（与提醒规则页同一口径：场外基金 4 位 / 场内 3 位 / 股票 2 位） */
const priceMeta = computed(() =>
  priceInputMeta((props.item?.asset_type ?? "").toString())
);

/** 无行情的品类（投顾组合 / 指数）：既没有报价，也没有事件提醒可用 */
const NO_QUOTE_TYPES = ["manager", "portfolio"];
const canAlert = computed(() => {
  const type = (props.item?.asset_type ?? "").toLowerCase();
  return !!props.item && !NO_QUOTE_TYPES.includes(type);
});

/** 事件提醒的口径说明（只进问号，不进正文） */
const eventTip = computed(() => {
  const type = (props.item?.asset_type ?? "").toLowerCase();
  return type === "manager"
    ? "他管理的基金换人（离任 / 新任）时提醒你。任期数据每日刷新，本地没有任期记录的经理不会触发。"
    : "这只基金的基金经理换人（离任 / 新任）时提醒你。任期数据每日刷新。";
});

const eventSourceText = computed(() => {
  if (!eventTarget.value) return "";
  return eventTarget.value.is_override ? "已单独设置" : "沿用默认设置";
});

/** 开关的无障碍标签（开关本身没有可读文字，读屏需要它说明「是什么、当前什么状态」） */
const eventAria = computed(
  () => `基金经理变更提醒（${eventActive.value ? "开" : "关"}）`
);

function goAlertCenter() {
  void router.push("/asset/alert-center");
}
</script>

<template>
  <DrawerSection title="提醒">
    <template #action>
      <el-button
        v-if="canAlert && detail"
        class="pd-sec__action-btn"
        size="small"
        :aria-label="expanded ? '收起提醒设置' : '展开提醒设置'"
        @click="toggleExpanded"
      >
        {{ expanded ? "收起" : "调整" }}
      </el-button>
    </template>

    <!-- 事件提醒（基金经理变更，#3982）：改即存，不需要第二个「保存」动作 -->
    <div v-if="supportsEvents" class="wqa-event">
      <div class="wqa-event__row">
        <span class="wqa-event__label">
          {{ eventTarget?.label || "基金经理变更" }}
          <BasisTip :text="eventTip" />
        </span>
        <el-switch
          :model-value="eventActive"
          :loading="eventSaving"
          :disabled="!eventTarget || eventSaving"
          :aria-label="eventAria"
          @update:model-value="toggleEvent"
        />
      </div>
      <p v-if="eventTarget" class="wqa-hint">
        {{ eventSourceText }} ·
        <el-button text size="small" @click="goAlertCenter">提醒设置</el-button>
      </p>
      <p v-else class="wqa-hint">提醒开关取数失败，稍后重试</p>
    </div>

    <p v-if="!canAlert && !supportsEvents" class="wqa-hint">
      该品类没有行情数据，暂不支持提醒。
    </p>

    <template v-if="canAlert">
      <p v-if="loading" class="wqa-hint">加载中…</p>
      <p v-else-if="!detail" class="wqa-hint">提醒数据加载失败</p>
      <template v-else>
        <p
          class="wqa-summary"
          :class="{ 'wqa-summary--off': summaryText === '未开启提醒' }"
        >
          {{ summaryText }}
        </p>

        <div v-if="expanded" class="wqa-body">
          <p class="wqa-hint">
            {{ latestText }}
            <span v-if="highText" class="wqa-hint__sub">· {{ highText }}</span>
          </p>

          <!-- 字段呈现复用提醒规则页的同一份 `AlertRuleFields`（源 CNB #1877）：
               此前这里另写一套 el-switch + el-input-number，字段与标签会各自漂。
               默认设置（家庭默认口径）不在抽屉里改第二遍——它只有一处入口，
               就是「提醒规则」面板的默认设置卡（`AlertFamilyCard`）。 -->
          <AlertRuleFields
            v-model:form="form"
            :price-meta="priceMeta"
            :window-days="windowDays"
            :show-save="false"
            :saving="saving"
            @save="save"
          />

          <div class="wqa-foot">
            <el-button text size="small" @click="goAlertCenter"
              >提醒与默认设置</el-button
            >
            <el-button
              size="small"
              type="primary"
              :loading="saving"
              :disabled="!dirty || saving"
              @click="save"
            >
              保存提醒
            </el-button>
          </div>
          <p class="wqa-hint wqa-hint--foot">
            到价提醒触发一次后自动关闭；跌幅同一天、回撤同一周各只提醒一次。
          </p>
        </div>
      </template>
    </template>
  </DrawerSection>
</template>

<style scoped lang="scss">
/* 折叠态摘要：与表单同一块骨架，靠一行文字回答「现在设了什么」，不给控件噪声 */
.wqa-summary {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-secondary);
  word-break: break-word;
}

.wqa-summary--off {
  color: var(--text-tertiary-ink);
}

.wqa-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.wqa-hint {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-secondary);
}

.wqa-hint__sub {
  color: var(--text-tertiary-ink);
}

.wqa-hint--foot {
  margin-left: var(--space-3);
  color: var(--text-tertiary-ink);
}

/* 事件提醒：一行开关 + 一行来源说明。刻意不放进折叠区——它没有输入控件，
   折叠反而多一次点击；也不会挤占首屏（两行文本）。 */
.wqa-event {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding-bottom: var(--space-2);
  margin-bottom: var(--space-1);
  border-bottom: 1px solid var(--border-light);
}

.wqa-event__row {
  display: flex;
  gap: var(--space-2);
  align-items: center;
}

.wqa-event__label {
  display: inline-flex;
  flex: 1;
  gap: var(--space-1);
  align-items: center;
  min-width: 0;
  font-size: var(--text-label);
  color: var(--text-primary);
}

.wqa-row {
  display: flex;
  gap: var(--space-2);
  align-items: center;
}

/* 标签自适应 + 输入框右对齐：不再给 72px 固定宽，右侧也不留大片空白 */
.wqa-row__label {
  flex: 1;
  min-width: 0;
  font-size: var(--text-label);
  color: var(--text-primary);
}

.wqa-row__num {
  width: 104px;
}

.wqa-row__unit {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.wqa-foot {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  margin-top: var(--space-2);
}
</style>
