<!--
  提醒中心 · 「默认设置」卡片（源 CNB #1684；二轮拆分自 index.vue；CNB #1877 收口布局）。

  改的是「**没有单独设过提醒的标的**」用的口径：单日跌幅 / 自高点回撤的开关与阈值。
  状态（family 草稿）仍由页面持有——本组件只渲染 + 转发保存事件，不自己取数。

  CNB #1877 三处改动：
  1. 「保存默认设置」进 `SectionHeader` 的 `#action` 槽（右对齐、**只在草稿变脏时出现**），
     不再左起另起一行——与「对照中心」同族毛病；
  2. 删掉「通知设置」按钮：它已由消息中心页签承担（§13），页内按钮是第二份导航；
  3. 那句「共 N 只…沿用这里的默认口径」的整段说明删掉——它和标题问号里那句是同一句，
     计数改由页面挂在 `SectionHeader` 的 `#badge` 槽（「已单独设 N 只」），
     符合 design.md「口径说明放问号，不进页面正文」。
-->
<script setup lang="ts">
import SectionHeader from "@/components/SectionHeader/index.vue";
import BasisTip from "@/components/BasisTip/index.vue";

defineOptions({ name: "AlertFamilyCard" });

export interface AlertFamilyDraft {
  CHANGE_PCT: { is_enabled: boolean; threshold_value: number };
  CHANGE_UP: { is_enabled: boolean; threshold_value: number };
  DRAWDOWN: {
    is_enabled: boolean;
    threshold_value: number;
    window_days: number;
  };
  /**
   * 事件提醒（#3982 基金经理变更）：只有开关，没有阈值 / 窗口。
   * `available=false`（事件口径没取到）时**整行不渲染**——不拿默认 false 冒充
   * 「用户关掉了它」。
   */
  MANAGER_CHANGE: { is_enabled: boolean; available: boolean; label: string };
}

/** 家庭默认草稿：`defineModel` 双向绑定（页面持有状态，本组件只渲染 + 回写字段）。 */
const family = defineModel<AlertFamilyDraft>("family", { required: true });

defineProps<{
  saving?: boolean;
  /** 草稿有没有未保存的修改：为真时「保存默认设置」才出现在操作槽 */
  dirty?: boolean;
  /** 标题右侧的计数（如「已单独设 3 只」）：口径说明已进问号，正文只留一个数 */
  countText?: string;
}>();

const emit = defineEmits<{
  (e: "save"): void;
}>();

/** 事件提醒的口径说明（只进问号：不占正文，也不写「A = B」式解释） */
const eventTip =
  "已关注的基金（或关注的基金经理名下基金）换人时提醒一次。任期数据每日刷新，本地没有任期记录的不会触发。";
</script>

<template>
  <section class="afc-card">
    <SectionHeader
      title="默认设置"
      info="这里设的是「没有单独设提醒的标的」用的口径；单只标的可在下方各自覆盖。"
    >
      <template v-if="countText" #badge>
        <span class="afc-count">{{ countText }}</span>
      </template>
      <template #action>
        <!-- 只在草稿**变脏**时才出现：没有改动时它是个点了没反应的按钮（用户实测
             「点保存像没生效」）。表单按钮档 40px（design.md Button 表）：EP 的默认档
             是 32px（工具条档），这里要显式 `size="large"` 落回 40px。 -->
        <el-button
          v-if="dirty"
          type="primary"
          size="large"
          :loading="saving"
          @click="emit('save')"
        >
          保存默认设置
        </el-button>
      </template>
    </SectionHeader>
    <div class="afc-body">
      <div class="afc-row">
        <span class="afc-row__label">单日跌幅</span>
        <el-switch v-model="family.CHANGE_PCT.is_enabled" />
        <el-input-number
          v-model="family.CHANGE_PCT.threshold_value"
          class="afc-row__num"
          :controls="false"
          :precision="2"
          :min="0.5"
          :max="50"
          :disabled="!family.CHANGE_PCT.is_enabled"
        />
        <span class="afc-row__unit">% 以上</span>
      </div>
      <div class="afc-row">
        <span class="afc-row__label">单日涨幅</span>
        <el-switch v-model="family.CHANGE_UP.is_enabled" />
        <el-input-number
          v-model="family.CHANGE_UP.threshold_value"
          class="afc-row__num"
          :controls="false"
          :precision="2"
          :min="0.5"
          :max="50"
          :disabled="!family.CHANGE_UP.is_enabled"
        />
        <span class="afc-row__unit">% 以上</span>
      </div>
      <div class="afc-row">
        <span class="afc-row__label">自高点回撤</span>
        <el-switch v-model="family.DRAWDOWN.is_enabled" />
        <el-input-number
          v-model="family.DRAWDOWN.threshold_value"
          class="afc-row__num"
          :controls="false"
          :precision="2"
          :min="1"
          :max="90"
          :disabled="!family.DRAWDOWN.is_enabled"
        />
        <span class="afc-row__unit">% 以上</span>
        <span class="afc-row__label">回看</span>
        <el-input-number
          v-model="family.DRAWDOWN.window_days"
          class="afc-row__num"
          :controls="false"
          :precision="0"
          :min="5"
          :max="250"
        />
        <span class="afc-row__unit">个交易日</span>
      </div>
      <!-- 事件提醒（#3982 基金经理变更）：没有阈值、没有窗口，只有开关。
           `available` 为假说明事件口径没取到（后端失败），整行不渲染——
           渲染一个默认 false 的开关，等于让用户「看见自己被关掉了」一个从没动过的东西。 -->
      <div
        v-if="family.MANAGER_CHANGE.available"
        class="afc-row afc-row--event"
      >
        <span class="afc-row__label">
          {{ family.MANAGER_CHANGE.label }}
          <BasisTip :text="eventTip" />
        </span>
        <el-switch v-model="family.MANAGER_CHANGE.is_enabled" />
      </div>
    </div>
  </section>
</template>

<style scoped lang="scss">
.afc-card {
  padding: var(--space-standard);
  background-color: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-raised);
}

.afc-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.afc-row {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
}

.afc-row__label {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  font-size: var(--text-label);
  color: var(--text-primary);
}

.afc-row__num {
  width: 96px;
}

.afc-row__unit {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

/* 事件行与上面三条阈值行之间加一道分隔：它没有输入框，靠留白区分语义（不是靠颜色） */
.afc-row--event {
  padding-top: var(--space-2);
  margin-top: var(--space-1);
  border-top: 1px solid var(--border-light);
}

/* 计数徽标（SectionHeader #badge）：中性底 + 等宽数字，不做语义染色——
   它不是盈亏，只是核对锚点（与 inventory 的「合计」同款）。 */
.afc-count {
  padding: 1px var(--space-2);
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
  background: var(--bg-soft);
  border-radius: var(--radius-pill);
}
</style>
