<script setup lang="ts">
import LayFrame from "../lay-frame/index.vue";
import LayFooter from "../lay-footer/index.vue";
import { useTags } from "@/layout/hooks/useTag";
import { useGlobal, isNumber } from "@pureadmin/utils";
import BackTopIcon from "@/assets/svg/back_top.svg?component";
import {
  h,
  computed,
  Transition,
  defineComponent,
  ref,
  watch,
  onMounted,
  onBeforeUnmount
} from "vue";
import { useRoute } from "vue-router";
import { usePermissionStoreHook } from "@/store/modules/permission";
import DiscrepancyBanner from "@/components/DiscrepancyBanner/index.vue";

const props = defineProps({
  fixedHeader: Boolean
});

const { showModel } = useTags();
const { $storage, $config } = useGlobal<GlobalPropertiesApi>();

const isKeepAlive = computed(() => {
  return $config?.KeepAlive;
});

const transitions = computed(() => {
  return route => {
    return route.meta.transition;
  };
});

const hideTabs = computed(() => {
  return $storage?.configure.hideTabs;
});

// 页脚显隐 = 全局设置 或 路由 meta.hideFooter。
// meta.hideFooter 用于高密度列表页（自选 /watchlist）按页隐藏页脚：
// 页脚是滚动内容里的全宽区块，约为 97px，占据表格可用高度近两行——
// 数据密集型页面让页脚让位于列表（watchlist/index.vue 的表格高度计算会随之释放）。
const currentRoute = useRoute();
const hideFooter = computed(() => {
  return (
    $storage?.configure.hideFooter || Boolean(currentRoute.meta.hideFooter)
  );
});

const stretch = computed(() => {
  return $storage?.configure.stretch;
});

const layout = computed(() => {
  return $storage?.layout.layout === "vertical";
});

const getMainWidth = computed(() => {
  return isNumber(stretch.value)
    ? stretch.value + "px"
    : stretch.value
      ? "1440px"
      : "100%";
});

/**
 * 内容流顶部的全局提示条（DiscrepancyBanner）会在**页面之外**占掉一段高度。
 *
 * 为什么必须量：整屏高页面（目前只有账本精灵）按 viewport 算 `min-height`，
 * 把它们之外的内容流高度漏算，就会比可用高度多出横幅那几十像素 —— 外层 el-scrollbar
 * 立刻多一条滚动条，贴底输入区被顶到折线以下（2026-11 实测：横幅 59px、溢出 56px）。
 * 死写一个 px 不行：横幅在窄屏会折行（55 → 80+），高度由文案长度决定。
 *
 * 挂成运行时变量 `--app-banner-height`（放在 .app-main 上，向下继承给页面），
 * 与静态布局令牌区分：`--layout-*` 是设计常量，这个值是实时量出来的。
 */
const bannerSlot = ref<HTMLElement | null>(null);
const bannerHeight = ref(0);
let bannerObserver: ResizeObserver | null = null;

function measureBanner(): void {
  bannerHeight.value = bannerSlot.value?.offsetHeight ?? 0;
}

onMounted(() => {
  bannerObserver = new ResizeObserver(measureBanner);
  if (bannerSlot.value) bannerObserver.observe(bannerSlot.value);
  measureBanner();
});

// 两条布局分支（fixedHeader / 非 fixedHeader）互斥，但固定页头开关切换时元素会换人，
// 换人瞬间必须改观察目标，否则后续折行不再更新。
watch(bannerSlot, el => {
  if (!bannerObserver) return; // 首帧：setup 先于 mounted
  if (el) bannerObserver.observe(el);
  measureBanner();
});

onBeforeUnmount(() => {
  bannerObserver?.disconnect();
  bannerObserver = null;
});

const getSectionStyle = computed(() => {
  return [
    hideTabs.value && layout.value ? "padding-top: 48px;" : "",
    !hideTabs.value && layout.value
      ? showModel.value == "chrome"
        ? "padding-top: 85px;"
        : "padding-top: 81px;"
      : "",
    hideTabs.value && !layout.value ? "padding-top: 48px;" : "",
    !hideTabs.value && !layout.value
      ? showModel.value == "chrome"
        ? "padding-top: 85px;"
        : "padding-top: 81px;"
      : "",
    props.fixedHeader
      ? ""
      : `padding-top: 0;${
          hideTabs.value
            ? "min-height: calc(100vh - 48px);"
            : "min-height: calc(100vh - 86px);"
        }`,
    // 见上方 bannerSlot 注释：整屏高页面靠它把横幅高度从自己的高度预算里减掉
    { "--app-banner-height": `${bannerHeight.value}px` }
  ];
});

const transitionMain = defineComponent({
  props: {
    route: {
      type: undefined,
      required: true
    }
  },
  render() {
    // 后台（隐藏）标签页跳过路由视图过渡：Chrome 对 hidden 页面暂停 rAF，
    // 而 Vue 过渡依赖 rAF 推进 enter/leave 状态——后台导航时 out-in 过渡会
    // 永远等不到下一帧而卡死，表现为「路由已切换、视图停在旧页」：页面组件
    // 不重挂载，setup 及 onActivated 均不执行，页签登记等一次性初始化逻辑
    // 全部丢失（个人中心 hidden 路由靠 setup 自登记页签，最先暴露此问题）。
    // 用户看不见后台页的动画，直接渲染即可；可见时过渡照常。
    if (typeof document !== "undefined" && document.hidden) {
      return this.$slots.default();
    }
    const transitionName =
      transitions.value(this.route)?.name || "fade-transform";
    const enterTransition = transitions.value(this.route)?.enterTransition;
    const leaveTransition = transitions.value(this.route)?.leaveTransition;
    return h(
      Transition,
      {
        name: enterTransition ? "pure-classes-transition" : transitionName,
        enterActiveClass: enterTransition
          ? `animate__animated ${enterTransition}`
          : undefined,
        leaveActiveClass: leaveTransition
          ? `animate__animated ${leaveTransition}`
          : undefined,
        mode: "out-in",
        appear: true
      },
      {
        default: () => [this.$slots.default()]
      }
    );
  }
});
</script>

<template>
  <section
    :class="[fixedHeader ? 'app-main' : 'app-main-nofixed-header']"
    :style="getSectionStyle"
  >
    <router-view>
      <template #default="{ Component, route }">
        <LayFrame :currComp="Component" :currRoute="route">
          <template #default="{ Comp, fullPath, frameInfo }">
            <el-scrollbar
              v-if="fixedHeader"
              :wrap-style="{
                display: 'flex',
                'flex-wrap': 'wrap',
                'max-width': getMainWidth,
                margin: '0 auto',
                transition: 'all 300ms cubic-bezier(0.4, 0, 0.2, 1)'
              }"
              :view-style="{
                display: 'flex',
                flex: 'auto',
                /* 2026-09-12：补 width:'100%'，掐断 flex-basis:auto 的 max-content 撑宽。
                 * 根因（页面级横向滚动条第 4 次回归，#1341/#1425 同源）：本 el-scrollbar 的
                 * wrap-style 是 display:flex + flex-wrap:wrap——滚动容器自身是 flex+wrap 容器，
                 * 而 view 的 flex:'auto' 即 flex-basis:auto，基准尺寸取内容 max-content。
                 * 当页面内容天然宽于视口（如自选页品类视图 Σ列宽 ≈1442px > 内容区 ≈1046px），
                 * flex-wrap 容器的子项换行后保持 max-content 宽、不再收缩，view 遂被撑到 Σ宽，
                 * wrap(overflow:auto) 出现页面级横向滚动条，el-table 固定列被推出视口。
                 * 显式 width:'100%' 后 flex-basis:auto 解析到视口宽：view 恒等于滚动视口宽，
                 * 超宽内容交由页面自身内部滚动（el-table）或 wrap 滚动承载，符合预期。 */
                width: '100%',
                /* 2026-09-05：改 overflow:hidden → 'clip'。
                 * 原 'hidden' 会建立滚动容器（scroll container），导致 fixedHeader 模式下
                 * 自选/列表类页面的 position:sticky 被它截断、无法向上找到真正的滚动
                 * 祖先 .el-scrollbar__wrap → 表头/分组条跟随整页内容一起被滚走。
                 * 'clip' 视觉效果同 hidden（仍裁剪绘制），但不会建立滚动上下文，
                 * CSS sticky 可上溯到 wrap 吸顶；不影响其他页面的内容滚动（wrap 仍是
                 * 滚动容器）。兼容 Chromium 90+/Firefox 81+/Safari 16+，现代浏览器全覆盖。 */
                overflow: 'clip',
                'flex-direction': 'column'
              }"
            >
              <el-backtop
                title="回到顶部"
                target=".app-main .el-scrollbar__wrap"
                :right="32"
                :bottom="32"
                class="back-to-top quick-entry-glass"
              >
                <BackTopIcon />
              </el-backtop>
              <!-- 对账差异提醒（#2438）：域 B 的 pending 差异若只待在工作台里，
                   用户就永远看不到（017074 那条挂了 7 周无人察觉即此）。横幅挂在
                   布局层 ⇒ 除工作台自身外的所有页面都能看见。
                   外套一层 flow-root：子元素的 margin-bottom 被包进来，量到的才是
                   它真正吃掉的高度（margin 不塌出去，否则每次少算 4px）。 -->
              <div ref="bannerSlot" class="app-banner-slot">
                <DiscrepancyBanner />
              </div>
              <div class="grow">
                <transitionMain :route="route">
                  <keep-alive
                    v-if="isKeepAlive"
                    :include="usePermissionStoreHook().cachePageList"
                  >
                    <component
                      :is="Comp"
                      :key="fullPath"
                      :frameInfo="frameInfo"
                      class="main-content"
                    />
                  </keep-alive>
                  <component
                    :is="Comp"
                    v-else
                    :key="fullPath"
                    :frameInfo="frameInfo"
                    class="main-content"
                  />
                </transitionMain>
              </div>
              <LayFooter v-if="!hideFooter" />
            </el-scrollbar>
            <div v-else class="grow">
              <!-- 同上：非 fixedHeader 分支也要有提醒位（两条分支互斥，只有一处会渲染） -->
              <div ref="bannerSlot" class="app-banner-slot">
                <DiscrepancyBanner />
              </div>
              <transitionMain :route="route">
                <keep-alive
                  v-if="isKeepAlive"
                  :include="usePermissionStoreHook().cachePageList"
                >
                  <component
                    :is="Comp"
                    :key="fullPath"
                    :frameInfo="frameInfo"
                    class="main-content"
                  />
                </keep-alive>
                <component
                  :is="Comp"
                  v-else
                  :key="fullPath"
                  :frameInfo="frameInfo"
                  class="main-content"
                />
              </transitionMain>
            </div>
          </template>
        </LayFrame>
      </template>
    </router-view>

    <!-- 页脚 -->
    <LayFooter v-if="!hideFooter && !fixedHeader" />
  </section>
</template>

<style scoped>
.app-main {
  position: relative;
  width: 100%;
  height: 100vh;
  overflow: hidden;
}

.app-main-nofixed-header {
  position: relative;
  display: flex;
  flex-direction: column;
  width: 100%;
}

/* 主内容容器：在滚动视口（fixedHeader 时的 .el-scrollbar__view）内 flex:1 撑满可用高度，
   页面才能到达视口底部、把整块区域交付给内部表格；否则 .grow 按内容高度撑开，
   视口底部留出死区（如自选页页脚区域吃不到）。 */
.grow {
  flex: 1;
  min-height: 0;
}

/* 提示条的外套：flow-root 让子元素的 margin-bottom 算进自身高度（量高度用），
   flex:none 保证它不参与主内容区的空间分配。 */
.app-banner-slot {
  display: flow-root;
  flex: none;
}
</style>
