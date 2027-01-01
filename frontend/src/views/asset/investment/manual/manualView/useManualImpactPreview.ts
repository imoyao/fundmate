import { computed, type Ref } from "vue";
import type { PositionCreate } from "@/api/types";
import { usePositionPreview } from "@/composables/usePositionPreview";

/** 「本次变更」能读的表单：只要它肯把预览载荷交出来（各表单自行组装，见各自 payload 模块） */
interface PreviewableForm {
  buildPreviewPayload?: () => PositionCreate | null;
}

/**
 * 完整记账页的「本次变更」预览链路。
 *
 * ## 为什么是 computed 而不是让表单广播 change
 *
 * `buildPreviewPayload()` 读的是表单内部的 reactive 字段，所以「改了哪个字段」
 * 天然成为这个 computed 的依赖——表单不用知道预览条存在，也不用发事件。
 *
 * ## 为什么把串接放在这里
 *
 * 五个表单是 v-if 互斥渲染（同时最多挂一个），未挂载的 ref 为 `undefined`，
 * 按顺序取第一个非空载荷即可。这条规则和 `isDirty` 的判定必须同源：
 * 两处各写一遍会漂移，表现是「换个表单预览还停在上一条」。
 *
 * 值全部来自后端 `POST /api/positions/preview/`（真跑一遍写路径再回滚），
 * 前端不另算——两套算法分叉时，用户看到 A、落库是 B。
 */
export function useManualImpactPreview(deps: {
  /** 取当前挂载的表单实例（顺序即取值优先级） */
  forms: () => Array<PreviewableForm | undefined>;
  selectedLedgerId: Ref<number | null>;
  fundOpType: Ref<string>;
  stockOpType: Ref<string>;
}) {
  const previewPayload = computed<PositionCreate | null>(() => {
    for (const form of deps.forms()) {
      const payload = form?.buildPreviewPayload?.();
      if (payload) return payload;
    }
    return null;
  });

  const {
    preview,
    loading,
    reset: resetPreview
  } = usePositionPreview(previewPayload);

  /**
   * 能否走全局「确认记账」：转换在步骤条第 3 步自提交、第 4 步是回执页；
   * 转托管表单自带提交按钮（份额与费用校验在表单内闭环）。这两条既不该有
   * 全局提交条，也不该有「本次变更」（它们走各自的服务与估算接口）。
   */
  const canSubmitGlobally = computed(
    () =>
      Boolean(deps.selectedLedgerId.value) &&
      deps.fundOpType.value !== "convert" &&
      deps.stockOpType.value !== "transfer" &&
      deps.stockOpType.value !== "bond_convert"
  );

  return {
    previewPayload,
    preview,
    loading,
    resetPreview,
    canSubmitGlobally
  };
}
