export interface BatchTargetOption {
  /** 列表内的稳定键：提醒中心用自选行 id，配比页用 symbol */
  id: string;
  symbol: string;
  name?: string | null;
  assetType?: string | null;
  /** 右侧副信息（如“股票类 · 已设 1 条”“当前 60%”） */
  meta?: string;
}
