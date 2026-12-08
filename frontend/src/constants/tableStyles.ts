/**
 * `el-table` 表头 / 单元格的字号字重基线（全站共用）。
 *
 * 视觉基线（边框 / 表头底色 / 行 hover / 文字色）由 `src/style/el-table.css` 统一维护，
 * 页面不得再用 `:deep(.el-table ...)` 覆盖；这里只放基线未定义的两项。
 *
 * 原在 `views/asset/inventory/constants.ts`（页内三张表共用）。2026-12-02 类现金明细
 * 收口成跨页共享组件（全面盘点 + 账户详情）后上移——共享组件不能反向依赖某个页面的
 * constants；inventory 侧保留 `INVENTORY_TABLE_*` 旧名 re-export，调用点无需改动。
 */
export const TABLE_HEADER_STYLE = {
  color: "var(--text-tertiary)",
  fontWeight: "500",
  fontSize: "13px"
};

export const TABLE_CELL_STYLE = {
  color: "var(--text-secondary)"
};
