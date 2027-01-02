# 多多贝 设计语言

**版本**: v2.3.4
**状态**: 正式版
**主题**: 亮色（暗色模式规划中）
**设计原则**: 温暖 · 精致 · 可信赖 · 涨势 · 专业 · 健壮


## Overview

多多贝 是一套专为个人全资产记账设计的视觉语言，基于现有代码实现提炼而成。不同于传统金融工具的冰冷与严肃，多多贝 追求 **"温暖的极简主义"** ——在保持专业、可靠、冷静的金融工具气质的同时，通过暖色基底、圆润形态和细腻质感，让"管钱"这件事变得从容、安心、有温度。

设计上融合了 Vercel Geist 的系统性与专业度，同时保留了 多多贝 独有的温暖情感与国内金融语境。


## Design Principles

1. **温暖 (Warm)**：暖奶油色背景 + 暖红珊瑚品牌色，中和金融产品的冰冷感
2. **精致 (Refined)**：大量留白 + 柔和阴影 + 大圆角，传递优雅质感
3. **可信赖 (Trustworthy)**：明亮的品牌色 + 极致的清晰友好，降低认知负担
4. **涨势 (Uptrend)**：品牌色 = 涨色 = 暖红，正向情绪强化
5. **专业 (Professional)**：高对比度 + 清晰信息层级 + WCAG AA 合规
6. **健壮 (Robust)**：设计系统需经得起极端场景检验——低对比度环境、宽屏显示器、暗色模式切换、字体降级。所有设计决策以"可落地、可维护、可扩展"为最终标准


## Colors

### 色阶语义说明

每个非背景色阶（100–1000）编码了明确的交互意图：

| 色阶 | 用途 |
|------|------|
| `100` | 默认背景 / 填充 |
| `200` | 悬停背景 |
| `300` | 激活背景 |
| `400` | 默认边框 |
| `500` | 悬停边框 |
| `600` | 激活边框 |
| `700` | 实心填充（高对比） |
| `800` | 实心填充（悬停） |
| `900` | 次要文字 / 图标 |
| `1000` | 主要文字 / 图标 |

### 基底色（暖色系统）

| Token | 色值 | 用途 |
|-------|------|------|
| `--bg-page` | `#FDFBF7` | 页面主背景（暖奶油白） |
| `--bg-warm` | `#FAF6F0` | 次级背景 / 区块分隔 |
| `--bg-card` | `#FFFFFF` | 卡片 / 容器背景 |
| `--bg-soft` | `#F5F0EB` | 柔和表面 / 毛玻璃基底 |
| `--bg-subtle` | `#F7F3EE` | 卡片内条目底纹（比 `--bg-soft` 更淡） |
| `--bg-hover` | `#F2EDE8` | 悬停/高亮底色 |
| `--skeleton-wave` | `#E2DBD3` | 骨架屏扫光带（vs `--bg-soft` 1.21:1；渐变单一来源 `src/style/_skeleton.scss`） |

### 品牌色（暖红珊瑚）

品牌色即涨色，传递"涨 = 好事 = 我们的品牌"的正向情绪。

| Token | 色阶 | 色值 | 用途 | 白字(#FFF)对比度 |
|-------|------|------|------|------------------|
| `--brand-100` | 100 | `#FFF5F3` | 背景填充 | — |
| `--brand-200` | 200 | `#FEEDE8` | 悬停背景 | — |
| `--brand-300` | 300 | `#FDD9D0` | 激活背景 | — |
| `--brand-400` | 400 | `#FABDB0` | 默认边框 | — |
| `--brand-500` | 500 | `#F69988` | 悬停边框 | — |
| `--brand-600` | 600 | `#F06B57` | 激活边框 | — |
| `--brand-700` | 700 | `#E34F38` | 品牌主色（链接 / 描边 / 文字高亮；白字 3.86:1 ❌ 不达标，**不作**实底按钮底色） | 3.86:1 ❌ |
| `--brand-800` | 800 | `#CC3D27` | **主按钮实底静息底色**（#1600） | 4.92:1 ✅ |
| `--brand-900` | 900 | `#A52E1C` | **主按钮实底 hover 底色**（#1600）；次要文字 | 6.98:1 ✅ |
| `--brand-1000` | 1000 | `#7A2010` | **主按钮实底 active 底色**（#1600）；主要文字 | 10.29:1 ✅ |

> **#1600（2026-09-19 实测，自算）**：`.el-button--primary > span` 白字落在 `--brand-700` 仅 **3.86:1**（需 4.5:1）。
> 实底主按钮底色整体下移一档：静息 `700→800(#CC3D27,4.92:1)`、hover `800→900(#A52E1C,6.98:1)`、active `900→1000(#7A2010,10.29:1)`，
> 三个值 HSL 色相 7.9–9.1° 与 `--brand-700(HSL 8.1°)` 同族（容差 ±3° 内），色相守恒。
> `--brand-700` 取值未改，仍用于链接 / 描边 / 文字高亮（见下表 Button · 主按钮行）。

### 功能色（金融涨跌 + 系统语义分离）

| 语义 | Token | 色值 | 用途 |
|------|-------|------|------|
| **涨（红）** | `--color-rise` | `#E34F38` | 盈利、上涨、正收益（与品牌色一致） |
| **跌（绿）** | `--color-fall` | `#7BC49A` | 亏损、下跌、负收益（柔和灰绿） |
| **危险（系统）** | `--color-danger-system` | `#D4364A` | 删除、错误、破坏性操作（独立于品牌红） |
| **警告（图形）** | `--color-warning-fill` | `#CC7000` | 强警示**图形**填充（条形 / 强调条），**禁作文字**（#2400；暗色 `#E8A33D`，成对定义见 `colors.css` / `dark.scss`） |

> **设计决策**：品牌红（`#E34F38`）代表"涨 = 好事"，独立危险色（`#D4364A`）代表"删除 = 需谨慎"。两者在视觉上有明显区分，避免用户将"删除"与"好事"关联。
>
> **编码红线**：业务代码中**禁止直接调用 `--brand-*` 系列变量**。所有涨跌颜色必须通过 `--color-rise` / `--color-fall` 间接引用，确保暗色模式切换时全站自动同步。

### 中性文字色（暖灰系统）

**色阶总则（本设计的颜色变更规则）**：同族颜色**锚定色相与饱和度，只调明度**；品牌珊瑚
`--brand-700`（`#E34F38`，HSL 8°, 76%, 55%）是全局色相锚点，任何变更不得改动品牌色相
（暗色侧同理，见 `design.dark.md` §品牌色）。凡 `color:` 用途必须逐一核对**全部底色**并取最差者判达标。

对比度实测于 2026-09-18（#1586）。三档底：白 `--bg-card` / 页 `--bg-page` / **最严底** `--bg-hover`。

| Token | 色值 | HSL | 用途 | 白底 | 页底 | 最严底 |
|-------|------|-----|------|------|------|--------|
| `--text-primary` | `#2D2A24` | 40.0°, 11.1%, 15.9% | 主要文字（暖黑） | ✅ 14.30:1 | ✅ 13.84:1 | ✅ 12.30:1 |
| `--text-secondary` | `#6B655C` | 36.0°, 7.5%, 39.0% | 次要文字（暖灰） | ✅ 5.77:1 | ✅ 5.58:1 | ✅ 4.96:1 |
| `--text-tertiary-ink` | `#716A60` | 35.3°, 8.1%, 41.0% | **辅助文字（`color:` 专用）** | ✅ 5.34:1 | ✅ 5.17:1 | ✅ 4.59:1 |
| `--text-tertiary` | `#8C8478` | 36.0°, 8.0%, 51.0% | 辅助**底色 / 描边 / 图形**；作正文不达标 | ❌ 3.69:1 | ❌ 3.57:1 | ❌ 3.17:1 |
| `--text-disabled` | `#C9C2B8` | 35.3°, 13.6%, 75.5% | **禁用**控件文字（WCAG 豁免）；非"无数据"占位 | ❌ 1.77:1 | ❌ 1.71:1 | ❌ 1.52:1 |

> **约定（2026-09-18 实测，#1586）**：`--text-tertiary` / `--text-disabled` 均不足 AA 正文 4.5:1，
> 凡 `color:` 用途一律走 `--text-tertiary-ink`。本表此前记的 14 / 8.5 / **4.8（"✅"）** / 3.1:1 为**失实数字**
> （凭估算写入、未实测）——其中「4.8:1 ✅」正是全站 253 处不达标用法长期未被发现的原因。
>
> **`--text-tertiary-ink` 于 2026-09-18 归位色阶**：原值 `#6B6258` 在**三个维度**上都脱离了本族色阶
> （H 31.6° vs 36.0°、S 9.7% vs 8.0%、L 38.2% vs 39.0%），结果它比 `--text-secondary` 还深
> （5.98 vs 5.77），**辅助文字反压次要文字**（层级倒挂）。现取值与 `--text-tertiary` 同族
> （H/S 差值来自 8bit 取整），仅明度不同，且严格轻于 secondary（5.34 < 5.77）。
>
> **为什么辅助级只比次要级浅 0.43 个对比度点**：AA 的 4.5:1 地板 + 最严底 `--bg-hover` 把可用区间夹得很窄
> —— 明度再抬一档（L=42%，白底 5.11:1）在最严底上只剩 **4.39:1**，不达标。故本设计**优先保 AA、牺牲阶梯幅度**；
> 若要真正拉开三级视觉间距，须同时下调 `--text-secondary` 的明度（波及全站次要文字），属独立决策。
>
> **例外**：非文本图形（图标字形）按 WCAG 1.4.11 只需 3:1，`--text-tertiary`（3.69:1）在此场景可用，
> 但须在代码里用 `audit-text-contrast: exempt <理由>` 写明并登记 `tech-debt.md`。
>
> **验证方式（强制）**：静态复核 `node scripts/audit_text_contrast.mjs --all`；
> 真机回归 `node scripts/axe_contrast_audit.mjs --routes /explore`（axe-core + 系统 Edge，
> 零新依赖；本约束见下节 Focus & Accessibility）。

### 告警 / 温度「文字级」色（-ink 族，2026-09-16 #1545）

暖沙金 `--color-warning` / `--temp-mid` 的底色级取值（`#D4C898`）在白底仅 **1.68:1**，
`--temp-low` / `--temp-high` 作文字也仅 **3.30:1 / 3.96:1** —— 均低于 WCAG AA 正文
要求的 4.5:1。**它们只能作底色 / 边框 / 图形 / 渐变，不得作前景文字。**

故同色系另立 `-ink` 族专供 `color:` 使用（亮暗双端定义）：

| Token | 亮色 | 白底对比度 | 暗色 | 暗卡对比度 |
|-------|------|-----------|------|-----------|
| `--color-warning-ink` | `#806218` | 5.71:1 | `#E0C98A` | 9.81:1 |
| `--temp-low-ink` | `#2F6B45` | 6.34:1 | `#7FC49A` | 7.82:1 |
| `--temp-mid-ink` | `#806218` | 5.71:1 | `#E0C98A` | 9.81:1 |
| `--temp-high-ink` | `#B03A36` | 5.99:1 | `#E87F7A` | 5.90:1 |

> **约定（可机器校验）**：`--color-warning` / `--temp-*` 只作背景、边框、图形；
> 文字一律走 `-ink`。守门判据：
> `grep -rn "color: var(--color-warning)" frontend/src` 与
> `grep -rn "color: var(--temp-" frontend/src` 均应为 **0 行**。
> 另由 `scripts/check_css_vars.mjs` 守卫三类「不报错、不生效」的样式事故：
> 幽灵令牌（`var(--x)` 而全仓无定义，#1545 T1.4）、自引用令牌（`--x: var(--x)`
> 会覆盖真实定义，#1602）、孤立样式表（文件存在但没有任何入口加载它，
> 92 行的 `login.css` 就这样静默躺了数月）。三者都是新增即拦，无基线。

#### 告警柔底 / 描边两档（`-10` / `-30`，#1875 补）

告警胶囊（如可转债「公告要强赎」徽章）此前只有 `--color-warning-20`（rgba 20%）可当底，
叠在白卡上偏灰偏淡；拿 `--color-warning-ink` 画 1px 边框又会过重、抢页面第一数字。
故补两档**不透明**柔底 / 描边，与 `-ink` 配对（字 `-ink` / 底 `-10` / 边 `-30`）：

| Token | 亮色 | 暗色 | 用途 | 字（`-ink`）落在其上的对比度 |
|-------|------|------|------|------------------------------|
| `--color-warning-10` | `#FBF3DC` | `#3B352D` | 告警胶囊 / 提示条**底** | 亮 5.15:1 / 暗 7.44:1 ✅ |
| `--color-warning-30` | `#EAD9A6` | `#5C5340` | 告警胶囊 **1px 描边** | —（非文字，不判 AA） |

> 亮色两值取自 #1875 设计稿 `.redeem-badge`（`#FBF3DC` / `#EAD9A6`）；**暗色不能沿用**
> —— `#FBF3DC` 在暗卡上是亮底、会把整颗徽章点亮，故暗色取
> `--color-warning-ink`(#E0C98A) 以 12% / 30% 叠 `--bg-card`(#242120) 的合成值。
> 两档都按**不透明**定义（不用 rgba）：叠在暖色底上的透明版会偏灰偏淡。

### 边框与分割线

| Token | 色值 | 用途 |
|-------|------|------|
| `--border-light` | `#F0EBE4` | 极浅边框 / 分割线 |
| `--border-default` | `#E5DDD4` | 默认边框 |
| `--border-subtle` | `rgba(229, 221, 212, 0.5)` | 卡片内部分割线（降低权重） |

#### 栏间竖向分割线（#2157）

「左栏 ｜ 右栏」这类**分栏**布局的竖向分割线，唯一实现是全局工具类 `.soft-col-divider`
（`frontend/src/style/index.scss`）——**禁止在业务组件里手写** `border-left: 1px solid var(--border-light)`：

- `lg` 及以上：`padding-left: var(--space-standard)`（24px）+ 1px 线，即「左栏 → 24px → 线 → 24px → 右栏文字」；
- `lg` 以下：两栏已纵向堆叠，**不画线**。

手写裸 border 会同时踩两个坑：**线贴住邻栏文字**（让文字顶着线读）与**窄屏孤线**
（border 写在不带断点的类名上，而两栏布局是 `lg:grid-cols-12`）。
守卫 `scripts/guard_col_divider.py` 阻断新增；存量 4 处冻结在脚本 `BASELINE`（逐处理由见脚本 docstring），只减不增。

以下**不属于**本判据，**有意放行**（别当漏判，也别顺手"统一"掉）：

- **语义强调条**：`3px` / `4px` + `--color-warning` / `--color-danger` / `--color-info` / `--temp-*`——颜色本身就是信息（如机会卡温度条、导入表内语义色竖条），与「栏间分割线」是两回事；
- **选中指示条**：`2px solid transparent` 占位、选中态只改 `border-left-color`（如目录 TOC）；
- **卡片内部降权分割线**：用 `--border-subtle`，它约束的是卡片内部，不是栏与栏之间。

若某处确需手写例外，在声明本行或相邻行加注释 `col-divider-allow` 并写明理由（刻意不提供文件级豁免）。


## Typography

### 字体家族

| 用途 | 字体 | 说明 |
|------|------|------|
| 正文 / UI | **Inter**, -apple-system, "PingFang SC", sans-serif | 全场景通用无衬线体系 |
| 数字 / 金额 | **SF Mono**, "JetBrains Mono", monospace | 等宽字体，强制 `tabular-nums` |

> **数字等宽对齐**：所有金额数字必须使用 `font-variant-numeric: tabular-nums`，确保小数点绝对对齐。

### 字阶系统

| Token | 字号 | 字重 | 行高 | 字距 | 字体 | 用途 |
|-------|------|------|------|------|------|------|
| `--text-hero` | 57px | **600** | 64px | -0.5px | Inter | 总资产数字（加粗锚点）。2026-10-18 校正：原记 48px，design-tokens.css 实值 57px，以令牌为准 |
| `--text-display` | 32px | **300** | 40px | -0.3px | Inter | 页面主标题移动档（细体优雅） |
| `--text-display-lg` | 40px | **300** | 48px | -0.3px | Inter | 页面主标题桌面大档 / 空态大数字 / 大图标（font-design.md §2.2 Display 32/40 双档，2026-10-18 补登） |
| `--text-title` | 24px | 500 | 32px | 0 | Inter | 区块标题 |
| `--text-heading` | 20px | 600 | 28px | 0 | Inter | 卡片标题 |
| `--text-body` | 16px | 400 | 24px | 0 | Inter | 正文 |
| `--text-small` | 14px | 400 | 20px | 0 | Inter | 小号正文 |
| `--text-label` | 13px | 500 | 18px | 0 | Inter | 标签 / 表头 / Badge |
| `--text-mono` | 16px | 400 | 24px | 0 | SF Mono | 金额数字（等宽） |
| `--text-mono-small` | 14px | 400 | 20px | 0 | SF Mono | 小号金额（等宽） |
| `--text-num-strong` | 18px | 600 | 24px | 0 | Inter | 指标网格值（常规强调数字） |
| `--text-num-hero` | 24px | 600 | 32px | 0 | Inter | hero 数字（XIRR / 单指标锚点） |

> **数字强调三档**（#2314）：详情页指标区曾并存 15/17/18/22px 四种自造字号，同语义
> （「重要数字」）在不同区块长得不一样，页面显杂乱。收敛为三档：
> **hero 24 / strong 18 / label 12**，标签一律 12px 400 弱化。取值须走令牌，
> 禁止手写 px——手写字号即「第 N 种档位」复辟。

> **详情页首屏「第一数字」锚点与概览卡**（#1734，2027-01 重构）：概览卡
> （`ProductIdentityCard` / `.product-detail__overview`，取代旧识别卡）顶部是指标带
> （`overviewSection/OverviewMetricBand.vue`）——主数字 hero 24（单位净值 / 最新收盘 /
> 最新点位）、日涨跌 strong 18（`RiseFallText size="strong"`）、标签与数据日期 label。
> 一个品类只有一个「第一数字」，且**全页只出现一处**：下方区块不再复述同一数字
> （「费率与费用」去掉净值与净值日期行、股票行情只留区间口径；指数「最新点位 + 日涨跌」
> 由 `index-returns` 同一端点下发 `close` / `day_change_pct`）。锚点取不到数字时
> 整块不渲染，不摆「—」的大号数字占位。名称 / 代码 / 类型 / 持有状态归页头副标题
> （`ProductHeaderSubtitle.vue`）；档案事实在指标带下方的事实网格（纯文字，格内不套
> 底色块），申赎费率是两张分档表，只属于「费率与费用」卡。

> **数字等宽对齐**：所有金额数字必须使用 `font-variant-numeric: tabular-nums`，确保小数点对齐。

### 正负符号强制约束

> **所有涨跌金额显示必须遵循：**
>
> 1. 数字与符号颜色一致（`+` 同涨色，`-` 同跌色）
> 2. 禁止仅改变数字颜色而符号保持默认色
> 3. **代码实现建议**：封装 `<MoneyDisplay>` 组件，内部统一处理符号和颜色


## Spacing

基于 4px 基数，与现有 Tailwind 类名对齐。

### 间距体系

| Token | 值 | Tailwind | 用途 |
|-------|-----|----------|------|
| `--space-1` | 4px | `p-1` / `gap-1` | 图标与文字间距 |
| `--space-2` | 8px | `p-2` / `gap-2` | 紧凑内边距 |
| `--space-3` | 12px | `p-3` / `gap-3` | 小内边距 |
| **`--space-compact`** | **16px** | `p-4` / `gap-4` | **表格/列表/密集数据区** |
| `--space-5` | 20px | `p-5` / `gap-5` | 段落间距 |
| **`--space-standard`** | **24px** | `p-6` / `gap-6` | **卡片默认内边距** |
| **`--space-loose`** | **32px** | `p-8` / `gap-8` | **大卡片/区块间距** |
| `--space-12` | 48px | — | 页面边距（桌面） |
| `--space-16` | 64px | — | 页面边距（宽屏） |

### 使用原则

- **卡片默认**：`--space-standard`（24px）
- **表格/列表/筛选栏**：`--space-compact`（16px）
- **仪表盘/概览卡片**：`--space-loose`（32px）
- **垂直节奏**：正文行高保持宽松（如 16px/24px），提升长列表阅读舒适度
- **紧凑模式下的行高**：列表项高度保持 40px，不缩小，确保金融数据点击热区充足

> **[新增] 数据表格强制紧凑原则**：在"资产总览"、"交易流水"、"自选"等**数据密集型场景**中，必须优先使用 `--space-compact`（16px）作为基准行高。表格行高度强制锁定在 **40px ~ 44px** 之间，严禁使用 `--space-standard`（24px）或 `--space-loose`（32px）作为表格行填充，以确保横向视觉扫视的信息密度。数字列必须强制启用 `tabular-nums` 确保小数点纵向绝对对齐。


## Viewport

### 断点单一来源（实际生效，`#1571` 起）

> 背景：本表此前写的是 `401 / 601 / 961 / 1200 / 1400`，**代码里零实现**；而业务文件里
> 手写着一批 `@media (width <= Npx)`（N 取 470~1180 之间十余个互不相同的值），
> Tailwind 的 `sm:` / `md:` / `lg:` 前缀（v4 默认断点）又已在 32 个文件里生效——
> **三套词汇并存**。同一屏在不同文件里按不同阈值换挡，且没有任何自动化拦截。

**已定案（2026-09-17，#1571）：对齐 Tailwind v4 默认断点。** 单一来源是
`frontend/src/style/_breakpoints.scss`（数值与 `tailwindcss/theme.css` 的
`--breakpoint-*` 逐条一致，用 `rem` 以跟随用户字号缩放）。

| 断点 | 宽度 | 等值像素 | 布局策略 |
|------|------|----------|----------|
| `sm` | ≥40rem | ≥640px | 大屏手机横向 / 小平板 |
| `md` | ≥48rem | ≥768px | 平板竖屏 |
| `lg` | ≥64rem | ≥1024px | 桌面端（设计稿基准） |
| `xl` | ≥80rem | ≥1280px | 大桌面 |
| `2xl` | ≥96rem | ≥1536px | 宽屏 |

- **强制**：业务样式里**禁止**再写 `@media (width <= 768px)` 这类裸值，一律：

  ```scss
  @use "@/style/breakpoints" as bp;

  .x {
    @include bp.below("md") { /* < 768px */ }
    @include bp.above("lg") { /* >= 1024px */ }
  }
  ```

  由 `scripts/guard_breakpoints.py`（pre-commit + CI `layout_guard`）拦截，
  存量写法已冻结为基线、**只减不增**。
- **同类「媒体查询写在基础声明之前、被同特异性后写规则压掉」的存量写法**：已在 `docs/spec/tech-debt.md`（2026-09-18）建台账，并按文件逐个迁移；探市页 3 处已随 #1583 修复（`ExploreDetailPanel` 的 `.context-grid` / `.detail-panel`、`ExploreTemperatureDashboard` 的 `.temperature-dashboard`）。
- **⚠️ `@include bp.*` 必须写在同规则的基础声明之后**：它编译成 `@media`，而媒体查询
  不改变特异性——放到前面会被基础声明压掉、静默失效。`stylelint --fix` 曾按
  「at-rule 要在 declaration 之前」自动这么挪过，故 `stylelint.config.js` 的
  `order/order` 已把 `include` 与 `media` 放同一槽位（见该文件注解）。
- **为什么不是另立一套 SCSS 数值**：`md:` / `lg:` 前缀早已在模板中使用，再定一套
  等于**新增第三套词汇**；对齐 Tailwind 后 SCSS mixin 与 Tailwind 前缀同阈值同语义。
  （同 #1506 否决 `.grid-12` 的理由：不引入并行的第二套体系。）

### 流体最大宽度

> ⚠️ **状态：未落地的响应式设想（#1506 核实）。** 下表三档最大宽度与 `--space-12` / `--space-16`
> 页面边距**在代码中零实现**——既没有按断点切换容器宽度，也没有任何流式过渡逻辑，只是设计意图。
> 当前实际生效的是下节 `--layout-*` 的固定双层容器，与本表的阶梯不是同一套东西。
> **在新页面里请勿照本挑宽度**，统一引用 `--layout-*` 令牌（CI 守卫会拦截写死的宽度字面量）。

| 断点 | 最大宽度 | 页面边距 |
|------|----------|----------|
| `lg` (≥1024px) | 1200px | `--space-12` (48px) |
| `xl` (≥1280px) | 1300px | `--space-12` (48px) |
| `2xl` (≥1536px) | **1400px** | `--space-16` (64px) |

> 在超宽屏下，内容区逐步扩展，避免"一行字孤零零挂在中间"。侧边栏保持固定宽度（`240px`），内容区为流体。

### 容器宽度单一来源（实际生效，`--layout-*`）

> 背景：内容列宽度曾以 `max-width: 1280px` 硬编码散落 9 个文件（13 处），外壳另有一套 `1400px`
> 散落 4 处，两档并存导致「探市页页头（壳）与内容区（内容列）左右边缘错开 60px」。
> #1506 把两档数值收口为本节令牌（**像素零变化**），先解决「无单一来源」，再谈「是否需要统一成一档」。

| 令牌 | 当前值 | 适用 |
|------|--------|------|
| `--layout-content-width` | 1400px | 内容列：页面页头 / 内容区 / 页面页脚（`PageHeaderBar` / `.inventory-shell` / 探市各区块 / `PageFooter`） |
| `--layout-shell-width` | 1400px | 外层壳：布局容器 `.main-content` / 全站页脚 `AppFooter` / 探市顶栏 `MarketHeader` |

- **强制**：任何页面或区块容器的最大宽度必须引用上述令牌，**禁止**写死 `1280px` / `1400px` 等字面量
  （含 Tailwind 任意值如 `max-w-[1280px]`），由 `scripts/guard_layout_widths.py` + CI `layout_guard` 拦截。
- **已定案（#1548）：两档收敛为一档 `1400px`。** `--layout-content-width` 由 `1280px` 改为 `1400px`，
  内容列与外壳同宽，探市页页头（壳）与内容区原先约 60px 的左右错位消失。
  - 这是**视觉变更**（内容列在 ≥1280px 视口下变宽），因此**单独成一个 PR**，不与拆分 / 重构类改动混提。
  - 调用方**零改动**——全部宽度都经令牌引用，改值即全站生效。
  - 若宽屏下正文行宽观感不适，**只需回调本令牌值**（例如回到 1280px），仍无需改任何调用方；
    这也是当初先建令牌、后改数值的原因（见 #1506 决策记录）。


## Elevation & Depth

所有阴影带有暖调（棕底），与奶油色背景协调。

| 层级 | Token | 阴影值 | 适用场景 |
|------|-------|--------|----------|
| 微凸起 | `--shadow-raised` | `0 2px 16px rgba(180, 150, 130, 0.06)` | 卡片、列表项 |
| 悬浮 | `--shadow-float` | `0 8px 32px rgba(180, 150, 130, 0.08)` | 下拉菜单、Popover |
| 模态 | `--shadow-modal` | `0 16px 48px rgba(180, 150, 130, 0.12)` | 抽屉、对话框 |

### 暗色模式预留

| Token | 亮色模式 | 暗色模式（规划） |
|-------|----------|------------------|
| `--shadow-raised` | 暖调阴影 | `inset 0 1px 0 rgba(255, 255, 255, 0.04)` |
| `--card-border` | `--border-light` | `1px solid rgba(255, 255, 255, 0.06)` |
| `--glow-brand` | `none` | `0 0 20px rgba(227, 79, 56, 0.2)` |

> **设计决策**：暗色模式下，层次感通过"边框提亮 + 内阴影"实现，而非依赖传统投影（在深色背景上容易呈现为脏污）。

### 暗色模式实现提示

> 品牌色的饱和度降低和涨跌色的提亮，建议通过 CSS 自定义属性（HSL 色值）动态计算，而非硬编码独立色值。具体实现方案将在 `/frontend/design.dark.md` 中详细定义。

### 毛玻璃（Glass）

用于**悬浮浮窗类**元素（记账托盘 QuickFab、回到顶部 el-backtop），营造"半透明底层 + 微高光边框"的轻量悬浮感。**禁止大面积铺底**，仅限全局浮窗。

| Token | 亮色值 | 说明 |
|-------|--------|------|
| `--glass-bg` | `rgba(255, 255, 255, 0.72)` | 玻璃基底 |
| `--glass-bg-hover` | `rgba(255, 255, 255, 0.88)` | 悬停提亮 |
| `--glass-border` | `rgba(255, 255, 255, 0.65)` | 边缘高光 |

> 实现要点（`src/style/index.scss` 的 `.quick-entry-glass`）：
> `background-color: var(--glass-bg)` + `border: 1px solid var(--glass-border)` + `box-shadow: var(--shadow-float)` + `backdrop-filter: blur(12px) saturate(160%)`。
> Token 定义在 `src/style/colors.css`（亮色）与 `src/style/dark.scss`（暗色），**改动 token 值必须双端同步并回归对比度**。
> 使用处：`src/components/QuickEntry/QuickFab.vue`、`src/layout/index.vue`、`src/layout/components/lay-content/index.vue`。

## Focus & Accessibility

所有可交互元素在 `:focus-visible` 状态下必须显示 Focus 环。

```css
--focus-ring: 0 0 0 2px var(--bg-card), 0 0 0 4px var(--brand-700);
```

- 内层环（2px）：与卡片背景色一致，制造干净间隙
- 外层环（4px）：品牌色，指示焦点位置

> **边界（#1815）**：`--focus-ring` 是**双环**，只用于**非输入类**的键盘焦点
> （按钮 / 链接 / 自定义控件 / 容器 `:focus-within`）。输入类控件
> （`el-input` / `el-textarea` / `el-select`）一律用「输入框基线契约」的
> `--input-focus-shadow` 柔光**单环**——把 `--focus-ring` 叠进输入框会得到三层描边，
> 守卫 `scripts/guard_input_focus.py` 会拦。

> 禁止移除 `outline` 而不提供替代视觉指示。所有交互元素需附带 `aria` 标签。

> **自动化测试约束**：所有 CSS 变量（颜色）变更必须通过 axe-core 或 Lighthouse 进行对比度回归测试，确保 WCAG AA 合规。禁止在无自动化验证的情况下修改 `--text-*` 或颜色相关变量。


## Shapes

| Token | 值 | Tailwind | 用途 |
|-------|-----|----------|------|
| `--radius-sm` | 6px | `rounded` | 输入框、信息块（非按钮） |
| `--radius-md` | 12px | `rounded-xl` | 卡片、弹窗（默认） |
| `--radius-lg` | 16px | `rounded-2xl` | 大卡片、模态框 |
| `--radius-pill` | 9999px | `rounded-full` | 按钮（`--radius-button`）、胶囊形状、Badge、Toggle |

**胶囊形状**用于：全站按钮（含小尺寸按钮）、Toggle / Switch、Badge / Tag、分段控制器、搜索框、数字徽章。按钮圆角唯一来源是 `--radius-button`（= `--radius-pill`），页面不得各自覆写；输入框仍走 `--input-radius`（`--radius-sm`），不随按钮改形。


## Components

> **设计语言层只规定「用什么、长什么样」的令牌与原则；组件怎么用、props/阈值/栅格列宽等实现细节，统一收口在 `docs/design/components.md`。** 下列组件为页面级 UI 强制复用清单，禁止各页面重新手写同类结构。

### 强制复用组件清单

| 组件 | 路径 | 一句话职责 |
|------|------|-----------|
| `SectionHeader` | `components/SectionHeader` | 区块统一标题行（标题 + 信息图标 + 右侧操作槽） |
| `MetricCard` | `components/MetricCard` | 单指标卡（标题[+口径问号] → 大数字 + 单位 + 等级标签 → 副文案） |
| `MetricGrid` | `components/MetricGrid` | 指标网格容器（auto-fit 栅格等宽分列，末行留空不拉伸） |
| `TemperatureGaugeCard` | `components/TemperatureGaugeCard` | 温度环形卡（探市 / 温度计 / 达报三页复用，纯 SVG） |
| `TemperatureContextCard` | `components/TemperatureContextCard` | 温度上下文解读卡（等级 + 恐惧贪婪 + 短中长期） |
| `PageHeaderBar` | `components/PageHeaderBar` | 页面统一页头（标题 / 副标题 / 更新时间胶囊 + 可选右侧操作槽 `#action`） |
| `PageFooter` / `MarketFooter` | `components/PageFooter` / `components/MarketFooter` | 探市 / 温度计页脚（复盘引导 + 公众号） |
| `AppFooter`（全站页脚） | `layout/components/lay-footer` | 三栏品牌/导航/公众号 + 风险免责 + 版权 |

**`MetricGrid` 响应式语义（2026-09-18 起真正生效，#1576；2026-11-28 栅格化，#3272）**：卡片最小宽度由 `--metric-basis` 控制，
三档为 `<1024px → 240px`（`bp.below("lg")`）、`<640px → 100%`（`bp.below("sm")`，每行一张卡）、
其余 `200px`。每列等宽，featured 跨 2 列（手机档、或容器窄于 `496px` 时收回跨 1 列）；末行条目不足时留空列，不再拉伸（#3272）。
**这三条覆盖必须写在基础声明之后**——媒体查询不改变特异性，写在前面会被
`.metric-grid { --metric-basis: 200px }` 压掉（2026-09-17 之前正是这样静默失效的，全档实测恒为
`200px`，详见 #1576）。同族先例见 #1557（暗色令牌被 `:root` 压掉）：**源序即语义**。

### 页头操作槽与「一层页头」原则（#1714）

`PageHeaderBar` 提供可选具名插槽 `#action`（右侧），页面级操作（历史 / 新对话 / 新建等）放进去，**不要在页头下方另起一条工具栏**——「页头 + 工具条」是双层头部，视觉上变成「页面里开了个窗口」，也是 #1714 复核时判定的主要违和来源。

- ✅ `<PageHeaderBar …><template #action>…</template></PageHeaderBar>`：操作槽与 `updatedAt` 胶囊同行靠右，窄屏随容器换行左对齐
- ❌ 禁止：页头之下再放 `.xxx-toolbar` 承载同类操作
- 页面需要「整屏高」（对话 / 工作台式）时写 `calc(100vh - var(--layout-topbar-height))`，**不要写 85px 这类 vh 魔法数字**（令牌与 `lay-content` 的 `padding-top` / `min-height` 同源）

### 对话类页面骨架（#1714，参考实现 `views/agent/index.vue`）

聊天不是仪表盘，**不套卡片外壳**：页头之下直接就是对话本身。

| 元素 | 约定 |
|------|------|
| 页头 | 只有一层：`PageHeaderBar` + `#action`（历史开关 / 新对话） |
| 历史栏 | **页内左栏**（定宽 260px + 自身滚动），折叠时 `v-if` 不渲染 → 零请求；展开不挤动消息列（旧实现是插在卡片顶部的折叠块，观感像下拉面板） |
| 消息列 | 限宽居中（约 820px）保阅读行宽；**输入 dock 与页面同宽贴底**（「消息窄、输入宽」是聊天界面通行比例） |
| 空态 | 在消息流内垂直居中，不套卡片 |
| 状态提示 | 贴输入区上方**左对齐**：右下角有全局「记一笔」FAB 常驻，文案放右侧会被压住 |

### 三条硬约定：输入框焦点环 / 整屏页面滚动 / 右下角 FAB 安全区（#1714 复核）

**① 焦点环只画一次。**

Element Plus 给 `.el-textarea__inner:focus` 自带
`box-shadow: 0 0 0 1px var(--el-input-focus-border-color) inset`（用**内描边**当边框）——
只清静态 `box-shadow` 时它照旧生效，于是「容器焦点环 + 内部描边」叠成双线，
观感就是「输入框一聚焦，外面多出一圈很奇怪的线」。

**#1772 起这件事由「输入框基线契约」（见下文）单点负责**：亮 / 暗同一条焦点规则、
只有一个环，页面**不再**手写「连 `:focus` 一起清掉」这类 `:deep` 对抗规则。页面侧只需：

- 让控件自己聚焦：什么都不用做，基线已画好唯一那一环；
- 让**容器**聚焦（如 agent 输入药丸）：用 `--input-focus-shadow: none` 关掉控件自身的焦点阴影，
  再由容器 `:focus-within` 画 `--focus-ring`；
- 容器自身不要在聚焦时同时留 `border` 与 `--focus-ring`：让 `border-color: transparent`，只留一环。

**② 整屏高的页面用「单一滚动 + sticky 贴底」，不要自算视口高。**

`height: calc(100vh - 顶栏)` 会把页面高度钉死在视口高，与 Layout（`lay-content` 的
`el-scrollbar`）自己的滚动容器**叠加**，右侧就长出两条滚动条。正确写法：

- 容器 `min-height: calc(100vh - var(--layout-topbar-height))`（内容少也占满一屏，多则交给外层唯一那条滚动条）；
- 内容区**不滚动**（`overflow: visible`）；
- 底部操作区（输入区 / 页脚动作）`position: sticky; bottom: 0` + **不透明底色**（否则内容从下面透出）；
- sticky 可用性依赖 `el-scrollbar__view` 的 `overflow: clip`（不建立滚动容器，真正的滚动祖先是 `.el-scrollbar__wrap`，见 `lay-content/index.vue` 注释，#1528 同因）。

参考实现：`frontend/src/views/agent/index.vue`。

**③ 贴底 / 右下角固定元素必须避让「记一笔」FAB。**

全局 FAB 固定在 `bottom-24 right-8`（距底 96px、距右 32px，直径 48px）⇒ 占据右侧
`[32, 80]px` 这条竖带。任何贴在右下角的操作区（对话页输入行、贴底工具栏等）都要用
**`--layout-fab-safe`** 预留横向空间，否则会和 FAB 压在一起——对话页的发送按钮就这样被压过
（用户截图实测：FAB 把发送按钮盖成半个圆）。

**但先问一句：这页真的需要 FAB 吗？** 隐藏控制有两个入口，**就近优先**（#1775）：

| 方式 | 落点 | 适用 |
|---|---|---|
| 路由 meta | `meta: { hideQuickEntry: true }` | 单个页面，且希望在路由定义处一眼看到（现有 8 个记账 / 录入类页面用它） |
| **集中清单** | `frontend/src/constants/fab.ts` 的 `QUICK_ENTRY_HIDDEN_ROUTES` | 一整类 / 前缀级目标（如 `/agent` 覆盖其全部对话页）——**新增屏蔽目标只改一行** |

两者都作用于「FAB + 回到顶部」两枚浮标（实现：`layout/index.vue` 的 `isGlobalFabHidden`
→ `.hide-global-fab` → `style/index.scss`）。

**隐藏与预留是一对**：命中隐藏的页面**不要**再预留 `--layout-fab-safe`（白掉一截宽度）；
从清单 / meta 摘掉时**必须恢复预留**，否则又会被压。

**隐藏后入口去哪了：全局快捷键 `N`。** 隐藏 FAB 的页面仍要能「记一笔」——单键 `N`
直接打开记账抽屉，实现见 `frontend/src/composables/useQuickEntryHotkey.ts`
（`layout/index.vue` 注入，未隐藏页同样可用）。三道防误触守卫缺一不可：输入焦点
（input/textarea/select/contenteditable 一律让键）、中文输入法 `isComposing`、EP 弹层
`.el-overlay` **可见**时让键（注意 EP 遮罩是 vShow 常驻 DOM，须判 `display` 而非判存在）。
首次进入隐藏页 toast 提示一次（**localStorage 去重，每浏览器仅首次**——#2099：曾用
sessionStorage，其生命周期仅单标签页会话，重启浏览器 / 新开标签页即重置，用户体感
「每次进自选页都弹」，干扰过大；存储不可用时退化为页内每次加载最多一次）。用户实测案例：自选页 `/watchlist`
的 FAB 压住表格右下角固定操作列（置顶/关注/移除按钮），2026-10-10 起该页走此机制隐藏。

### 输入框基线契约（#1772：el-input / el-textarea / el-select 唯一真相源）

`el-input` / `el-textarea` / `el-select` 的内部视觉**只有一个真相源**：`frontend/src/style/element-plus.scss`
的「输入基线」块。底色、边框三态、圆角、高度、文本域几何、焦点环全部由**令牌**表达，
亮 / 暗两侧是同一条规则（`dark.scss` 的旧输入块已删除），**聚焦时只画一个环**。

**页面侧只允许两件事：在容器上覆盖令牌、或写纯几何的 `:deep`。禁止再复制一套视觉覆盖。**

#### 1. 令牌（声明在页面容器上，`element-plus.scss` 的 `:root` 是默认值）

| 令牌 | 默认值 | 覆盖场景（真实读者） |
|------|--------|----------------------|
| `--input-bg` | `var(--bg-card)` | agent 输入药丸设 `transparent`（药丸自带底色） |
| `--input-border-color` | `var(--border-default)` | agent 设 `transparent` |
| `--input-hover-border-color` | `color-mix(in srgb, var(--brand-500) 45%, var(--border-default))` | agent 输入药丸在内层设 `transparent`（hover 反馈改在药丸边框上，且直接读本令牌，不另配色） |
| `--input-focus-border-color` | `var(--brand-700)` | 改焦点色时**必须与 `--input-focus-shadow` 同时覆盖** |
| `--input-focus-shadow` | `inset 1px 品牌色 + 3px 12% 品牌柔光`（**单环**） | OCR / 识别导入柔环（40% 品牌 400）、agent `none` |
| `--input-radius` | `var(--radius-sm)` | 标签搜索框 `--radius-pill`、agent 药丸 `0` |
| `--input-height` | `auto`（= EP 原生 32px） | QuickEntry 三表单 / 流水编辑弹窗 `40px` |
| `--input-textarea-padding` | `5px 11px` | 添加自选弹窗 `8px 12px`、agent `4px 2px` |
| `--input-textarea-resize` | `vertical` | agent `none` |
| `--input-transition` | `var(--el-transition-box-shadow)` | 柔光类用 `box-shadow 0.4s ease` 等放慢呼吸 |

> **坑**：CSS 自定义属性的 `var()` 在**声明处**替换 —— 页面只改 `--input-focus-border-color`
> 不会传导进默认的 `--input-focus-shadow`，要改焦点观感请直接覆盖 `--input-focus-shadow` 本身。

> **hover 为什么不是纯品牌色**（D169，2026-12 全站输入框审计）：`--brand-500`（`#F69988`）
> 与 `--color-danger`（`#E34F38`）同色系，1px 铺在 900px 宽的下拉上（手工录入页实测）会被
> 读成「校验失败」；在 132px 的筛选器上则是一条刺眼的粉线。故 hover 降为「品牌 45% + 边框色」
> 的混合暖粉——仍属品牌色系，是静态暖边框（`--border-default`）同一条色带上的强档。
> **hover 弱提示 / focus 强提示**的层级由此成立。颜色只在 `:root` 定义一次，全站（含 agent
> 胶囊）读同一个变量。

> **agent 输入药丸的 hover**（2026-12 用户截图反馈）：`--input-hover-border-color` 必须在
> **内层字段**（`.chat-input-field`）覆盖成 `transparent`，否则 hover 时会冒出一个**只包住
> 文字区的直角品牌色矩形**（实测 `rgb(246,153,136) 0 0 0 1px inset`）——在 40px 高的表单框里
> 它是「可以输入」的提示，铺到 880px 宽的胶囊里就成了一条从开关右侧拉到发送按钮的红线，
> 与圆角形状直接打架。
>
> 覆盖必须写在**内层**而不是胶囊上：自定义属性在声明处完成替换，写在胶囊上会让胶囊自己读到的
> 值也变成 `transparent`（hover 边静默失效）。hover 反馈改由药丸自身的 `:hover` 边框承担，
> 值直接取 `var(--input-hover-border-color)` —— **不在页面里另配色**，与 focus 环
> （`--input-focus-shadow`）共用同一个形状：**一个形状只画一次**。

**把输入框嵌进圆柱容器（药丸 / 胶囊）的标准配方** —— 别自己发明五个令牌：

```scss
.pill {                      /* 容器：自己承担底色、边框、hover、focus */
  --input-bg: transparent;
  --input-border-color: transparent;
  --input-radius: 0;         /* 内框不画圆角：它本来就不该被看见 */
  /* …容器自身的 border/radius/hover/focus 用全局令牌 */
  border: 1px solid var(--border-default);
  border-radius: var(--radius-pill);

  &:hover:not(:has(input:focus, textarea:focus)) { border-color: var(--input-hover-border-color); }
  &:has(input:focus, textarea:focus) { border-color: transparent; box-shadow: var(--input-focus-shadow); }
}
.field {                     /* 内层：掐掉控件自己那一圈，写在**这一层** */
  --input-focus-shadow: none;
  --input-hover-border-color: transparent;
}
```

判据：容器 hover / focus 时**只有一圈**，且形状等于容器圆角；内层控件的 `box-shadow`
在任何状态下都不含不透明色。

#### 2. 焦点表达（亮 / 暗完全一致，**只有一环**）

三条规则，无 `!important`：

- input：`.el-input:not(.is-exceed) .el-input__wrapper.is-focus`
- textarea：`.el-textarea:not(.is-exceed) .el-textarea__inner:focus`
- select：`.el-select__wrapper.is-focused:not(.is-disabled)`

`:not(.is-exceed)` 给超长红边让位；禁用态原生 input 拿不到焦点，无需再排 `.is-disabled`。

表达式 = `--input-focus-shadow` 默认值：**1px 品牌内描边 + 3px 12% 品牌柔光**。

> **`--focus-ring` 不属于输入类控件**（#1815）。它是无障碍的**双环**指示器
> （`0 0 0 2px 间隙 + 0 0 0 4px 品牌实环`，见「Focus & Accessibility」），
> 早先输入基线把它拼进 `--input-focus-shadow`，于是一个聚焦输入框叠出
> 「1px 内描边 + 2px 间隙 + 4px 实环」**三层描边**——正是「输入框一聚焦，
> 描边好几层」的成因。`--focus-ring` 只用于**非输入类**的键盘焦点
> （按钮 / 链接 / 自定义控件 / 容器 `:focus-within`）。
> 守卫 `scripts/guard_input_focus.py` 会拦住「把 `--focus-ring` 写回输入基线」。

#### 2.1 校验错误态：红边取代焦点环，不叠加

`.el-form-item.is-error` 下的 input / textarea / select（含其 `.is-focus` / `:focus`
变体）统一为 `box-shadow: 0 0 0 1px var(--color-danger) inset`——**错误优先、且只有一层**；
否则「红框 + 品牌柔光」同框又是多层描边。该规则写在焦点规则之后：两者特异性同为
`(0,4,0)`，靠顺序取胜，不依赖 EP 内部规则的档位。

#### 3. 允许的 `:deep` 例外（纯几何，现存 2 个文件，验收阈值 ≤2）

| 文件 | 保留内容 |
|------|----------|
| `views/asset/assetEntry/AssetEntryForm.vue` | 仅金额输入框的 `text-align: right`（几何）。2026-11-03 重做后 padding / 字号 / 圆角全部交回输入基线，不再有页面级视觉覆盖 |
| `views/asset/investment/manual/conversion/components/ConversionFeeFold.vue` | 手续费输入框的 `tabular-nums` + `text-align: right`（几何，2026-10 基金转换页加入；本表此前漏登） |

`rg -l -e ':deep\([^)]*(el-input__wrapper|el-textarea__inner|el-input__inner)' frontend/src`
**应恒等于上表列出的文件数（现存 2 个）**（注释里写这个正则同样计数，别在注释中复述）。原表中
`BatchFixPanel.vue` 的「两条内边距微调」已随 #1792 面板重写移除——纯 class 选择器即可达成，
不再需要 `:deep`。新增页面既不要成第 3 个，也不要另起一套 `:deep` 视觉覆盖 —— 需要差异就改令牌。

### 资产代码（symbol）展示契约（venue，2026-09-24 #1662 / D35 + D36）

资产代码列 / 标签**直接展示后端返回的 `symbol`，前端不得自行拼前缀或剥前缀**。后端已按**交易场所（venue）** 落定形态，前端任何「补 `SZ` / 去掉 `SZ`」的动作都会与库内身份不一致（历史上 `SZ004369` 与 `004369` 并存导致同一基金两行，就是这条被绕过的后果）。

| venue | 后端返回形态 | 展示 | 例 |
|---|---|---|---|
| 场内 `EXCHANGE` | `{MARKET}{CODE6}` | 原样 | `SH600519` / `SZ159915` |
| 场外 `OTC` | **裸 6 位码**（永不带前缀） | 原样 | `004369` |
| 无交易场所 | 原样 | 原样 | `MGR_*` / `ZH*` / `CSI*` |

- **写入侧**：新增 / 编辑持仓时 `venue` 字段由 `src/constants/market.ts` 的 `venueOfAssetType()` 推导，经 `usePositionSubmit.ts` **单点**携带（组件内不得再手写 `'OTC'` / `'EXCHANGE'` 字面量）。
- **展示侧**：不要把 symbol 当作「固定格式」去截断 / 补零 / 大写化——形态由后端负责，前端只渲染。
- 完整约定见 `docs/spec/conventions.md` §2.7；一致性由 `scripts/audit_symbol_venue_conformance.py` 守卫。

### 交互状态映射（通用规则）

| 状态 | 背景 | 边框 | 阴影 |
|------|------|------|------|
| Default | 基础色阶（如 `--brand-700`） | 无 | 无 |
| Hover | 色阶 +100（`700` → `800`） | 无 | `--shadow-raised` |
| Active | 色阶 +200（`700` → `900`） | 基础色阶 1px | 无 |
| Focus | 基础色阶 | 无 | `--focus-ring` |
| Disabled | 不透明度 50% + 灰度 30% | 无 | `cursor: not-allowed` |

> **实底主按钮阶梯（#1600）**：因 `--brand-700` 白字仅 3.86:1 不达标，主按钮的**静息底色改用品阶 800**（而非 700），故其 Hover=900、Active=1000；其余以品牌色为基色的组件（链接、描边、文字高亮）仍从 700 起算，不受影响。

### Button

| 变体 | 背景 | 文字 | 圆角 | 高度 | 用途 |
|------|------|------|------|------|------|
| 主按钮 | `--brand-800`（静息）/ `--brand-900`（hover）/ `--brand-1000`（active） | `#FFFFFF` | `--radius-pill` | 40px | 主要操作（保存、确认） |

> **主按钮底色（#1600）**：原静息 `--brand-700(#E34F38)` 白字 3.86:1 未达 WCAG AA，故实底静息下移至 `--brand-800(#CC3D27,4.92:1)`，hover/active 顺延至 `--brand-900(6.98:1)`/`--brand-1000(10.29:1)`。三值 HSL 色相 7.9–9.1° 同族，全达标。暗色端见 `design.dark.md`（static `#C94A33`/hover `--brand-800`/active `--brand-500`）。
| 次按钮 | 透明 / `--bg-card` | `--text-primary` | `--radius-pill` | 40px | 次要操作（取消、重置） |
| 文本按钮 | 透明 | `--text-secondary` | `--radius-pill` | 40px | 轻量操作 |
| **涨按钮** | `--color-rise` | 白色 | `--radius-pill` | 40px | 买入 / 盈利操作 |
| **跌按钮** | `--color-fall` | 白色 | `--radius-pill` | 40px | 卖出 / 亏损操作 |
| **危险按钮** | 透明 | `--color-danger-system` | `--radius-pill` | 40px | 删除/错误/破坏性操作 |
| **软涨按钮** | `--brand-100` | `--brand-700` | `--radius-pill` | 40px | 已选中/候补操作（边框 `--brand-400`） |
| **软跌按钮** | `#F0F9F2` | `#38A354` | `--radius-pill` | 40px | 已选中/候补操作（边框 `#D4E8DB`） |

> **危险按钮交互补偿**：为弥补 `--color-danger-system: #D4364A` 视觉警示力不足的问题，采用"幽灵按钮 + 悬停填充"模式。

| 状态 | 背景 | 边框 | 文字 |
|------|------|------|------|
| Default | 透明 | `--color-danger-system` 1px | `--color-danger-system` |
| Hover | `--color-danger-system` | 无 | 白色 |
| Active | `--color-danger-system`（+ 半透明叠加层） | 无 | 白色 |

> **软按钮使用原则**：当一个页面需要同时展示多个操作时，主操作使用实心按钮，辅助操作使用软按钮，避免"红绿灯"式的视觉噪音。

> **软按钮反馈**：由于软按钮背景通透，点击时不进行位移（无 `translateY`），而是通过背景色加深（如 `--brand-100` → `--brand-200`）或边框消失来反馈，保持轻量感。

#### 按钮物理反馈

> 主按钮（Primary）在 `:active` 状态下增加 `transform: translateY(1px)`，配合阴影消失，模拟"按下被吸进去"的物理反馈。

```css
.btn-primary:active {
  transform: translateY(1px);
  box-shadow: none;
}
```

#### 紧凑工具条按钮 · 尺寸梯度与热区（2026-10-09 定案）

工具条类（自选页头部、卡片头、列表头）的按钮走**三级高度梯度**，与上表 40px 的表单按钮并存、不互相覆盖：

| 变体 | 视觉尺寸 | 命中区 | 用途 |
|------|---------|--------|------|
| 主 CTA | 36px 高 | 36×36 | 工具条最右的主操作（如「添加自选」） |
| 次级文字按钮 | 32px 高 | 32×32 | 次要操作（如「管理」） |
| **纯图标按钮** | **28×28 正圆** | **40×40** | 刷新 / 导出 / AI 导入 / 实时估值 |

两条机械约束（**优先级高于本表的尺寸数值**，因为它们由 CI 强制，其余只是规范）：

1. **命中区扩到 40×40 只能用 `::after` 伪元素**（`position: absolute; inset: -6px`），**禁止用 `padding` 扩**——padding 与 border 一样绘制在 border-box 上，`content-box + width 28 + padding 6 + border 1` 得到的可见圆是 **42px**：既比 28 大一圈，又会被下一条的行容器盖子切掉上下各 1px，圆变成「上下压扁的椭圆」。
2. **行容器禁止 `max-height` + `overflow: hidden`**：那是折叠态机制 2026-09-05 废弃后留下的天花板，行内控件高度各有各的来源，盖子只进不出就会切边。要收敛溢出请在控件本身收尺寸，不要在容器上盖盖子。

> 两条由 `scripts/guard_control_clip.py` 在 CI `layout_guard` 阻断；回归样本见 `scripts/tests/guard_control_clip.test.js`。确需豁免，在出问题的**规则块内**写 `control-clip-allow` 注明理由。
> 参考实现：`frontend/src/views/asset/watchlist/components/WatchlistHeadPrimary.vue`。

#### 复合按钮 · 发送 / 停止（#1714）

对话输入区的「发送」与「停止」是**同一个按钮的两个态**，不是两个按钮：

| 态 | 图标 | `aria-label` | 可用性 | 底色 |
|------|------|--------------|--------|------|
| 空闲 | ↑（`ArrowUp`） | `发送` | 输入为空时禁用 | `--brand-solid`（`--brand-800`，白 4.92:1 ✅） |
| 思考中 | ■ 12px 圆角方块 | `停止` | 可点（仅 abort 已发出的瞬间禁用防连点） | 同上，**不换色、不换位、不换尺寸** |

- **位置与尺寸恒定**：换底色（如借 `--color-danger`）或挪位置会让用户以为「冒出了另一个按钮」，与「发送键就地变停止」的直觉相反；停止不是破坏性操作，主操作焦点保持唯一。
- 方块用 `currentColor` 填充（跟随 `--text-inverse`，两主题恒白，实底 4.92:1 达 AA），**不复用**图标库的 `VideoPause`——双竖线是「暂停」语义，方块才是「停止」。
- 思考中**不锁输入框**：允许先打下一句，停止 / 本轮结束后直接发；锁输入框等于强迫用户干等。
- 快捷键：`Enter` 发送 · `Shift+Enter` 换行 · 思考中 `Esc` 停止（与按钮 `title` 提示一致）。
- 参考实现：`frontend/src/views/agent/index.vue` 的 `.chat-send` / `.chat-send__stop-glyph`。
- **停止必须真的通知服务端**（2026-12-01）：点击停止要发 `POST /api/agent/chat/cancel/`，请求体带本轮 `turn_id`——首轮此时还没有 `session_id`，只按会话取消等于什么都没发，服务端会照跑两次模型调用并把整轮落库；同一逻辑也用在**超时**分支（前端不再等待 ≠ 后端该继续）。只 `abort()` 等于只停了界面。
- **禁止回潮**：不得在消息气泡旁另起独立「停止」按钮（#1714 初版即如此，UI 复核后收敛）。

### Input

| 属性 | 值 |
|------|-----|
| 背景 | `--bg-card` |
| 文字 | `--text-primary` |
| 边框 | `--border-default` |
| 圆角 | `--radius-sm` |
| 高度 | 40px |
| Focus | 边框 `--brand-700` + 输入基线柔光单环（`--input-focus-shadow`） |

### Card

| 属性 | 值 |
|------|-----|
| 背景 | `--bg-card` |
| 圆角 | `--radius-md` |
| 阴影 | `--shadow-raised` |
| 内边距 | `--space-standard`（24px）/ 紧凑 `--space-compact`（16px） |

### Badge / Tag

| 变体 | 背景 | 文字 | 圆角 |
|------|------|------|------|
| 默认 | `--bg-soft` | `--text-secondary` | `--radius-pill` |
| 涨 | `--brand-100` | `--brand-700` | `--radius-pill` |
| 跌 | `#F0F9F2` | `#38A354` | `--radius-pill` |
| 品牌 | `--brand-200` | `--brand-700` | `--radius-pill` |
| 危险 | `#FEF0F0` | `--color-danger-system` | `--radius-pill` |

#### 风格标签三档徽章（#2044 · 基金经理代表作）

代表作的风格标签（持仓集中度 / 行业集中度 / 市值风格）用**同族底色、递进墨重**的三档胶囊表达档位强度。**刻意不用红绿**：集中度高≠坏、中性≠好，红绿是涨跌语义专用（见上表「涨 / 跌」变体）。

| 档位 | 背景 | 文字 | 字重 | 映射（key 后缀） |
|------|------|------|------|------------------|
| 低 | 透明 + 1px `--border-subtle` | `--text-secondary` | 400 | `low` 分散 / `small` 偏中小盘 |
| 中 | `--bg-soft` | `--text-secondary` | 400 | `mid` 中性 / `balanced` 均衡 |
| 高 | `--bg-soft` | `--text-primary` | 600 | `high` 高集中 / `large` 偏大盘 |

- 圆角 `--radius-pill`（Badge 语言），字号 11px；徽章文字直接用后端 `label`，不改写。
- `basis`（判定依据）经 `el-tooltip` hover 展示；徽章 `tabindex="0"` 保证键盘可达（#1838）。
- 后端**不返回颜色**，配色在此层由 key → 档位映射决定；数据不足的维度**缺席**而非 null 占位，`style_labels` 为空则整行不渲染（不显示空容器 / 占位徽章）。
- 参考实现：`views/product/components/ProductManagerSection.vue` 的 `.mgr-section__style-badge`。

#### 估 / 确认状态徽标（#2143 · ValuationSourceBadge 唯一实现）

估值状态徽标（「估」/「确认」）收敛为 `ValuationSourceBadge` 组件，**禁止页面另写「估」胶囊**（强制复用清单已登记）。

| 状态 | 背景 | 文字 | 语义 |
|------|------|------|------|
| `estimated` 预估 | `--brand-100` | `--brand-700` | 沿用 #1104「估」胶囊——「这个数字不是确认值」的视觉锚点，比口径标签重一档 |
| `confirmed` 已确认 | `--bg-soft` | `--text-secondary` | 设计系统默认徽章档：尘埃落定的安静态，让数字本身承载注意力 |

- 状态由**后端数据驱动**（`status` prop），前端禁止按日期自行推断；未知状态整块不渲染（诚实缺席）。
- 红绿是涨跌语义专用，两态均不使用。
- 两档尺寸：md 16px（盈亏副行）/ sm 14px（日历格密排）；圆角 `--radius-pill`。
- 组件**不内置 el-tooltip**：完整提示文案由调用方按语境传入 `tip`（盘中免责走 `ESTIMATE_DISCLAIMER` 单一出口；日历格说明走外层悬浮卡 `PnlCalendarUnitTip`），徽标自身以 `role="note"` + `aria-label` 保读屏与键盘可达。

### Tooltip / 提示气泡（2026-11-02）

提示文案**按长度选载体**，不按调用方自觉选。判据集中在 `utils/tooltipText.ts`，两个载体（`SectionHeader` 的 `info`、`CrowdingHeaderTip` 的 `content`）共用它，页面不必自己判断「这条算不算长」。

| 载体 | 适用 | 规格 | 实现 |
|------|------|------|------|
| 深色短语气泡 | ≤48 字（约两行） | 限宽 320（`--tooltip-max-width`），12px / 行高 20 | Element Plus 默认 `el-tooltip`，类名不带 popper-class |
| 浅色说明卡 | >48 字（2~4 句） | 限宽 380（`--tooltip-max-width-rich`），`--bg-soft` 表面 + `--border-default` 描边 + `--shadow-float`，左对齐，按句分行 | `popper-class="rich-tip rich-tip--paragraphs"` |

- **禁止把一段说明塞进一行**：默认气泡此前没有宽度上限，110 字会铺成 1083×32 的横条（截图反馈「提示消息也太长了」）。限宽写在 `:where(.el-popper.is-dark)` 上（特异性 0），是**默认值**——局部要更窄（如通知标题 238px）可直接覆盖，不会被顶回去。
- **按句分行**：口径说明天然一句一个意思，切成分行等于免费得到几个小标题；切分只在括号 / 引号**外**的 `。` 处发生（`splitTipSentences`）。
- **结构化内容仍走插槽**：口径 + 图例这类多段落富内容用 `SectionHeader` 的 `#info` 插槽（自带 `rich-tip`），字符串路径只管「一段话」。
- 已知边界：升格后的说明卡仍是 hover 气泡——不可选中复制、触屏不可达。内容若需要被引用（公式、口径全文），应当落到页面正文或文档，而不是继续加长气泡。

#### 口径说明放哪儿：问号悬停，不进页面正文（2026-12-21，源 CNB #1864）  <!-- cross-repo-ref-allow -->

> owner 原话：「不要解释性文字，用问号给一句简单解释就好……现在页面上有好多文字提示，
> 完全没有必要」。

**判据**：一条说明**该不该出现在页面正文**，只问一句——**离开它这个数字会被误读吗**？

| 形态 | 去哪儿 | 例子 |
|---|---|---|
| 数字本身的语义已自解释 | **什么都不写** | 「管理规模 258.64 亿」不需要解释 |
| 会被误读（口径 / 窗口 / 来源不同） | 标题旁问号，`el-tooltip` 悬停一句 | 最佳回报是**累计**、任职年化是**几何**、从业年限取哪个窗口 |
| 关系到的是一次操作（不可逆 / 有代价） | 页面正文，一句 | 「清仓」确认框 |

- 载体：`MetricCard` 的 `tip`（问号，`ep:question-filled`，`cursor: help`，键盘可聚焦）；
  区块级用 `SectionHeader` 的 `info`（载体按文案长度自动选，见上节）。
- 问号**配色**跟 `SectionHeader.__info` 同基线：`--text-tertiary-ink`（白底 5.34:1）。
  `--text-tertiary`（3.69:1）只够图形级 3:1，同一枚问号别两种深浅。
- 问号 tooltip 的 `trigger` 要显式带 `focus`（`EP 2.14` 默认只有 `hover`）：口径只靠
  悬停承载时，键盘用户拿不到就等于没有。写法 `:trigger="['hover', 'focus']"`。
  **`tabindex="0"` 只是「能 Tab 到」，弹不弹是 `trigger` 决定的两个独立决定**
  ——两处写在模板的不同位置，很容易只做前者（鼠标走查 100% 通过，键盘用户全空）。
  判据：`scripts/guard_a11y_interaction.py` 规则 5（`el-tooltip` 内含 `tabindex`
  就必须含 `focus`），回归网 `scripts/tests/guard_a11y_interaction.test.js`。
- **副文案只留事实**（更新时间、「在任 3 只」这类），**不留口径解释**
  ——「现任基金中最高 / 分年度收益派生 · 窗口见下 / 现任基金合计 · 见基行事」这类
  已全部移进 `tip`（`ManagerIdentity.vue`）。
- 后端仍**必须**下发口径原文（`basis`）：它是问号里那句话的**唯一文案源**，
  前端不得自拟一份平行口径。基金详情页的经理条目同样带 `representative_basis`
  （与 `representative.basis` 同一份 `BASIS`），「代表作」小标的悬停读它——不读前端常量。
- **机器判据**：`scripts/guard_inline_formula_copy.py`（并入 `ci.yml` 的 `scripts_test`，
  阻断）扫 `<template>` 的**可见文本**，出现「等式 + 运算符」的汉字片段即红；
  悬停插槽（`BasisTip` / `el-tooltip`）、`title` / `aria-label`、注释全部放行。
  回归网 `scripts/tests/guard_inline_formula_copy.test.js`（9 条，含 2 条变异探针）。
- **两类分界**：数字的**时效与出处**（「最新基准日 2026-10-09」「数据来源：见基行事 · 截至 …」）
  是真信息，留在页面上；**公式**（`A = B + C`）、机制解释（「可撤销」「写日志」「按什么口径派生」、
  「买入为什么显示 —」）进悬停。
- **写卡 / 写 PR 时的自问**：这句字删掉，用户还能不能看懂这个数？能 → 删（或挂问号）。

### Table（el-table）

> **全站 `el-table` 视觉基线统一维护在 `src/style/el-table.css`**（2026-08 起强制）。
> 此前各页面各自 `:deep(.el-table)` 覆盖主题导致风格分化，现收敛为单一维护点，
> 文件头注释即规则。新增页面表格直接用 `<el-table>` 即可自动继承基线，
> **禁止在页面内 `:deep(.el-table)` 覆盖视觉基线**。

| 属性 | 值 | 说明 |
|------|-----|------|
| 边框 | `--border-light` | 由 `--el-table-border-color` 注入 |
| 表头底色 | `--bg-muted` | 淡灰蓝（本就用于表格条纹） |
| 行 hover | `--bg-soft` | 柔和表面 |
| 表头文字 | `--text-tertiary` | 弱化表头 |
| 正文文字 | `--text-primary` | — |

**页面内可保留**：行内行为样式（如操作列按钮悬停浮现），不涉及视觉基线。

**横向滚动**：表格横向滚动支持浏览器原生 `Shift + 滚轮`（无需任何代码，Element Plus 表格默认支持），**禁止引入拖拽滚动库**（金融表格复制数字场景易误触）。行高统一 44px（`el-table.css` 基线，见上），页面禁止用 `size` / `:row-style` 单独覆盖。

#### 表头吸顶（#3200，2026-11-20）

`position: sticky` 相对**最近的 scrolling ancestor** 定位。而 `overflow-x: auto` 会让该容器成为 sticky 的截断点——**x 轴是 auto 就够了**，纵向写 `visible` / `clip` 都救不回来（实测 computed 变成 `{x:auto, y:clip}`，表头照样随页面滚走）。所以「自建 table 既要横向滚动、又要表头吸顶」是**结构性死冲突**，不是样式没写对。

**只有两种合法写法**：

| 形态 | 做法 | 现成先例 |
|------|------|----------|
| A（推荐）迁 `el-table` | header / body 是两层 DOM，横滚落在 body 内部；外框 `overflow: clip visible` + `.el-table__header-wrapper { position: sticky; top: 0 }` | `views/asset/watchlist/components/WatchlistTableSection.vue`、`views/asset/fund-ranking/components/FundRankingTable.vue` |
| B 表格内部滚动 | 表格容器 `max-height` + `overflow-y: auto`，表头相对该容器吸顶（表只在卡片内滚） | `views/product/components/ProductHoldingSection.vue` |

**禁止**：自建 `<table>` + 表头 `position: sticky` + 容器裸 `overflow-x: auto`（无内部纵向滚动容器）——这种表头一定吸不住，而页面看着「样式都写了」。

判据机械化：`scripts/guard_sticky_table.py`（CI 的 `layout_guard` job，阻断；回归网 `scripts/tests/guard_sticky_table.test.js`）。既有例外只能在 `position: sticky` 同行标注 `sticky-table-allow` 并写明理由，不提供文件级豁免。行为侧的判据在 `frontend/e2e/fund-ranking.spec.ts` 的「表头吸顶与横向滚动」用例（滚动两档下表头偏移差 ≤2px）。

#### 稠密阅读表（`.detail-table`，源 CNB #553）

`el-table` 管的是**业务表**（44px 行高、可排序、冻结列）；产品详情页这类
**阅读型稠密表**（13px 字号、无交互、一行十来列）走 `src/style/_detail-table.scss`。
两套基线各有归属，不许互相覆盖，也不许在页面里手抄第三套。

| 口径 | 值 |
|------|-----|
| 单元格间距 | `padding: var(--space-2)`——**横纵同值**，`6px` 那类为挤列临时缩的值作废 |
| 行分隔线 | `tbody tr + tr` 一条 1px `--border-subtle`（只有这一种策略） |
| 表头 | 500 字重 + `--text-tertiary-ink`，不加底色、不加实线（阅读页表头不该比数据更响） |
| 表尾 | 一条 1px `--border-light` 与数据分开；首列回落到弱色 |
| 数字列 | `.detail-table__num`：右对齐 + `tabular-nums`，**唯一写法**；不加在整张表上 |
| 窄屏 | 容器 `overflow-x: auto` 横滚，**不做卡片化** |

判据机械化：`scripts/guard_detail_tables.py`（CI 的 `frontend` job）。
约定细节见 `docs/design/components.md`「稠密表格」一节。

#### 盈亏双线列的视觉层级（#2210）

「盈亏」列的 `PnlDualLine`（已确认 / 估值两行同显）必须**层级分明**：真实（已确认）收益为主，估值副行不得读成「并列的第二组数字」。

| 层 | 内容 | 处理 |
|------|------|------|
| 主 | 「已确认」行（真实收益） | 口径标签 `--text-secondary`；金额在基准字重上提到 **600**，字号与涨跌色（`--color-rise-ink` / `--color-fall-ink`）保持全强度 |
| 次 | 「估」副行（`PnlEstimateLine` 带数字时） | 整行（徽章 + 金额）`opacity: 0.72`——与 `MoneyWithRatio` 比例行同一弱化档；涨跌色语义不变，只退强度 |
| 分组 | 主副两行 | 组距 `var(--space-1)`（4px，间距基数档）——组间拉开成组，组内（标签 ↔ 数字）维持 6px |

- 副行为**纯提示文字**（「未开启实时估值」等，无数字）时不叠加弱化：本就 `--text-tertiary-ink` 11px，再降透明度会跌破可读对比度。
- 自选页「持仓收益」列不经 `PnlDualLine`，但副行共用 `PnlEstimateLine`，弱化自动生效，容器组距同步 `var(--space-1)`。
- 层级手段只有**字重 / 间距 / 透明度**，不新增色值、不动色令牌；暗色由既有令牌自动切换（见 `design.dark.md`）。

#### 行高例外（需登记，2026-09-03）

> 行高 44px 是**单行单元格**的基线。当某列必须承载**两组双行信息**（如自选页「产品列 = 名称 / 代码+标签」与「金额列 = 金额 / 比例」）时，44px 会裁切或逼着把内容压成单行、牺牲可读性。
> 已登记例外：
>
> | 页面 | 行高 | 承载结构 | 登记原因 |
> |------|------|----------|----------|
> | 自选（`views/asset/watchlist`） | 56px | 产品列两行（名称 / 代码+类型+标签文字 chips）+ 金额列两行（金额 / 比例） | #1281 三轮实测：78px 三行式一屏仅 3 行；40px 单行压扁式名称只剩两三个字不可用；56px 为平衡点（产品列内容 42px + padding 12px + 2px 余量），每屏可显示行数约为三行式的 1.4 倍 |
>
> 新页面若要超过 44px 行高，须先在本节登记并说明取舍，经设计评审确认后方可实施，禁止无登记静默覆盖。

#### 滚动条 UI（2026-09-03 落地）

EP 表格滚动条为覆盖式（`.el-scrollbar__bar`），默认 thumb 冷灰——与暖色语言不符。已在 `src/style/el-table.css` 统一为 `--border-default` 暖色细条（竖/横均 6px，悬停 `--text-disabled`）。**保持默认 hover 显现、不常驻**：自选页曾尝试 `scrollbar-always-on` 常驻，结果纵向 + 横向两条常亮形成「双滚动条」观感（#1281 第二轮反馈），故回归默认。

#### 行内图标规范
表格行内状态图标（置顶/关注等）默认 `--text-tertiary`，行 hover 提亮 `--text-secondary`，语义靠 icon 形状区分（禁用多彩硬编码）；hover 浮现按钮统一 opacity 0→1 机制（150ms ease，与 Motion 表一致）。

#### [新增] 行内操作交互规范
依据"克制与冷静"的原则，表格列表中**禁止**每一行永久显示操作按钮（如"删除"、"编辑"）。
- **默认状态**：操作按钮保持 `opacity: 0` 或 `visibility: hidden`。
- **Hover 状态**：仅当鼠标 `Hover` 或触控"长按"触及到**特定行**时，操作按钮通过 `200ms ease-out` 缓动淡入浮现，并提供 `--shadow-raised` 或 `--bg-soft` 的轻量底纹反馈。
- **目的**：最大化降低行内视觉噪音，让用户聚焦于数据，而非操作。
- **置灰语义（2026-11-12 补）**：某行不可编辑时编辑按钮**不隐藏、置灰**（`--text-disabled`），并以 tooltip 说明原因（如流水未归账本、暂不支持修改），让「为什么点不动」可见。判据写成纯函数返回原因文案（空串=可编辑），由 `TransactionTable` 的 `editDisabledReason` prop 按行承载；原生 `disabled` 按钮不派发鼠标事件，tooltip 触发层须用外层 `<span>` 包裹。删除按钮不受该判据约束。

#### [新增] 冻结列与横向滚动规范
表头与左侧锚点列的"视口留驻"是金融表格的专业基石。
1. **固定列（冻结）**：强制要求"基金/股票名称 + 代码"作为首列，宽度固定约 180-220px，**必须由 `el-table` 的 `fixed` 属性进行左侧冻结**，任用户如何横向滑动，始终锚定在屏幕最左侧。
2. **横向滚动**：除固定的名称列外，所有数值列（最新价、涨跌幅、持仓市值等）必须在表格宽度不足时，启用流畅的横向滚动。
3. **滚动条 UI**：全局表格滚动条必须自定义统一风格，厚度 `6px-8px`，颜色使用 `--border-default`（`#E5DDD4`），悬停时稍亮。**必须支持 `Shift + 鼠标滚轮`**（浏览器原生、Element Plus 默认支持，禁用第三方拖拽滚动库）；滚动条 thumb 原生可点按拖拽，配合 `user-select: none` 防止误选中数字。
4. **默认列预算与「表格内部滚动」（#1285 立；2026-09-11 #1421/#1422/#1425 修订；2026-10-26 放宽）**：
   - **默认可见列总宽 ≤ 1132px**（2026-10-26 由 1040 修订）。1040 是按最受约束的主流笔记本 1366×768（内容区 = 1366 − 侧栏 240 − 内边距）推出的「不横滚」值；实测**「走势」列（92px）是持仓场景的必看信息**，为守 1040 而把它藏起来反而更亏（#2650 的 `scope:"category"` 收法被 owner 否决）。**owner 拍板：1366 屏允许表格内部横向滚动**，两端冻结列常驻。上限仍守 1132px：**要加默认列，必须在 PR 里说明宽度来源并同步改本值与 `columnBudget.spec.ts`**，不允许静默加宽。
   - **列宽一律用 `minWidth` 表达**，**只有固定列**（`product` 左冻结 / `_actions` 右冻结 / `_selection`）才用 `width`。理由：Element Plus 的 `updateColumnsWidth()` 只把「不带数字 `width`」的列纳入容器余量分配，**全列固定宽会让表格实体宽度恒等于列宽之和，容器再宽也铺不满、右侧留大片空白**（#1421 根因 2）；改用 `minWidth` 后宽屏按比例拉伸铺满、窄屏回到最小宽。**只留一个弹性列同样不行**：容器余量会**整条**灌给那一列（#3208 实测首列占 36%~76%，`width="120"` 的窄列反被挤成两行），故非固定列一律 `minWidth`、**至少两个弹性列**。判据机械化：`scripts/guard_table_columns.py`（CI 的 `layout_guard` job，阻断；回归网 `scripts/tests/guard_table_columns.test.js`）。存量 15 处已横滚 / 弹窗内小表 / 单文本列表在 `<el-table` 上方一行标注 `table-col-allow` 并写明理由（绑定 #3210），不提供文件级豁免；标记里的「N 列 / 合计 M」会被守卫对账（注释是豁免的唯一证据，加列/改宽必须同步改注释；含 `v-for` 的表不校验）。列宽写在配置（`*.ts`）里的表守卫看不见，须登记 `CONFIG_TABLE_JUDGE`，由 `frontend/src/__tests__/tableColumnFlexInvariant.spec.ts` 直接 import 配置本体判定（未登记即红）。
   - **横向滚动只发生在表格内部**：`.el-table` 外框宽 = 容器宽（**页面级横向滚动条禁止**，见第 1/2 款与 #1341）；列总宽超出容器时由 Element Plus 在表格内部滚动，且 **`product`（左冻结）与 `_actions`（右冻结）恒定不滚**——用户滚中间列时始终能看到「这是哪只标的」与「能对它做什么」。
   - 历史沿革（同一问题三次回归，改前先读）：#1285 立预算 → #1341 修**页面级**溢出 → #1421 定位「全列固定宽导致铺不满」→ #1422 一度把默认集扩到 ≈1338px、以内部滚动承载，**实测整表超出设计宽度** → #1425 收敛回 8 列 ≈1010px（列多但守预算）→ #2650 把走势列退到品类视图（1040 卡线）→ **2026-10-26 放宽到 1132、走势列恢复默认可见**（用户实测反馈：自选页默认落在「持仓」分组，看不到走势列等于丢了持仓的核心信息）。
5. **混合视图 / 品类视图列集（#1285；列集于 #1421/#1425 修订）**：列定义带 `scope` —— `mixed`＝混合视图通用列，`category`（默认）＝品类专属列（仅品类视图显示；`appliesTo` 限定适用 `asset_type`；用户在列设置显式开启后任何视图都显示）。**混合视图显示通用列**；**品类视图**（类型筛选命中单一品类）显示该品类完整列组。
   - **通用列的判定标准**：该列对「**全部品类**」或「**全部可交易品类**（`TRADABLE_TYPES` 7 类）」都成立、不会恒为 `—`，**且放得进默认列预算**（`BUDGET = 1040`，见 `__tests__/columnBudget.spec.ts`）——两者取交集才是 `mixed`。据此 `mixed` 集（**顺序即默认展示顺序**）= **名称 / 当日盈亏 / 最新价 / 走势 / 持有数量 / 持仓市值 / 持仓收益 / 操作**（= 1036px；`trend` 2026-10-26 起默认可见，`created_at` 自 #2640 起降为可选，`change_pct` 自 #2641 并入 `day_pnl` 后删除；**2026-10-30 重排**：当日盈亏由倒数第二前移到第二个数据列）。持仓类列虽对指数 / 经理 / 投顾组合不适用，但对 7 类可交易标的全部成立，属**可交易品类通用列**。
   - `category` 档 = **真品类专属列**（可转债条款：转股溢价率 / 强赎状态 / 剩余年限 / 评级；指数估值：市盈率 / 股息率；基金最大回撤；跨渠道关联；投顾指标：区间收益 / 回撤 / 超额 / 基准 / 持仓集中度）+ **放不进默认预算的可交易通用列**（添加后涨幅）+ `defaultHidden` 可选列（成本价 / 资产类型 / 所属分组 / 更新时间 / 备注）。
   - **品类视图的列集由 `appliesTo` 决定，与 `scope` 无关**（`scope` 只回答「混合视图要不要出现」）。实现见 `useWatchlistColumnVisibility.isVisibleInView`：#1425 前把 `scope === "mixed"` 短路在最前，导致**基金经理、投顾组合这类无行情/无持仓语义的品类视图里也冒出「最新价 / 涨跌幅 / 持有数量」**——新增 mixed 列时必须同时检查品类视图是否需要 `appliesTo` 收窄（如最新价/涨跌幅用 `QUOTE_TYPES`）。

#### [新增] 空状态与加载态（品牌隐喻共鸣）
为呼应品牌文档 `brand-v1.7.md` 的品牌故事，需在工具端赋予情感。
- **空状态（暂无持仓）**：严禁使用干瘪的文字提示（如"暂无数据"）。使用 **珊瑚红 `#E34F38` 单色细线的鹦鹉螺插画**（来自品牌海洋生态插画映射，见 `brand-v1.7.md` §9–§10）作为视觉锚点，文字直接说明「为什么会空」与「下一步做什么」，不再叠加品牌标语（标语只保留在登录页品牌区）。
- **加载状态**：使用珊瑚红 `#E34F38` 的鹦鹉螺单螺旋辅助图形，配合 6-8 秒 `scale(1) → scale(1.03)` 品牌呼吸动效。

> **资产缺失提示**：上述鹦鹉螺单线插画与单螺旋辅助图形当前在 `brand-v1.7.md` §9–§10 标注为"待开工"，落地前需先在 `logos/` 或图标目录补齐对应 SVG 资产，避免空状态/加载态引用悬空。

#### 卡片内嵌空态 / 待取数的落地口径（2026-12-23）

品牌插画尚未落地期间，**卡片内部的单栏占位**（如「经理透视」某一路数据源暂无 / 仍在取数）按下面三条执行，不套鹦鹉螺：

- **文案居中**（水平 + 垂直），有动作链接时链接落在文案下方——`space-between` 把一句话顶在左上角会被读成「渲染坏了」（用户 2026-12-23 走查原话）；
- **高度按内容收**，`min-height` 取 **96px**（≈两行文案 + 一个链接），不留一大片空白；
- **「还在取数」用骨架占位 + 一句话，不用纯文案**：骨架（`@include sk.wave-bar`，尺寸按真实内容排）负责把版面占到位，避免出图时跳一次；一句话（「正在向上游取数，首次加载约需 10~15 秒」）负责解释为什么慢——十几秒的纯扫光会被读成假死。**「确实没有」才用空态文案**，两者不要混成一个样式。
- 现成实现：单栏空态/未连接 → `MgrSectionGate.vue`；首访整块加载 → `ManagerScoreBusy.vue` + `ManagerScoreSkeleton.vue`（同一区块禁止各栏自写一套）。

#### 经理档案：任职基金稀疏表与空块不渲染（2026-12-30）

> 走查截图：展开后 20 行几乎全「—」、表尾「展开」药丸与灰底截断块并排、下一节标题零间距贴上来、
> 后端枚举 `no_stint_record` 直出页面、标题右侧常驻口径说明被右边缘裁掉。

- **空块不渲染**：在管产品指标矩阵 / 代表作自持 / 职业生涯任职段三块里，没数据的那块整块消失，三块全空时整节消失——不再每块各写一行「暂无…」连成三行灰字；后端 `reason` 枚举不上页面（口径同「一个数据只有一个可用入口 · 空阶段不渲染」）。
- **口径进问号**：「A / C 份额按独立代码列示、不合并」读 `product_matrix.basis`，挂到区块标题旁 `BasisTip`，不再作常驻说明挤在标题行右侧；自持区间「定期报告按区间披露、不折算精确占比」同理。
- **稀疏表**：空值「—」降到 `--text-tertiary-ink` 辅助文字级，有值格子自然浮出；列不删（横向可比是这几列存在的理由）。展开态 `el-table` 走 `max-height: 420px` 表内滚动，不铺满两屏。
- **表尾一行**：折叠动作是文字链（`展开全部 N 只` / `展开其余 N 只` / `收起` + 方向箭头），后端截断提示「共 N 只，当前仅返回前 M 只」作同行的次级文字，不再并排两枚药丸；被后端截断时按钮不说「全部」，避免与条数自相矛盾。
- **单一品类表不贴类型标签**：任职基金表只列基金，行内不再重复「基金」徽标（`ProductDisplay` 不传 `type-label`）。
- **节距与标题层级**：`mgr-evidence` 与「任职基金」「前十大重仓」同用 `--space-loose`，标题统一 `mgr-section__subtitle`。

#### 职业生涯时间线：竖向、断点进轴、两页共用（2026-12-31）

> 走查截图：经理详情页「职业生涯任职段」是两块左侧 4px 彩条 + 下方三行断点灰字，
> 断点与段各说各话，看不出时间先后；彩条颜色还不能带任何含义。

- **竖向，不做横向**：每段要放公司、起止、年化、回撤（报告页再加机构类型、风格与附注），
  横向条下方只有一行 12px 的位置，放不下；短空档在等比尺上不足 1px、手机上一整年只有 37px。
  横向唯一强过竖向的是「看得出每段多长」，而「换了 2 家、中间空了 8 个月」一句备注就够。
  375px 窄屏仍竖向，不换排法。
- **段与空档落在同一根轴上**：左列日期（起点次级色 / 终点三级色，等宽数字）、中间一根轴、
  右边内容，自上而下就是时间顺序。空档是轴上一截**虚线** + 一句「日期空档 · 约 8 个月」
  （不足一个月说「N 天」）——不写起止日期（那就是上下两段的边界，写两遍是重复）。
- **节点只有一种颜色**：有净值 = 实心 `--brand-700`；无净值 = 空心（`--bg-card` 底 +
  `--text-tertiary-ink` 边）；在任 = 外加一圈 `--brand-500` 环。**删除按序号轮换的
  `is-band-0..3` 彩色左边框**——颜色不带含义，还会被读成「这段涨、那段跌」。
- **颜色只留给收益数字**：年化 / 回撤沿用 `tone()` 与 `--color-rise-ink` / `--color-fall-ink`，
  公司名、机构类型 pill、轴、节点一律中性；无净值段的「—」降到 `--text-tertiary-ink`。
- **断点不再另起一段文字**：`unavailable` 断点是某个无净值段的复述（同区间），不重复画；
  对不上任何可见段的（窗口外的无净值任职）画成**空心 ghost 段**（带起止日期，段名「任职记录」）；
  `gap` 才画成空档备注。「不硬连 / 显式留空 / 水平延续」这类实现承诺不上页面（口径同
  「机制说明不进正文」）。
- **收尾一行**：轴到此换一短横，接「跨公司稳定性」+ `stability.narrative`（原样展示，
  不解析、不截字符串；「N 处断点」这类计数由服务层改掉——线上已经画出来了）+ 口径问号
  `BasisTip`（`disclaimer` 与宿主追加口径按句合并）。报告页多一项「各段年化极差」。
- **一个组件两处用**：`frontend/src/views/manager/components/CareerTimeline.vue`，
  经理详情页（`ManagerEvidenceMatrix`）与深度报告（`ReportCareerTimeline`）共用；
  报告页多出来的机构类型 / 风格 / 较长说明走 `detailed` 开关，排法完全相同。
  行的合并、去重、排序、时长文案在 `careerTimelineModel.ts`（纯函数，有单测）。

### [新增] Filter & Selection（筛选与过滤）

> **核心原则**：投资列表数据通常需要多维交叉筛选，为降低认知负荷，筛选逻辑统一**强制降维到两级**。

1. **两级筛选架构**：
   - **一级筛选（主维度）**：如"资产类型（全部/场内/场外）"或"资产类别（全部/股票/基金）"。使用 `SegmentedControl` 的 **`default` 档** 平铺在顶部栏（胶囊 `--radius-pill`，字体 `--text-label`，选中态为软按钮 `--brand-100` 底 + `--brand-700` 字，见下节「Segmented（分段控制器）」）；带计数时用其可选 `count` 徽章。**一级筛选不横向滚动**——选项多到需要滚动就说明该维度该降级为二级（#1731）。
   - **二级筛选（状态/子维度）**：如"持有状态（全部/持仓/观察中/已清仓）"或"自定义分组"。**严禁将此维度放在左侧边栏**。必须将其转化为 **`水平滑动胶囊栏 (Horizontal Scroll Capsules)`**，紧贴在一级筛选栏下方。超出容器宽度时支持触控/鼠标滚轮横向滑动，严禁强制换行挤压表格空间。**它是与 `SegmentedControl` 并列的独立语言**（分水岭：需横向滚动 ⇒ 胶囊栏，平铺 ⇒ 分段控制器），不属守卫第 ③ 条的回潮，参考实现 `views/asset/favorites/components/RoadFilterBar.vue` 的 `.road-pills--scroll`。

2. **去冗余原则**：明确各筛选维度的交集逻辑，**禁止在列表上方同时出现"全部/股票/基金"与"场内/场外"等语义重叠的筛选层**，统一整合进两级筛选架构中。

### 导入预览问题摘要三卡片（#1791）

> 导入向导第 3 步「预览与修正」的摘要面板（`views/asset/investment/import/components/SummaryPanel.vue`）。**三卡片是数据分诊的唯一分类法**，已吞并并删除原胶囊 Tab（全部 / 已校验 / 重复项 / 待确认）——禁止两套分类口径并存。

| 卡片 | 图标语义色 | 内容 |
|------|-----------|------|
| 数据完整 | `--color-success-ink` | 条数 + 三态全选复选框 +【展开查看】 |
| 疑似重复 | `--color-warning-ink` | 条数 + 复选框 +「已自动跳过，如需保留请手动勾选」+【展开查看】 |
| 需要修正 | `--color-danger-ink` | 条数 + 细分错误 chips（`--color-danger-10` 底 / `--color-danger-30` 边 / `--color-danger-ink` 字）+【批量修正】+【展开查看】 |

- **和式不变量**：三类互斥完备（complete / duplicate / fix），卡片条数 = 展开后表格条数 = 底部「展开全部数据（总条数）」——三处共用同一分类谓词，**不是各数一遍再对数**。
- **卡即过滤器**：【展开查看】过滤下方表格、再点【收起】复原；无论展开哪一类，摘要面板**常驻**（表格是唯一滚动容器）。
- 面板底部恒显「已选择 N 条」+【展开全部数据（总条数）】。
- 组件级结构与实现细节见 `docs/design/components.md`「导入预览问题摘要三卡片」。

### 批量修正面板（内联展开，#1792）

> 导入向导第 3 步的修正面板（`views/asset/investment/import/components/BatchFixPanel.vue`），源设计 #783 §4~§5。**由摘要面板下方内联展开（`.step3-fixpanel`）**——摘要、内联修正面板、表格三者同屏互不覆盖是验收硬项（`rg -e 'el-drawer' …/PreviewStep.vue` 须 0 命中）。**#3643 后续 修订**：逐条填写的卡片表单不再挤在 180px 内联面板里（输入框被压扁、根本没法输入），改由 `BatchFixPanel` 内的子组件 `BatchFixDrawer.vue` 渲染在右侧 560px 抽屉（`[data-fix-drawer]`）；内联面板只保留分类批量分区 +【打开逐条修正】入口，进入 `single` 形态时自动展开抽屉。

- **形态随阈值切换**（判定纯函数 `classifyFixMode`，`composables/batchFixLogic.ts`，边界由 vitest 单测钉住）：

  | 条件 | 形态 | 说明 |
  |------|------|------|
  | 无问题行 | `none` | 「本批数据校验通过」空态 |
  | 单一可批量分区（任意条数） | `batch` | §4-3：同类型固定走分类批量，≤10 也不进逐条 |
  | >10 条且含可批量分区 | `batch` | 纯解析错误则 `table` |
  | ≤10 条混合 | `single` | 卡片式单条表单（在右侧抽屉，内联面板只留入口） |
  | ≤10 条纯解析错误 | `table` | 引导去完整表格 +【跳过】 |

- **四分区**（`batch` 形态，分区头点击即过滤表格）：代码未匹配（【应用到全部】【全部跳过】）、单价/数量缺失（【自动填充】【查看已填充数据】【撤销】【逐条修正】【全部跳过】）、数据不一致（【自动修正金额】【逐条修正】【全部跳过】）、**逆回购识别**（信息型，非问题分区：【查看转换结果】【撤销】）。
- **撤销栈**：分区级【撤销】仅在栈顶作用域匹配时可点（`undoTopScope`），顶部【撤销上一步】逐层回滚任意最近操作，上限 20 层；回滚统一走 `UNDO_FIELDS` 快照（`snapshotRows/restoreRows`，单测覆盖）。
- **逆回购**：解析期按代码模式识别（沪 204xxx / 深 1318xx → `reverse_repo` + 配置目标「活钱」）；**类型识别是解析事实不可撤**，配置目标可撤（回「长期增值」）。
- **有界内滚**：面板 `flex: 0 1 auto; max-height: 42%; overflow-y: auto`——面板内部滚动，表格仍是主滚动区。
- **逐条卡片抽屉（#3643 后续）**：`BatchFixDrawer.vue`（`size="560px"`、`direction="rtl"`、`destroy-on-close`），标题「逐条修正 — {范围}（N 条）」；卡片表单改为纵向字段组（标签在上、输入框占满宽度，数量/单价并排 `minmax(0,1fr)` 两列），不再把输入框与按钮挤一行。关闭抽屉后内联面板保留【打开逐条修正】入口（空态显示「该范围内的问题已全部处理」）；面板内【收起批量修正】仍会一并收起抽屉。
- **别名记忆成功态（#3643 后续）**：系统按持久别名表自动补上的行标「自动匹配」tag、汇总条报「已自动匹配 N 行」、搜索候选挂「曾自动匹配」chip——三处统一成功色（`--color-success-ink` / `--color-success-20`），表示系统自动匹配结果而非用户输入。补码抽屉点选是**乐观更新**：先同步落「已应用」成功态并渲染，整表重算推到下一事件循环；本次「名称 → 代码」同时 fire-and-forget 写别名表（`POST /api/importers/aliases/`），不等响应、失败不影响本次补码。
- **测试锚点**（E2E 断言用，勿删）：`[data-fix-panel]` / `[data-fix-mode]` / `[data-section]` / `[data-fix-drawer]` / `[data-fix-card]`（`single` 卡片在抽屉内）。
- 无硬编码 hex，全部走语义令牌；暗色适配见 `design.dark.md` 注记，组件结构见 `docs/design/components.md`「批量修正面板」。

### 分组胶囊 Tab（Group Tab）

横向分组导航（自选页 watchlist 采用，2026-08-14 方案 B 落地）：

| 属性 | 值 |
|------|-----|
| 形态 | 胶囊（`--radius-pill`），高度 32px，`px-3`，字号 13px（`--text-label`） |
| 选中态 | `--brand-100` 底 + `--brand-700` 字 + `--brand-400` 边框（软按钮规范），hover 底 `--brand-200` |
| 未选中 | `--text-secondary` 字，hover 底 `--bg-hover` |
| 名称截断 | `max-width: 8em` + ellipsis + `title` 全名提示（展示截断 8 汉字；后端管存储、前端管展示） |
| 数量徽章 | `--text-tertiary-ink` + `tabular-nums`（继承正文字族，**不**切 `--font-mono`），选中态 `--brand-700`；`count > 0` 才渲染（空分组不占位） |
| 编辑/删除 | 自定义分组项 hover 浮现（opacity 0→1，150ms ease，与表格操作列同一机制） |
| 横向滚动 | 分组多时 `overflow-x-auto`，滚动条细化为 `--border-light` 色 |
| 布局 | tab 左对齐 + 右侧（新建 / segmented）右对齐（`justify-between`）；与筛选行、表格用 `--border-subtle` 分割线分区 |

> **编码红线**：tab 选中态属「软按钮」语义（已选中/候补操作），允许引用 `--brand-*`；涨跌数字仍必须走 `--color-rise` / `--color-fall`。分组/标签色为用户数据（非设计令牌），缺失回退中性 token（`--text-tertiary`）并注释「数据色例外」。

### Segmented（分段控制器）

「多选一、选项少（2–6）」的视图 / 维度 / 档位切换统一走 `SegmentedControl`
（`frontend/src/components/SegmentedControl/index.vue`，#1717 收敛，2026-09-27 落地；已登记进
`docs/design/components.md` 强制复用清单）：

| 属性 | 值 |
|------|-----|
| 形态 | 胶囊（`--radius-pill`），轨道底 `--bg-soft`，`gap: 2px` |
| `default` 档 | 轨道 32px / `padding: 3px` / 1px `--border-default` 描边；选项 26px、`padding: 0 14px`、字号 `--text-label` |
| `small` 档 | 轨道 24px / `padding: 2px` / 无描边；选项 20px、`padding: 0 10px`、字号 12px |
| `block` | 轨道撑满父容器 + 选项 `flex: 1` 等分（如设置抽屉的 4 档刷新频率、对账补录弹窗的交易类型 4 项） |
| 未选中 | `--text-secondary` 字；hover 提到 `--text-primary` + `--bg-hover` |
| 选中态 | `--brand-100` 底 + `--brand-700` 字 + `font-weight: 600`（软按钮规范），无边框 |
| 数量徽章 | 可选（`SegmentedOption.count`）：`--text-tertiary-ink` + `tabular-nums`，选中态 `--brand-700`；字号 = 同级标签 −1px（`default` 12px / `small` 11px）。**传 `0` 照渲染**——筛选场景里「某类别 0 条」本身就是结论 |
| 禁用 | 整组 `disabled`：`--text-disabled` 字 + `not-allowed`，hover 不给底色（徽章同步退化中性色） |
| 过渡 | `background-color` / `color` 150ms ease |

> **轨道为何用 `--bg-soft` 而不是 `--bg-muted`**：选中底 `--brand-100`（#fff5f3）接近白色，
> 落在冷灰轨道（`--bg-muted` #f5f7fa）上几乎不可见；暖米色轨道才能衬托出选中胶囊。

> **为什么选中态是软按钮，而不是实心品牌底（#1731 裁决）**：本仓曾漂出 3 处「实心品牌底」
> 选中态（eaccount-import 的导入方式 / AI 识别方式、聚合维度切换）。统一裁掉的理由有两条，
> 第二条是硬伤：
>
> 1. **对比度不达标**：实心态当时用的 `--brand-600`(#F06B57) 配 `--text-inverse`(白) 实测
>    **3.02:1**，连 WCAG AA 的**大字档 3:1** 都不到；`design.md` 也明文把 `--brand-600` 定义为
>    「激活边框」而非填充色。
> 2. **与真实主按钮撞脸**：改用它**本应**用的合规实底 `--brand-solid`（=`--brand-800`，白字 4.92:1）
>    同样不行——`.el-button--primary` 的底色就是 `--brand-solid`，于是同屏会出现两个「主按钮」，
>    分段控制器抢走页面唯一的供能焦点。
>
> 故裁决：**`SegmentedControl` 不提供 `variant="solid"`**，全站分段控制器一律软按钮。
> 品牌实底（`--brand-solid` / `-hover` / `-active`）只属于真正的行动按钮。

> **语言边界：哪些「多选一」不归本组件（#1731 定稿）**：`role="tablist"` 的「多选一、选项少（2–6）」
> 一律走 `SegmentedControl`；只有下面两类**不**收编，各有独立登记语言：
>
> | 语言 | 判别特征 | 规范位置 | 参考实现 |
> |------|----------|----------|----------|
> | **分组胶囊 Tab** | 横向滚动的**分组导航**；选中态多一道 `--brand-400` 边框、hover 加深到 `--brand-200`；配 `--border-subtle` 分割线；可带数量徽章 | 本节上方的「分组胶囊 Tab（Group Tab）」 | `views/asset/watchlist/components/FilterGroupTabs.vue`、`views/explore/index.vue` 的 `.panel-switch` |
> | **水平滑动胶囊栏** | **二级筛选**（状态 / 子维度），`overflow-x: auto` **严禁换行**；语义上属筛选维度而非「切换视图」 | 「Filter & Selection」第 2 条 | `views/asset/favorites/components/RoadFilterBar.vue` 的 `.road-pills--scroll` |
>
> 两者的共同点是「**选项数量可能很多、需要横向滚动**」——这正是它们与分段控制器（选项少、平铺）
> 的分水岭。**不属以上两类**的手写「多选一」按钮组，一律视为回潮，由守卫拦截。
> 同页的一级 / 二级分工示例见 `RoadFilterBar.vue`：一级标的类别是 `SegmentedControl`（带数量徽章），
> 二级状态筛选是水平滑动胶囊栏。

> **裁决（#1449 / #2199）：自选页「类型快捷筛选」归水平滑动胶囊栏，不归分段控制器**。
> 该条目的选项集由用户偏好决定（`user_preferences.watchlist_quick_filters` 外露类型，默认 4 项），
> 自定义后可达 11 项（全部 + 10 类型），**超出分段器「选项少（2–6）、平铺」的适用域**，
> 按分水岭切换为胶囊栏语言，视觉规格与分组胶囊 Tab 逐值对齐（32px 胶囊 / `--radius-pill` /
> 软按钮选中态）。布局上它是筛选行的**第二个弹性区**：与分组胶囊 Tab 并列（中间以分区分隔线切开），
> 不打架时按内容宽排布，争夺时两区各限 `max-width: 50%`、各自横滑兜底
> （隐滚动条 + 滚轮横滑 + 右缘渐变遮罩，同 FilterGroupTabs 模式），右侧操作段固定不参与争夺。
> **股票、基金为常驻外显（`PINNED_QUICK_TYPES`）**：无论用户如何配置都恒在外露列表最前两位，
> 自定义弹窗内对应项 disabled 恒勾选。实现见 `views/asset/watchlist/components/QuickTypePills.vue`。

> **编码红线（#1717 收紧）**：分段控制器**只有 `SegmentedControl` 一个实现**。
> ① 禁止页面使用 `el-segmented`——其选中滑块是 JS 绝对定位的独立子元素
> `.el-segmented__item-selected`，圆角取自 `calc(var(--el-border-radius-base) - 2px)`，与轨道 / 选项项
> 各算各的，只覆盖其中一两个选择器就会出现「选中方块 + hover 胶囊」（#1717 实测）；且滑块初始几何是
> 硬编码的 `left: 0; width: 10px`、真实几何由 JS 在挂载与 `modelValue` 变化后写回，配上 EP 自带的
> `transition: all .3s`，**每次点击**都会「从上一项滑到并缩放到本项」，观感就是「点一下就闪一下」。
> ② 禁止页面自写 `.xxx-segmented` 样式块（#1717 前已漂移出 6 种形态）。
> ③ **禁止页面手写 `role="tablist"` 的「多选一」按钮组**（#1731 收紧）——语言边界见上；
> 仅两类登记例外（分组胶囊 Tab / 水平滑动胶囊栏，按类名白名单放行）。
> 三类回潮都由静态守卫 `scripts/guard_segmented.py` 在 CI 拦截。
>
> ⚠️ **守卫的已知边界**：`role="tablist"` 是第 ③ 条的栅栏，因此**不带 `role` 的手写切换控件**
> （如「透明底 + 选中态下划线」的 tab）与**品牌中间阶作实底填充**都拦不住，属刻意留白。

### Avatar（生成式头像）

> 头像基于 DiceBear（10.x）以 `{style}/{seed}.svg` 生成式产出，**不落盘、不上传**（D9），
> 用户可换风格 / 换 seed / 开关 CSS 动画。实现收口在 `src/utils/avatar.ts`。

**风格全集**（卡通系 + 抽象系，全年龄友好）：

| 风格 key | 中文名 | 动画 |
|----------|--------|------|
| `adventurer` | 冒险家 | — |
| `adventurer-neutral` | 冒险家·中性 | — |
| `lorelei` | 柔线 | — |
| `micah` | 简约 | — |
| `big-smile` | 大笑脸 | — |
| `fun-emoji` | 表情 | — |
| `big-ears-neutral` | 大耳朵 | — |
| `bottts` | 机器人 | — |
| `clay` | 软陶 | ✅ |
| `blobs` | 气泡 | ✅ |
| `shapes` | 几何 | ✅ |
| `squircles` | 圆角方格 | ✅ |
| `waves` | 波浪 | ✅ |
| `glyphs` | 字形 | — |

**风格选择器（个人中心）**：

| 属性 | 值 |
|------|-----|
| 形态 | 缩略图卡片网格（64px 卡片 + 风格预览小图 + 中文名） |
| 默认态 | `--bg-card` 底 + `--border-default` 1px 描边 + `--radius-md` |
| Hover | `--border-brand-400` + `--shadow-raised` + 上浮 scale 1.04 |
| 选中 | `--brand-700` 文字 + `--brand-400` 描边 + `style-pop` 果冻回弹 |
| 动效 | 每卡按风格名哈希确定性轻微错位（`rotate ±2°` + `translateY ±3px`），刷新不跳 |
| 动画标记 | 支持动画的风格名称旁带「呼吸圆点」（`card-dot-breathe`）暗示可动 |

**头像动画规范**：

- 动画为 DiceBear 10.x 内嵌 CSS（几 KB、`<img>` 直接播放、确定性、尊重 `prefers-reduced-motion`）。
- 个人中心提供「头像动态」开关（默认开启），关掉后 URL 不带 `animationVariant`。
- 动画仅对官方支持风格生效，其他风格传参会被忽略（不报错）。
- 缩略图卡片预览一律使用 `animated: false`（静态），避免网格内多图同时动画造成视觉噪点。
- OSS 兼容：老 9.x URL 解析不报错，重建时自动升级到 10.x。


### 对话气泡（账本精灵，2026-09-26 #1121 S1-B，同日参考竞品截图二次打磨）

| 角色 | 底色 | 文字 | 描边 |
|------|------|------|------|
| 用户（右） | `--brand-solid` | `--text-inverse` | 透明 |
| 助手 / 等待（左） | `--bg-soft` | `--text-primary` / 等待态 `--text-tertiary` | `--border-subtle` |
| 服务提示（左） | `--bg-soft` | 标签 `--color-danger` | `--color-danger` |

- 全部语义令牌，暗色自动生效（`design.dark.md` 无专属规则）；实现细节（头像行 / 尾角收小 / 空态 hero / 底部 dock）见 `docs/design/components.md` §ChatBubble。
- 指标数值不染涨跌色（汇总值非涨跌语义）；等待态动画省略号不用 Emoji。
- 空态 hero 的「账本精灵」用品牌渐变词（`--brand-700 → --brand-900`，`background-clip: text`，`@supports` 回退实色）；底部能力快捷 chips 只列后端已有工具支撑的能力，禁止放未实现能力当摆设。
- 结果态结构化块（#1712）：后端把【结论】/【明细】/【风险提示】三小节解析为 blocks（行级工具数据组装成表格块），`blocks` 缺失即回退纯文本气泡。结论块加粗置顶；风险提示块弱化（小字号 + `--text-tertiary`）；明细表格**行级**盈亏 / 盈亏率列按正负染 `--color-rise-ink` / `--color-fall-ink`（涨红跌绿，0 与非数值不染），汇总值 / 指标 chips 仍一律不染；表格数字千分位 2 位小数、空值显示 `—`，超 50 行截断并标注「仅展示前 50 行」。渲染一律文本插值（Vue 自动转义），禁 v-html。
- 历史会话栏（#1719，方案 A **页内折叠**，非抽屉非新路由）：工具栏左侧「历史」开关展开面板；面板底 `--bg-muted`，条目 hover `--bg-card` + `--border-light`，**当前续聊会话**高亮 `--border-color: --color-primary`；条目标题 `--text-primary`、时间 · 轮次元信息 `--text-label` + `--text-tertiary`，新对话入口 `--color-primary`。面板自身 `max-height: 40vh` 内部滚动（不把聊天气泡挤出视口），**默认折叠**——未展开不发任何列表请求。全部语义令牌，暗色自动生效。

## Data Visualization

### 图表配色板

| Token | 色值 | 用途 |
|-------|------|------|
| `--chart-01` | `#E34F38` | 主要数据（品牌红 / 涨） |
| `--chart-02` | `#F06B57` | 次要数据（珊瑚） |
| `--chart-03` | `#E8A87C` | 暖杏色 |
| `--chart-04` | `#D4A68A` | 暖沙色 |
| `--chart-05` | `#C9B89C` | 奶油棕 |
| `--chart-06` | `#7BC49A` | 鼠尾草绿（跌） |
| `--chart-07` | `#A3B5C7` | 灰蓝 |
| `--chart-08` | `#D5C4C4` | 暖灰粉 |

### 多序列分类色（`--cat-01..08`，对比页专用）

`--cat-01..08` 是**多序列分类色**（莫兰迪八色：蓝 / 玫 / 绿 / 琥珀 / 紫 / 青 / 棕 / 灰），
专用于统一对比页的槽位色点、归一化走势线与底部对比栏色点（`COMPARE_DOT_TOKENS`）。
它与 `--chart-*` 的暖色梯度**区别明显**（后者多线并排时分不清谁是谁），**两者勿混用**：
其它图表继续用 `--chart-*`，对比页统一读 `--cat-*`，改色只改这一组令牌，
组件内禁止写死 hex（源码见 `src/style/colors.css`）。

| Token | 色值 | 用途 |
|-------|------|------|
| `--cat-01` | `#4A78A8` | 对比序列 1 |
| `--cat-02` | `#C4767E` | 对比序列 2 |
| `--cat-03` | `#6E9C5E` | 对比序列 3 |
| `--cat-04` | `#D19A4E` | 对比序列 4 |
| `--cat-05` | `#8A6FA8` | 对比序列 5 |
| `--cat-06` | `#4F9A97` | 对比序列 6 |
| `--cat-07` | `#A8754F` | 对比序列 7 |
| `--cat-08` | `#7C8794` | 对比序列 8 |

### 涨跌色应用

| 元素 | 涨（红） | 跌（绿） |
|------|----------|----------|
| 盈亏数字 | `--color-rise` | `--color-fall` |
| 收益率标签 | `--brand-100` 底 + `--color-rise-ink` 字 | `#F0F9F2` 底 + `--color-fall-ink` 字 |
| 走势图 | 红色渐变区域 | 绿色渐变区域 |

> 所有图表颜色通过 `getComputedStyle` 动态读取 CSS 变量，禁止硬编码色值。

> **柱体填充用 `--color-rise` / `--color-fall`，柱上文字用 `-ink` 级**（与「盈亏数字」
> 一致）：柱体是大面积填充、可低饱和；文字压在卡片底色上，必须走 AA 达标的 `-ink`。

### 柱状图的可读性约定

> **为什么单列一节**：这几条都不是审美偏好，每一条都对应一类会「说错话」的图表错误。

| 规则 | 理由 |
|------|------|
| **柱长 = 该项自身金额，一律从 0 起** | 不从 0 起，长短就不再等于大小。瀑布图（悬空柱：柱高 = 变动量、柱位 = 累计水位）只适合表达「从起点经若干笔增减落到终点」的**过程**；拿它画**构成**，会让短柱因位置更高而被读成更大 |
| **轴上限给柱顶标签留余量** | 上限压在最大值上时，最高那根柱的标签会顶出绘图区——曾实测「标注落在 400 万刻度线以上」，看着像图坏了 |
| **轴刻度与柱标签过万缩写为「万 / 亿」** | 六位数刻度会把绘图区挤窄、标签互相压住；柱顶的长数字会和相邻柱的标签糊成一团。tooltip 保持完整精度 |
| **类目少（≤6）时全员挂标签，多了才按比例收起** | 4 根柱时逐根给金额信息最全；类目一多，柱顶数字互相挤压反而看不出重点（收起后完整值仍在轴触发 tooltip 里） |

> **一图只回答一个问题**：标题写「构成」就只画构成（各类金额比大小），标题写「变化」才画过程。
> 两者混在一张图里，用户既比不出大小、也读不出过程。同一结论已在左卡用数字给出时，
> 图不要再画第二遍——「同一份数据在一个视口里出现两次」是本项目反复裁决过的形态。

> **轴标签色走 `--text-tertiary-ink`**：轴标签是**文字**（不是描边 / 图形），
> `--text-tertiary` 白底仅 3.69:1，达不到正文 4.5:1。

> 参考实现：`views/asset/panorama/components/assetComposition.ts`（纯计算，不碰 DOM）
> 与同目录 `compositionView.ts`（读 CSS 变量、组装 option）。


## Voice & Content

> 文案是设计的一部分，极致清晰和友好是财务工具的核心。

- **标题/按钮/标签**：动词 + 名词：`新建持仓`、`删除账户`、`导入交割单`，禁用 `确定`、`OK`
- **正文/说明**：完整句子：`该操作将删除所有关联交易记录`
- **错误提示**：描述问题 + 给出下一步：`导入失败，文件格式不匹配。请检查 CSV 列头是否包含"交易日期"`
- **成功提示**：直接陈述结果：`持仓已删除`、`导入完成（12 条记录）`
- **进行中**：动词 + 省略号：`导入中…`、`计算中…`
- **空状态**：指向第一个行动：`暂无持仓，点击"新建持仓"开始记录`
- **数字**：阿拉伯数字 + 货币符号（`12 条记录`、`¥3,245.67`）
- **语气**：温暖、直白、不卑不亢。不说「请」，不说「非常」，不说「卓越」
- **涨势语言**：多用「收益」「增长」「积累」，少用「亏损」「风险」

### 反 AI 味：界面不是给作者自己看的（2026-11-13）

> owner 2026-11-13：「『全部待办 · 按现在能不能动手排好了』这种标题不是人能写出来的。去掉 AI 味。」
> 同一轮还删掉了它的旁白（「队列默认把『可直接处理』排在最前，不需要先弄懂数据是从哪扫出来的。」）与页脚承诺（「每条待办都写明影响范围；处理后可凭日志编号撤销。」）。

- **标题是标签，不是句子**：`·` 后面只放**计数或单位**（`核对差异 · 涉及 12 条记录`），不放从句。标题里出现「按…排好了」「这就是你要的…」这类完整判断，等于把设计说明写进了标题。
- **不对界面做旁白**：用户在看着这个界面，不需要有人告诉他界面长什么样。「都会集中列在下面」「点一条，右侧会打开…」「队列默认把…排在最前」都是旁白——要么做成**可见的结构**（分组、列名、排序标识），要么删掉。
- **通用版三段式一律不写**：`这是什么 / 不处理会怎样 / 处理之后` 只在**用户刚点进来的那一类事**上成立；给「全部」再写一份，就是把「这里有多少事」说第四遍。
- **不自证清白**：可撤销、写日志、按什么口径派生，属文档与日志（见「先删，再重排」②），不进界面。
- **用用户的词，不用系统的词**：写「对不上」「少记了一笔」「找不到持仓」，不写「差异项」「异常记录」「数据缺失」「归属未定」；不写「一键」「智能」「轻松」「只需」「即可」「来龙去脉」。
- **自查三问**（无机器守卫，改完自己过一遍）：① 这句话换个人会这么说吗？不会 ⇒ 删。② 这个标题的后半段能不能删？能 ⇒ 删。③ 这一屏的用户可见文本行数比改前少了吗？没少 ⇒ 没做完。

### 数字格式规范

| 规则 | 标准 | 示例 |
|------|------|------|
| 千分位分隔符 | 使用逗号 | `¥12,345.67` |
| 小数点位数 | 金额保留 2 位 | `¥3,245.67` |
| 份额/数量 | 保留 2 位 | `1,234.56 份` |
| 百分比 | 保留 2 位，带 `%` | `+12.34%` |
| 负数 | 使用减号 `-` | `-¥1,234.56` |
| 零值 | 统一格式 | `¥0.00` 或 `0.00%` |
| **超大数值（≥1 亿）** | 默认显示完整数字，可选"缩写模式" | `¥123,456,789.00` → `¥1.23亿` |
| **负数会计模式** | 默认使用减号 `-`，未来可扩展括号模式 | `-¥1,234.56` → `(¥1,234.56)` |
| 货币符号 | 与数字**同基线**、缩到数字的 `0.4em`~`0.85em`（hero 档最小），是「数字的一部分」而非独立元素 | `¥3,760,616.88` |
| 正负号 | 与数字同号（`1em`）、排在货币符号**之前**，且**不吃 `tabular-nums`** | `-¥1,234.56`、`-10.15%` |
| 负号排版 | 符号在格式化函数里**只生成一次**，数字一律按绝对值格式化 | `-¥176.0万`（不是 `¥-176.0万`） |

> **实现约束**：缩写模式为全局开关（用户偏好设置），默认关闭，显示完整数字。

> **实现约束（符号字号）**：`.currency / .sign / .suffix` 用 `em`，而 `em` 参照**父元素**字号
> ——所以 `.money-display.size-*` 必须先把**数字字号落在根节点**上，符号的「几分之几」才成立。
> 漏了这一步，hero 的 `¥` 会按继承来的正文 16px 计算（`0.7 × 16 = 11.2px`），
> 却与 57px 数字同基线，看上去就是「沉在左下角的一个小符号」。
> 负号另有一条：`tabular-nums` 是继承的，而 Inter 的 tnum 会把 `-` 换成**等宽数字格里的居中版本**
> （实测 6.02px → 8.44px），于是「符号与数字之间多出一道缝」——`.sign` 上必须显式 `font-variant-numeric: normal`。

### 日期时间格式规范

| 场景 | 格式 | 示例 |
|------|------|------|
| 纯日期 | `YYYY-MM-DD`（短杠） | `2026-08-15` |
| 日期 + 时间 | `YYYY-MM-DD HH:mm`（短杠 + 时分，**不带秒**） | `2026-08-15 12:30` |
| 仅时间 | `HH:mm` | `12:30` |

> **实现约束**：
>
> - 全站日期时间展示统一走 `src/utils/date.ts` 的 `formatDate` / `formatDateTime` / `formatTime` 三个纯函数（等宽数字，本地时区），**禁止**各页面自行 `toLocaleString` / 手拼字符串 / `slice` 截断。
> - 后端 ISO 字符串（带 `T`）展示前必须格式化，禁止原样渲染。
> - 金融场景秒无意义，日期+时间统一不带秒；仅行情类「实时更新」场景可用秒级精度。
> - 「更新时间」类展示位由组件（如 `RealtimeStatusIndicator` / `PageHeaderBar`）内部统一格式化，调用方传入原始时间字符串即可。


## Motion

| 场景 | 时长 | 缓动 |
|------|------|------|
| 按钮 hover | 150ms | ease |
| 卡片出现 | 300ms | ease-out |
| 数字变化 | 400ms | 平滑过渡 |
| 模态开关 | 250ms | ease-in-out |
| 头像风格选择 | 200ms | `cubic-bezier(0.34, 1.56, 0.64, 1)` |
| 头像卡片呼吸点 | 2.4s | ease-in-out（循环） |

> 尊重 `prefers-reduced-motion`。


## Dark Mode（规划中）

暗色模式将遵循以下方向：

| 维度 | 亮色模式 | 暗色模式（规划） |
|------|----------|------------------|
| 页面背景 | `#FDFBF7`（暖奶油白） | `#1A1816`（深灰） |
| 卡片背景 | `#FFFFFF`（纯白） | `#242120`（稍亮灰） |
| 卡片边框 | `--border-light` | `1px solid rgba(255, 255, 255, 0.06)` |
| 卡片阴影 | `--shadow-raised` | `inset 0 1px 0 rgba(255, 255, 255, 0.04)` |
| 品牌色 | `#E34F38`（暖红珊瑚） | 饱和度降低 20% |
| 涨色（`--color-rise`） | `#E34F38` | `#F06B57`（稍亮） |
| 跌色（`--color-fall`） | `#7BC49A` | `#5DAF85`（稍亮） |
| 主文字 | `#2D2A24`（暖黑） | `rgba(237, 234, 229, 0.92)`（暖灰白，避免光晕） |
| 品牌发光 | `none` | `0 0 20px rgba(227, 79, 56, 0.2)` |

> **核心原则**：
>
> - 非纯黑背景，使用深灰层级
> - 品牌色饱和度降低，避免在暗色背景上"震动"
> - 阴影消失，发光 + 边框提亮 + 内阴影替代
> - 所有涨跌颜色通过 `--color-rise` / `--color-fall` 变量自动切换

> **暗色模式实现提示**：品牌色的饱和度降低和涨跌色的提亮，建议通过 CSS 自定义属性（HSL 色值）动态计算，而非硬编码独立色值。具体实现方案将在 `/frontend/design.dark.md` 中详细定义。


## Do's & Don'ts

**Do:**

- 用暖奶油色背景（`--bg-page: #FDFBF7`）
- 用大圆角（12–16px）和胶囊形状
- 用大量留白让数据呼吸
- 用暖红珊瑚作为品牌色（涨 = 好事）
- 用独立危险色（`#D4364A`）表示删除/错误
- 核心位置（总资产）用 Inter + 字重 600 建立视觉锚点
- 所有金额使用等宽字体 + `tabular-nums`
- 正负符号与数字保持同色（涨红跌绿）
- 图表颜色通过 `getComputedStyle` 动态读取
- 所有可交互元素显示 `:focus-visible` 环
- 保持 WCAG AA 对比度（正文 ≥ 4.5:1）
- 主按钮 `:active` 增加 `translateY(1px)` 物理反馈
- 软按钮点击时**不位移**，仅背景加深或边框消失
- 卡片内分割线使用 `--border-subtle` 降低视觉权重
- **所有 CSS 变量（颜色）变更必须通过 axe-core 或 Lighthouse 进行对比度回归测试**

**Don't:**

- 不使用 Georgia（衬线体）
- 不用冷白色或灰白色作为主背景
- 不用小圆角（<6px）作为卡片圆角
- 不用绿色传递正面情绪（国内语境绿 = 跌）
- 不将危险色（删除）与品牌色（涨）混用
- 不在暗色模式下简单反转亮度
- 不用颜色作为唯一信息载体（涨跌配 `+`/`-` 符号）
- 不直接调用 `--brand-*` 变量，通过 `--color-rise` / `--color-fall` 间接引用
- 不将 `--text-tertiary` 大面积直接置于 `--bg-page` 上
- **不跳过自动化对比度测试直接修改颜色变量**


## 变更与过程记录

设计令牌 / 原则的**变更历史**与**单次改动的决策理由**，不保留在本文件（避免污染「设计语言唯一标准」），统一归档至 `docs/spec/changelog.md`。组件级的 props、阈值、栅格列宽等**实现细节**收口于 `docs/design/components.md`。本文件只回答「视觉令牌 + 设计原则 + 全局规范」。

*本文档为 多多贝 项目视觉设计语言（令牌与原则）的唯一标准，所有 UI 开发必须遵循。组件实现细节见 `docs/design/components.md`，变更记录见 `docs/spec/changelog.md`。现有代码逐步向本规范靠拢，新功能开发严格按此执行。*

---

## 数字等宽对齐落地规范（2026-08-15）

> 账户管理页（`views/asset/ledgers/index.vue`）已落地，全站新页面遵循。

- **页面根容器**：业务页根元素统一声明 `font-family: var(--font-ui)` + `font-variant-numeric: tabular-nums`，**禁止硬编码字体栈**（如 `"PingFang SC", "Microsoft YaHei"`），字体继承自动覆盖全页数字。
- **金额/统计数字**：`.metric-value`、指标区、关联负债行等数字容器显式补 `font-variant-numeric: tabular-nums`（与根容器双保险），消除数字宽度抖动与锯齿感。
- **MoneyDisplay 组件**：内部已自带 `tabular-nums` 与等宽数字字体，外层容器无需重复处理，仅需保证不覆盖其字体/字距。

## 表单字段标签与数字输入对齐规范（2026-11-12）

> 对账中心补录弹窗（`reconcile-workbench/SupplementDialog`）、快速记账（`QuickEntry`）、编辑交易（`TransactionEditDialog`）已落地，全站新页面遵循。

- **买卖成交字段标签唯一来源**：`src/constants/index.ts` 的 `TRADE_FIELD_LABELS`（交易日期 / 成交数量 / 成交价格 / 手续费 / 备注）。同一字段全站只允许一个叫法，页面**禁止自造同义标签**——历史反例：份额叫过「这笔的份额 / 卖出份额 / 卖出数量」、价格叫过「成交单价 / 买入价格 / 卖出价格」、费用叫过「卖出费用 / 手续费(元)」，三个入口三个叫法。品类差异（基金份额 vs 股票股/张）下沉到输入框下方的辅助提示文案，不进标签。
- **边界**：页面专属语境不受本表约束——编辑弹窗的只读净值（净值(元)）、卖出预估金额、覆盖式改持仓的成本单价都不是成交字段，不得套用本表。
- **无步进器数字输入统一左对齐**：Element Plus 默认把 `.el-input-number` 里的数字**居中**，与同表单普通文本框（左对齐）混排时输入起点不一致。全站默认已在 `src/style/element-plus.scss` 写死 `.el-input-number.is-without-controls .el-input__inner { text-align: left; }` 并叠加 `font-variant-numeric: tabular-nums`；页面**禁止再各写一份 `:deep` 对齐覆盖**。带步进器（`controls` 默认开启）的保留 EP 居中——两侧步进按钮已框定文本区。
- **关闭入口唯一**：`el-dialog` / `el-drawer` 自带的右上角 × 与自定义「收起 / 关闭」文字按钮是同一件事，**只保留 ×**，不要做成两个（历史反例：对账抽屉 header 里「收起」+ × 并存）。
- **交易录入字段顺序全站一律「先日期、后量价费」**：交易类型 → 交易日期 → 成交数量 → 成交价格 → 手续费。QuickEntry `BuyForm` / `SellForm` 既有此序（交易日期紧跟标的/持仓）；补录弹窗（`reconcile-workbench/SupplementTradeFields`）2026-11-12 对齐——此前「交易日期」排在量价费之后，用户先想到「哪天成交的」却被排在最后。标签仍走 `TRADE_FIELD_LABELS`，禁止自造叫法。
- **「卖出全仓」是单值快捷填充，不是比例档位（防第二份档位表回潮）**：对账补录弹窗成交数量的「卖出全仓」按钮只在卖出时出现，点击把数量填成**按流水算的份额**（差异行 `DiscrepancyItem.expected_value`）。它属**单值快捷填充**——数值来自对账差异行，无档位可切；与快速记账 / 快速卖出的**比例档位** `QuickRatioPicker`（档位表 `utils/trading.ts` 的 `SELL_QUICK_RATIOS`，全部/1/4/…）分工：比例档位解决「按持仓比例切」，单值快捷填充解决「按流水直接补」。在该场景再新增百分比按钮组 / 第二份档位表 / 自写 segmented 样式块均属回潮（`guard_segmented.py` 拦样式块）。数据缺失（`expected_value` 空或 ≤0）时按钮 disabled + helper 文案说明，**禁止静默填 0**；点击后仍可手改，不锁输入框、不高亮成「已选比例」；按钮走次按钮语言，不抢弹窗「补上这笔」的主按钮焦点。

## 对账抽屉信息层级（2026-11-12）

> 对账中心队列抽屉（`reconcile-workbench/ReconQueueDetail` + `ReconContextPanel` + `ReconInvestmentTrail`）已落地，后续抽屉类容器遵循。

- **产品标识全抽屉只说一次**：产品名称 + 代码唯一出处是抽屉头部，走 `ReconProductDisplay`（适配缺代码 / 现金等特殊码后复用 `ProductDisplay`，见 `reconcile-workbench/utils/reconProduct.ts`）。「来龙去脉」卡禁止再渲染产品名标题——同一信息两处各说一遍属于冗余层级，不是强调。
- **判断句归头部**：「需要你对照……」这类 lead 判断句只在头部语境出现；差异类型（discrepancy）待办的卡内 lead 不渲染（数字格已承载结论），其余 kind 保留。
- **行内编辑置灰 + tooltip**：投资轨迹流水的可编辑性由纯函数 `trailEditBlockReason` 判定（空串=可编辑，非空=置灰原因兼 tooltip 文案）；未归账本流水（`ledger_id == null`）编辑置灰并说明原因，删除照给。编辑弹窗必须复用 `TransactionEditDialog`，禁止另写表单。

## 通用抽屉骨架与小卡片语言（2026-12-24）

> 对账中心队列抽屉 / 流水抽屉已接入 `AppDrawer`，全站带动作的右侧抽屉按此收口。

- **抽屉骨架统一走 `AppDrawer`**（`frontend/src/components/AppDrawer/index.vue`）：header 固定、body 单一滚动、footer 吸底固定；宽度单一来源 `--drawer-width`；抽屉内二级弹窗须 `append-to-body`，并通过 `nestedOpen` 统一处理遮罩与内容淡化（`.is-dimmed`，不是卡片自身加透明度）。禁止各抽屉再自写 `matchMedia` 宽度、双滚动（表格 `max-height`）或把动作按钮埋进长内容底部。
- **动作区吸底**：会随内容滚走的动作不是可用动作。有「返回 / 处理 / 补录」等操作的抽屉，动作统一由 `AppDrawer` footer 承载；聚焦态的返回入口同样在 footer，不在列表内部。
- **内容卡片单一外壳**：对账中心小卡片统一走 `ReconCard`（`--bg-card` + `--border-light` + `--radius-md` + `--shadow-raised`），内部不再套第二层卡片外壳；产品标题走 `ReconProductDisplay` / `ProductDisplay`，小卡片标题 14/500、辅助元信息 13，禁止自写字号与产品单元格。
- **上下文 chip 悬贴**：事实 chip（如份额 / 账本 / 流水数）直接置于头部下方，不外套浅色大背景容器占用纵向空间。
- **按钮语言全站统一（2026-12-25 owner 拍板，取消对账中心例外）**：形状、尺寸与语义不再按页面分叉，全站按钮走 `--radius-button`（= `--radius-pill`）；对账中心此前 `.recon-workbench-page` / `.recon-detail-drawer` / `.recon-trail-drawer` / `.recon-dialog` 下的局部 `.el-button` 圆角覆写已删除。**无理由的例外一律不保留**：任何页面不得再自写按钮 `border-radius`。
  - **尺寸两档**：卡片 / 表格 / 清单行内 `size="small"`（32px）；页头主行动、抽屉 footer、弹窗与确认框默认尺寸（40px），同一行不混用。
  - **语义**：页头主 CTA、弹窗确认 `type="primary"`（实底）；卡片 / 行内 / 抽屉主操作 `type="primary" plain`；次要 / 中性用默认按钮；破坏性 / 撤销 `type="danger" plain`。
  - **禁用变体**：动作按钮一律 `el-button`，不再用 `text` / `link` 变体或原生 `<button>` 模拟动作入口（折叠头、可点标题、筛选 chips 除外）；同组按钮用 `gap` 排布并清掉 `.el-button + .el-button` 的左外边距。
  - **位置**：抽屉动作统一进 `AppDrawer` footer 吸底（见上一条），不在内容区顶部或底部随滚动漂移。

## 「补全缺失信息」弹窗的信息层级（2026-11-13）

> 对账中心域 F 的 `reconcile-workbench/DanglingRefRemediationDialog`（owner 2026-11-12：「这是啥？看不懂。这个日期字段填什么？」）。

- **表单只渲染真正要补的字段**：分组键是 `(ledger_id, symbol)`，组内代码必然相同 ⇒ 对有代码的组，「标的代码」输入框永远补 0 条。该项已齐时改成**只读一行**（`代码 · 组内 N 条都已填写`），不给空输入框；交易日期同理。判据 `utils/danglingRefEnrichScope.ts` 的 `inspectGroupNeeds`（纯函数 + 单测）。
- **预览只列真变化**：后端 `changes` 对每条流水都返回 before/after（不填时 after 原样回填 before），前端无条件列出来就会被读成「N 条变更」，与统计行「无需改动 N 条」自相矛盾。列表标题写「将改动的前 N 条」，一条都没有时直接说「没有字段会被改动」。判据 `pickChangedRows`。
- **可补 0 条时挡住提交并说清原因**：`enrichBlockReason` 的 `needsFill === false` 分支排在 `hasField` **之前**——否则会把语义问题（这组没得补）说成漏填（「请至少填写标的代码或交易日期」）。该状态下不渲染三步清单与二次勾选，只给一句说明，并指向**「待重建持仓」阶段**（2026-11-13 漏斗重构后，`rebuild` 组不再进入本弹窗；文案不得指向界面上不存在的按钮）。
- **字段说明写「填了会影响什么」**：交易日期是**成交当天**、且会把整组统一写成同一天，不是「补录一笔交易」。组内流水并非同一天成交时这个入口本身不适用——说明里如实讲，不要在文案上假装它能逐条补。

## 先删，再重排：信息密度的默认动作（2026-11-13）

> owner 2026-11-13：「删掉多余的标语、说明文字和次要标签。如果删完界面就看不懂，说明布局本身就有问题，直接重新设计。」
> 触发场景：对账中心「重建持仓」弹窗（一句主标语 + 一句操作机制说明 + 三行派生口径 bullet + 原因输入框，全都在说同一件事）。

- **第一遍是删**：改任何区块时先删三类东西——① 标语（标题已经把话说完了）；② 解释**操作机制**的套话（「这是写操作，写错了可凭日志编号撤销」）；③ 重复标签（同一个值在结构区里出现过，正文又用句子复述一遍）。删完再读一遍，**还看得懂就收工**。
- **删完看不懂 ⇒ 改布局，不是把字加回来**：读不出来说明信息没被**位置**承载（该进标题的写进了正文、该进表格的散成了 bullet）。此时正解是重排层级；把文字加回去属于掩盖问题。
- **机制解释不进界面**：可撤销、写审计日志、按什么口径派生——这些是「实现承诺」，属文档与日志；界面上只留用户**当下要做的那个决定**（一个动词 + 一个输入）。
- **一个值只说一次**：标的、账本、条数、派生份额在结构区出现后，正文不得再复述；要强调就加重样式，不要重写句子。
- **跨页指路条不进页面顶部**（owner 2026-12-31，删 `AnalysisCrosslink`）：页面不自留导航条交代「哪些东西搬去了哪个页面」——用户自己去探索，那是侧边栏与标题的职责。跨页引用**按章节就近放**：某一节的内容确实依赖另一页数据时，在该节标题 / 操作区给一个按钮（如资产总览页头的「投资复盘」按钮），不集中在页顶汇总，更不写「结构区只放哪些面」这类自述用途的话。
- **验收口径**：同一屏的**用户可见文本行数**必须下降（新增能力另计）。只是换了说法、行数没降 = 没做完。
- **三端同权**：同一处改动必须同时让 ①用户体验（少读一行就少一分犹豫）、②开发体验（判据集中、组件 API 单一来源、不新增第二份实现）、③AI Agent 体验（命名与判据可 grep、单文件可读、不靠口头约定）三者**都不变差**。任一条变差即视为未完成。

## 一个数据只有一个可用入口（漏斗，2026-11-13）

> owner 2026-11-13：「既然这个数据只能先通过重建持仓恢复，那么就不应该在核对差异里面被看到，一个数据应该只有一个唯一可用入口。」
> 判据：`reconcile-workbench/utils/danglingRefEnrichScope.ts` 的 `danglingNextStep`（`reattach` / `fill` / `rebuild` / `empty`）。

- **按「下一步动作」分段，不按后端域分组**：同一份数据在不同阶段需要不同动作时，它是**不同阶段的数据**，应落到对应阶段；不要在同一张卡上并列两个按钮——并列的后果是用户选哪个都可能走进死胡同（2026-11-13 实测：分组卡同时给「重建持仓」与「补全信息」）。
- **清单只做导航，不做第二套动作**：队列 / 待办卡点进去是**跳到该数据所在阶段**；动作按钮只在阶段内出现一次。同一份数据在页面上出现两次 = 缺陷，不是「多入口方便」。
- **判据只有一份**：阶段归属由纯函数算出（`danglingNextStep`），组件只做映射；在 SFC 里再写一遍条件即视为漂移。
- **空阶段不渲染**：某阶段没有数据时整段消失，不留「暂无」占位——占位会把「这里没事」读成「这里有个待办」。

## 提示性 Banner 品牌色规范（2026-08-15）

> 账户管理页「未归置持仓提示」banner 已由危险色改为品牌色，全站提示性 banner 遵循。

- **语义分工**：提示性信息（存在未归置数据、待处理建议）用**品牌色**——`--brand-100` 底 + `--brand-700` 图标/文字；**危险色只留给破坏性操作**（删除、清理、错误）。
- **Token**：背景 `var(--brand-100)`、图标与文字 `var(--brand-700)`，禁止硬编码 hex。
- **例外**：真正的风险警示（如负债率偏高）仍用系统危险色（`--color-danger` + `--color-danger-20`），与提示性 banner 区分开，避免「提示」与「危险」语义混淆。

## 提醒设置：两处入口同构（2026-12-22）

> 提醒中心的规则抽屉（`AlertRuleDrawer`）与产品详情页「设提醒」共用同一个壳；详情页不再用居中弹窗。

- **一个设置只留一套壳**：两处都开右侧 560px 抽屉（`direction="rtl"`、`destroy-on-close`），都复用 `AlertRuleEditor` → `AlertRuleFields`。理由：做的是同一件事、渲染同一份字段，两套壳会让关闭语义、脏门禁、窄屏表现各写一遍。
- **字段行结构固定**：开关 → 标签（固定列宽对齐）→ 阈值 → 单位；「再次提醒步进」跟在阈值同一行、以「之后每再涨 / 再跌」连接，不另起一组标签。
- **未启用 ≠ 已配置**：到价阈值没设过时显示占位符「未启用」，**不拿现价充数**——现价当默认值会让「一开启就触发」，而用户并没有设过这条线。
- **分组用发丝线**：到价 / 日内涨跌 / 回撤 / 持有收益四组之间 `1px dashed var(--border-light)`，组内行间距 `--space-1`。
- **机制说明不进正文**：触发一次自动关闭、按日/按周去重、按步进取值都收进 `BasisTip` 问号（见「口径说明放哪儿」）。
- **保存按钮脏门禁**：表单与基线逐字段比较（JSON 快照），没改过就 `disabled`；改回原值重新变干净。保存成功后才复位基线。
- **规则动作文案**：每条规则只给「停用 / 启用」+「删除」；**不再有「恢复默认」**——删掉覆盖行自然回到家庭默认，删除确认文案负责说清后果（默认开着 ⇒ 沿用默认仍提醒；默认关着 ⇒ 不再提醒）。整卡批量动作只作用于该产品自有规则，删除确认带条数。
