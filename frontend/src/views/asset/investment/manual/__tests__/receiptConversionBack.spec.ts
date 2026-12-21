/**
 * 记账回执文案 + 转换向导返回入口守卫（#3868）。
 *
 * 回归形态：回执按钮写「返回持仓」却绑 router.back()（从盘点/直达链接进来落点错）；
 * 转换向导「上一步」只在第 2 步标题栏，第 1 / 3 步无固定入口。判据：
 *   1. 回执按钮文案与行为一致（「返回上一页」，不再是「返回持仓」）；
 *   2. 转换向导卡头三步都有返回入口（不再 v-if step===1），第 2 步回填写页、
 *      第 1 / 3 步退出向导交父页；
 *   3. 父页接 @back；结果页不提供「返回修改重提交」（避免重复记账）。
 *
 * 判据纪律：断言完整子串，不是裸标识符；不用全文 includes 喂注释假绿。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const receipt = read("../manualView/ManualSavedReceipt.vue");
const form = read("../ConversionForm.vue");
const page = read("../index.vue");

describe("记账回执文案（#3868）", () => {
  it("回执按钮文案与 router.back() 行为一致，不再冒充「返回持仓」", () => {
    expect(receipt).toContain(`emit('back')">返回上一页</el-button>`);
    expect(receipt).not.toContain("返回持仓");
  });
});

describe("转换向导返回入口（#3868）", () => {
  it("卡头返回入口三步都在（不再 v-if step===1）", () => {
    expect(form).toContain('class="conversion-head__back"');
    expect(form).not.toContain('v-if="step === 1"');
    expect(form).toContain('step >= 2 ? "返回" : "上一步"');
  });

  it("第 2 步回填写页，第 1 / 3 步 emit back 交父页", () => {
    expect(form).toContain("if (step.value === 1) step.value = 0;");
    expect(form).toContain('else emit("back");');
    expect(form).toContain('(e: "back"): void;');
    expect(page).toContain('@back="router.back()"');
  });

  it("结果页按钮是「返回」不是「返回修改」（避免重复记账/幂等吞修改）", () => {
    // 卡头按钮文案按 step 分：结果页（>=2）是「返回」，不是「返回修改重提交」
    expect(form).toContain('step >= 2 ? "返回" : "上一步"');
    // onBack 只做两件事：回填写页 / emit back，不碰 submit 或 resetSubmit
    const from = form.indexOf("function onBack()");
    expect(from).toBeGreaterThan(-1);
    const body = form.slice(from, form.indexOf("}", from) + 1);
    expect(body).not.toContain("submit(");
    expect(body).not.toContain("resetSubmit");
    expect(body).not.toContain("返回修改");
  });
});
