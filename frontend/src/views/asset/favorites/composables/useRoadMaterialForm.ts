/**
 * 「增加线索」表单状态与提交逻辑（从 RoadMaterialDrawer 抽出，行为与视觉零变化）。
 */
import { computed, ref, watch } from "vue";
import {
  createResearchMaterial,
  getByoStorage,
  summarizeResearchMaterial,
  type ByoStorageStatus
} from "@/api/research";
import { detectSourceType, validateMaterial } from "../researchForms";
import { apiErrorMessage } from "@/utils/apiError";

export interface UseRoadMaterialFormOptions {
  /** 抽屉是否打开（打开时重置表单） */
  isOpen: () => boolean;
  subjectKey: () => string;
  onSaved: () => void;
  onClose: () => void;
}

export function useRoadMaterialForm(opts: UseRoadMaterialFormOptions) {
  const pickedFile = ref<File | null>(null);
  const url = ref("");
  const text = ref("");
  const title = ref("");
  const note = ref("");
  const manualType = ref<string | null>(null);
  const visibility = ref<"private" | "public">("private");
  const storageBackend = ref<"default" | "byo">("default");
  const byoStatus = ref<ByoStorageStatus | null>(null);
  const error = ref("");
  const saving = ref(false);
  const summarizing = ref(false);
  /** 素材已入库后置 true：摘要失败时阻止重复提交再存一条 */
  const saved = ref(false);

  const sourceType = computed(() =>
    detectSourceType(pickedFile.value, url.value, manualType.value)
  );
  /** 无文件、无链接、只粘了正文时，识别为纯文本（或手动指定的类型） */
  const effectiveSourceType = computed(() =>
    sourceType.value === "auto" && text.value.trim()
      ? manualType.value || "纯文本"
      : sourceType.value
  );

  watch(
    () => opts.isOpen(),
    open => {
      if (!open) return;
      pickedFile.value = null;
      url.value = "";
      text.value = "";
      title.value = "";
      note.value = "";
      manualType.value = null;
      visibility.value = "private";
      storageBackend.value = "default";
      error.value = "";
      summarizing.value = false;
      saved.value = false;
      void getByoStorage()
        .then(res => {
          byoStatus.value = res.data;
        })
        .catch(() => {
          byoStatus.value = null;
        });
    }
  );

  function clearFile() {
    pickedFile.value = null;
  }

  function acceptFile(file: File | null) {
    if (!file) return;
    pickedFile.value = file;
    if (!title.value) title.value = file.name.replace(/\.[^.]+$/, "");
  }

  /** 粘贴：图片→截图文件；文本→自动分辨链接与正文；输入框内交给各自 v-model */
  function onPaste(e: ClipboardEvent) {
    const target = e.target as HTMLElement | null;
    if (
      target &&
      (target.tagName === "INPUT" || target.tagName === "TEXTAREA")
    ) {
      return;
    }
    const items = e.clipboardData?.items;
    if (items) {
      for (const item of Array.from(items)) {
        if (item.kind === "file" && item.type.startsWith("image/")) {
          const file = item.getAsFile();
          if (file) {
            e.preventDefault();
            acceptFile(
              new File([file], `截图-${Date.now()}.png`, { type: file.type })
            );
            return;
          }
        }
      }
    }
    const plain = e.clipboardData?.getData("text/plain")?.trim();
    if (!plain) return;
    e.preventDefault();
    if (/^https?:\/\/\S+$/i.test(plain)) {
      url.value = plain;
      if (!title.value) title.value = "";
    } else {
      text.value = text.value ? `${text.value}\n${plain}` : plain;
    }
  }

  function onImaImported(name: string) {
    opts.onSaved();
    opts.onClose();
    void name;
  }

  async function submit() {
    error.value = "";
    const type = effectiveSourceType.value;
    const msg = validateMaterial({
      subjectKey: opts.subjectKey(),
      file: pickedFile.value,
      url: url.value,
      text: text.value,
      title: title.value,
      visibility: visibility.value,
      storageBackend: storageBackend.value,
      byoConnected: Boolean(byoStatus.value?.configured),
      sourceType: type
    });
    if (msg) {
      error.value = msg;
      return;
    }
    // URL 链接不拿链接本身当标题：留空交给后端用页面 <title> 解析，
    // 只有后端也解析不到时才回落到链接 / 「未命名线索」。
    const finalTitle = title.value || (type === "URL 链接" ? "" : "未命名线索");
    saving.value = true;
    saved.value = false;
    try {
      const created = await createResearchMaterial({
        subjectKey: opts.subjectKey(),
        title: finalTitle,
        visibility: visibility.value,
        storageBackend: storageBackend.value,
        sourceType: type,
        url: type === "URL 链接" ? url.value : null,
        site: type === "URL 链接" && url.value ? new URL(url.value).host : null,
        content: text.value,
        note: note.value,
        file: pickedFile.value
      });
      saved.value = true;
      const materialId = created.data?.id;
      if (materialId != null) {
        summarizing.value = true;
        try {
          await summarizeResearchMaterial(materialId);
        } catch (err) {
          // 素材已入库：刷新档案让线索可见，抽屉保持打开并透出摘要失败原因，
          // 避免静默丢摘要或重复点保存又存一条。
          opts.onSaved();
          error.value = `线索已保存，但摘要生成失败：${apiErrorMessage(err, "请稍后再试")}`;
          return;
        } finally {
          summarizing.value = false;
        }
      }
      opts.onSaved();
      opts.onClose();
    } catch (err) {
      // 透出后端信封里的具体原因（如「链接未跟随，请手工粘贴正文」），
      // 否则可恢复的抓取/解析回执会被通用文案盖掉。
      error.value = apiErrorMessage(err, "线索没能保存，请稍后再试。");
    } finally {
      saving.value = false;
    }
  }

  return {
    pickedFile,
    url,
    text,
    title,
    note,
    manualType,
    visibility,
    storageBackend,
    byoStatus,
    error,
    saving,
    summarizing,
    saved,
    sourceType,
    effectiveSourceType,
    acceptFile,
    clearFile,
    onPaste,
    onImaImported,
    submit
  };
}
