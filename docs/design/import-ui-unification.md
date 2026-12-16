# 导入页 UI 统一（文件导入 × 连接器流水导入）

> 状态：实施中（2026-12-16，P4 第一步）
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

- 新组件 `import/components/ImportStatusTag.vue`：`variant: new | dup | error` + 默认 slot 文案；样式单一真相源（语义色、圆角、focus-visible）；
- `mcp-import/FlowPreviewTable.vue` 三态（新增 / 本地已有 / 无法导入）换用；
- `import/` 页状态列有交互语义（修正入口、代码匹配），**本期不动**，二期收敛到同一组件；
- 放在 `import/components/` 而非全局 `components/`：两个消费方都在 `asset/investment/` 子树（`mcp-import` 已从这里导入 `ImportFlowCard`，先例成立），避免污染全局命名空间。

### 2.3 错误行补录出口

popover 在「上游原始数据」之后追加两个动作：

1. **复制原始数据**：`navigator.clipboard.writeText`，TSV `键\t值` 行格式（可贴进 Excel / 手动记账备注核对）；
2. **去手动记账补录**：`router.push('/investment/manual')`，文案明确「此行不会自动导入，需人工补录」。

**不做预填**：手动记账页的预填机制是 position-id 语义（转场内/卖出），与「凭空补一笔」不同构；query 预填需改 manual 表单状态机，属独立卡。复制到剪贴板已覆盖「核对无误后重敲」的最低可用路径。

### 2.4 机器守卫（`scripts/guard_import_ui.py`）

扫描范围：`frontend/src/views/asset/investment/{import,mcp-import}/**/*.{vue,ts}`。

| 规则 | 判定 | 形态 |
|---|---|---|
| R1 `size="small"` 计数 | 按文件基线只减不增，新增即挂 PR | 基线 `scripts/import-ui-baseline.json`，`--report` 回写 |
| R2 `font-size: *em` 计数 | 同上（px 已由 stylelint 全局禁，不重复） | 同上 |
| R3 el-button 高度覆盖（`height`/`min-height` 直接声明在 `.el-button` 选择器内） | 同上 | 同上 |

基线策略照 `guard_service_size.py`：**只减不增**（当前计数即天花板），回归网 `scripts/tests/test_guard_import_ui.py` 含新增违规 GROW 探针与基线贴合校验。CI 接线：加进「前端设计语言回潮」守卫 job（不新增 job，`gate.needs` 不动），`changes.frontend` filter 登记 script + baseline + 回归网三件（不登记则「只改守卫」的 PR 静默不跑）。

## 三、验收判据

- [ ] `ImportStatusTag` 两页语义一致；mcp-import 预览表三态视觉与改前等价（截图目视）
- [ ] 错误行 popover：复制剪贴板内容为 TSV；跳转 `/investment/manual` 可达
- [ ] 守卫：当前基线全绿；人为新增 `size="small"` 时挂 PR（回归网 GROW 探针证明）
- [ ] CI：frontend job 唤起 filter 覆盖守卫三件；全部门禁绿
