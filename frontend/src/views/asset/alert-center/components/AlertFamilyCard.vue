<!--
  提醒中心 · 「默认设置」卡片（源 CNB #1684；二轮拆分自 index.vue，页面规模门禁 400 行）。

  改的是「**没有单独设过提醒的标的**」用的口径：单日跌幅 / 自高点回撤的开关与阈值，
  外加「通知设置」入口（弹窗开关 / 静音类别在 /settings/notifications）。
  状态（family 草稿）仍由页面持有——本组件只渲染 + 转发保存事件，不自己取数。
-->
<script setup lang="ts">
import { useRouter } from "vue-router";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { IconifyIconOffline } from "@/components/ReIcon";

defineOptions({ name: "AlertFamilyCard" });

export interface AlertFamilyDraft {
  CHANGE_PCT: { is_enabled: boolean; threshold_value: number };
  CHANGE_UP: { is_enabled: boolean; threshold_value: number };
  DRAWDOWN: {
    is_enabled: boolean;
    threshold_value: number;
    window_days: number;
  };
}

/** 家庭默认草稿：`defineModel` 双向绑定（页面持有状态，本组件只渲染 + 回写字段）。 */
const family = defineModel<AlertFamilyDraft>("family", { required: true });

defineProps<{
  hint: string;
  saving?: boolean;
}>();

const emit = defineEmits<{
  (e: "save"): void;
}>();

const router = useRouter();
</script>

<template>
  <section class="afc-card">
    <SectionHeader
      title="默认设置"
      info="这里设的是「没有单独设提醒的标的」用的口径；单只标的可在下方各自覆盖。"
    />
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
      <div class="afc-actions">
        <!-- 表单按钮档 40px（design.md Button 表）：EP 的默认档是 32px（工具条档），
             这里要显式 `size="large"` 落回 40px，不能靠「不写 size」当 40px 用。 -->
        <el-button
          type="primary"
          size="large"
          :loading="saving"
          @click="emit('save')"
        >
          保存默认设置
        </el-button>
        <!-- 用户 2026-12-19 实测：这行原先是 `text` 按钮，看着像一句灰字，
             「不点击谁能知道这是一个按钮」⇒ 改成带描边的次级按钮（与主按钮同高）。 -->
        <el-button size="large" @click="router.push('/settings/notifications')">
          <IconifyIconOffline icon="ep:setting" class="mr-1" />
          通知设置
        </el-button>
      </div>
      <p class="afc-hint">{{ hint }}</p>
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

.afc-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  margin-top: var(--space-2);
}

.afc-hint {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-tertiary-ink);
}
</style>
