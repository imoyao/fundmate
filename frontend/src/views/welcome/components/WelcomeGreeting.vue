<template>
  <!-- 顶部欢迎语（规范：docs/design/welcome-greeting-spec.md；2026-12-14 按
       docs/design/notifications-ia.md §7.1 重做为单行） -->
  <div class="flex justify-between items-center mb-6" aria-live="polite">
    <div class="flex flex-col gap-2">
      <!-- 未读状态行：**单行、永不展开正文**。
           旧实现把 500 字上限的 body（净值 / 均线 / 免责声明）就地铺开，把 24px 的
           「已记账 N 天」挤到第二屏，也是用户报「首屏负担很重」的直接原因。
           只放「待办」与 P0：P1/P2 用铃铛红点即可，全都堆到首屏这一行等于没有重点。
           点击去消息中心（不是就地展开），去哪儿见 action_path。 -->
      <router-link v-if="showUnread" :to="unreadLink" class="welcome-unread">
        <IconifyIconOffline
          :icon="BellIcon"
          class="welcome-unread__icon"
          aria-hidden="true"
        />
        <span class="welcome-unread__text">{{ unreadText }}</span>
        <span class="welcome-unread__arrow" aria-hidden="true">›</span>
      </router-link>

      <!-- 主数据行：数据态展示问候+天数 -->
      <div class="flex items-center gap-2">
        <template v-if="welcomeState === 'data'">
          <span
            class="font-medium"
            :style="{
              color: 'var(--text-primary)',
              fontSize: '24px',
              fontWeight: 500
            }"
          >
            <span class="welcome-nickname">{{ userTitle }}</span>
            {{ greetingText }},你已记账
            <span
              class="font-bold"
              :style="{
                color: 'var(--color-rise-ink)',
                fontVariantNumeric: 'tabular-nums'
              }"
              >{{ recordDays }}</span
            >
            天
          </span>
        </template>
      </div>

      <!-- 首页消息播报：真实数据派生，轮动展示 -->
      <Transition name="ticker-fade" mode="out-in">
        <p
          :key="tickerIndex"
          class="flex items-center gap-2 text-sm"
          :style="{ color: 'var(--text-tertiary-ink)' }"
        >
          <span
            class="shrink-0 font-medium"
            :style="{ color: 'var(--brand-700)' }"
            >播报</span
          >
          <span>{{ currentHomeMessage }}</span>
        </p>
      </Transition>
    </div>

    <!-- 右侧按钮：仅空状态（含未读）显示「导入持仓，看清每日涨跌」。
         #936：原指向 `/asset/entry` 是死链（全仓无此路由，点击无反应），且「先记账」与
         「先有持仓才能算涨跌」的真实上手顺序相反。改为直达持仓快照导入（holding-import）——
         默认的文件 / AI 两档跳过选账户步骤、由后端按文件自动归因，是零持仓用户门槛最低的
         第一步（#1788 新增的「手动录入」分段才需要先选归属账户）。
         用 name 而非字面 path：名称写错时 vue-router 会直接告警，不会像死链那样静默存活
         （静态兜底见 scripts/check_router_links.mjs）。 -->
    <router-link
      v-if="welcomeState === 'empty'"
      :to="{ name: 'InvestmentHoldingImport' }"
      class="btn-welcome-cta"
      aria-label="导入持仓，看清每日涨跌"
    >
      导入持仓，看清每日涨跌
    </router-link>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { IconifyIconOffline } from "@/components/ReIcon";
import BellIcon from "~icons/ep/bell";
import type { NotificationItem } from "@/api/notification";
import type { WelcomeState } from "../composables/useWelcomeData";

defineOptions({ name: "WelcomeGreeting" });

const props = defineProps<{
  welcomeState: WelcomeState;
  /** 首页横栏候选（最高优先级 1 条未读）；接口失败或无可展示消息时为 null */
  unreadBanner: NotificationItem | null;
  userTitle: string;
  greetingText: string;
  recordDays: number;
  tickerIndex: number;
  currentHomeMessage: string;
}>();

/**
 * 是否显示这一行。**只有待办与 P0 配得上首屏**：
 * 所有未读都往这里堆，结果是每条都不重要（用户对 58 条的直接感受）。
 * P1/P2 一律只留铃铛红点。
 */
const showUnread = computed(() => {
  const item = props.unreadBanner;
  if (!item) return false;
  return item.kind === "todo" || item.level === "P0";
});

const unreadText = computed(() => {
  const item = props.unreadBanner;
  if (!item) return "";
  return item.kind === "todo" ? item.title : `1 条新提醒 · ${item.title}`;
});

/** 去消息中心并定位到这一条：首页这一行是入口，不是详情 */
const unreadLink = computed(() => {
  const id = props.unreadBanner?.id;
  return id
    ? { path: "/notifications", query: { focus: String(id) } }
    : "/notifications";
});
</script>
