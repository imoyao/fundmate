/**
 * ProductDisplay 的 `badge` 契约（源 CNB #1684 四轮）。
 *
 * 这里不挂载组件（vitest 环境是 node，没有 DOM 渲染器）：钉的是**组件源码层面的
 * 三条契约**，它们都是「改错了也只有上屏才看得见」的那类：
 *
 * 1. `badge` **默认空串** ⇒ 不传徽标的调用方行为零变化（本次的保险）；
 * 2. 徽标**只渲染一次**、且放在元信息行/代码行（不挤占名称行）；
 * 3. 组件**不自己算徽标** —— 判据在 `@/utils/marketBadge`，组件只负责展示
 *    （`docs/spec/frontend-ui.md` §1.4 编码红线），故源码里不得出现 `marketBadgeOf`。
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(process.cwd(), "src");
const s = readFileSync(
  join(SRC, "components/ProductDisplay/index.vue"),
  "utf-8"
);

describe("ProductDisplay · badge 契约", () => {
  it("badge 是 String 且默认空串（不传 = 行为零变化）", () => {
    expect(s).toMatch(/badge:\s*\{\s*type:\s*String,\s*default:\s*""\s*\}/);
  });

  it('空串时不渲染（v-if="badge"），不是画一个空壳', () => {
    expect(s).toContain('<span v-if="badge" class="product-badge">');
  });

  it("徽标在元信息行 / 代码行，不在名称行（不挤占名称的截断预算）", () => {
    const nameLine = s.match(
      /<span class="product-name"[^>]*>[\s\S]*?<\/span>/
    );
    expect(nameLine?.[0] ?? "").not.toContain("badge");
    expect(s).toMatch(/<div class="product-meta-row">[\s\S]*?product-badge/);
  });

  it("组件不自己算徽标（不 import marketBadge / 不出现 marketBadgeOf）", () => {
    // 只看 `script setup` 段里的 **import 与调用**：注释里说明「判据在
    // @/utils/marketBadge」是应该的，不算自己算（先剥注释再判）
    const script =
      s
        .match(/<script setup[\s\S]*?<\/script>/)?.[0]
        ?.replace(/\/\*[\s\S]*?\*\//g, "")
        .replace(/\/\/.*$/gm, "") ?? "";
    expect(script).not.toContain("marketBadgeOf");
    expect(script).not.toContain("marketBadge");
  });

  it("头部注释写清了「加不加由维护者自评」的两条判据", () => {
    expect(s).toContain("徽标（`badge`）加不加？");
    expect(s).toContain("跨市场混排");
    expect(s).toContain("不要错标");
  });
});
