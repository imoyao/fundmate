# AI 识别入口统一与草稿槽按域化 · 实施方案

> 2026-12-08。上游调研见
> `unified-import-entry-evaluation-2026-08-16.md`、
> `ai-recognizer-architecture-2026-08-13.md`。
> 本文只写「怎么改」，事实依据均标注到文件与行号，改动时可逐条核对。

---

## 0. 决策（用户 2026-12-08 拍板，不再讨论）

| # | 决策 | 含义 |
|---|---|---|
| D1 | **对账中心彻底放弃原地确认入库** | 只保留「有 N 条待入库草稿 → 去导入页核对」的链接，不再有 commit 按钮 |
| D2 | **AI 识别输入彻底内联** | 不留任何 AI 弹窗；导入向导 Step 1 内分段承载，与文件上传并列 |
| D3 | **重复行默认不勾选** | 与后端「重复默认跳过」一致；要导需逐行手动勾（#1882 逃生门保留） |

配套：**一次做完，不拆期**。改动互相依赖（草稿槽、确认入口、组件退役），拆开会出现两套槽并存的中间态。

---

## 1. 问题陈述

同一件事——「把外部数据搬进来」——系统给了两个终点不同的核对界面：

| | 导入向导 Step 2 | 识别弹窗 `RecognizerImportModal` |
|---|---|---|
| 可编辑 | ✅ 可编辑单元格、批修面板、基金匹配抽屉、卖出补腿 | ❌ **零个输入控件**（`grep -c "el-input\|editable"` = 0） |
| 列宽 | 全页，`PreviewTable` 自适应 | 10 列合计 1140px 塞进 `min(720px, 100vw-32px)`，必然横滚 |
| 重复行 | 默认不勾（`isAutoSelectableRow` 排除 `is_duplicate`） | 全量提交，无勾选概念 |
| 草稿 | `recon-draft`，含 `currentStep/selectedKeys/selectedMode` | `recon-draft:recognizer`，三者全缺 |
| 确认入库 | 预览勾选 → `confirmImport` | 对账中心 `commitCandidates` 直接提交（**绕过预览**） |

结论：**弹窗那条路是弱核对 + 直接入库的捷径**。删掉弹窗、合并到 Step 2，等价于关掉这条捷径。

---

## 2. 现状事实（均已核对代码）

### 2.1 四处 AI 入口的真实形态

| 入口 | 组件形态 | 场景 | 结果去向 |
|---|---|---|---|
| 导入向导 Step 0「AI 识别」卡片 | **弹窗** `AiImportModal` → `onAiRowsFound` → Step 2 | `txn_import` | 导入预览（**已经是正确形态**，只差去掉弹窗壳） |
| 对账中心「AI 识别」 | **弹窗** `RecognizerImportModal` | `txn_import` / `holding_import` | 对账草稿 `:recognizer` → 原地 commit |
| 记一笔抽屉「AI 识别 >」 | 同上的弹窗（上一轮 #3503 已改为跳对账中心） | `txn_import` | 同上 |
| E 账户页 AI 识别 | **内联面板** `EaccountAiPanel`（`div.ai-import-panel`，非 dialog） | `holding_import` | 持仓预览 → `handleReconcile` |
| 自选页 | `OcrImportModal` | `watchlist_import` | 直接加自选 |

**关键旁证**：持仓域（A）的 AI 已经是内联全页面板，视觉与合规均已验证（`#1731` 修过 `--brand-600` 实底白字 3.02:1 不达 AA，改用 `SegmentedControl` small 档；`scripts/guard_segmented.py` 守着回潮）。**C 域照抄 A 域即可，不是新设计。**

### 2.2 向导内部三种输入，行为不一致

| Step 0 卡片 | 行为 | 性质 |
|---|---|---|
| 上传文件 | `goToUploadStep()` → `currentStep = 1` | 站内 |
| 手动批量录入 | `router.push({ name: "InvestmentManual" })` | **离站**（跳 `/investment/manual`） |
| AI 识别 | `showAiModal = true` | **弹窗**（第三条路） |

三张并列的卡片，三种导航语义。弹窗是异类——「上传文件」是站内的，AI 没有理由不是。

### 2.3 草稿槽的真实缺陷

```ts
// useReconDraft.ts:112
const draftKey = (): string => `${KEY_PREFIX}`;          // 恒 "recon-draft"，domain 不进 key
const RECOGNIZER_KEY = `${KEY_PREFIX}:recognizer`;        // 独立槽
```

写入方有两个，写的是**同一个 key**：

- 交易导入（域 C）`useImportWizard.ts:1083 persistDraft`
- 持仓导入（域 A）`useEaccountImport.ts:549 persistDraft`

两边读取时都做域过滤：

```ts
// useImportWizard.ts:1110
if (draft.domain !== draftDomain) return false;
```

于是：**后保存的覆盖先保存的，被覆盖那份既看不见、也不能恢复、且零提示。**

`:recognizer` 独立槽（#1250 P3-1）就是为了绕开这条。所以它是**补丁，不是能力**。

### 2.4 独立槽没有任何独有能力（逐字段）

| 能力 | `recon-draft` | `recon-draft:recognizer` |
|---|---|---|
| `domain` / `ledgerId` / `savedAt` | ✅ | ✅ |
| `currentStep` | ✅ | ❌ |
| `selectedKeys` | ✅ | ❌ |
| `selectedMode` | ✅ | ❌ |
| TTL / 存储 | 7 天 / localForage | 同 |

「混合交易 + 持仓」是伪能力：`saveRecognizerCandidates` 有互斥校验（`txn` 必须域 C、`holding` 必须域 A，`useReconDraft.ts:226-234`），而 `buildCandidates` 每次只按单一场景产出——两种 kind 同时存在根本存不进去。`ReconDraftSummary.vue` 渲染两个 panel，其中一个**永远是空的**。

### 2.5 第 3 点决策已有现成实现

```ts
// previewPredicates.ts:176
export function isAutoSelectableRow(row: PreviewRow): boolean {
  return (
    !row.is_duplicate && !row.error && !isRowBlocked(row) &&
    !isMissingCode(row) && !row.is_cash_transfer &&
    !row._ignored && !row.consumed_by
  );
}
```

`onAiRowsFound`（`useImportWizard.ts:210`）→ `selectAllValid()` 用的就是它。**重复行默认不勾已经成立**，本次只需不破坏这条路径。真正违反 D3 的是弹窗那条路（全量提交、无勾选）。

### 2.6 两域的不对称是设计，不要拉平

| | 域 C（交易） | 域 A（持仓） |
|---|---|---|
| 勾选态 | 有（`selectedKeys`） | **无**（`EaccountParsePreview` grep 零命中） |
| 提交范围 | 勾选的行 | 全量 `previewRows` |
| `currentStep` | `>=2 → 2`（回预览） | 恒 `0`（#1694：result 不存草稿，写 1 会恢复后内容区空白） |
| 错误行 | 可跳过 | `errorCount > 0` 直接拦（`handleReconcile:476`） |

迁移时**保留**这些差异，不要为了「结构统一」给 A 域硬塞勾选态。

---

## 3. 目标结构

### 3.1 一条规则

> **批量录入只有一个核对界面 = 导入向导 Step 2（`PreviewStep`）。**
> AI 识别是 Step 1 的一种输入方式，与文件上传并列，不是独立通道。

### 3.2 拓扑

```
Step 0 选账户 + 选输入方式（三卡并列）
  ├─ 上传文件      → Step 1「文件」档 → Step 2 预览 → 结果
  ├─ AI 识别       → Step 1「截图/文本」档 → Step 2 预览 → 结果   ← 本次改造
  └─ 手动批量录入   → /investment/manual（离站，保持不变）

对账中心：不再有 AI 按钮、不再有 commit 按钮，只留文字链「有 N 条待入库草稿 → 去导入页核对」
记一笔抽屉：「AI 识别 >」→ 跳 /inventory/investment/import（带 ai=1 预选 AI 档）
```

### 3.3 草稿槽：按域分槽

```
recon-draft:C   ← 交易：文件导入 + AI 识别共用（同域同语义，都是「这批数据」）
recon-draft:A   ← 持仓：文件 / AI / 手动共用
recon-draft:recognizer  ← 退役，内容迁移到 C/A
```

同域内不同输入方式共享一份草稿是**正确语义**：用户换了输入方式，上一批未提交的行仍然要能找回。跨域互不覆盖修掉 2.3 的静默丢失。

---

## 4. 改动清单

八项，按依赖顺序。每项给出落点与判据。

### 4.1 `useReconDraft.ts` — 槽 key 按域化 + 旧草稿迁移

**改**：
- `draftKey(domain: ReconDomain)` 取代无参版本：`` `${KEY_PREFIX}:${domain}` ``
- `saveDraft` / `getDraft` / `getDraftWithSet` / `discardDraft` / `hasDraft` 全部接 `domain` 参数
- 新增 `migrateLegacyDrafts()`：
  1. 读旧 `recon-draft` → 有 `domain` 则写入 `recon-draft:<domain>`，**写入成功后**再删旧键
  2. 读 `recon-draft:recognizer` → 按候选 `kind` 推 domain（`txn`→C / `holding`→A），转成 `ReconDraftPayload` 写入对应域槽，再删旧键
  3. 任一步失败只 `console.warn`，**不删任何东西**（localForage 无事务，宁可留旧数据下次重试）

**判据**：
- 迁移幂等：连跑三次结果一致，不产生重复、不丢数据
- 旧 `:recognizer` 的 `candidates` 必须转成 `rows` 并补 `currentStep=2`（它不是 `PreviewRow` 结构，需经 `addRowKeys` 补 `_rowKey`）
- **迁移失败不得删源**：写入 `await` 成功后才 `removeItem`

**风险点**：`:recognizer` 的行是 `OcrTxnRow & {kind}`，没有 `_rowKey`、`ledger_id` 可能为空。迁移要复用 `onAiRowsFound` 的归一化逻辑，**否则恢复出来的行无法勾选/提交**。建议把该归一化抽成独立纯函数，迁移与 `onAiRowsFound` 共用一份。

### 4.2 `useImportWizard.ts` — 读写 `:C`

- `persistDraft` / `checkDraft` / `restoreDraft` / `discardCurrentDraft` 传 `draftDomain`（已是 `"C"`）
- `checkDraft` 里的域过滤 `if (draft.domain !== draftDomain) return false` 降级为**双保险**（key 已按域隔离，此判断仍保留，防手工改 key）
- 挂载时先 `await migrateLegacyDrafts()` 再 `checkDraft()`

**判据**：存在 A 草稿时导 C，A 草稿**不被覆盖**，`hasDraft(A)` 仍为 true。

### 4.3 `useEaccountImport.ts` — 读写 `:A`

- 同样传 `draftDomain`（`"A"`）
- **不补** `selectedKeys` / `selectedMode`（见 2.6，A 域无勾选态）
- `currentStep` 保持 `0`

**判据**：存在 C 草稿时导 A，C 草稿不被覆盖。

### 4.4 新建 `AiInputPanel.vue`（内联形态），退役 `AiImportModal.vue`

从 `AiImportModal.vue`（335 行）剥掉 `el-dialog` 外壳与 `#footer`，保留：

- `SoftBanner` 配额三态条
- `el-tabs`：图片（`ImageUploader`）/ 文本（`el-input textarea`）
- `recognitionHint` 提示
- 「开始识别」按钮移到面板底部
- `duplicateNoticeOf` / `duplicateRowsNoticeOf`（#3502 已加）原样带过来

`AiImportModal.vue` 删除。`useImportWizard` 里 `showAiModal` / `openAiImport` 改为 `inputMode` 状态。

**判据**：
- 组件内 grep 无 `el-dialog`
- 保留 `duplicateNoticeOf` 与 `duplicateRowsNoticeOf` 调用（上一轮补的提示不能丢）

### 4.5 `UploadStep.vue` — 三段输入分段

模板加一个 `SegmentedControl`「上传文件 / 截图识别 / 粘贴文本」，由 Step 0 选定的卡片预置初值：

| 档位 | 渲染 |
|---|---|
| 文件 | 现有 `ModeSelect` + `TemplateDownloadSection` + `UploadArea` + `FormatGuide`（不动） |
| 截图 / 文本 | `AiInputPanel` |

`UploadStep.vue` 现 87 行，预计 +20~30 行（分段 + 条件渲染）。若越过 `check_vue_size --threshold 400`，把三段渲染再拆一层子组件——**不要靠删注释压行数**。

**判据**：Step 1 三个档位互斥渲染，文件档行为与改动前逐像素一致（现有文件导入链路零回归）。

### 4.6 `index.vue` + `LedgerSelectStep` — 卡片改为站内跳转

- `onAiImport()`：`openAiImport()` → `goToUploadStep({ input: "ai" })`（新增可选参数，默认 `"file"`）
- 删 `AiImportModal` 挂载点与 `showAiModal` 绑定
- Step 0 卡片文案「AI 识别后逐行核对入账」保持（语义已兑现）

**判据**：点「AI 识别」卡片后 URL 不变、`currentStep === 1`、`showAiModal` 标识消失。

### 4.7 对账中心撤掉 AI 与 commit

- `ReconActionHero.vue`：移除「AI 识别」按钮，保留「导入交割单」文字链（跳 `/inventory/investment/import`）
- `ReconDraftSummary.vue`：两个 `RecognizerCandidatesPanel` 改为一行链接文案，`commit` / `discard` / `remove` 事件全部移除
- `useWorkbenchDomains.ts`：删 `commitCandidates` / `discardCandidates` / `removeCandidate` / `loadRecognizerCandidates` / `recognizerCandidates` 状态
- 删除 `RecognizerCandidatesPanel.vue`

**判据**：
- 对账中心全目录 grep `commitCandidates` / `confirmImport` 零命中
- 存在待入库草稿时，页面显示「有 N 条待入库草稿」且点击跳到导入页

### 4.8 记一笔抽屉跳导入页（回退 #3503 的落点）

`TransactionDrawer.vue`：`goToAiRecognize()` 的目标从 `ReconcileWorkbench?recognize=1` 改为 `InvestmentImport?ai=1`。

同时清理 #3503 留在 `useWorkbenchActions.ts` 的 `route.query.recognize` 分支（4.7 撤掉 AI 后它指向不存在的弹窗）。

**判据**：抽屉点「AI 识别 >」落到导入向导 Step 1 的 AI 档，`currentStep === 1`。

### 4.9 组件与共享函数收尾

| 文件 | 处置 |
|---|---|
| `RecognizerImportModal.vue` | 删除 |
| `recognizerImport/useRecognizerImport.ts` | 删除（弹窗编排） |
| `recognizerImport/RecognizerPreviewTable.vue` | 删除（只读表被 `PreviewTable` 取代） |
| `recognizerImport/recognizerImportModel.ts` | **保留但瘦身**：`duplicateNoticeOf` / `truncationNoticeOf` / `canRecognizeOf` 迁到 `@/constants/ocr`；`buildCandidates` / `countMissingCode` / `domainOf` 随弹窗删除 |
| `recognizerImport/__tests__/recognizerImportModel.spec.ts` | 随函数搬迁拆到 `constants/__tests__/ocr.spec.ts`，删除针对弹窗的契约断言 |
| `RecognizerCandidatesPanel.vue` | 删除 |

**判据**：全仓 `grep -rn "RecognizerImportModal\|recon-draft:recognizer\|commitCandidates" frontend/src` 零命中。

---

## 5. 反向压力测试（改动前先确认答案）

| 场景 | 期望行为 | 若不满足则 |
|---|---|---|
| 有 A 草稿（50 行持仓）时去导 C | A 草稿完好，C 另起一份 | 槽 key 未真正按域隔离 |
| 有 C 草稿时去导 A | C 草稿完好 | 同上 |
| 迁移中途 `setItem` 失败 | 旧 `:recognizer` 仍在，下次重试 | 删源早于写入成功 = 数据丢失 |
| 旧 `:recognizer` 迁移后恢复 | 行可勾选、可编辑、可提交 | 归一化没补 `_rowKey` / `ledger_id` |
| AI 识别 59 条含 8 条重复 | 预览表 8 条不勾，提示「其中 8 条与已有记录重复」 | `selectAllValid` 被绕过 |
| 用户手动勾上重复行提交 | 允许（#1882 逃生门），回执如实报 `keptCount` | 硬拦 = 替用户删账 |
| AI 识别后不提交就关页 | 草稿保住，重进可恢复 | `persistDraft` 没触发 |
| 两个标签页同开同一域 | 后保存覆盖前者（已知限制，不修） | 若声称已修则属过度设计 |
| 抽屉 AI 识别 | 落 Step 1 AI 档，不是对账中心 | 4.8 未生效 |

---

## 6. 风险与回滚

| 风险 | 影响 | 缓解 |
|---|---|---|
| 草稿迁移丢数据 | 用户未提交的行消失 | 写成功才删源；失败不删；迁移前 `hasLegacy` 检查幂等 |
| `:recognizer` 行结构转换不全 | 恢复后行不可操作 | 归一化复用 `onAiRowsFound` 同一份函数，不另写 |
| 删除对账中心 commit 后仍有入口残留 | 用户点了报错 | 4.7 判据用 grep 兜底 |
| `UploadStep` 膨胀 | 体积守卫红 | 超 400 行就拆子组件，不删注释压行 |
| `prettier`/`eslint` 漏掉新文件 | CI 红（上一轮已踩） | 新增文件必须进 `--write` 的 FILES 清单 |

**回滚**：整体回退到 `origin/dev` 即可。草稿槽在 localForage（浏览器本地），代码回退后旧 `recon-draft` 键不再被读——应保留一次「读到 `:C`/`:A` 但代码不认识时回落旧键」的双读窗口，**至少保留一个版本周期**再删旧键读取逻辑。

---

## 7. 验收标准

- 导入向导 Step 0「AI 识别」卡片 → Step 1 AI 档，URL 不变、`currentStep===1`，无任何 dialog 出现
- Step 2 预览与文件通道同构：可编辑单元格、批修、基金匹配、勾选全部可用
- 重复行默认不勾（`is_auto_selectable` 判据），提示条显示重复条数
- 对账中心无 AI 按钮、无 commit 按钮；有草稿时显示跳转链接
- 记一笔抽屉 AI 识别落导入向导，不落对账中心
- 跨域草稿互不覆盖（A↔C 双向验证）
- 旧 `recon-draft` / `recon-draft:recognizer` 迁移后行可操作，迁移失败不丢源
- 全仓 grep `RecognizerImportModal` / `commitCandidates` / `recon-draft:recognizer` 零命中
- 门禁：`eslint` / `prettier --check` / `stylelint` / `vue-tsc` 全绿；`check_vue_size --threshold 400 --mode fail --baseline`、`check_view_thickness.py`、`guard_service_size` 通过

---

## 8. 落地顺序

依赖链（前项不做则后项无法验证）：

```
4.1 槽按域化  →  4.2 / 4.3 两侧接域槽  →  （验证跨域不覆盖）
4.4 AiInputPanel  →  4.5 UploadStep 接入  →  4.6 Step0 改站内跳转
4.7 对账中心撤 AI/commit  →  4.8 抽屉改目标（4.7 之后才能真正生效）
4.9 组件退役（最后，等前面全绿）
```

前八项完成后才能删组件——**删早了会让中间态无法回归**。

---

## 9. 未纳入本次范围（明确排除）

- **自选页 `OcrImportModal`**：`watchlist_import` 是加自选，不是批量录入，语义不同，不动
- **两标签页同域并发写草稿**：localForage 无锁，已知限制，不为它引入协商机制
- **A 域补勾选态**：无业务需求，且会改变「全量提交」语义，明确不做
- **`recon-draft` 要不要按 familyId 再分槽**：当前前端无 familyId 暴露（`useReconDraft.ts:8` 注释），不在本次范围

## 10. 落地偏差（as-built 记录，2026-12-08）

计划与实现在下列位置不同，以代码为准：

| # | 计划写的 | 实际做的 | 原因 |
|---|---|---|---|
| 1 | 状态名 `inputMode` | `importSource: Ref<ImportSource>`，`ImportSource = "file" \| "ai-image" \| "ai-text"` | `inputMode` 与「文件 / 图片 / 文本」三值不对应（`mode` 在面板里已有 image/text 两值语义），改名避免两个 `mode` 互相混淆 |
| 2 | `openAiImport()` → `goToUploadStep({ input: "ai" })` | `openAiImport()` → `goToUploadStep("ai-image")`；`goToUploadStep(source: ImportSource = "file")` | 对象参数只有一个键、没有第二个可选键，直接传字符串更省一层解构 |
| 3 | 未列 | 额外删除 `dropCandidateAt()` 及其 spec `reconDraftCandidates.spec.ts` | `RecognizerCandidatesPanel` 删除后它已无消费方（「逐条移除候选」只服务于对账中心的原地核对），留着是死代码；4 条用例随函数一起失效，不是「改用例凑绿」 |
| 4 | `recognizerImportModel.ts` 保留 | 瘦身到只剩 `PreviewRow` 类型 + `truncationNoticeOf`（自选页 `OcrCandidateList` 仍在用） | 其余（`duplicateNoticeOf` / 限额文案 / 候选构造）随弹窗退役；`duplicateNoticeOf` 迁至 `constants/ocr.ts`，三处（导入面板 / A 域 / 抽屉）统一引用 |
| 5 | 未列 | `scripts/guard_reverse_entry.py` 与回归网注释更新（`RecognizerImportModal` 标注已退役，样本保留作历史参照） | 守卫逻辑不变；只避免「拿去对照的组件已不存在」把后来人带偏 |
| 6 | 未列 | 同步 `docs/spec/decisions.md`（D164）/ `soft-banner.md` / `tech-debt.md` / `design/account-dialog-form.md` | 四处仍把已删组件当现行文件引用（弹窗宽度、额度提示条、`.ocr-primary-btn` 收敛点、`RecognizerUsageBanner`），不改就是规格漂移 |

**验收实测（2026-12-08，worktree `fm-ai-unify`）**：`vitest` 254 文件 / **3236 例全绿**；`vue-tsc` 0 错；`eslint` / `prettier --check` / `stylelint` 全过；`node --test "scripts/tests/*.test.js"` **635 例全绿**；`check_vue_size --threshold 400 --mode fail --baseline ../scripts/vue-size-baseline.json` → `VUE_EXIT=0`（**必须带 `--baseline` 指向文件**，只写 `--baseline` 不跟路径会退化成「无基线」模式，等于假绿）；`check_view_thickness` / `guard_service_size` / `guard_ts_any` / `guard_reverse_entry` / `guard_segmented` / `guard_rule_registry` / `check_api_conventions` / `check_design_doc_index` 全 OK。改动总量 42 文件 **+566 / −2575**（净删 2009 行）。
