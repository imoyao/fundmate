# AI 批量导入弹窗重构规格

> 状态：已实施（PR #3790 / #3791）；文末「待确认」项与验收清单以最终实现为准。
>
> 基于 `frontend/design.md` v2.3.4 设计语言。源截图为「粘贴文本」态的 AI 批量导入弹窗；
> 对应真实组件 `frontend/src/components/QuickEntry/OcrImportModal.vue` 及其子组件。
> 本文为规格交付（无 Ardot 画布），配套高保真预览见 `ocr-import-redesign-preview.html`。

## 1. 任务摘要

- **目标**：把截图中的 AI 批量导入弹窗重构到多多贝设计语言，消除「实心红底白字选中态」等与 design.md 冲突的观感。
- **受众**：已在记账、需要批量把基金/股票代码导入自选的投资者。
- **场景**：从全局「记一笔」入口打开弹窗，在「粘贴文本」页签输入代码后点「开始识别」。
- **交付形态**：桌面端弹窗组件（1440 视口下居中，弹窗宽 `min(720px, 100vw - 32px)`）。
- **成功标准**：
  1. 分段切换为软按钮选中态，符合 design.md §Segmented 的 #1731/#2199 裁决。
  2. 颜色、字号、间距、圆角、阴影全部可在 §5 token 表逐项对上，无字面量硬编码。
  3. 正文对比度 ≥ 4.5:1，禁用态按 WCAG 1.4.3 豁免登记。

## 2. 信息架构

单一弹窗，自上而下六个区块（优先级 P0 为任务闭环必需）：

| 区块 | 目的 | 优先级 | 高度占比 |
|------|------|--------|----------|
| 标题栏 | 标识弹窗 + 关闭出口 | P0 | ~14% |
| 额度通栏 | 告知今日剩余 AI 导入次数 | P1 | ~10% |
| 方式分段切换 | 在「上传图片 / 粘贴文本」间切换 | P0 | ~10% |
| 格式说明 | 告知输入格式与示例 | P1 | ~16% |
| 输入文本域 | 承载多行代码输入 | P0 | ~34% |
| 底栏按钮 | 取消 / 提交识别 | P0 | ~16% |

> 识别结果确认区（`OcrCandidateList`）不在本截图状态内，属于识别后的下一态，本次重构不展开。

## 3. 内容清单

全部沿用真实文案，不新造：

| 区块 | 文案 |
|------|------|
| 标题栏 | AI 批量导入 |
| 额度通栏 | ✦ 今日 AI 导入额度剩余 **29** / 30 次 |
| 分段切换 | 上传图片 · 粘贴文本（当前选中：粘贴文本） |
| 格式说明标题 | 格式说明 |
| 格式说明正文 | 每行一只，支持 6 位代码，名称可不填 |
| 格式示例 | 示例：110011 易方达中小盘 |
| 文本域占位 | 在此粘贴基金/股票代码，一行一个 |
| 底栏 | 取消 · 开始识别（无输入时为禁用态） |

> 额度数字 29 / 30 为截图快照值，运行时由 `useOcrQuota` 动态注入；三态（正常 / 紧张 / 用尽）见 §8。

## 4. 视觉方向

- **三个形容词**：温暖、克制、清晰。
- **参考锚点**：多多贝自身 design.md 暖色令牌体系；Vercel Geist 的系统性排版与信息层级。
- **反例（明确不做）**：
  - 不做截图中「粘贴文本」那种实心红底白字选中态。design.md §Segmented 的 #1731/#2199 已裁决禁止：该实心态用 `--brand-600` 配白字仅 3.02:1，且会与主操作按钮撞脸。
  - 不做渐变紫、玻璃拟态大面积铺底、纯黑标题（用 `--text-primary` 暖黑 `#2D2A24`）。
  - 不用装饰性破折号、不用眉标堆叠、不用假数据凑版式。
- **换 App 测试**：暖奶油底 `#FDFBF7` + 暖红珊瑚（涨 = 好事）绑定的是「投资记账 / 涨红」语义；换成医疗或效率工具 App，这套配色语义不成立。视觉与产品语义绑定，不是通用模板。

## 5. 设计 token

数值全部来自 `frontend/design.md` v2.3.4 与 `frontend/src/style/colors.css`，不改值。命名沿用项目 token 原名（kebab-case）。

### 颜色（含面积占比）

| token | 值 | 用途 | 面积占比 |
|-------|-----|------|----------|
| `--bg-page` | `#FDFBF7` | 弹窗外场景 / 遮罩下页面底 | 场景底 |
| `--bg-card` | `#FFFFFF` | 弹窗主体背景 | ~78% |
| `--bg-soft` | `#F5F0EB` | 分段轨道、次按钮底 | ~6% |
| `--bg-hover` | `#F2EDE8` | 次按钮 hover | 交互态 |
| `--bg-muted` | `#F5F7FA` | 主按钮禁用态底 | 禁用态 |
| `--brand-100` | `#FFF5F3` | 分段选中底 | ~3% |
| `--brand-700` | `#E34F38` | 额度数字、示例文字、分段选中字 | ~2% |
| `--brand-solid` = `--brand-800` | `#CC3D27` | 主按钮实底静息（白字 4.92:1） | ~4% |
| `--brand-solid-hover` = `--brand-900` | `#A52E1C` | 主按钮 hover（6.98:1） | 交互态 |
| `--text-primary` | `#2D2A24` | 标题、格式说明正文、次按钮字 | ~4% |
| `--text-secondary` | `#6B655C` | 额度标签、次要说明 | ~2% |
| `--text-tertiary-ink` | `#716A60` | 「格式说明」小标题 | ~1% |
| `--text-disabled` | `#C9C2B8` | 主按钮禁用字（WCAG 豁免） | 禁用态 |
| `--text-inverse` | `#FFFFFF` | 主按钮白字 | ~2% |
| `--border-light` | `#F0EBE4` | 标题栏 / 底栏分割线 | ~1% |
| `--border-default` | `#E5DDD4` | 文本域静态描边 | ~1% |
| `--color-danger` | `#D4364A` | 额度用尽、行内错误文字 | 语义态 |

> 面积比口径：暖白底合计约 78%，暖灰文字与描边约 14%，品牌红强调约 8%（数字 / 示例 / 选中字 / 主按钮）。强调色只出现在有明确语义的四处，不扩散。

### 字体

| token | 值 | 用途 |
|-------|-----|------|
| 字族（正文） | `Inter, -apple-system, "PingFang SC", sans-serif` | 全弹窗正文 UI |
| `--font-mono` | `"SF Mono", "JetBrains Mono", monospace` | 代码、额度数字、示例 |
| `--text-heading` | 20px / 600 / 行高 28px | 弹窗标题 |
| `--text-body` | 16px / 400 / 行高 24px | 格式说明正文 |
| `--text-small` | 14px / 400 / 行高 20px | 额度数字、按钮 |
| `--text-label` | 13px / 500 / 行高 18px | 「格式说明」小标题 |
| `--text-mono-small` | 14px / 400 / 行高 20px | 等宽示例、额度数字 |

> 字体优先遵循项目 design.md（正文指定 Inter），不套用通用设计指南里「避免 Inter 优先」的默认，属用户约束覆盖。

### 间距 / 圆角 / 阴影 / 描边 / 动效

| token | 值 | 用途 |
|-------|-----|------|
| `--space-2` / `--space-3` | 8px / 12px | 图标与文字、紧凑间隙 |
| `--space-compact` | 16px | tab 与说明、按钮间距 |
| `--space-standard` | 24px | 弹窗 header / body / footer 内边距 |
| `--radius-sm` | 6px | 按钮、文本域 |
| `--radius-lg` | 16px | 弹窗外框 |
| `--radius-pill` | 9999px | 分段轨道与选项 |
| `--shadow-modal` | `0 16px 48px rgba(180, 150, 130, 0.12)` | 弹窗浮起 |
| `--border-light` | 1px | header / footer 分割线 |
| 分段切换过渡 | `background-color, color 150ms ease` | SegmentedControl 规范 |
| 主按钮按压 | `transform: translateY(1px)` 120ms ease | 物理反馈 |
| 文本域焦点 | `box-shadow 0.2s ease` | 输入基线柔光单环 |

## 6. 组件清单

| 组件 | 变体 / 状态 | 关键尺寸 | 依赖 token |
|------|-------------|----------|------------|
| `el-dialog` | modal | 宽 `min(720px, 100vw - 32px)` | `--bg-card` `--radius-lg` `--shadow-modal` `--space-standard` |
| 标题栏 | default | 内边距 24px / 24px / 16px，下分割线 | `--text-heading` `--border-light` |
| `OcrUsageBanner` | 正常 / 紧张 / 用尽 | 图标 14px，数字 14px 等宽粗体 | `--text-secondary` `--brand-700` `--color-danger` |
| `SegmentedControl` | default + block，选中 = 软按钮 | 轨道 32px / padding 3px / 1px 描边；选项 26px / padding 0 14px / 13px | `--bg-soft` `--brand-100` `--brand-700` `--radius-pill` |
| `OcrTextPanel` 格式说明 | default | 标题 13px / 正文 16px / 示例 14px 等宽斜体 | `--text-tertiary-ink` `--text-primary` `--brand-700` |
| `el-input` textarea | default / focus / error | 8 行，圆角 6px，焦点柔光单环 | `--input-*` 令牌族 `--font-mono` |
| `el-button` 主 | default / hover / active / disabled | 高 40px / padding 0 24px / 圆角 6px | `--brand-solid` 族 `--text-inverse` `--bg-muted` `--text-disabled` |
| `el-button` 次 | default / hover | 高 40px | `--bg-soft` `--bg-hover` `--text-primary` |

> 分段切换强烈建议直接复用 `SegmentedControl` 组件（design.md 强制复用清单，#1717 唯一实现）。禁止页面自写分段样式或 `el-segmented`。

## 7. 布局与响应式

- 弹窗宽 `--dialog-width-wide` = `min(720px, 100vw - 32px)`，水平垂直居中。
- 桌面（≥1024）：六区块纵向单列；header / body / footer 三段，body 内用 `--space-standard` 24px 分隔。
- 窄屏（<640）：弹窗宽 `100vw - 32px`；底栏两按钮仍横排，各占 flex 1，高度保持 40px 触控热区；文本域宽度随容器收缩。
- 断点跟随设计语言统一词汇（`bp.below("sm")` = <640px），业务样式禁止手写裸 `@media (width <= Npx)`。

## 8. 交互与动效

| 触发 | 反馈 | 时长 / 缓动 | 可打断 |
|------|------|-------------|--------|
| 切换方式页签 | 选中胶囊底色与字色过渡，清空上次识别结果；切到「粘贴文本」自动聚焦文本域 | 150ms ease | 是 |
| 文本域聚焦 | 1px 品牌内描边 + 3px 12% 品牌柔光（单环，不叠双环） | 200ms ease | 是 |
| 额度扣除 | 数字 `usage-pop` 缩放 1 → 1.18 → 1 | 200ms ease | 是 |
| 主按钮 hover | 底色 `--brand-800` → `--brand-900` | 150ms ease | 是 |
| 主按钮 :active | `translateY(1px)` + 阴影消失 | 120ms ease | 是 |
| 无输入时点「开始识别」 | 禁用态 `--bg-muted` + `--text-disabled`，`cursor: not-allowed`，无按压反馈 | 无 | 不适用 |
| 额度紧张（≤2）| 数字转 `--text-primary`；用尽转 `--color-danger` 并提示 | 200ms color | 不适用 |

## 9. 验收清单

- [ ] 分段选中态为软按钮（`--brand-100` 底 + `--brand-700` 字），无实心红底白字。
- [ ] 分段复用 `SegmentedControl`，无页面自写 `role="tablist"` 或 `el-segmented`。
- [ ] 弹窗圆角 16px、阴影 `--shadow-modal`、白底，header/body/footer 内边距 24px。
- [ ] 标题 20px/600 `--text-primary`，非加粗大号黑字。
- [ ] 额度数字等宽 14px 粗体 `--brand-700`；标签 `--text-secondary`；图标弱色。
- [ ] 格式说明正文 `--text-primary`，示例等宽斜体 `--brand-700`，小标题 `--text-tertiary-ink`。
- [ ] 文本域焦点只有一圈柔光，无「内描边 + 双环」三层描边。
- [ ] 主按钮实底 `--brand-800` 白字，禁用态 `--bg-muted` + `--text-disabled`。
- [ ] 所有颜色可在 §5 token 表逐项对上，业务代码无硬编码 hex。
- [ ] 正文对比度 ≥ 4.5:1（`--text-primary` 14.30:1 / `--text-secondary` 5.77:1 / `--text-tertiary-ink` 5.34:1 白底）；禁用态按 WCAG 1.4.3 豁免并登记。
- [ ] 键盘可达：关闭、页签、按钮均可 Tab 聚焦且有 `:focus-visible` 环。

**去 AI 味观感项**

- [ ] 换 App 测试通过：暖奶油 + 涨红语义绑定投资记账，换品类不成立。
- [ ] 无默认渐变紫 / 玻璃拟态；强调色仅四处，有明确清单。
- [ ] 主次有差异：标题 / 正文 / 辅助三级靠字重与色阶区分，不只靠颜色深浅。
- [ ] 无装饰堆砌：额度通栏纯文字分层，无色块无边框。
- [ ] 无卡片套卡片：弹窗内只有一层容器，分组靠间距与分割线。
- [ ] 图标风格统一：线性图标，弱色，无孤立出挑样式。
- [ ] 容器高度跟随内容，文本域空态有清晰占位文案，无空框撑高。
- [ ] 完成度：无裁切 / 遮挡 / 缺线 / 文字错色。

## 待确认（≤5）

1. **额度数字 29 / 30**：静态预览用截图快照值，运行时由 composable 动态注入。需确认交付静态稿时是否沿用 29 / 30（影响 §3）。
2. **分段档位**：规格选 default 档（32px 轨道，视觉接近截图）；真实代码当前为 `size="small"`（24px）。是否统一为 default，还是保持 small 以零改动（影响 §6 / §9）。
3. **落地范围**：本次交付规格 + HTML 预览。真实组件 `OcrImportModal.vue` 已部分遵循 design.md（已用 SegmentedControl），是否需要在下一阶段直接改真实组件（影响整体）。

> 专项规则建议：AI 批量导入弹窗 token 对照表 — 适用场景：该弹窗及其子组件改版 — 触发条件：同一分段 / 按钮 / 文本域规格第 3 次出现分歧 — 待固化条目：§5 token 表与 §6 组件清单可直接沉淀为组件契约。
