---
title: 探市概览档 L0 改版：温度卡降格 + 国家队ETF锚点卡
status: draft
date: 2026-12-15
source: owner 反馈「综合市场温度卡没必要这么大」+「概览要能看见国家队ETF指标」
---

# 探市概览档 L0 改版设计

## 一、目标与信息架构裁决

owner 两点诉求：
1. 综合市场温度卡（当前 featured 大卡）没有必要这么大，缩小或重设计；
2. 概览档增加国家队ETF的指标入口（小卡片）。

**与既有架构的冲突声明**：`thermometer-information-architecture.md`（#3571）规定
「L0 概览 3~5 个核心指标，已在 #984 刻意精简过，不再加」。本次是 **owner 主动扩槽位**，
实现取「重构换血」而非「加高」：温度卡降格让出的版面恰好放入国家队ETF卡，
**L0 行高与总宽度不变、指标总数从 3 → 4**（仍在「3~5 个」区间内），
因此不产生「指标墙」回退。此裁决记录在案，后续若再加 L0 入口需重新走准入评审。

## 二、现状

`ExploreTemperatureDashboard.vue`（概览档温度锚点）：

```
MetricGrid（featured 跨 2 列 + 普通卡各 1 列，基准 4 列宽）
├─ TemperatureGaugeCard  size=lg + featured（约 55% 宽，含仪表盘 + 进度条 + 跳转链接）
├─ MetricCard 恐贪指数（1 列）
└─ MetricCard 股债性价比（1 列）
IndexMarketBar（整条复用自选页）
```

## 三、改版方案

### 3.1 温度卡降格

- `size="lg"` → **`size="sm"`**，去掉 `featured`（跨 2 列 → 跨 1 列）；
- footer 进度条删除：数值 + 仪表盘 + 档位徽章已表达同一信息，三重冗余只留前两个；
- 保留 `clickable` + 「查看详细温度 ›」跳转深度档（入口语义不变，#1549 两档同卡约束仍满足：
  深度档仍用 lg+featured 英雄卡，概览档用 sm 入口卡——组件本就支持此形态，非新造）。

### 3.2 新增国家队ETF锚点卡

**形态**：与恐贪/股债同规格的 `MetricCard` 风格小卡（1 列），点击切到「国家队ETF」档
（`switchPanel('etf')`，复用现有档位切换，不新增路由）。

**内容契约**（一卡一句结论 + 一个数字，符合 L0「看得懂」定位）：

| 元素 | 内容 | 空态 |
|---|---|---|
| 标题 | 国家队ETF | 同左 |
| 主数值 | 最新信号日 7 类宽基中 \|z\| 最大的类别 **z 值** | `—` |
| 结论行 | 「沪深300 护盘 z=+3.2」/「无显著异动（\|z\|<3）」 | 数据源不可用：引导语「进入档位查看」 |
| 徽章 | P1/P2 级异动日显示对应档位徽章（红=护盘 / 绿=减持，对齐红涨绿跌） | 无徽章 |

**数据来源：新增后端摘要端点，不在前端直打第三方**

```
GET /api/nt-signal/overview/
→ { "data": { "signal_date": "2026-12-12",
              "top_mover": { "category": "hs300", "name": "沪深300",
                             "direction": "buy", "z": 3.2 } | null,
              "max_level": "P1" | "P2" | null } }
```

- 实现：`nt_signal.source` 已有 dashboard 缓存（每日 job 拉取 + 失败静默降级），
  端点只读缓存做摘要，**不回源第三方**——概览档是首屏，不能被跨域慢请求拖住；
- 缓存缺失（job 未跑过）返回 `data=null`，前端渲染空态；
- 免登录可读（与探市页免登录一致，市场数据无跨家庭泄漏面）；
- **与「数据策略：按需存、禁止全量堆砌」对齐**：只出摘要 3 字段，不透传全量 dashboard。

**懒挂载纪律**：概览卡挂载时请求该端点一次（本站接口，非第三方跨域）；
`useNationalTeamData`（funddb/fundfof 全量）仍只在进入 ETF 档时首次加载，不变。

### 3.3 改版后布局

```
MetricGrid（4 × 1 列等宽，窄屏自动换行）
├─ TemperatureGaugeCard size=sm（综合温度，可点去深度）
├─ MetricCard 恐贪指数
├─ MetricCard 股债性价比
└─ NtOverviewCard（新增，可点去 ETF 档）
IndexMarketBar（不动）
```

- 「一屏看懂市场冷热」的档位提示语保留；国家队ETF卡的加入让概览同时锚定「份额异动」；
- 卡片视觉遵循 `docs/design/brand-v1.7.md` 令牌（色彩/圆角/字号），不引入新样式语言；
- a11y：与 MetricCard 同规格——`role`/`aria-label`/键盘 Enter 触发跳转，复用既有卡片组件实现。

## 四、改动清单

| 层 | 文件 | 改动 |
|---|---|---|
| 后端 | `domains/national_team/signal_views.py` + `services/nt_signal/` | 新增 `GET /overview/` 摘要端点（读缓存 + 纯函数摘要，单测覆盖空态/异动态/降级态） |
| 前端 | `views/explore/components/ExploreTemperatureDashboard.vue` | 温度卡降格；插槽顺序调整 |
| 前端 | `views/explore/components/nationalTeam/NtOverviewCard.vue`（新） | 锚点卡组件（展示 + 空态 + 点击 emit） |
| 前端 | `api/ntSignal.ts` | `getNtSignalOverview()` |

## 五、验收判据

- [ ] 概览档一行 4 卡等宽，行高不高于改版前恐贪卡高度的两倍；
- [ ] 综合温度卡保留仪表盘 + 档位徽章 + 跳转，无进度条；
- [ ] 国家队ETF卡：有异动时显示「类别 + 方向 + z 值 + 档位徽章」；无异动显示「无显著异动」；缓存缺失/请求失败显示引导空态，不白屏；
- [ ] 点击温度卡→深度档、点击 ETF 卡→国家队档，键盘可操作；
- [ ] `/overview/` 缓存缺失时返回 `data=null` 且耗时 < 50ms（不回源）；
- [ ] 单测：摘要纯函数 + 端点三种形态；前端组件空态/异动态快照。

## 六、不做的事

- 不改「深度」「国家队ETF」两档的既有布局；
- 概览不新增第五张卡（L0 上限 5，剩余槽位留给未来准入评审）；
- 不做卡片自定义/拖拽（#3571 明确不做通用仪表盘自定义）。
