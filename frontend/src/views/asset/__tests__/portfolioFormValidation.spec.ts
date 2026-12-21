/**
 * 新建组合表单校验 + 基准下拉失败态守卫（#3867）。
 *
 * 回归形态：名称为空提交只弹 toast，不聚焦不标红；基准接口失败静默变空列表，
 * 用户分不清「没有基准可选」还是「加载失败」。判据：
 *   1. el-form 绑 rules，名称项 prop + input ref 齐全；
 *   2. 空名称提交走 validate 失败分支：标红（EP 内建）+ 滚动 + 聚焦，不再弹 toast；
 *   3. 基准标注可选、加载中/失败两态分离、失败给重试。
 *
 * 判据纪律：断言完整子串，不是裸标识符；不用全文 includes 喂注释假绿。
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const read = (rel: string) =>
  readFileSync(fileURLToPath(new URL(rel, import.meta.url)), "utf-8");

const page = read("../portfolio/index.vue");

describe("新建组合表单校验 + 基准下拉失败态（#3867）", () => {
  it("el-form 绑定 rules，名称项 prop + input ref 齐全", () => {
    expect(page).toContain(':rules="rules"');
    expect(page).toContain('prop="name"');
    expect(page).toContain('ref="nameInputRef"');
    expect(page).toContain("const rules: FormRules");
    expect(page).toContain('callback(new Error("请输入组合名称"))');
  });

  it("空名称提交走 validate 失败：滚动 + 聚焦，不再只弹 toast", () => {
    expect(page).toContain("formRef.value?.validate().catch(() => false)");
    expect(page).toContain('formRef.value?.scrollToField("name")');
    expect(page).toContain("nameInputRef.value?.focus()");
    expect(page).not.toContain('ElMessage.warning("请输入组合名称")');
  });

  it("基准标注可选，加载中/失败态分离，失败给重试", () => {
    expect(page).toContain('label="基准指数（可选）"');
    expect(page).toContain("benchmarkLoading");
    expect(page).toContain("benchmarkError.value = true");
    expect(page).toContain("'加载中…'");
    expect(page).toContain('@click="loadBenchmarks"');
    expect(page).toContain("基准指数加载失败");
  });
});
