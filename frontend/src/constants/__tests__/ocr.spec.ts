import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  EMPTY_QUOTA_HINT,
  LOW_QUOTA,
  OCR_USAGE_LABEL,
  RECOGNIZE_EMPTY_HINT,
  duplicateRowsNoticeOf,
  recognizeFailureOf,
  usageHintOf
} from "../ocr";

/**
 * 口径守卫：四处 AI 识别入口（对账中心弹窗、手动记账抽屉弹窗、导入向导弹窗、
 * E账户面板）共用 `@/constants/ocr`，**不得各自手写一份**。
 *
 * 判据是源码契约而不是渲染：这四处分散在弹窗、抽屉、面板、composable 里，靠单测
 * 挂完整 Vue 实例成本太高；而漂移的形态恰恰是「某处又写死了自己那句话」——
 * 直接在源码里查这些死字符串，比渲染断言更贴得住。
 *
 * 判据只查**具体那句旧文案**，不做「出现『额度』就算违规」这类宽泛匹配：
 * 宽泛匹配会把注释和合法说明一起判红，最终逼人把注释删掉。
 *
 * 断言前先剥注释（`codeOnly`）：本次改动恰恰要在注释里写清「原来是哪一句」，
 * 若对着全文 includes，注释就成了假红来源——反过来同样的坑会变成假绿
 * （写一句违规文案在注释里，代码随便写都过）。判据只看**代码**。
 */

const read = (rel: string): string =>
  readFileSync(new URL(rel, import.meta.url), "utf8");

/** 去掉 HTML 注释、块注释、整行 `//` 注释，只留可执行代码 */
function codeOnly(src: string): string {
  return src
    .replace(/<!--[\s\S]*?-->/g, "")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");
}

/** 四处入口的相对路径（相对本 spec） */
const SURFACES = {
  importWizard:
    "../../views/asset/investment/import/components/AiImportModal.vue",
  eaccountPanel:
    "../../views/asset/investment/eaccount-import/components/EaccountAiPanel.vue",
  eaccountComposable:
    "../../views/asset/investment/eaccount-import/composables/useEaccountImport.ts",
  /** 抽屉 / 对账中心共用的识别 composable */
  drawerComposable:
    "../../components/QuickEntry/recognizerImport/useRecognizerImport.ts"
} as const;

describe("额度标签：不写场景名", () => {
  it("常量本身不带「持仓/交易」——额度按 feature 独立计，场景由入口表明", () => {
    expect(OCR_USAGE_LABEL).not.toContain("持仓");
    expect(OCR_USAGE_LABEL).not.toContain("交易");
    expect(OCR_USAGE_LABEL).toContain("AI 识别额度");
  });

  it("导入向导弹窗用共享常量，不再写死「今日持仓识别额度」", () => {
    const src = codeOnly(read(SURFACES.importWizard));
    expect(src).toContain("OCR_USAGE_LABEL");
    expect(src).not.toContain("今日持仓识别额度");
  });

  it("E账户面板用共享常量，不再写死「今日 AI 持仓识别额度剩余」", () => {
    const src = codeOnly(read(SURFACES.eaccountPanel));
    expect(src).toContain("OCR_USAGE_LABEL");
    expect(src).not.toContain("今日 AI 持仓识别额度剩余");
  });
});

describe("失败与空结果：四处同一句话", () => {
  it("导入向导弹窗不再手写失败分支（含「持仓识别次数」这句错位文案）", () => {
    const src = codeOnly(read(SURFACES.importWizard));
    expect(src).toContain("recognizeFailureOf");
    expect(src).not.toContain("今日持仓识别次数已用完");
    expect(src).not.toContain("AI 识别服务暂时繁忙");
  });

  it("E账户面板的失败提示走同一判定（原来只说「AI 识别失败，请稍后重试」）", () => {
    const src = codeOnly(read(SURFACES.eaccountComposable));
    expect(src).toContain("recognizeFailureOf");
    expect(src).not.toContain("AI 识别失败，请稍后重试");
  });

  it("「什么都没识别到」也统一，不按场景各写一句", () => {
    const wizard = codeOnly(read(SURFACES.importWizard));
    const eaccount = codeOnly(read(SURFACES.eaccountComposable));
    expect(wizard).toContain("RECOGNIZE_EMPTY_HINT");
    expect(eaccount).toContain("RECOGNIZE_EMPTY_HINT");
    expect(wizard).not.toContain("未能识别出交易记录");
    expect(eaccount).not.toContain("未识别到有效持仓");
    expect(RECOGNIZE_EMPTY_HINT).toContain("未能识别出记录");
  });
});

describe("判定本身", () => {
  it("额度三态阈值只有一处（LOW_QUOTA）", () => {
    expect(usageHintOf(LOW_QUOTA, false)).toBe("额度紧张，谨慎使用");
    expect(usageHintOf(LOW_QUOTA + 1, false)).toBe("");
    expect(usageHintOf(0, true)).toBe("额度已用尽，请明日再试");
  });

  it("429 无后端文案时兜底 = 额度用尽提示（同一件事不两种说法）", () => {
    expect(recognizeFailureOf({ response: { status: 429 } }).message).toBe(
      EMPTY_QUOTA_HINT
    );
  });

  it("抛字符串也能拿到文案（信封外的形态不能落到兜底句）", () => {
    expect(recognizeFailureOf("服务维护中").message).toBe("服务维护中");
  });

  it("503 / 超时都要点明「失败不消耗次数」", () => {
    expect(recognizeFailureOf({ response: { status: 503 } }).message).toContain(
      "不消耗次数"
    );
    expect(recognizeFailureOf({ code: "ECONNABORTED" }).message).toContain(
      "不消耗次数"
    );
  });
});

describe("已入库重复行：识别完成就要显式提醒", () => {
  it("无重复行静默；有重复行报条数 + 默认跳过 + 可勾选保留口径", () => {
    expect(duplicateRowsNoticeOf([])).toBe("");
    expect(duplicateRowsNoticeOf([{ is_duplicate: false }])).toBe("");
    const notice = duplicateRowsNoticeOf([
      { is_duplicate: true },
      { is_duplicate: false },
      { is_duplicate: true }
    ]);
    expect(notice).toContain("2 条");
    expect(notice).toContain("默认跳过");
    expect(notice).toContain("勾选");
  });

  it("四处识别入口都消费同一提醒函数，没各自手写一份", () => {
    const wizard = codeOnly(read(SURFACES.importWizard));
    const eaccount = codeOnly(read(SURFACES.eaccountComposable));
    const drawer = codeOnly(read(SURFACES.drawerComposable));
    expect(wizard).toContain("duplicateRowsNoticeOf");
    expect(eaccount).toContain("duplicateRowsNoticeOf");
    expect(drawer).toContain("duplicateRowsNoticeOf");
  });

  it("E账户 AI 识别必须 unwrap 信封，且透传 is_duplicate——否则提醒是死代码", () => {
    const src = codeOnly(read(SURFACES.eaccountComposable));
    expect(src).toContain("unwrap<{");
    expect(src).toContain("is_duplicate: r.is_duplicate");
  });
});

describe("同内容重复识别提示：图片与文本两条通道都下发、四处都消费", () => {
  it("导入向导与 E账户都消费 duplicate_hint（此前两处 grep 零命中）", () => {
    const wizard = codeOnly(read(SURFACES.importWizard));
    const eaccount = codeOnly(read(SURFACES.eaccountComposable));
    expect(wizard).toContain("duplicateNoticeOf");
    expect(eaccount).toContain("duplicateNoticeOf");
  });
});
