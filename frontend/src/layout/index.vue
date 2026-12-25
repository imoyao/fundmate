<!-- frontend/src/layout/index.vue -->
<template>
  <!-- 绑定背景色 -->
  <div
    ref="appWrapperRef"
    :class="[
      'app-wrapper',
      set.classes,
      { 'hide-global-fab': isGlobalFabHidden }
    ]"
    :style="{ backgroundColor: 'var(--bg-page)' }"
  >
    <div
      v-show="
        set.device === 'mobile' &&
        set.sidebar.opened &&
        layout.includes('vertical')
      "
      class="app-mask"
      role="button"
      tabindex="0"
      aria-label="关闭侧栏菜单"
      @keydown.enter="useAppStoreHook().toggleSideBar()"
      @click="useAppStoreHook().toggleSideBar()"
    />
    <NavVertical
      v-show="
        !pureSetting.hiddenSideBar &&
        (layout.includes('vertical') || layout.includes('mix'))
      "
    />
    <div
      :class="[
        'main-container',
        pureSetting.hiddenSideBar ? 'main-hidden' : ''
      ]"
    >
      <div v-if="set.fixedHeader">
        <!-- 替换原来的 <LayHeader /> -->
        <div
          :class="{ 'fixed-header': set.fixedHeader }"
          :style="[
            set.hideTabs && layout.includes('horizontal')
              ? isDark
                ? 'box-shadow: 0 1px 4px #0d0d0d'
                : 'box-shadow: 0 1px 4px rgba(0, 21, 41, 0.08)'
              : ''
          ]"
        >
          <LayNavbar
            v-if="
              !pureSetting.hiddenSideBar &&
              (layout.includes('vertical') || layout.includes('mix'))
            "
          />
          <NavHorizontal
            v-if="!pureSetting.hiddenSideBar && layout.includes('horizontal')"
          />
          <LayTag />
        </div>
        <!-- 主体内容 -->
        <LayContent :fixed-header="set.fixedHeader" />
      </div>
      <el-scrollbar v-else>
        <el-backtop
          title="回到顶部"
          target=".main-container .el-scrollbar__wrap"
          :right="32"
          :bottom="32"
          class="back-to-top quick-entry-glass"
        >
          <BackTopIcon />
        </el-backtop>
        <!-- 替换原来的 <LayHeader /> -->
        <div
          :class="{ 'fixed-header': set.fixedHeader }"
          :style="[
            set.hideTabs && layout.includes('horizontal')
              ? isDark
                ? 'box-shadow: 0 1px 4px #0d0d0d'
                : 'box-shadow: 0 1px 4px rgba(0, 21, 41, 0.08)'
              : ''
          ]"
        >
          <LayNavbar
            v-if="
              !pureSetting.hiddenSideBar &&
              (layout.includes('vertical') || layout.includes('mix'))
            "
          />
          <NavHorizontal
            v-if="!pureSetting.hiddenSideBar && layout.includes('horizontal')"
          />
          <LayTag />
        </div>
        <!-- 主体内容 -->
        <LayContent :fixed-header="set.fixedHeader" />
      </el-scrollbar>
    </div>
    <!-- 外观设置抽屉 -->
    <LaySetting />
    <!-- 产品对比浮栏（#1969）：按当前品类桶显示，对比页自身不重复展示 -->
    <CompareDock v-if="compareDockKind" :kind="compareDockKind" />
    <!-- 全局快速记账入口 -->
    <QuickFab @open="openQuickEntry" />
    <TransactionDrawer
      v-model="showTransactionDrawer"
      @submitted="onTransactionSubmitted"
    />
  </div>
</template>

<script setup lang="ts">
import "animate.css";
import "@/components/ReIcon/src/offlineIcon";
import { setType } from "./types";
import { useLayout } from "./hooks/useLayout";
import { useAppStoreHook } from "@/store/modules/app";
import { useSettingStoreHook } from "@/store/modules/settings";
import { useDataThemeChange } from "@/layout/hooks/useDataThemeChange";
import { useRoute } from "vue-router";
import {
  h,
  ref,
  reactive,
  computed,
  onMounted,
  onBeforeMount,
  onBeforeUnmount,
  defineComponent
} from "vue";
import {
  useDark,
  useGlobal,
  deviceDetection,
  useResizeObserver
} from "@pureadmin/utils";

import LayTag from "./components/lay-tag/index.vue";
import LayNavbar from "./components/lay-navbar/index.vue";
import LayContent from "./components/lay-content/index.vue";
import LaySetting from "./components/lay-setting/index.vue";

import NavVertical from "./components/lay-sidebar/NavVertical.vue";
import NavHorizontal from "./components/lay-sidebar/NavHorizontal.vue";
import BackTopIcon from "@/assets/svg/back_top.svg?component";

import { QuickFab, TransactionDrawer } from "@/components/QuickEntry";
import CompareDock from "@/components/CompareDock/index.vue";
import {
  useCompareBasket,
  COMPARE_KINDS,
  kindFromPath,
  type CompareKind
} from "@/composables/compareBasket";
import { isQuickEntryHidden } from "@/constants/fab";
import { useQuickEntryHotkey } from "@/composables/useQuickEntryHotkey";
import { useNotificationPush } from "@/composables/useNotificationPush";
import { emitter } from "@/utils/mitt";

const appWrapperRef = ref();
// 站内提醒（应用内弹窗）：挂在 Layout 这一处，全站只跑一份轮询。
// 偏好（开关 / 静音类别 / 间隔）走云端 user_preferences，设置中心在 /settings/notifications。
useNotificationPush();

const { isDark } = useDark();
const { layout } = useLayout();
const isMobile = deviceDetection();
const pureSetting = useSettingStoreHook();
const route = useRoute();

// 全局记账抽屉
const showTransactionDrawer = ref(false);
// 隐藏右下角全局悬浮控件（FAB + 回到顶部）：路由 meta.hideQuickEntry 就近声明优先，
// 其次看集中清单 constants/fab.ts（#1775：新增屏蔽目标只改清单一行即可）
const isGlobalFabHidden = computed(() =>
  isQuickEntryHidden(route.path, route.meta?.hideQuickEntry)
);

// 产品对比浮栏（#1969）：对比页自身不显示（页面已有槽位行与移除）；
// 产品详情页跟随路径品类段；其余页面回退展示第一个非空篮子。
const compareBasket = useCompareBasket();
const compareDockKind = computed<CompareKind | null>(() => {
  if (route.name === "ProductCompare") return null;
  const routeKind = kindFromPath(route.params.assetType as string | undefined);
  if (routeKind) return routeKind;
  return COMPARE_KINDS.find(k => compareBasket.countOf(k) > 0) ?? null;
});
onMounted(() => void compareBasket.load());
// 「记一笔」唯一打开动作：FAB、N 快捷键、自选页常驻按钮（#3869 emitter）三条入口共用。
// 统一 set true（非 toggle）——抽屉已开时重复触发不会关闭；快捷键另有 hasOpenOverlay 守卫
// 在抽屉开着时不抢键。三条入口走同一函数，杜绝「两个打架」。
function openQuickEntry() {
  showTransactionDrawer.value = true;
}
// FAB 被 hideQuickEntry 隐藏的页面（自选等）靠 N 快捷键 + 页头常驻按钮保留入口；
// 未隐藏的页面三者并存。首次进入隐藏页的快捷键提示见 composable 注释。
useQuickEntryHotkey(openQuickEntry, isGlobalFabHidden);
// #3869：自选页「记一笔」按钮经 emitter 请求打开（页面不直接持有 layout 的抽屉状态）
emitter.on("open-quick-entry", openQuickEntry);
onBeforeUnmount(() => emitter.off("open-quick-entry", openQuickEntry));
const onTransactionSubmitted = () => {
  // 记账成功后，可以在这里触发全局的资产刷新
  // 例如调用 store 中的 action 来更新仪表盘数据
};
const { $storage } = useGlobal<GlobalPropertiesApi>();

const set: setType = reactive({
  sidebar: computed(() => {
    return useAppStoreHook().sidebar;
  }),

  device: computed(() => {
    return useAppStoreHook().device;
  }),

  fixedHeader: computed(() => {
    return pureSetting.fixedHeader;
  }),

  classes: computed(() => {
    return {
      hideSidebar: !set.sidebar.opened,
      openSidebar: set.sidebar.opened,
      withoutAnimation: set.sidebar.withoutAnimation,
      mobile: set.device === "mobile"
    };
  }),

  hideTabs: computed(() => {
    return $storage?.configure.hideTabs;
  })
});

function setTheme(layoutModel: string) {
  window.document.body.setAttribute("layout", layoutModel);
  $storage.layout = {
    layout: `${layoutModel}`,
    theme: $storage.layout?.theme,
    darkMode: $storage.layout?.darkMode,
    sidebarStatus: $storage.layout?.sidebarStatus,
    epThemeColor: $storage.layout?.epThemeColor,
    themeColor: $storage.layout?.themeColor,
    overallStyle: $storage.layout?.overallStyle
  };
}

function toggle(device: string, bool: boolean) {
  useAppStoreHook().toggleDevice(device);
  useAppStoreHook().toggleSideBar(bool, "resize");
}

// 判断是否可自动关闭菜单栏
let isAutoCloseSidebar = true;

useResizeObserver(appWrapperRef, entries => {
  if (isMobile) return;
  const entry = entries[0];
  const [{ inlineSize: width, blockSize: height }] = entry.borderBoxSize;
  useAppStoreHook().setViewportSize({ width, height });
  width <= 760 ? setTheme("vertical") : setTheme(useAppStoreHook().layout);
  /** width app-wrapper类容器宽度
   * 0 < width <= 760 隐藏侧边栏
   * 760 < width <= 990 折叠侧边栏
   * width > 990 展开侧边栏
   */
  if (width > 0 && width <= 760) {
    toggle("mobile", false);
    isAutoCloseSidebar = true;
  } else if (width > 760 && width <= 990) {
    if (isAutoCloseSidebar) {
      toggle("desktop", false);
      isAutoCloseSidebar = false;
    }
  } else if (width > 990 && !set.sidebar.isClickCollapse) {
    toggle("desktop", true);
    isAutoCloseSidebar = true;
  } else {
    toggle("desktop", false);
    isAutoCloseSidebar = false;
  }
});

onMounted(() => {
  if (isMobile) {
    toggle("mobile", false);
  }
});

onBeforeMount(() => {
  useDataThemeChange().dataThemeChange($storage.layout?.overallStyle);
});
</script>

<style lang="scss" scoped>
.app-wrapper {
  position: relative;
  width: 100%;
  height: 100%;

  &::after {
    clear: both;
    display: table;
    content: "";
  }

  &.mobile.openSidebar {
    position: fixed;
    top: 0;
  }
}

.app-mask {
  position: absolute;
  top: 0;
  z-index: 2001;
  width: 100%;
  height: 100%;
  background: #000;
  opacity: 0.3;
}

.re-screen {
  margin-top: 12px;
}
</style>
