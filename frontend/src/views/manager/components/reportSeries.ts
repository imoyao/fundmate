// 报告页图表 series 契约。独立成 .ts 文件而非从 .vue 导出，
// 使 `tsc --noEmit`（CI typecheck 第一步）也能解析该类型。

export type ReportSeries = {
  name: string;
  data: Array<number | null>;
  /** 折线（默认）或柱 */
  kind?: "line" | "bar";
  /** CSS 变量名；不传按 `DEFAULT_COLORS` 顺序取 */
  colorVar?: string;
  /** 虚线：辅助口径（基准），与主口径区分 */
  dashed?: boolean;
  /** 面积填充（回撤用） */
  area?: boolean;
  /** 按数值正负着色（滚动超额、分年度超额用） */
  colorBySign?: boolean;
};
