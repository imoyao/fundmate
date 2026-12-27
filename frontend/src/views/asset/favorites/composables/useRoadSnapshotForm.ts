/**
 * 「记一次复盘」表单状态与提交逻辑（从 RoadSnapshotDrawer 抽出，行为与视觉零变化）。
 */
import { ref, watch } from "vue";
import { createResearchSnapshot } from "@/api/research";
import { validateSnapshot, type DirectionKey } from "../researchForms";

export interface UseRoadSnapshotFormOptions {
  /** 抽屉是否打开（打开时重置表单） */
  isOpen: () => boolean;
  subjectKey: () => string;
  onSaved: () => void;
  onClose: () => void;
}

export function useRoadSnapshotForm(opts: UseRoadSnapshotFormOptions) {
  const today = () => new Date().toLocaleDateString("sv-SE");
  const occurredAt = ref(today());
  const direction = ref<DirectionKey>("watch");
  const title = ref("");
  const body = ref("");
  const refIds = ref<number[]>([]);
  const isCurrent = ref(true);
  const error = ref("");
  const saving = ref(false);

  watch(
    () => opts.isOpen(),
    open => {
      if (!open) return;
      occurredAt.value = today();
      direction.value = "watch";
      title.value = "";
      body.value = "";
      refIds.value = [];
      isCurrent.value = true;
      error.value = "";
    }
  );

  function toggleRef(id: number) {
    refIds.value = refIds.value.includes(id)
      ? refIds.value.filter(x => x !== id)
      : [...refIds.value, id];
  }

  async function submit() {
    error.value = "";
    const msg = validateSnapshot({
      subjectKey: opts.subjectKey(),
      title: title.value,
      body: body.value
    });
    if (msg) {
      error.value = msg;
      return;
    }
    saving.value = true;
    try {
      await createResearchSnapshot({
        subjectKey: opts.subjectKey(),
        title: title.value.trim(),
        body: body.value.trim(),
        occurredAt: occurredAt.value,
        direction: direction.value,
        linkedMaterialIds: refIds.value,
        isCurrent: isCurrent.value
      });
      opts.onSaved();
      opts.onClose();
    } catch {
      error.value = "这次复盘没能保存，请稍后再试。";
    } finally {
      saving.value = false;
    }
  }

  return {
    occurredAt,
    direction,
    title,
    body,
    refIds,
    isCurrent,
    error,
    saving,
    toggleRef,
    submit
  };
}
