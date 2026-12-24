// frontend/src/views/product/components/trendControlsMetrics.ts
/**
 * 走势卡工具栏的**置灰判据**（#2171 后续：工具栏位置稳定化）。
 *
 * ## 为什么要有这个文件
 *
 * 工具栏那一排（区间 / 价格-业绩 / K线-折线 / 买卖点 / 统一大小 / 历轮 / 经理任期）
 * 原来靠 `v-if` 按**当前态**装卸：切到「业绩」→ 视图切换器整块消失；取消勾选「买卖点」
 * → 「统一大小 / 历轮」一起消失。于是每点一次，右侧控件整体左移，用户得追着鼠标找按钮。
 *
 * 新口径是**能力稳定 ⇒ 恒渲染；当前态不可用 ⇒ 置灰 + 说明原因**：
 * - 渲染判据只能看**这个标的本就该有什么**（有没有 OHLCV、有没有买卖流水、有没有历史轮次），
 *   不能看用户刚点的那个开关；
 * - 不可用不是一回事：`v-if` 隐藏会让人以为功能没了，可点但无效是假可操作性（#2453），
 *   两者之间只有「置灰 + 一句原因」这一条路。
 *
 * ## 为什么判据抽成纯函数
 *
 * 本仓没有 jsdom / `@vue/test-utils`，**模板层的「恒渲染」拿不到 DOM 断言**。
 * 能机器化的只有「原因文案与可用性」这一半，所以把判定做成纯函数单测：
 * 以后谁想把「业绩口径」改回卸载、或把原因写成一段解释，测试会先红。
 * 模板层那一半靠 `trendSection/TrendSectionControls.vue` 头注释留判据（写明每个控件
 * 为什么恒渲染），并在 review 时逐条对照——这条边界比假装有测试覆盖更诚实。
 */
import type { TrendBasis } from "./trendBasisMetrics";

/** 业绩口径下没有 K 线：收益率没有 OHLC 画法（#2454） */
export const VIEW_GREYED_UNDER_RETURN = "业绩口径画收益率，没有 K 线";

/** 「统一大小 / 历轮」依附于买卖点开关：母开关没勾时它们无处作用 */
export const SUB_TOGGLE_GREYED_WITHOUT_MARKERS = "先勾选「买卖点」";

/**
 * 视图切换器（K线 / 折线）的置灰原因；空串 = 可用。
 *
 * 不渲染的情况（`!candleCapable`，场外基金 / 指数）返回空串：调用方根本不渲染它，
 * 此时给一句「为什么不能切」既没人看得到，又会在别处被误当成「该显示这句话」。
 */
export function viewToggleDisabledReason(o: {
  candleCapable: boolean;
  basis: TrendBasis;
}): string {
  if (!o.candleCapable) return "";
  return o.basis === "return" ? VIEW_GREYED_UNDER_RETURN : "";
}

/**
 * 「统一大小 / 历轮」两个子开关的置灰原因；空串 = 可用。
 *
 * 它们只在「买卖点」勾着时才有作用——隐藏会让工具栏左移，可点又是假可操作性，
 * 故置灰并给出**一条可执行的下一步**（去勾母开关），而不是解释机制。
 */
export function markersSubToggleDisabledReason(o: {
  showMarkers: boolean;
}): string {
  return o.showMarkers ? "" : SUB_TOGGLE_GREYED_WITHOUT_MARKERS;
}
