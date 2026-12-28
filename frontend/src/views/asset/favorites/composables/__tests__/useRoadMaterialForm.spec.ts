import { beforeEach, describe, expect, it, vi } from "vitest";

const createResearchMaterial = vi.fn();
const summarizeResearchMaterial = vi.fn();
const getByoStorage = vi.fn();

vi.mock("@/api/research", () => ({
  createResearchMaterial: (...args: unknown[]) =>
    createResearchMaterial(...args),
  summarizeResearchMaterial: (...args: unknown[]) =>
    summarizeResearchMaterial(...args),
  getByoStorage: (...args: unknown[]) => getByoStorage(...args)
}));

import { useRoadMaterialForm } from "../useRoadMaterialForm";

function makeForm() {
  const onSaved = vi.fn();
  const onClose = vi.fn();
  const form = useRoadMaterialForm({
    isOpen: () => false,
    subjectKey: () => "110011",
    onSaved,
    onClose
  });
  return { form, onSaved, onClose };
}

describe("useRoadMaterialForm · 保存线索", () => {
  beforeEach(() => {
    createResearchMaterial.mockReset();
    summarizeResearchMaterial.mockReset();
    getByoStorage.mockReset();
  });

  it("URL 链接不拿链接当标题：留空交给后端解析页面标题", async () => {
    createResearchMaterial.mockResolvedValue({ data: { id: 7 } });
    summarizeResearchMaterial.mockResolvedValue({
      data: { ai_summary: "主旨：…" }
    });
    const { form, onSaved, onClose } = makeForm();
    form.url.value = "https://mp.weixin.qq.com/s/abc";
    await form.submit();
    expect(createResearchMaterial.mock.calls[0][0].title).toBe("");
    expect(summarizeResearchMaterial).toHaveBeenCalledWith(7);
    expect(onSaved).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("保存成功后自动生成摘要；非链接来源仍保留兜底标题", async () => {
    createResearchMaterial.mockResolvedValue({ data: { id: 9 } });
    summarizeResearchMaterial.mockResolvedValue({
      data: { ai_summary: "主旨：…" }
    });
    const { form } = makeForm();
    form.text.value = "一段正文";
    await form.submit();
    expect(createResearchMaterial.mock.calls[0][0].title).toBe("未命名线索");
    expect(summarizeResearchMaterial).toHaveBeenCalledWith(9);
  });

  it("摘要失败：线索已保存仍刷新档案，抽屉保持打开并透出原因", async () => {
    createResearchMaterial.mockResolvedValue({ data: { id: 8 } });
    summarizeResearchMaterial.mockRejectedValue({
      response: { data: { message: "今日摘要次数已用完，请明日再试" } }
    });
    const { form, onSaved, onClose } = makeForm();
    form.url.value = "https://mp.weixin.qq.com/s/abc";
    await form.submit();
    expect(onSaved).toHaveBeenCalledTimes(1);
    expect(onClose).not.toHaveBeenCalled();
    expect(form.error.value).toContain("线索已保存");
    expect(form.error.value).toContain("今日摘要次数已用完");
    expect(form.saved.value).toBe(true);
    expect(form.saving.value).toBe(false);
  });

  it("优先展示后端信封 message，而不是通用兜底文案", async () => {
    createResearchMaterial.mockRejectedValue({
      response: {
        data: {
          message:
            "链接跳转到其他地址，出于安全考虑未跟随，请提供最终链接或手工粘贴正文"
        }
      }
    });
    const { form } = makeForm();
    form.url.value = "https://mp.weixin.qq.com/s/abc";
    form.title.value = "文章";
    await form.submit();
    expect(form.error.value).toContain("请提供最终链接或手工粘贴正文");
  });

  it("抛出物不是后端信封时回落到通用文案", async () => {
    createResearchMaterial.mockRejectedValue({});
    const { form } = makeForm();
    form.url.value = "https://mp.weixin.qq.com/s/abc";
    form.title.value = "文章";
    await form.submit();
    expect(form.error.value).toBe("线索没能保存，请稍后再试。");
  });
});
