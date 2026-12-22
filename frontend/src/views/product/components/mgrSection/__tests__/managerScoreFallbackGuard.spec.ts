/**
 * 经理评分区块「失败不消失」源码守卫（2026-12-22 走查反馈）。
 *
 * 背景：`ManagerScore.vue` 首版用 `<section v-if="!failed">` + catch 里
 * `failed=true`，只要 `GET /api/products/manager-score/` 出现任何异常（404 /
 * 网络 / 后端尚未部署新端点），整块评分区块就会从详情页消失——用户走查时
 * 明确反馈「雷达图直接看不到了 / 区块都没了」。
 *
 * 这是「改回去也不会有人发现」的形态，钉成两条可执行判据：
 * 1. 区块容器 `<section class="mgr-score">` **不得**带任何隐藏型 v-if；
 * 2. 失败分支必须存在，且提供可点的「重试」入口，不能静默空白。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const src = readFileSync(
  fileURLToPath(new URL("../ManagerScore.vue", import.meta.url)),
  "utf-8"
);

/** 去掉注释再判（注释里复述了旧写法，不能算命中） */
const code = src
  .replace(/\/\*[\s\S]*?\*\//g, "")
  .replace(/<!--[\s\S]*?-->/g, "");

describe("经理评分区块失败降级（区块不得消失）", () => {
  it("容器 section 常驻，不带 v-if 隐藏门控", () => {
    const section = code.match(/<section\b[^>]*class="mgr-score"[^>]*>/);
    expect(section, "找不到 .mgr-score 容器").not.toBeNull();
    expect(section![0]).not.toMatch(/v-if/);
  });

  it("catch 里不再把整块 failed 门控直接藏掉（保留 failed 状态即可）", () => {
    // failed 变量本身保留用于降级提示，但不得再出现 v-if="!failed"
    expect(code).not.toContain('v-if="!failed"');
  });

  it("失败分支存在，且提供重试入口", () => {
    expect(code).toContain('v-else-if="failed"');
    const retry = code.match(/@click="load\(\)"/g);
    expect(retry && retry.length, "失败分支缺少可点的重试入口").toBeGreaterThan(
      0
    );
  });
});
