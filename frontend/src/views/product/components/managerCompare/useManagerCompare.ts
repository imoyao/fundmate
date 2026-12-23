/**
 * 经理横向对比的数据与状态（#1945 · #1941 P1）。
 *
 * 取数只在「已选 ≥2 位经理」时发起（1 位时没有对比对象，发出去也是 400）。
 * 「最多 4 位」在 `toggleManagerCode` 里拦，不在请求后处理 400——用户不该为本可
 * 避免的错误看到报错。
 */
import { computed, ref } from "vue";
import {
  getManagerCompare,
  type ManagerCompareResult
} from "@/api/products/managerCompare";
import { canCompare, toggleManagerCode } from "./managerCompareModel";

export function useManagerCompare(initialCode: string) {
  const codes = ref<string[]>(
    [initialCode.trim().toLowerCase()].filter(Boolean)
  );
  const data = ref<ManagerCompareResult | null>(null);
  const loading = ref(false);
  const failed = ref(false);
  const hint = ref("");

  const ready = computed(() => canCompare(codes.value));

  /**
   * 增删一位经理。已有对比结果时**自动重取**（否则页面会摆着旧组合的数值，
   * 而那三列里已经删掉了一位——读者看到的是一份不存在的对比）；不足 2 位时清空结果，
   * 不留一份「1 位经理的对比」。
   */
  function toggle(code: string) {
    const next = toggleManagerCode(codes.value, code);
    codes.value = next.codes;
    hint.value = next.reason;
    if (!ready.value) {
      data.value = null;
      return;
    }
    if (data.value) void load();
  }

  function contains(code: string): boolean {
    return codes.value.includes(code.trim().toLowerCase());
  }

  async function load(): Promise<void> {
    if (!ready.value) {
      hint.value = "至少选择 2 位经理后开始对比";
      return;
    }
    loading.value = true;
    failed.value = false;
    try {
      const res = await getManagerCompare({ mgr_codes: codes.value.join(",") });
      data.value = res?.data ?? null;
    } catch {
      failed.value = true;
      data.value = null;
    } finally {
      loading.value = false;
    }
  }

  return { codes, data, loading, failed, hint, ready, toggle, contains, load };
}
