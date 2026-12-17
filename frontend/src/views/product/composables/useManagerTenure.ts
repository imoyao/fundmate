// 净值图「经理任期色带」的状态与派生（#3719）。
// 拉端点拿任期段 → 按当前图日期轴生成 markArea + 图例；显隐开关在这里，
// 图表配置在 ../components/tenureBandMetrics（纯函数），模板在 ProductTrendSection.vue。
import { computed, ref, watch, type Ref } from "vue";
import {
  getManagerTenures,
  type TenureBand,
  type TenureSegment
} from "@/api/products";
import { getChartPalette } from "@/composables/echarts/theme";
import {
  buildTenureMarkArea,
  isTenureTarget,
  type TenureMarkArea
} from "../components/tenureBandMetrics";

export interface UseManagerTenureOptions {
  symbol: Ref<string>;
  assetType: Ref<string | undefined>;
  /** 净值图当前日期轴（ISO 升序）；band 夹到它上面 */
  dates: Ref<string[]>;
}

export function useManagerTenure(options: UseManagerTenureOptions) {
  const { symbol, assetType, dates } = options;

  /** 显隐开关：默认开（任期归因是核心诉求），无数据时开关不显示 */
  const showTenure = ref(true);
  const bands = ref<TenureBand[]>([]);
  const segments = ref<TenureSegment[]>([]);

  /** 当前图窗口（dates 首末）作后端裁剪入参；dates 为空则不裁剪 */
  function windowParams(): { start?: string; end?: string } {
    const list = dates.value;
    return list.length ? { start: list[0], end: list[list.length - 1] } : {};
  }

  async function load() {
    // 品类门控 + 空 symbol：静默跳过，不发无效请求
    if (!symbol.value || !isTenureTarget(assetType.value)) {
      bands.value = [];
      segments.value = [];
      return;
    }
    try {
      const res = await getManagerTenures({
        symbol: symbol.value,
        ...windowParams()
      });
      bands.value = res.data?.bands ?? [];
      segments.value = res.data?.segments ?? [];
    } catch {
      // 任期是叠加层，拉不到静默降级：主曲线不受影响（设计 §6）
      bands.value = [];
      segments.value = [];
    }
  }

  // symbol / 品类变化重拉；dates 首末变化说明区间切换，也重拉以重新裁剪
  watch(
    () => [
      symbol.value,
      assetType.value,
      dates.value[0],
      dates.value[dates.value.length - 1]
    ],
    load,
    { immediate: true }
  );

  /** markArea（含图例）：调色板命令式读取 CSS 变量真实色值，ECharts 不解析 var(--x) */
  const tenureMarkArea = computed<TenureMarkArea>(() =>
    buildTenureMarkArea(bands.value, dates.value, getChartPalette())
  );

  /** 有可绘制色带才显示开关与图例（窗口外 band 已被 metrics 过滤） */
  const hasTenure = computed(() => tenureMarkArea.value.data.length > 0);

  /** 图表实际是否叠加：开关开 + 有可绘制色带 */
  const tenureActive = computed(() => showTenure.value && hasTenure.value);

  return {
    showTenure,
    bands,
    segments,
    tenureMarkArea,
    hasTenure,
    tenureActive
  };
}
