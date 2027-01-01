/**
 * ProductDisplay 的「经理编码不上屏」兜底契约。
 *
 * 项目口径：经理 symbol 统一形态 `MGR_<小写哈希>` 是**内部派生码**（命名空间前缀
 * 对用户无意义），前端 UI 正文一律不展示经理编码；经理靠「名称 + 所属公司」识别。
 *
 * 问题现场：首页自选摘要表（`WatchlistWidgetTable.vue`）没传 `show-code`，而本组件
 * `showCode` 默认 `true` ⇒ 经理行渲染 `# MGR_<hash>` + 复制按钮（泄露）。
 * 修法双层：宿主传 `shouldShowAssetCode(item)`（见 `@/utils/assetDisplay`），
 * 组件层再兜一层 `codeVisible = showCode && !isManagerSymbol(symbol)`。
 *
 * vitest 环境是 node（无 DOM 渲染器），这里钉组件源码层面的契约 + 判据本身的行为：
 * 1. `showCode` 默认值不变（股票 / 基金 / 投顾代码行为零变化）；
 * 2. `codeVisible` 的表达式固定为「showCode && !isManagerSymbol(symbol)」；
 * 3. 模板里代码段与复制按钮**全部**以 `codeVisible` 为门，不再直接判 `showCode`。
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { isManagerSymbol } from "@/utils/productIdentity";

const SRC = join(process.cwd(), "src");
const s = readFileSync(
  join(SRC, "components/ProductDisplay/index.vue"),
  "utf-8"
);

describe("ProductDisplay · 经理编码兜底", () => {
  it("show-code 默认仍为 true（股票 / 基金 / 投顾代码行为不变）", () => {
    expect(s).toMatch(
      /showCode:\s*\{\s*type:\s*Boolean,\s*default:\s*true\s*\}/
    );
  });

  it("codeVisible = showCode && !isManagerSymbol(symbol)（判据唯一实现在 productIdentity）", () => {
    expect(s).toContain('from "@/utils/productIdentity"');
    expect(s).toMatch(
      /const codeVisible = computed\(\s*\(\) => props\.showCode && !isManagerSymbol\(props\.symbol\)\s*\)/
    );
  });

  it("模板里代码段与复制按钮全部以 codeVisible 为门，不再直接判 showCode", () => {
    expect(s).not.toContain('v-if="showCode"');
    // 紧凑模式 + 默认模式：两处代码段、两处复制按钮，一处不少
    expect(s.match(/v-if="codeVisible"/g)).toHaveLength(4);
    expect(s.match(/<CopyCodeButton v-if="codeVisible"/g)).toHaveLength(2);
    expect(s).toMatch(
      /<span\s+v-if="codeVisible"\s+class="product-code-compact"/
    );
    expect(s).toMatch(/<span v-if="codeVisible" class="product-code"/);
  });

  it("默认（不传 show-code）时经理 symbol 的 codeVisible 为 false；普通 symbol 仍为 true", () => {
    // showCode 默认 true（上面已钉）⇒ 只看 !isManagerSymbol(symbol)
    for (const symbol of [
      "MGR_98ce0328fff1",
      "mgr_98CE0328FFF1",
      " MGR_abc123 "
    ]) {
      expect(isManagerSymbol(symbol)).toBe(true);
    }
    for (const symbol of [
      "SH600519",
      "004369",
      "SZ159915",
      "ZH123456",
      "MGR_",
      ""
    ]) {
      expect(isManagerSymbol(symbol)).toBe(false);
    }
  });
});
