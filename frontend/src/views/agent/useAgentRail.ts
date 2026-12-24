/**
 * 对话页左栏（会话导航）的收/展偏好。
 *
 * 2026-12-19 改口径：**默认随视口自适应，用户显式点过之后才以他的选择为准**。
 * 旧口径是「默认展开」。实测（1280/1366/1440 三档，Edge 真机量测）：
 * 左栏固定 232px，展开时对话列只剩 762 / 848 / 880px——把「看数字」的主区
 * 让给了导航。现在 <2xl(1536px) 默认收起，≥2xl 默认展开（此时对话列仍 ≥1000px）。
 *
 * 为什么用「显式 vs 默认」而不是「记住最后一次」：视口会变（外接屏 / 分屏 / 拖窗口）。
 * 若把自适应结果也写进存储，用户在大屏上从未点过、只是窗口大，换到小屏后就永远
 * 停在「展开」——他从未表达过偏好，却拿到了一个决定。所以存储只记**点出来的**值。
 *
 * 不落 store / cookie：这是纯本机展示偏好，跨端同步没有意义。
 *
 * 抽成模块而不是留在页面里：页面已有 400 行门禁，这段是「偏好读写 + 副作用」，
 * 与实际渲染无关，单测也不该为此拉起页面。
 */
import { computed, ref, watch, type ComputedRef } from "vue";

const RAIL_COLLAPSED_KEY = "fm.agent.railCollapsed";

/** 读用户显式选择：没存过返回 null（= 交给自适应），脏值同样当没存过。 */
function readExplicit(): boolean | null {
  try {
    const raw = localStorage.getItem(RAIL_COLLAPSED_KEY);
    if (raw === "1") return true;
    if (raw === "0") return false;
    return null;
  } catch {
    return null; // 隐私模式 / 禁用存储：退回自适应，不抛错
  }
}

export function useAgentRail(isNarrow: () => boolean): {
  railCollapsed: ComputedRef<boolean>;
  toggle: () => void;
} {
  const explicit = ref<boolean | null>(readExplicit());

  /** 显式选择优先；没选过就看视口（窄 = 收起）。 */
  const railCollapsed = computed<boolean>(() => explicit.value ?? isNarrow());

  watch(explicit, value => {
    if (value === null) return;
    try {
      localStorage.setItem(RAIL_COLLAPSED_KEY, value ? "1" : "0");
    } catch {
      // 写失败只影响「下次进来」的形态，不影响本次会话
    }
  });

  /** 切换：把当前实际形态取反，并落成显式选择（此后不再随视口漂移）。 */
  function toggle(): void {
    explicit.value = !railCollapsed.value;
  }

  return { railCollapsed, toggle };
}
