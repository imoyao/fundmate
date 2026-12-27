/**
 * IMA 目标知识库区块的门禁与「不写死」守卫（#4144）。
 *
 * 口径与「默认账本 / 绑定同步账户」一致：候选来自上游、用户自选、服务端按 user_id
 * 持久化、可随时更换。前端不硬编码任何知识库 ID，也不在打开抽屉时自动打 IMA。
 *
 * 同 `ledgerBindingsGating.spec.ts`：vitest 跑在 node 环境，源码断言不挂载 .vue。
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
const imaTag = (template.match(/^[ \t]*<ImaTargetKb\b[\s\S]*?\/>/m) ?? [""])[0];

const component = read("../components/ImaTargetKb.vue");
const composable = read("../useMcpConnections.ts");

describe("连接详情：IMA 目标知识库区块门禁", () => {
  it("区块真的挂在模板里，且仅在已连接的 IMA 卡片下渲染", () => {
    expect(imaTag, "找不到 <ImaTargetKb> 开标签").not.toBe("");
    const vIf = imaTag.match(/v-if="([^"]*)"/)?.[1] ?? "";
    expect(vIf).toContain("hasConnection");
    expect(vIf).toContain("service.provider === 'ima'");
  });

  it("不在前端写死任何知识库 ID", () => {
    for (const source of [component, composable]) {
      expect(source).not.toMatch(/ima_kb_[A-Za-z0-9_-]+/);
    }
    expect(composable).toContain("fetchImaKnowledgeBases()");
    expect(composable).toContain("saveImaTargetKb(knowledgeBaseId)");
  });

  it("候选按需拉：仅在用户展开选库表单时发请求", () => {
    expect(component).toMatch(
      /function openForm\(\)[\s\S]*?emit\("load-candidates"\)/
    );
    expect(composable).not.toMatch(
      /load\(\)[\s\S]{0,400}loadImaCandidates\(\)/
    );
  });
});
