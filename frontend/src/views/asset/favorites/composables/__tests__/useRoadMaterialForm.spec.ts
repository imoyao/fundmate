import { beforeEach, describe, expect, it, vi } from "vitest";

const createResearchMaterial = vi.fn();
const getByoStorage = vi.fn();

vi.mock("@/api/research", () => ({
  createResearchMaterial: (...args: unknown[]) =>
    createResearchMaterial(...args),
  getByoStorage: (...args: unknown[]) => getByoStorage(...args)
}));

import { useRoadMaterialForm } from "../useRoadMaterialForm";

function makeForm() {
  return useRoadMaterialForm({
    isOpen: () => false,
    subjectKey: () => "110011",
    onSaved: vi.fn(),
    onClose: vi.fn()
  });
}

describe("useRoadMaterialForm · 失败原因透出", () => {
  beforeEach(() => {
    createResearchMaterial.mockReset();
    getByoStorage.mockReset();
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
    const form = makeForm();
    form.url.value = "https://mp.weixin.qq.com/s/abc";
    form.title.value = "文章";
    await form.submit();
    expect(form.error.value).toContain("请提供最终链接或手工粘贴正文");
  });

  it("抛出物不是后端信封时回落到通用文案", async () => {
    createResearchMaterial.mockRejectedValue({});
    const form = makeForm();
    form.url.value = "https://mp.weixin.qq.com/s/abc";
    form.title.value = "文章";
    await form.submit();
    expect(form.error.value).toBe("线索没能保存，请稍后再试。");
  });
});
