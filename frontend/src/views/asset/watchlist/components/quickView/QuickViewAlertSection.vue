<script setup lang="ts">
import { computed, ref, toRef } from "vue";
import { useRouter } from "vue-router";
import DrawerSection from "@/components/ProductDrawer/DrawerSection.vue";
import type { WatchlistItem } from "@/api/watchlist";
import AlertSettingsDialog from "../AlertSettingsDialog.vue";
import { useQuickViewAlert } from "./useQuickViewAlert";

/**
 * 「提醒」区块（速览抽屉内）：到价 / 单日跌幅 / 回撤三类规则。
 *
 * 默认收起：折叠态只给生效口径摘要，点「调整」才展开输入控件；
 * 保存成功后收起并刷新摘要，避免表单常驻挤占 720px 抽屉的首屏。
 * 取数、校验、保存全部收在 `useQuickViewAlert`，这里只负责折叠态与渲染。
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
  precision,
  windowDays,
  latestText,
  highText,
  summaryText,
  toggleExpanded,
  save,
  onSettingsSaved
} = useQuickViewAlert(toRef(props, "item"), () => !!props.autoExpand);

/** 家庭默认设置弹窗属于本区块的 UI 状态，不进 composable */
const settingsVisible = ref(false);

/** 无行情的品类（基金经理 / 投顾组合）不提供提醒 */
const NO_QUOTE_TYPES = ["manager", "portfolio"];
const canAlert = computed(() => {
  const type = (props.item?.asset_type ?? "").toLowerCase();
  return !!props.item && !NO_QUOTE_TYPES.includes(type);
});

function goAlertCenter() {
  void router.push("/asset/alert-center");
}
</script>

<template>
  <DrawerSection title="提醒">
    <template #action>
      <el-button
        v-if="canAlert && detail"
        text
        size="small"
        class="wqa-action-btn"
        :aria-label="expanded ? '收起提醒设置' : '展开提醒设置'"
        @click="toggleExpanded"
      >
        {{ expanded ? "收起" : "调整" }}
      </el-button>
    </template>

    <p v-if="!canAlert" class="wqa-hint">该品类没有行情数据，暂不支持提醒。</p>

    <template v-else>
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

          <div class="wqa-row">
            <el-switch v-model="form.priceUp.enabled" size="small" />
            <span class="wqa-row__label">涨到</span>
            <el-input-number
              v-model="form.priceUp.value"
              class="wqa-row__num"
              size="small"
              :controls="false"
              :precision="precision"
              :min="0"
              :disabled="!form.priceUp.enabled"
            />
            <span class="wqa-row__unit">元</span>
          </div>

          <div class="wqa-row">
            <el-switch v-model="form.priceDown.enabled" size="small" />
            <span class="wqa-row__label">跌到</span>
            <el-input-number
              v-model="form.priceDown.value"
              class="wqa-row__num"
              size="small"
              :controls="false"
              :precision="precision"
              :min="0"
              :disabled="!form.priceDown.enabled"
            />
            <span class="wqa-row__unit">元</span>
          </div>

          <div class="wqa-row">
            <el-switch v-model="form.pct.enabled" size="small" />
            <span class="wqa-row__label">单日跌幅</span>
            <el-input-number
              v-model="form.pct.value"
              class="wqa-row__num"
              size="small"
              :controls="false"
              :precision="2"
              :min="0.5"
              :max="50"
              :disabled="!form.pct.enabled"
            />
            <span class="wqa-row__unit">% 以上</span>
          </div>

          <div class="wqa-row">
            <el-switch v-model="form.drawdown.enabled" size="small" />
            <span class="wqa-row__label">自高点回撤</span>
            <el-input-number
              v-model="form.drawdown.value"
              class="wqa-row__num"
              size="small"
              :controls="false"
              :precision="2"
              :min="1"
              :max="90"
              :disabled="!form.drawdown.enabled"
            />
            <span class="wqa-row__unit">% 以上（近 {{ windowDays }} 日）</span>
          </div>

          <div class="wqa-foot">
            <el-button text size="small" @click="goAlertCenter"
              >提醒中心</el-button
            >
            <el-button text size="small" @click="settingsVisible = true"
              >默认设置</el-button
            >
            <el-button
              size="small"
              type="primary"
              :loading="saving"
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

    <AlertSettingsDialog v-model="settingsVisible" @saved="onSettingsSaved" />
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

/* 区块动作「调整 / 收起」：原来与提醒摘要同色同形，看不出是个可点的按钮
   （用户 2026-12-21 反馈）。给一层胶囊包边：--bg-soft 底 + 1px 描边 + 圆角 pill，
   与静态文字区分开，同时仍低于主按钮一档（它不是主操作）。 */
.wqa-action-btn {
  height: 22px;
  padding: 0 var(--space-2);
  font-size: var(--text-label);
  color: var(--text-secondary);
  background: var(--bg-soft);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);
}

.wqa-action-btn:hover,
.wqa-action-btn:focus-visible {
  color: var(--text-primary);
  background: var(--bg-subtle);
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
