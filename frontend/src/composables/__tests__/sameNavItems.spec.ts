import { ref } from "vue";
import { describe, expect, it } from "vitest";
import { sameNavItems, type PageNavItem } from "@/composables/usePageNav";

const base: PageNavItem[] = [
  { id: "nav-trend", label: "走势对比" },
  { id: "nav-block-valuation", label: "估值分位" }
];

describe("sameNavItems", () => {
  it("内容相同的新数组视为等价（引用变化不算锚点集合变化）", () => {
    expect(
      sameNavItems(
        base,
        base.map(item => ({ ...item }))
      )
    ).toBe(true);
  });

  it("id / 顺序 / label 任一变化都视为不同", () => {
    expect(sameNavItems(base, [base[0]])).toBe(false);
    expect(sameNavItems(base, [base[1], base[0]])).toBe(false);
    expect(
      sameNavItems(base, [
        base[0],
        { id: base[1].id, label: `${base[1].label}（新）` }
      ])
    ).toBe(false);
    expect(
      sameNavItems(base, [{ id: "nav-other", label: base[0].label }, base[1]])
    ).toBe(false);
  });

  it("ref 承载的 items 可以按内容去重，只是导入引用不触发", () => {
    const items = ref<PageNavItem[]>([...base]);
    const before = items.value;
    if (
      !sameNavItems(
        items.value,
        base.map(item => ({ ...item }))
      )
    ) {
      items.value = base.map(item => ({ ...item }));
    }
    expect(items.value).toBe(before);
  });
});
