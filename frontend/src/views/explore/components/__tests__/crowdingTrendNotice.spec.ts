import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * 拥挤度趋势空态文案守卫。
 *
 * 为什么用源码断言：用户看到「拥挤度趋势暂不可用，稍后自动恢复」并报「出 bug 了吗」。
 * 排查结论是**不是取数 bug**——当时外部源 fundfof 自 #1502 起默认关停
 * （FUNDFOF_CROWDING_ENABLED），fetch_history 返回 None → 后端 200 + data:null +
 * 可读 message → 前端走空态（2026-12-24 已获授权恢复默认开；显式关停或上游不可达时空态仍适用）。
 * 真正的问题是文案误导：
 *   · 「稍后自动恢复」暗示会自愈，但源是被关停的，不会自己恢复；
 *   · 前端拿到 res.message 只判了 res.data，把后端原因整个丢掉。
 *
 * 所以这里钉住三件事，防止回潮：
 * 1. 两处空态（data:null / catch）统一为「数据源暂不可用，请稍后重试」；
 * 2. 后端 message 被消费并展示为原因（不是只判 res.data 就丢）；
 * 3. 误导文案「稍后自动恢复」不再出现在脚本里。
 */
const source = readFileSync(
  new URL("../IndustryCrowdingTrend.vue", import.meta.url),
  "utf8"
);

describe("拥挤度趋势空态：文案不再误导", () => {
  it("两处空态统一为统一常量，不再各写一句", () => {
    expect(source).toContain(
      'const DATA_UNAVAILABLE_NOTICE = "数据源暂不可用，请稍后重试"'
    );
    // 脚本里两处赋值都走常量（出现 2 次：data:null 分支 + catch 分支）
    const uses = source.match(/notice\.value = DATA_UNAVAILABLE_NOTICE/g) || [];
    expect(uses).toHaveLength(2);
  });

  it("后端 message 被消费为可读原因，而不是丢弃", () => {
    expect(source).toContain("noticeReason.value =");
    expect(source).toContain('res.message && res.message !== "success"');
    expect(source).toContain("原因：{{ noticeReason }}");
  });

  it("误导文案「稍后自动恢复」已移除", () => {
    const script = source.slice(source.indexOf("<script"));
    expect(script).not.toContain("稍后自动恢复");
  });
});
