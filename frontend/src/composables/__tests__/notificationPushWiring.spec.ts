/**
 * 站内弹窗提醒的**接线**回归（源 #1684）。
 *
 * WHY 光有纯判据不够：这份功能最可能的失败形态是「写了但没接上」——
 * 与 CNB #564「分诊三周没落一张标签」同族，代码在仓库、测试全绿、生产静默。
 * 故这里用源码断言钉住三处接线（判据均可在 CI 的 node 环境跑）：
 *
 * 1. `layout/index.vue` 真的调了 `useNotificationPush()`（全站只此一处 → 不会两份轮询）；
 * 2. 设置中心路由已登记，且铃铛浮层与消息中心各有一个入口指向它（否则用户到不了）；
 * 3. 偏好键在 `api/preferenceKeys.ts` 登记表里（云端键唯一真相源，禁止就地编键）。
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(process.cwd(), "src");
const read = (rel: string) => readFileSync(join(SRC, rel), "utf-8");

describe("站内弹窗提醒：接线", () => {
  it("Layout 挂载点调了 useNotificationPush()（全站只跑一份轮询）", () => {
    const code = read("layout/index.vue");
    expect(code).toContain('from "@/composables/useNotificationPush"');
    expect(code).toMatch(/useNotificationPush\(\)/);
  });

  it("设置面板并进单路由页签（旧地址保留 redirect，铃铛浮层不再堆快捷入口）", () => {
    // 2026-12-22（源 CNB #1877）：设置页不再是独立路由，面板并进 /notifications；
    // 旧地址 /settings/notifications 保留为 redirect（书签不能 404）。
    const routes = read("router/modules/remaining.ts");
    expect(routes).toMatch(/path:\s*["']\/settings\/notifications["']/);
    expect(routes).toContain('"/notifications?tab=settings"');

    const hub = read("views/notifications/hub.vue");
    expect(hub).toContain("./settings/index.vue");
    // 面板组件还在（被 hub 挂载），只是不再由路由直接挂
    expect(read("views/notifications/settings/index.vue")).toContain(
      "NotificationSettings"
    );
    const shell = read("components/NotificationHubShell/index.vue");
    expect(read("components/NotificationHubShell/hubTabs.ts")).toContain(
      "settings"
    );
    expect(shell).toContain("hubTabs");
    const bell = read("layout/components/lay-notice/index.vue");
    expect(bell).not.toContain("/settings/notifications");
  });

  it("云端偏好键已登记，且 composable 用的是登记常量而非手写字符串", () => {
    expect(read("api/preferenceKeys.ts")).toContain(
      'NOTIFICATION_PUSH_PREFS: "notification-push-prefs"'
    );
    const code = read("composables/useNotificationPush.ts");
    expect(code).toContain("PREFERENCE_KEYS.NOTIFICATION_PUSH_PREFS");
    expect(code).not.toContain('cloudKey: "notification-push-prefs"');
  });

  it("弹窗不落在消息盒之外的地方：写入口只有 useNotificationPush（单一实现）", () => {
    const files = [
      "composables/useNotificationPush.ts",
      "layout/index.vue",
      "layout/components/lay-notice/index.vue"
    ];
    const callers = files.filter(f => read(f).includes("ElNotification("));
    expect(callers).toEqual(["composables/useNotificationPush.ts"]);
  });
});
