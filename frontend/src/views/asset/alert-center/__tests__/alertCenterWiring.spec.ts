/**
 * 提醒中心的**接线**回归（源 CNB #1684）。
 *
 * 这份功能最可能的失败形态是「写了但没接上」（同 CNB #564 与
 * `notificationPushWiring.spec.ts` 的立场）：页面在仓库、单测全绿、用户到不了。
 * 故用源码断言钉住四处接线：
 *
 * 1. 路由已登记（hidden 路由，且 `showLink: false` 不进侧边栏——`routeRankGuard` 钉死侧栏）；
 * 2. 自选页图标区有入口指向它（否则用户「没有看到入口」）；
 * 3. 抽屉提醒区块也指向它（「统一入口」从哪都能进）；
 * 4. 一览接口用的是 `GET /api/alerts/overview/`（**只读**，
 *    不是那个会顺带扫描写库的 `/alerts/`；#3854 起规则资源搬出 `/api/watchlist`）。
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { supportsAlert } from "../alertCenterModel";

const SRC = join(process.cwd(), "src");
const read = (rel: string) => readFileSync(join(SRC, rel), "utf-8");

describe("提醒中心：接线", () => {
  it("旧地址保留为 redirect、面板由单路由 hub 挂载（不新增侧边栏菜单）", () => {
    // 2026-12-22（源 CNB #1877）：三块并进 `/notifications` 单路由页签，本面板不再
    // 直接挂在路由上；旧地址 `/asset/alert-center` 保留 redirect（书签不能 404）。
    const routes = read("router/modules/watch.ts");
    expect(routes).toMatch(/path:\s*["']\/asset\/alert-center["']/);
    expect(routes).toContain('tab: "alerts"');
    expect(routes).toMatch(/showLink:\s*false/);
    // 面板被 hub 壳挂载 + 面板不再自带 shell
    expect(read("views/notifications/hub.vue")).toContain(
      "@/views/asset/alert-center/index.vue"
    );
  });

  it("自选页有**带文字**的入口（用户 2026-12-19：纯图标按钮看不出来是按钮）", () => {
    // 2026-12-23：入口搬到 WatchlistHeadActions，由 WatchlistHeadPrimary 转发 emit、
    // 页面负责 router.push（仍是纯展示 + 事件转发）
    // 2026-12-24：提醒中心从「更多」下拉提回**常驻带文字按钮**（用户明确要求带文字入口）
    const head = read(
      "views/asset/watchlist/components/WatchlistHeadActions.vue"
    );
    expect(head).toContain("open-alert-center");
    expect(head).toContain("emit('open-alert-center')");
    // 按钮**自己带文字**（不只是 bell 图标）——纯图标圆按钮用户认不出是按钮
    const button = head.match(
      /<el-button[^>]*@click="emit\('open-alert-center'\)"[\s\S]*?<\/el-button>/
    )?.[0];
    expect(button, "没找到提醒中心的 el-button").toBeTruthy();
    expect(button).toContain("提醒中心");
    // 常驻：不在「更多」下拉里再留一份（两处入口 = 两份可点、状态各说各话）
    expect(head).not.toMatch(
      /<el-dropdown-item[^>]*@click="emit\('open-alert-center'\)"/
    );
    // 转发链：操作区 emit → HeadPrimary 转发 → 页面 router.push
    const primary = read(
      "views/asset/watchlist/components/WatchlistHeadPrimary.vue"
    );
    expect(primary).toContain(
      "@open-alert-center=\"emit('open-alert-center')\""
    );
    const page = read("views/asset/watchlist/index.vue");
    expect(page).toContain("/asset/alert-center");
  });

  it("消息中心统一页签也能进提醒规则与通知设置（单路由三面板）", () => {
    const tabs = read("components/NotificationHubShell/hubTabs.ts");
    expect(tabs).toContain('"alerts"');
    expect(tabs).toContain('"settings"');
    // 旧地址 → 面板的映射留在壳侧（redirect 的目标来自这里）
    expect(tabs).toContain("/asset/alert-center");
    expect(tabs).toContain("/settings/notifications");
  });

  it("抽屉的提醒区块也有入口（统一入口从哪都能进）", () => {
    const section = read(
      "views/asset/watchlist/components/quickView/QuickViewAlertSection.vue"
    );
    expect(section).toContain("/asset/alert-center");
  });

  it("一览走只读 overview 端点（不调会顺带扫描写库的 /alerts/）", () => {
    const api = read("api/watchlistAlerts.ts");
    // #3854：规则资源搬到 /api/alerts/（不再挂在 /api/watchlist 下）
    expect(api).toContain('"/api/alerts/overview/"');
    const comp = read("views/asset/alert-center/composables/useAlertCenter.ts");
    expect(comp).toContain("getAlertOverview");
    expect(comp).not.toContain('"/api/alerts/"');
  });

  it("列表默认只看「已设提醒」（用户 2026-12-19：只显示已配置预警项）", () => {
    const comp = read("views/asset/alert-center/composables/useAlertCenter.ts");
    expect(comp).toMatch(
      /listFilter\s*=\s*ref<AlertListFilter>\(["']configured["']\)/
    );
    expect(comp).toContain("filterAlertRows");
    const page = read("views/asset/alert-center/index.vue");
    expect(page).toContain("已设提醒");
  });

  it("有「添加预警」入口，可搜自选与全市场（用户 #1684 二轮）", () => {
    const page = read("views/asset/alert-center/index.vue");
    expect(page).toContain("AddAlertDialog");
    expect(page).toContain("添加预警");
    const dialog = read(
      "views/asset/alert-center/components/AddAlertDialog.vue"
    );
    // 两个来源：自选页签 + 全市场搜索（走全站唯一搜索入口，不直调 API）
    expect(dialog).toContain("SearchInput");
    expect(dialog).toContain("useAssetSearch");
    expect(dialog).toContain("搜索全市场");
    // #3854：规则按业务键归属，页面不再「先加入自选再设提醒」
    const comp = read("views/asset/alert-center/composables/useAlertCenter.ts");
    expect(comp).not.toContain("createWatchlistItem");
    expect(comp).toContain("upsertAlert");
  });

  it("配额文案走纯函数（免费 10 条 / 付费不限），不写死在模板里", () => {
    const page = read("views/asset/alert-center/index.vue");
    // 三轮：额度从「SectionHeader 上的一行小字」升级成进度条组件（`AlertQuotaBar`），
    // 判据仍在纯函数里——组件只渲染 `quotaView`,页面只把它传下去。
    expect(page).toContain("AlertQuotaBar");
    expect(page).toContain(':quota="quota"');
    const bar = read("views/asset/alert-center/components/AlertQuotaBar.vue");
    expect(bar).toContain("quotaView");
    expect(bar).toContain('role="progressbar"');
    expect(read("api/watchlistAlerts.ts")).toContain(
      "quota: WatchlistAlertQuota"
    );
  });

  it("满额时入口按钮**不静默置灰**（ui-ux：别用 disabled 隐藏缺什么）", () => {
    const page = read("views/asset/alert-center/index.vue");
    // 三处「添加预警」入口都走 openAddDialog（满额时弹原因），不再绑 :disabled
    expect(page).toContain("openAddDialog");
    expect(page).not.toMatch(/添加预警[\s\S]{0,200}:disabled="!canAddAlert/);
    expect(page).not.toContain(':disabled="!canAddAlert(quota)"');
  });

  it("消息页页头只保留「全部已读」描边按钮，跨页导航走统一页签（§13）", () => {
    const page = read("views/notifications/index.vue");
    // 裸文字形态的判据：样式块里 `.notice-page__action { background:none; border:none }`
    const style = page.slice(page.indexOf("<style"));
    expect(style).not.toMatch(/background:\s*none/);
    expect(style).not.toMatch(/border:\s*none/);
    // 页头操作只剩「全部已读」；原「提醒中心 / 消息设置」两颗跳转按钮改由统一页签承担
    expect(page).toContain('icon="ep:finished"');
    expect(page).not.toContain('icon="ep:bell"');
    expect(page).not.toContain('icon="ep:setting"');
    // 面板不再自带页头（三块由 hub 壳统一渲染），主操作走 Teleport 进壳的操作槽
    expect(page).toContain("HUB_ACTION_SLOT_ID");
    expect(page).not.toContain("@/components/NotificationHubShell/index.vue");
    const shell = read("components/NotificationHubShell/index.vue");
    expect(shell).toContain("SegmentedControl");
    expect(shell).toContain("flex-wrap: wrap");
  });

  it("添加预警是多选 + 全选本页 + 带计数的批量动作（对齐 owner 参考页）", () => {
    const dialog = read(
      "views/asset/alert-center/components/AddAlertDialog.vue"
    );
    expect(dialog).toContain("useAlertTargetPicker");
    expect(dialog).toContain("全选本页");
    expect(dialog).toContain("去设置（{{ picked.length }}）");
    expect(dialog).toContain("AlertTargetRow");
    // 不再是单选：不再有「只有一个选中项」的 ref
    expect(dialog).not.toContain("selected = ref");
    const picker = read(
      "views/asset/alert-center/composables/useAlertTargetPicker.ts"
    );
    expect(picker).toContain("selectableLimit");
    expect(picker).toContain("toggleSelectAll");
    const page = read("views/asset/alert-center/index.vue");
    expect(page).toContain("onAddTargets");
  });

  it("「全选本页」带半选态，额度封顶时看得见「只勾上了一部分」（复核建议）", () => {
    const dialog = read(
      "views/asset/alert-center/components/AddAlertDialog.vue"
    );
    // 原生 input 画不出 indeterminate，必须是 el-checkbox 的 :indeterminate
    expect(dialog).not.toContain('type="checkbox"');
    expect(dialog).toContain(":indeterminate=");
    expect(dialog).toContain("partiallyPickedOf");
    const picker = read(
      "views/asset/alert-center/composables/useAlertTargetPicker.ts"
    );
    expect(picker).toContain("partiallyPickedOf");
  });

  it("半选态点击后把 DOM 对齐回 props（否则读屏在 mixed/true/false 之间漂）", () => {
    const dialog = read(
      "views/asset/alert-center/components/AddAlertDialog.vue"
    );
    // el-checkbox 的 model-value 在半选时前后都是 false ⇒ Vue 的 vModelCheckbox
    // 见 value===oldValue 直接 return、不回写 DOM；而浏览器点击会把 indeterminate
    // 清掉并翻转 checked。故必须显式复算一次，把视觉 / DOM / 无障碍树对齐。
    expect(dialog).toContain("syncSelectAllDom");
    expect(dialog).toContain("input.indeterminate = somePickedOnPage.value");
    expect(dialog).toContain("input.checked = allPickedOnPage.value");
    expect(dialog).toMatch(/nextTick\(\s*syncSelectAllDom\s*\)/);
    // 必须拿得到组件实例（没有 ref 就 select 不到那个 input）
    expect(dialog).toContain('ref="selectAllRef"');
  });

  it("全选框的可访问名报出「已选 N / 本页 M」（indeterminate 说不了的那一项）", () => {
    const dialog = read(
      "views/asset/alert-center/components/AddAlertDialog.vue"
    );
    expect(dialog).toContain("pickedCountOnPage");
    expect(dialog).toContain("selectAllAriaLabel");
    expect(dialog).toContain(':aria-label="selectAllAriaLabel"');
    expect(dialog).toContain("全选本页：已选 ${");
    // 半选本身已由 aria-checked="mixed" 承载 ⇒ 名称那句里不重复说「部分选中」
    const labelExpr =
      dialog.match(/selectAllAriaLabel = computed\(([\s\S]*?)\);/)?.[1] ?? "";
    expect(labelExpr).toContain("全选本页");
    expect(labelExpr).not.toContain("部分选中");
  });

  it("满额口径只有一处（弹窗不再自带第二份 `quotaFull`）", () => {
    const dialog = read(
      "views/asset/alert-center/components/AddAlertDialog.vue"
    );
    // 满额 ⇒ 剩余额度 0 ⇒ 一只也勾不上 ⇒ `!picked.length` 已经挡住，不需要第二个判据
    expect(dialog).not.toContain("quotaFull");
    expect(dialog).not.toContain("quotaBlocksAdd");
    // 入口那颗（点开弹原因）仍走同一判据
    const page = read("views/asset/alert-center/index.vue");
    expect(page).toContain("quotaBlocksAdd(quota.value)");
  });

  it("名称展示有徽标与兜底，编码不再渲两遍（ui-ux 第 1 条）", () => {
    const card = read("views/asset/alert-center/components/AlertItemCard.vue");
    expect(card).toContain("identityOf");
    expect(card).toContain("identity.code");
    expect(card).toContain("identity.badge");
    const row = read("views/asset/alert-center/components/AlertTargetRow.vue");
    expect(row).toContain("identityOf");
  });

  it("行内不再渲染「未设提醒」占位（它是没有信息量的空态），教学句只在空态出现一次", () => {
    const card = read("views/asset/alert-center/components/AlertItemCard.vue");
    // 判据是**模板里没有这个渲染节点**（先剥掉 HTML 注释——否则在注释里提一句
    // 这个占位名就会让断言转红，无法区分「说明」与「渲染」）
    const template = card
      .slice(card.indexOf("<template>"), card.indexOf("</template>"))
      .replace(/<!--[\s\S]*?-->/g, "");
    expect(template).not.toContain("未设提醒");
    expect(template).not.toContain("aic-empty");
    expect(card).not.toContain("点「设置」设一条到价线");
    const page = read("views/asset/alert-center/index.vue");
    expect(page).toContain("还没有设过提醒的标的");
  });

  it("页面渲染「距现价多远」提示（用户点名的体验细节）", () => {
    const card = read("views/asset/alert-center/components/AlertItemCard.vue");
    expect(card).toContain("distanceOf");
    const editor = read(
      "views/asset/alert-center/components/AlertRuleEditor.vue"
    );
    expect(editor).toContain("useAlertRuleEditor");
    const model = read(
      "views/asset/alert-center/composables/useAlertRuleEditor.ts"
    );
    expect(model).toContain("distanceOf");
  });

  it("页头只保留「添加预警」主入口（Teleport 进壳的操作槽），套用模板收进工具栏", () => {
    const page = read("views/asset/alert-center/index.vue");
    // 2026-12-22：面板不再自带 `#action` 插槽 —— 主操作用 Teleport 挂进壳的
    // 页头操作槽（HUB_ACTION_SLOT_ID），且只在激活时占位。
    const teleport = page.match(/<Teleport([\s\S]*?)<\/Teleport>/)?.[1] ?? "";
    expect(teleport).toContain("添加预警");
    expect(teleport).not.toContain("套用模板");
    expect(teleport).toContain("hubActive");
    expect(page).toContain("套用模板");
    // 卡头不再重复放第二颗「添加预警」（空态 CTA 仍可保留）
    const listSection =
      page.match(
        /<SectionHeader title="我的标的">([\s\S]*?)<\/SectionHeader>/
      )?.[1] ?? "";
    expect(listSection).not.toContain("添加预警");
  });

  it("预设模板弹窗已接线：页面有入口、弹窗能多选并校验配额", () => {
    const page = read("views/asset/alert-center/index.vue");
    expect(page).toContain("PresetApplyDialog");
    expect(page).toContain("套用模板");
    expect(page).toContain("onApplyPreset");
    const dialog = read(
      "views/asset/alert-center/components/PresetApplyDialog.vue"
    );
    expect(dialog).toContain("presetRuleSummary");
    expect(dialog).toContain("presetNewRuleCount");
    expect(dialog).toContain("shortfall");
    expect(dialog).toContain("BatchTargetPicker");
    expect(dialog).toContain("按分类预选");
    const comp = read("views/asset/alert-center/composables/useAlertCenter.ts");
    expect(comp).toContain("applyPreset");
    expect(comp).toContain("ALERT_QUOTA_EXCEEDED_CODE");
  });

  it("预设模板阈值改为只读（此前可编辑但不落盘，是假控件）", () => {
    const dialog = read(
      "views/asset/alert-center/components/PresetApplyDialog.vue"
    );
    const template = dialog
      .slice(dialog.indexOf("<template>"), dialog.lastIndexOf("</template>"))
      .replace(/<!--[\s\S]*?-->/g, "");
    // 弹窗里不再有阈值输入框（只有只读文本）
    expect(template).not.toContain("el-input-number");
    expect(template).not.toContain("draftRules");
    expect(dialog).not.toContain("onRuleThreshold");
    expect(dialog).toContain("presetRuleSummary(template)");
  });

  it("套用模板只补空缺、不覆盖用户自设规则（数据安全）", () => {
    const dialog = read(
      "views/asset/alert-center/components/PresetApplyDialog.vue"
    );
    // 弹窗提前告知「将跳过 N 条」，并在确认文案里说清不覆盖
    expect(dialog).toContain("presetSkippedRuleCount");
    expect(dialog).toContain("跳过");
    expect(dialog).not.toContain("已有同类规则会被覆盖");

    // 2026-12-22（源 CNB #1877 P2）：判据搬到**后端**（一次请求 + 一个事务），
    // 前端不再 for 循环串行 upsert；「已有同类规则就跳过」由服务层判。
    const comp = read("views/asset/alert-center/composables/useAlertCenter.ts");
    expect(comp).toContain("applyPresetBatch");
    expect(comp).not.toContain("for (const rule of presetRules)");
    // 乐观更新：就地补空缺（「该类型还没有规则」才补）
    expect(comp).toContain(
      "row.rules.some(r => r.alert_type === rule.alertType)"
    );
    expect(comp).toContain("skippedRules");
  });

  it("触发记录已接线：页面展示、composable 取数、接口指向 history 端点", () => {
    const page = read("views/asset/alert-center/index.vue");
    expect(page).toContain("AlertHistoryCard");
    expect(page).toContain("loadHistory");
    const comp = read("views/asset/alert-center/composables/useAlertCenter.ts");
    expect(comp).toContain("getAlertHistory");
    const api = read("api/watchlistAlerts.ts");
    expect(api).toContain('"/api/watchlist/alerts/history/"');
  });

  it("规则生命周期已接线：停用/已触发可见，单条启停与删除、整卡批量动作都走批量端点", () => {
    const card = read("views/asset/alert-center/components/AlertItemCard.vue");
    expect(card).toContain("inactiveRuleSummary");
    expect(card).toContain("delete-rule");
    expect(card).toContain("toggle-rules");
    expect(card).toContain("ruleToggleActionText");
    expect(card).toContain("bulk-delete");
    expect(card).toContain("row.holding");
    // 旧的「恢复默认」动作已退役：不再用 `ruleDeleteActionText` 决定按钮文案
    expect(card).not.toContain("ruleDeleteActionText");
    const comp = read("views/asset/alert-center/composables/useAlertCenter.ts");
    expect(comp).toContain("applyAlertBatch");
    expect(comp).toContain("removeRule");
    expect(comp).toContain("removeProductRules");
    expect(comp).toContain("toggleRules");
    const page = read("views/asset/alert-center/index.vue");
    expect(page).toContain("removeRule");
    expect(page).toContain("removeProductRules");
    expect(page).toContain("@delete-rule");
    expect(page).toContain("@toggle-rules");
    expect(page).toContain("@bulk-delete");
  });

  it("默认设置卡：保存按钮进 #action 槽且只在草稿变脏时出现，删掉重复的「通知设置」按钮", () => {
    const family = read(
      "views/asset/alert-center/components/AlertFamilyCard.vue"
    );
    // 用 lastIndexOf：模板里有内层的 `<template #action>` / `<template #badge>`
    const template = family
      .slice(family.indexOf("<template>"), family.lastIndexOf("</template>"))
      .replace(/<!--[\s\S]*?-->/g, "");
    // 按钮在 SectionHeader 的 #action 槽里（右对齐，不新起一行）
    expect(template).toContain("#action");
    expect(template).toContain('v-if="dirty"');
    expect(template).toContain("保存默认设置");
    // 「通知设置」已由消息中心页签承担（§13），页内第二颗跳转按钮删掉
    expect(template).not.toContain("通知设置");
    expect(template).not.toContain("/settings/notifications");
    // 整段口径说明改由问号 + 一枚计数徽标承担（design.md「口径说明放问号，不进正文」）
    expect(template).toContain("#badge");
    expect(template).not.toContain("沿用这里的默认口径");

    const page = read("views/asset/alert-center/index.vue");
    // dirty 来自 composable 的快照比对，不是页面自己猜
    expect(page).toContain("familyDirty");
    expect(page).toContain(":dirty=");
    expect(page).toContain(":count-text=");
    // 未保存就切页签 / 离开页面要问一句（守卫自带 onBeforeRouteLeave，页面只传判据）
    expect(page).toContain("useUnsavedChangesGuard");
    expect(page).toContain("familyDirty.value");
    const comp = read("views/asset/alert-center/composables/useAlertCenter.ts");
    expect(comp).toContain("familyDirty");
    expect(comp).toContain("markFamilySaved");
    // 载入后与保存成功后都要刷新快照，否则 dirty 永远为真 / 永不归零
    expect(comp).toContain("fillFamilyFrom(data.settings)");
  });

  it("单日涨幅与持有收益率（含步进）已接入默认卡片与编辑器", () => {
    const family = read(
      "views/asset/alert-center/components/AlertFamilyCard.vue"
    );
    expect(family).toContain("CHANGE_UP");
    expect(family).toContain("单日涨幅");
    const editor = read(
      "views/asset/alert-center/components/AlertRuleEditor.vue"
    );
    expect(editor).toContain("AlertRuleFields");
    // 字段呈现抽到共享组件（源 CNB #1877）：三处表单只此一份
    const fields = read(
      "views/asset/alert-center/components/AlertRuleFields.vue"
    );
    expect(fields).toContain("holdingUp");
    expect(fields).toContain("holdingDown");
    const model = read(
      "views/asset/alert-center/composables/useAlertRuleEditor.ts"
    );
    expect(model).toContain("CHANGE_UP");
    expect(model).toContain("HOLDING_RETURN_UP");
    expect(model).toContain("HOLDING_RETURN_DOWN");
    expect(model).toContain("stepPct");
    expect(model).toContain("hasHolding");
    const comp = read("views/asset/alert-center/composables/useAlertCenter.ts");
    expect(comp).toContain("CHANGE_UP");
    // step_pct 的组装已随「一次批量提交」搬进 alertRuleSave（决策与执行分层）
    const save = read("views/asset/alert-center/alertRuleSave.ts");
    expect(save).toContain("step_pct");
  });
});

describe("套用模板走批量端点（源 CNB #1877 P2：不再干等）", () => {
  it("前端一次请求，不再 for 循环串行 upsert", () => {
    const api = read("api/watchlistAlerts.ts");
    expect(api).toContain("/api/alerts/preset-apply/");
    expect(api).toContain("applyPresetBatch");

    const comp = read("views/asset/alert-center/composables/useAlertCenter.ts");
    expect(comp).toContain("applyPresetBatch");
    // 串行循环已删除（每个标的每条规则一次往返 = 150 次）
    expect(comp).not.toContain(
      "await upsertAlert({\n              symbol: row.item.symbol"
    );
    // 乐观更新：先就地补空缺（列表立刻变成功态），再后台重拉
    expect(comp).toContain("applyOptimistic");
    expect(comp).toContain("void load().catch");
  });

  it("配额超限整批回滚：文案说「本次未写入任何规则」而不是「已为 N 只套用」", () => {
    const comp = read("views/asset/alert-center/composables/useAlertCenter.ts");
    expect(comp).toContain("本次未写入任何规则");
    // 后端侧断言（同口径，见 backend/tests/domains/test_asset_alerts.py）
    expect(comp).toContain("ALERT_QUOTA_EXCEEDED_CODE");
  });

  it("弹窗改宽版双栏（信息密度）：--dialog-width-wide + 左右两栏", () => {
    const dialog = read(
      "views/asset/alert-center/components/PresetApplyDialog.vue"
    );
    expect(dialog).toContain("--dialog-width-wide");
    expect(dialog).not.toContain("--dialog-width-compact");
    expect(dialog).toContain("apd-grid");
    // 左栏模板 / 右栏标的（决定与挑对象分开）
    expect(dialog).toContain("apd-col--left");
    expect(dialog).toContain("apd-col--right");
    // 窄屏回退成单栏
    expect(dialog).toContain("grid-template-columns: minmax(0, 1fr)");
  });
});

describe("规则设置改抽屉 + 共享字段（源 CNB #1877 P1）", () => {
  it("行卡不再内联展开表单；点「设置」打开 AlertRuleDrawer", () => {
    const card = read("views/asset/alert-center/components/AlertItemCard.vue");
    const template = card
      .slice(card.indexOf("<template>"), card.lastIndexOf("</template>"))
      .replace(/<!--[\s\S]*?-->/g, "");
    expect(template).not.toContain("AlertRuleEditor");
    expect(template).not.toContain("aic-editor");
    expect(card).toContain("emit('open-editor')");

    const page = read("views/asset/alert-center/index.vue");
    expect(page).toContain("AlertRuleDrawer");
    expect(page).toContain("@open-editor");
    expect(page).toContain("openEditor(row.item.key)");
    // 抽屉队列：多选确认后逐只设（「第 2 / 3 只」+ 下一只）
    const comp = read("views/asset/alert-center/composables/useAlertCenter.ts");
    expect(comp).toContain("editQueue");
    expect(comp).toContain("nextInQueue");
    expect(comp).toContain("queueEdit");
  });

  it("抽屉走 el-drawer（右侧 / 560px / destroy-on-close）", () => {
    const drawer = read(
      "views/asset/alert-center/components/AlertRuleDrawer.vue"
    );
    expect(drawer).toContain("el-drawer");
    expect(drawer).toContain('size="560px"');
    expect(drawer).toContain('direction="rtl"');
    expect(drawer).toContain("destroy-on-close");
    // 标题用产品名 + 编码 + 现价锚点（与 ProductDrawer 的信息层一致）
    expect(drawer).toContain("identityOf");
    expect(drawer).toContain("formatPrice");
  });

  it("字段呈现只有一份：三处表单都渲染 AlertRuleFields，不再各写一套 el-input-number", () => {
    const fields = read(
      "views/asset/alert-center/components/AlertRuleFields.vue"
    );
    expect(fields).toContain("holdingUp");
    const editor = read(
      "views/asset/alert-center/components/AlertRuleEditor.vue"
    );
    expect(editor).toContain("AlertRuleFields");
    expect(editor).not.toContain("el-input-number");

    const section = read(
      "views/asset/watchlist/components/quickView/QuickViewAlertSection.vue"
    );
    expect(section).toContain("AlertRuleFields");
    // 剥注释再断言：注释里讲解「此前这里另写一套 el-input-number」不算渲染
    const sectionTpl = section
      .slice(section.indexOf("<template>"), section.lastIndexOf("</template>"))
      .replace(/<!--[\s\S]*?-->/g, "");
    expect(sectionTpl).not.toContain("el-input-number");
    // 家庭默认设置不再有第二份表单（已删 AlertSettingsDialog：只有两类阈值且缺 CHANGE_UP）
    expect(section).not.toContain("AlertSettingsDialog");
    expect(
      read("views/asset/alert-center/components/AlertFamilyCard.vue")
    ).toContain("CHANGE_UP");
  });
});

describe("提醒与自选解耦（源 CNB #1877：不再拦「请先加入自选」）", () => {
  it("页面不再写阻断式文案，池外标的照样进队列", () => {
    const page = read("views/asset/alert-center/index.vue");
    const tpl = page
      .slice(page.indexOf("<template>"), page.lastIndexOf("</template>"))
      .replace(/<!--[\s\S]*?-->/g, "");
    expect(tpl).not.toContain("请先加入");
    expect(tpl).not.toContain("还不在自选");
    // 合成行：池外标的造一行进抽屉（保存按业务键建规则）
    const comp = read("views/asset/alert-center/composables/useAlertCenter.ts");
    expect(comp).toContain("syntheticRow");
    expect(comp).toContain("supportsAlert");
  });

  it("「搜索全市场」页签不再说「加入自选并设置」", () => {
    const dialog = read(
      "views/asset/alert-center/components/AddAlertDialog.vue"
    );
    expect(dialog).not.toContain("加入自选并设置");
    expect(dialog).not.toContain("需先加入后再从本页设阈值");
    expect(dialog).toContain("可直接设提醒");
    expect(dialog).toContain("supportsAlert");
    // 无行情品类（经理 / 投顾组合 / 指数）从结果里滤掉（后端会 422）
    expect(dialog).toContain("supportsAlert(hit.type)");
  });

  it("supportsAlert 与后端同口径（经理 / 投顾组合 / 指数不支持）", () => {
    expect(supportsAlert("stock")).toBe(true);
    expect(supportsAlert("fund")).toBe(true);
    expect(supportsAlert("etf")).toBe(true);
    expect(supportsAlert("manager")).toBe(false);
    expect(supportsAlert("portfolio")).toBe(false);
    expect(supportsAlert("index")).toBe(false);
    expect(supportsAlert(null)).toBe(true);
  });
});
