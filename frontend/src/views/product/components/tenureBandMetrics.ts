// 净值图「经理任期色带」的纯函数（#3719）：把后端任期 band 映射到净值图日期轴，
// 生成 ECharts markArea 与图例。只做数据变换、不碰 DOM / ECharts / 取数，可单测。
//
// 设计红线：
// - band 的 start/end 是**自然日**，dates 是**交易日**。markArea 的 xAxis 必须是
//   轴上真实存在的值，故把 band 夹到「>= start 的首个交易日 ~ <= end 的末个交易日」；
//   整个 band 落在窗口外 → 丢弃（不叠加、不报错，诚实降级）。
// - 颜色按「经理组合」稳定映射调色板：同一组经理在不同时间颜色一致；共管也是一条
//   色带，只是标签写「A / B」，与独管在文字上区分（不靠颜色，色弱用户也读得出）。
// - 调色板由调用方传入（getChartPalette 读 CSS 变量后的真实色值），本模块不硬编码色值。

export interface TenureManager {
  name: string;
  code: string | null;
  is_current: boolean;
}

export interface TenureBand {
  /** 自然日 YYYY-MM-DD（区间起，闭） */
  start: string;
  /** 自然日 YYYY-MM-DD（区间末，闭） */
  end: string;
  managers: TenureManager[];
  is_co_managed: boolean;
  is_current: boolean;
}

export interface TenureLegendItem {
  /** 稳定 key：排序后的经理名 join(" / ") */
  key: string;
  label: string;
  color: string;
  is_co_managed: boolean;
}

export interface TenureMarkArea {
  /** ECharts markArea.data：每项是 [起点, 终点] 两个 xAxis 锚点 */
  data: Array<[Record<string, unknown>, Record<string, unknown>]>;
  legend: TenureLegendItem[];
}

/**
 * 任期色带只对场外基金有意义：后端按 fund_code 查 manager_tenures，
 * 股票 / 指数 / 投顾组合 / 经理页都不发这条请求（避免无效往返）。
 * assetType 为空时允许尝试（老数据未带品类提示，后端查不到会返回空段）。
 */
export function isTenureTarget(assetType: string | undefined): boolean {
  return !assetType || assetType === "fund";
}

/** band 在日期轴上的可绘制区间（交易日索引），窗口外返回 null。 */
export function mapBandToAxis(
  band: TenureBand,
  dates: string[]
): { startIdx: number; endIdx: number } | null {
  if (!dates.length || !band?.start || !band?.end) return null;
  let startIdx = -1;
  for (let i = 0; i < dates.length; i += 1) {
    if (dates[i] >= band.start) {
      startIdx = i;
      break;
    }
  }
  if (startIdx < 0 || dates[startIdx] > band.end) return null;
  let endIdx = startIdx;
  for (let i = startIdx; i < dates.length; i += 1) {
    if (dates[i] <= band.end) endIdx = i;
    else break;
  }
  return { startIdx, endIdx };
}

/** 经理组合的稳定 key（排序后 join，保证 A+B 与 B+A 同 key）。 */
export function bandKey(band: TenureBand): string {
  return band.managers
    .map(m => m.name)
    .sort()
    .join(" / ");
}

/** 稳定字符串 → 调色板下标（同一组合恒得同一颜色，与出现顺序无关）。 */
function paletteIndex(key: string, size: number): number {
  if (size <= 0) return 0;
  let hash = 0;
  for (let i = 0; i < key.length; i += 1) {
    hash = (hash * 31 + key.charCodeAt(i)) | 0;
  }
  return Math.abs(hash) % size;
}

/** 色带标签：独管写名字，共管写「A / B · 共管」，在任附「在任」。 */
export function bandLabel(band: TenureBand): string {
  const names = bandKey(band);
  if (!names) return "";
  const suffix = band.is_co_managed ? " · 共管" : "";
  return `${names}${suffix}`;
}

/**
 * 构造 markArea + 图例。
 *
 * @param bands 后端返回的任期色带
 * @param dates 净值图当前日期轴（ISO，升序）
 * @param palette 真实色值调色板（getChartPalette()）
 * @param alpha 色带透明度（淡底不盖住净值曲线）
 */
export function buildTenureMarkArea(
  bands: TenureBand[],
  dates: string[],
  palette: string[],
  alpha = 0.12
): TenureMarkArea {
  const data: TenureMarkArea["data"] = [];
  const legendMap = new Map<string, TenureLegendItem>();
  for (const band of bands || []) {
    const mapped = mapBandToAxis(band, dates);
    if (!mapped) continue;
    const key = bandKey(band);
    const color =
      palette[paletteIndex(key, palette.length)] ?? palette[0] ?? "";
    const label = bandLabel(band);
    const startValue = dates[mapped.startIdx];
    const endValue = dates[mapped.endIdx];
    data.push([
      {
        xAxis: startValue,
        name: label,
        itemStyle: { color, opacity: alpha },
        label: {
          show: true,
          formatter: label,
          position: "insideTop",
          fontSize: 10,
          color
        }
      },
      { xAxis: endValue }
    ]);
    if (!legendMap.has(key)) {
      legendMap.set(key, {
        key,
        label,
        color,
        is_co_managed: band.is_co_managed
      });
    }
  }
  return { data, legend: Array.from(legendMap.values()) };
}
