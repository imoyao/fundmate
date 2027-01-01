import { computed, type Ref } from "vue";
import type { PositionCreate } from "@/api/types";
import { usePositionPreview } from "@/composables/usePositionPreview";

/** 「本次变更」能读的表单：只要它肯把预览载荷交出来（各表单自行组装，见各自 payload 模块） */
interface PreviewableForm {
  buildPreviewPayload?: () => PositionCreate | null;
}

/**
 * 自带提交按钮的操作：转换（向导第 3 步自提交）、转托管、可转债转股。
 * 它们既不该有全局提交条，也不该有「本次变更」——各自走独立服务 / 估算接口。
 */
const SELF_SUBMIT_OPS = new Set(["fund_convert", "transfer", "bond_convert"]);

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
  /** 当前操作码（canonical，来自后端操作目录） */
  opCode: Ref<string | null>;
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

  /** 能否走全局「确认记账」：自带提交按钮的操作（见 `SELF_SUBMIT_OPS`）不挂全局条 */
  const canSubmitGlobally = computed(
    () =>
      Boolean(deps.selectedLedgerId.value) &&
      !SELF_SUBMIT_OPS.has(deps.opCode.value ?? "")
  );

  return {
    previewPayload,
    preview,
    loading,
    resetPreview,
    canSubmitGlobally
  };
}
