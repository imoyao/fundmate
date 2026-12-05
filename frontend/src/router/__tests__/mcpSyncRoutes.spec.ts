/**
 * MCP 同步/对账路由的静态守卫（#3328 回归网）。
 *
 * 背景：新增路由写在 `record.ts` 的 children 里，而 `product.ts` 有一条
 * `/:assetType/:symbol` 两段通配路由。若新路由的路径/name 被改坏，用户点
 * 「去对账」会落到产品详情页的「未找到该产品」空态 —— 看似业务空态、
 * 实为路由错误，不报错就不会被发现，必须钉住。
 *
 * 为什么用源码静态断言而不是运行时 resolve：
 * index.ts 的 `utils.ts` 顶部 `import { router }` 与路由表互相引用，测试里
 * 无论 mock 还是直接 import 都会撞循环依赖 / 模块初始化顺序，单跑绿、
 * 与别的 spec 并行跑就红 —— 这种"测试自身不稳"比没有守卫更糟。
 * 路由声明是纯配置，直接读源码校验路径与 name 即可，零依赖、确定性。
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const recordSrc = readFileSync(
  fileURLToPath(new URL("../modules/record.ts", import.meta.url)),
  "utf8"
);

/** 取某个路由 name 的整块（从 name 往前找到 path、往后到同级 `},`），
 *  避免全文 includes 让「别的路由用了同名 path」喂假绿 */
function routeBlock(name: string): string {
  const at = recordSrc.indexOf(`name: "${name}"`);
  if (at < 0) return "";
  // path 在 name 之前：从 name 往回找最近的 `path: "`
  const pathAt = recordSrc.lastIndexOf('path: "', at);
  const start = pathAt < 0 ? at : recordSrc.lastIndexOf("\n    {", pathAt);
  const next = recordSrc.indexOf("\n    },", at);
  return recordSrc.slice(
    start < 0 ? at : start,
    next < 0 ? recordSrc.length : next
  );
}

describe("MCP 同步/对账路由声明", () => {
  it("对账页声明了正确路径与组件", () => {
    const block = routeBlock("McpReconcile");
    expect(block).toContain('path: "/investment/mcp-reconcile"');
    expect(block).toContain("mcp-reconcile/index.vue");
  });

  it("导入页声明了正确路径与组件", () => {
    const block = routeBlock("McpImport");
    expect(block).toContain('path: "/investment/mcp-import"');
    expect(block).toContain("mcp-import/index.vue");
  });

  it("两条路由都不进侧边栏（从卡片带参进入）", () => {
    for (const name of ["McpReconcile", "McpImport"]) {
      expect(routeBlock(name)).toContain("showLink: false");
    }
  });
});
