/** OverflowChips 的单条输入（#1864） */
export interface OverflowChip {
  key: string;
  label: string;
  /** 用户数据色（可选，缺失回退中性 token） */
  color?: string;
  /** 是否可点击编辑（有 id 的真实自选行） */
  clickable?: boolean;
}
