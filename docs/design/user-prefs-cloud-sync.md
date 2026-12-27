---
title: 用户偏好云端同步设计（user_preferences 键登记 + 双层持久化收敛）
status: implemented
date: 2026-12-15
source: 探市 banner 反复打扰 + 自选指数条配置「过几天失效」排查
---

# 用户偏好云端同步设计

## 一、根因与目标

**现象**：两类「用户设过就不再提示/不再变」的配置在几天后失效——
探市引导 banner（`explore:auth-guide-dismissed:v1`，localStorage）重新出现；
自选指数条个性化（`watchlist-index-bar-selection`，localforage/IndexedDB）回到默认。

**根因**：这两份配置的「记忆」存在浏览器本地，而浏览器侧存储是 best-effort 的：

1. 磁盘空间紧张时 Chromium 会驱逐未申请持久化的站点存储（IndexedDB / localStorage 整站清掉）；
2. Edge「关闭时清除浏览数据」/手动清理同样整站清除；
3. 站内「清空缓存并返回登录页」会 `storageLocal().clear()`——若 localforage 降级到 localStorage 驱动，一并清掉。

**结论**：这类配置的记忆单位是「人」，不是「这台浏览器」。凡登录态下展示的偏好，
持久化真相源放服务端 `user_preferences`（#1337 已建）；本地仅作缓存兜底。

**目标**：
- 上述两处配置跨设备、跨清缓存不再丢失；
- 把仓库里已出现两次的「本地 + 云端」双层持久化实现收敛为一个共享 composable，停止复制粘贴；
- 键名、值形态、读写协议有唯一登记表，新增偏好有章可循（可维护性诉求）。

## 二、产品判据：哪些配置跟着人走

| 判据 | 归属 | 通道 |
|---|---|---|
| 登录态下展示、丢了产生打扰或重复劳动 | 人 | 云端 `user_preferences` + 本地缓存 |
| 无身份可用（匿名探市草稿） | 设备 | 仅本地 |
| 会话级/表单草稿/多标签状态 | 会话 | 内存/localStorage，可丢 |

**本期迁移（方案 B 范围）**：
1. 探市引导 banner dismiss 标记；
2. 自选指数条个性化选择（选中 + 顺序）。

**明确不上云（保持现状）**：探市未登录观察草稿（无身份）；表单草稿、多标签缓存等会话态。
**另开 issue 后置**：表头列自定义/快捷筛选已有云端同步，不动；主题/布局偏好后续评估。

## 三、存储设计

### 3.1 真相源与通道（全部复用既有设施，零新表）

- 服务端：`user_preferences` 表（user 域，按 `user_id` 私有，`(user_id, key)` 唯一），
  端点 `GET/PUT /api/users/preferences/<key>/`（#1337）。无值返回 `data=null`；
  写入为 upsert，`updated_at` 由后端维护。
- 客户端：`api/userPreference.ts` 的 `getUserPreference / putUserPreference`。

### 3.2 键登记表（唯一真相源：`frontend/src/api/preferenceKeys.ts`）

新增一个常量模块集中登记所有云端偏好键，禁止散落在各 composable 里手写字符串：

```ts
/** 云端用户偏好键登记表。新增键必须在此登记并在本文档表格同步一行。 */
export const PREF_KEYS = {
  /** 自选表格列显隐+顺序（#993/#1337，历史键：连字符命名） */
  watchlistColumnSettings: "watchlist-column-settings",
  /** 自选快捷筛选外露类型（#1449，历史键：下划线命名，保留不改避免丢数据） */
  watchlistQuickFilters: "watchlist_quick_filters",
  /** 探市已登录引导条「不再提示」（本期新增） */
  exploreAuthGuideDismissed: "explore-auth-guide-dismissed",
  /** 自选指数条个性化选中+顺序（本期新增） */
  watchlistIndexBarSelection: "watchlist-index-bar-selection",
  /** 产品对比篮子（#1969，按品类分桶；值是 { buckets: { fund, index, manager } } 对象） */
  compareBasket: "compare-basket"
} as const;
```

**命名规范**：
- `<域>-<对象>` 小写连字符；需要按版本重置语义时改键名加 `-vN` 后缀（老键作废不迁移）；
- 历史遗留的 `watchlist_quick_filters`（下划线）**保留不改**——改键名等于换格子，用户数据全丢；
- 一个逻辑关注点一个键，不塞大杂烩对象（禁止 `{"banner":…,"indexBar":…}` 一键全装）。

### 3.3 值形态规范

| 规则 | 理由 |
|---|---|
| JSON 对象，**≤ 2KB** | Text 列无强制限制，但键值存储不是仓库；超限说明该拆结构化表 |
| 只存 **delta/用户显式选择**，不存全量推导结果 | 新增默认项不被旧缓存吃掉（沿用列配置的 hidden/shown 口径） |
| 每个值带 `updated_at`（客户端毫秒时间戳） | 本地合并比较依据（云端 `updated_at` 由后端行维护，同义） |
| 结构演进 = 加可选字段，不改旧字段语义 | 旧客户端读到新值不崩 |

本期两个键的值形态：

```jsonc
// explore-auth-guide-dismissed
{ "dismissed": true, "updated_at": 1734277200000 }

// watchlist-index-bar-selection —— 与现有 localforage 结构完全一致
{ "keys": ["sh000001", "sz399001"], "updated_at": 1734277200000 }
```

### 3.4 读写协议（与既有两处实现同构，收敛为共享 composable）

新增 `frontend/src/composables/useSyncedPreference.ts`，泛型骨架：

```
useSyncedPreference<T>(opts: {
  key: string;
  readLocal: () => Promise<Stamp<T> | null>;   // localforage/localStorage
  writeLocal: (v: T) => Promise<void>;
  apply: (v: T) => void;                        // 应用到内存单例状态
})
```

协议四条（纯函数部分可单测，复用 `watchlistColumnPrefs.pickNewer`）：

1. **读**：页面加载先应用本地缓存（不等网络）→ 异步 GET 云端 → `pickNewer` 择新单向收敛；
2. **写**：只在**用户显式动作**时触发（关 banner / 弹窗保存），`PUT` fire-and-forget，
   失败仅 `console.warn`（本地已写，功能不坏）；
3. **迁移**：云端无值 && 本地有 → 把本地值 PUT 上云（老用户清缓存前自动抢救一次）；
4. **降级**：未登录 / 云端不可达 → 纯本地行为，与现状完全一致。

既有两处实现（列配置、快捷筛选）在本期**顺手替换**为共享 composable：
二者结构同构、都有单测回归网，替换是机械搬移，不改变键名与值形态。

### 3.5 两个新键的接入点

| 键 | 本地存储 | 改动文件 | 备注 |
|---|---|---|---|
| `notification-push-prefs` | localStorage（同名） | `composables/useNotificationPush.ts` | 站内弹窗提醒的开关 / 静音类别 / 间隔（2026-12-18，源 CNB #1684） |
| `agent-model-selection` | 无（前端不缓存，服务端唯一真相源） | 后端 `services/ai_recognizer/llm_user_config.py`（`/api/agent/model-selection/` 读写） | 账本精灵模型选择：`{kind: system}` / `{kind: openrouter_free, model}` / `{kind: custom, config_id}`（2026-12-19） |
| `explore-auth-guide-dismissed` | localStorage（同名，从 VueUse useLocalStorage 改为共享 composable） | `views/explore/index.vue` | banner 仅登录态显示，服务端存储语义成立 |
| `watchlist-index-bar-selection` | localforage（同名） | `views/asset/watchlist/composables/useIndexBarSelection.ts` | 「读不到≠用户选了默认、不落盘」等既有防护全部保留 |
| `compare-basket` | localStorage（`compare-basket-local`） | `composables/compareBasket.ts` | 产品对比篮子（#1969）：值必须是 `{ buckets: { fund, index, manager } }` 对象，按品类分桶、上限基金/指数 5 / 经理 4 |

### 3.6 防御性加固

应用启动（`main.ts`）调用一次 `navigator.storage.persist()`（失败静默）：
降低磁盘压力下的驱逐概率。**不作为正确性保障**，只是缓冲。

## 四、实施记录与通道契约（2026-12-15）

已实现，落在 `feat/prefs-cloud-sync` 分支。骨架为 `frontend/src/composables/useSyncedPreference.ts`，云端键唯一登记表为 `frontend/src/api/preferenceKeys.ts`；两处既有重复实现（自选指数条、自选列设置）与新增的探市 banner 均收口到同一通道，自选快捷筛选一并迁移。

实施过程中固化了两条通道契约（均为实测发现的缺陷根修，非设计变更）：

1. **value 必须是 JSON 对象（dict）**：`PUT /api/users/preferences/<key>/` 对标量/数组一律 422 拒收。因此布尔偏好包装为 `{ "dismissed": true }`，数组偏好包装为 `{ "keys": [...] }`；骨架 `save()` 在 dev 环境对非对象值与超过 2KB 的值打告警。新增偏好键时必须先想好 dict 内的字段结构，不要依赖标量通道。
2. **updated_at 时区序列化已根修**：原先东八区墙钟经 Flask 序列化成 RFC 1123 GMT 字符串（虚增 8 小时），导致「本地较新」合并恒偏向云端。后端 `_pref_to_dict` 现对 naive 时间补 `Asia/Shanghai` 后输出 ISO `+08:00` 字符串（`PreferenceOut.updated_at: Optional[str]`），前端 `Date.parse` 后时序正确。

兼容性：本地三种历史形态（信封 `{value, updated_at}`、扁平对象自带 `updated_at`、裸布尔/裸数组）全部兼容读取，无数据迁移风险。另在应用启动时申请 `navigator.storage.persist()` 降低整站存储被驱逐的概率（拒绝不影响云端兜底）。

## 五、验收判据

- [ ] 关闭 banner → 清空 localStorage → 刷新 → banner 仍不出现（登录态）；
- [ ] 指数条改选 → 清空 IndexedDB + localStorage → 刷新 → 配置从云端恢复；
- [ ] 换浏览器登录同账号 → 两项配置自动出现（迁移种子生效）；
- [ ] 未登录 / 断网时行为与现状一致（本地兜底，无报错）；
- [ ] `preferenceKeys.ts` 登记表覆盖全部云端键；本文档表格与代码同步；
- [ ] 共享 composable 单测：pickNewer 合并、迁移种子、PUT 失败静默；
- [ ] 既有列配置/快捷筛选单测全绿（替换不回归）。

## 六、不做的事

- 不为偏好新建后端表/端点（复用 #1337）；
- 不做实时双向同步、多设备冲突编辑 UI（last-write-wins 足够）；
- 不迁移主题/布局/表单草稿（另立 issue 评估）。
