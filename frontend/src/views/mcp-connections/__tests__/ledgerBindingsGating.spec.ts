/**
 * 「默认账本 / 绑定账本」区块的展示门禁守卫。
 *
 * 背景（2026-12-18）：连接详情抽屉里 `<McpLedgerBindings>` 原先只用
 * `v-if="hasConnection"` 门禁 —— 只要连上就渲染「默认账本」小卡片。于是且慢 / 万得
 * 这类**只做数据查询、没有上游账户与本地账本对账**的服务也挂出一张空的「设置默认」
 * 卡片；而真正支持账户同步的只有天天基金（ttfund）与同花顺投资账本（tzzb）。
 *
 * 判据：区块渲染条件必须同时包含 `hasConnection` 与 `service.supportsSync`
 * （supportsSync 由后端目录 `supports_sync` 决定，仅 tzzb / ttfund 为 true）。
 * 采用源码断言而非挂载组件：本仓 vitest 跑在 node 环境、不挂载 .vue
 * （同 `cashLikeCardGuard.spec.ts` 范式）。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const panel = read("../components/ConnectionInfoPanel.vue");
const template = panel.slice(
  panel.indexOf("<template>"),
  panel.lastIndexOf("</template>", panel.indexOf("<script"))
);

/** 取 `<McpLedgerBindings ... />` 这枚开标签（真开标签，排除注释形态） */
const bindTag = (template.match(/^[ \t]*<McpLedgerBindings\b[\s\S]*?\/>/m) ?? [
  ""
])[0];

describe("连接详情：默认账本区块按 supportsSync 门禁", () => {
  it("默认账本区块真的挂在模板里（不是注释掉的一行）", () => {
    expect(bindTag, "找不到 <McpLedgerBindings> 开标签").not.toBe("");
  });

  it("渲染条件同时要求 hasConnection 与 service.supportsSync", () => {
    const vIf = bindTag.match(/v-if="([^"]*)"/)?.[1] ?? "";
    expect(vIf, "v-if 缺 service.supportsSync").toContain(
      "service.supportsSync"
    );
    expect(vIf, "v-if 缺 hasConnection").toContain("hasConnection");
  });

  it("回归：不得退回「连上就显示」（v-if 不能只有 hasConnection）", () => {
    // 旧 bug：且慢 / 万得连上也会出现这张卡片。把门禁删回 hasConnection 即转红。
    expect(bindTag).not.toMatch(/v-if="\s*hasConnection\s*"/);
  });
});
