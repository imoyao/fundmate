# 导入页 UI 统一（文件导入 × 连接器流水导入）

> 状态：实施中（2026-12-16，P4 第二步）
> 上游文档：`docs/dev/unified-connectors-and-import.md` §1.3 / §3.4
> 参照模式：`docs/design/account-dialog-form.md`（档位判定 + 量测基线）

## 一、问题

`mcp-import`（连接器流水导入）与 `import`（对账单/文件导入）两套页面各自演化，2026-12-16 盘点：

| # | 现象 | 证据 |
|---|---|---|
| 1 | 按钮档位混用：两套页面 84 处 `size="small"`（24px）与 9 处 `size="large"`（40px）、4 处 `size="default"`（32px）并存，同一排 24px 与 40px 并排出现过 | `guard_import_ui --report` 实测（84） |
| 2 | 字阶绕过 token：3 处 `font-size: *em`（px 已被 stylelint `declaration-property-value-disallowed-list` 全局禁，em 是放行口子） | stylelint 只拦 px |
| 3 | 错误行没有行动出口：mcp-import 错误行 popover 已展示原因 + 上游原始数据（`raw`），但用户看完只能自己开手动记账凭记忆重敲 | `FlowPreviewTable.vue` popover 无 action |
| 4 | 守卫缺失：按钮同高、字阶越级无机器守卫，规范只在散文里 | §3.4 未落地 |

## 二、设计决策

### 2.1 按钮两档（判定规则）

Element Plus 高度映射：`large`=40px、`default`=32px、`small`=24px。

| 档位 | el-button size | 用途 | 判定 |
|---|---|---|---|
| 行动区 | `large`（40px） | 页面主 CTA（确认导入等），一屏至多一组 | ✅ 允许 |
| 工具条 | `default`（32px） | 表格工具、次级操作、行内按钮 | ✅ 允许 |
| 违规档 | `small`（24px） | — | ❌ 存量基线只减不增，清零为终态 |

**理由**：两档在视觉节奏上够用（行动 vs 工具），第三档只带来「同一排两种高度」的对齐事故；与弹窗宽度档位（`account-dialog-form.md`）同一思路——档位少、判定硬、可机器化。

**不改**：`PreviewTable.vue` 行内操作区的 `min-height: 24px`（紧凑行操作是刻意设计，非 el-button size 语义）。CSS 高度覆盖**不禁止但受管**：守卫 R3 以基线零增长看住「`.el-button` 选择器内声明 height」——存量 1 处即上述刻意设计，将来再加覆盖必须显式动基线、在 PR 里说明理由。

### 2.2 状态标签共享组件

- 新组件 `import/components/ImportStatusTag.vue`：`variant` 四语义色
  `success | warning | info | danger`（二期起，与 EP type / colors.css 语义
  token 对齐）+ `appearance` 双形态（`text`=纯文字，mcp-import 预览表既有视觉；
  `pill`=胶囊，内部渲染 el-tag，import/ 页状态列既有视觉）；
- 业务映射留各页，组件只管视觉：mcp-import 三态直传 variant；import/ 页
  `StatusKind → variant` 唯一映射在 `composables/statusVariant.ts`
  （`Record<StatusKind, …>`，状态种类漏配色即编译错，配套 `statusVariant.spec.ts`）；
- `mcp-import/FlowPreviewTable.vue` 三态（new→success / dup→info / error→danger）
  与 `import/StatusCell.vue` 11 分支（一期未动的交互列）二期均收敛到本组件，
  tooltip / 交互语义原样保留在 usage 处。

### 2.3 错误行补录出口

popover 在「上游原始数据」之后追加两个动作：

1. **复制原始数据**：`navigator.clipboard.writeText`，TSV `键\t值` 行格式（可贴进 Excel / 手动记账备注核对）；
2. **去手动记账补录**：`router.push('/investment/manual')`，文案明确「此行不会自动导入，需人工补录」。

**不做预填**：手动记账页的预填机制是 position-id 语义（转场内/卖出），与「凭空补一笔」不同构；query 预填需改 manual 表单状态机，属独立卡。复制到剪贴板已覆盖「核对无误后重敲」的最低可用路径。

### 2.4 机器守卫（`scripts/guard_import_ui.py`）

扫描范围：`frontend/src/views/asset/investment/{import,mcp-import}/**/*.{vue,ts}`。

| 规则 | 判定 | 形态 |
|---|---|---|
| R1 `size="small"` 计数（**仅 el-button 开标签内**） | 按文件基线只减不增，新增即挂 PR | 基线 `scripts/import-ui-baseline.json`，`--report` 回写 |
| R2 `font-size: *em` 计数 | 同上（px 已由 stylelint 全局禁，不重复） | 同上 |
| R3 el-button 高度覆盖（`height`/`min-height` 直接声明在 `.el-button` 选择器内） | 同上 | 同上 |

**R1 口径修正（二期，2026-12-16）**：一期用字符串正则抓任意 `size="small"`，
把 el-tag(21) / el-table(4) / el-input(3) / el-select(5) / el-date-picker(1) /
SegmentedControl(2) 的 small 也误计入 84 处基线——这些是表格行密度语义
（20px 紧凑标签、单元格输入框），**不是按钮档位债**。二期收窄为「el-button
开标签内」（引号感知扫描，属性值含 `>` 如 `v-if="…length > 1"` 不截断），
非按钮组件移出扫描；同期 48 处按钮档全部升至 `default`（删属性即缺省档），
按钮档清零为终态达成。el-tag 的 small 不在两档判定管辖内（§2.1 只约束按钮）。

**R2 清零（收尾，2026-12-16）**：3 处 `font-size: *em` 是符号/标点的相对
缩放惯用法（对勾 0.7em / 连接线 0.65em / 箭头 0.85em），换成字号 token
会放大符号、改坏视觉；改为**等价百分比**（70% / 65% / 85%），视觉零变化，
而 `%` 与 rem 同属本仓放行惯用法（守卫脚本注释明确不重复管），em 基线归零。
回归网加「% 不计数」探针钉住口径。终态基线：`small=0`、`em_font=0`、
`btn_height=1`（`PreviewTable` 行内操作区的刻意紧凑设计，唯一受管覆盖）。

基线策略照 `guard_service_size.py`：**只减不增**（当前计数即天花板），回归网 `scripts/tests/test_guard_import_ui.py` 含新增违规 GROW 探针与基线贴合校验。CI 接线：加进「前端设计语言回潮」守卫 job（不新增 job，`gate.needs` 不动），`changes.frontend` filter 登记 script + baseline + 回归网三件（不登记则「只改守卫」的 PR 静默不跑）。

## 三、验收判据

- [x] `ImportStatusTag` 两页语义一致：variant 统一为四语义色词汇；mcp-import
      预览表三态视觉与改前等价（text 形态样式原样迁出）；import/ 页状态列
      pill 形态即 el-tag 壳（视觉等价），tooltip / 交互原样保留
- [x] 错误行 popover：复制剪贴板内容为 TSV；跳转 `/investment/manual` 可达（一期）
- [x] 守卫：R1 收窄到 el-button（回归网含 el-tag 不计数 / 多行 / 属性值含 `>`
      探针）；按钮档 `size="small"` 清零（48→0）；R2 `font-size: *em` 清零
      （3→0，等价百分比改写、视觉零变化）；基线回写，终态 `small=0 /
      em_font=0 / btn_height=1`；人为新增 `size="small"` 或 em 字号时挂 PR
      （回归网 GROW 探针证明）
- [x] CI：frontend job 唤起 filter 覆盖守卫三件（一期）；全部门禁绿
