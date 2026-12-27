/**
 * 「从我的 IMA 选资料」状态与受控接口调用（从 RoadImaPicker 抽出，行为与视觉零变化）。
 */
import { computed, ref, watch } from "vue";
import {
  connectIma,
  fetchImaKnowledge,
  fetchImaKnowledgeBases,
  importImaMaterial,
  saveImaTargetKb,
  type ImaConnectionStatus,
  type ImaKnowledgeBase,
  type ImaKnowledgeItem
} from "@/api/research";
import { fetchImaConnectionStatus } from "@/api/mcp";

export const IMA_SCOPE_NOTICE =
  "本应用将访问你 IMA 账号下的知识库，仅在你自己选定的目标库内读写，可随时更换；授权为账号级，不承诺技术上读不到其他资料。";

export interface UseRoadImaPickerOptions {
  /** 抽屉打开时重新拉一次连接态 */
  isOpen: () => boolean;
  subjectKey: () => string;
  visibility: () => "private" | "public";
  storageBackend: () => "default" | "byo";
  onImported: (title: string) => void;
}

export function useRoadImaPicker(opts: UseRoadImaPickerOptions) {
  const expanded = ref(false);
  const status = ref<ImaConnectionStatus | null>(null);
  const loadingStatus = ref(false);
  const clientId = ref("");
  const apiKey = ref("");
  const connecting = ref(false);
  const error = ref("");

  const bases = ref<ImaKnowledgeBase[]>([]);
  const basePickerOpen = ref(false);
  const loadingBases = ref(false);
  const basesError = ref("");
  const selectedBaseId = ref("");
  const savingBase = ref(false);

  const items = ref<ImaKnowledgeItem[]>([]);
  const loadingItems = ref(false);
  const itemsError = ref("");
  const keyword = ref("");
  const importingId = ref("");

  const filteredItems = computed(() => {
    const q = keyword.value.trim().toLowerCase();
    if (!q) return items.value;
    return items.value.filter(i => (i.title || "").toLowerCase().includes(q));
  });

  function mediaTypeLabel(type: number | null): string {
    const map: Record<number, string> = {
      1: "PDF",
      3: "Word",
      4: "PPT",
      5: "Excel",
      7: "图片",
      9: "Markdown",
      11: "笔记",
      20: "纯文本"
    };
    return (type != null && map[type]) || "资料";
  }

  async function loadStatus() {
    loadingStatus.value = true;
    error.value = "";
    try {
      // 连接态是纯本地状态接口，不打 IMA 上游
      const st = await fetchImaConnectionStatus();
      status.value = st.data;
      if (status.value?.connected && status.value.target_knowledge_base_id) {
        void loadItems();
      }
    } catch {
      error.value = "读取 IMA 连接状态失败，请稍后重试。";
    } finally {
      loadingStatus.value = false;
    }
  }

  async function connect() {
    error.value = "";
    if (!clientId.value || !apiKey.value) {
      error.value = "请填写 IMA Client ID 与 API Key。";
      return;
    }
    connecting.value = true;
    try {
      const res = await connectIma(clientId.value, apiKey.value);
      status.value = res.data;
      clientId.value = "";
      apiKey.value = "";
      if (status.value?.connected && !status.value.target_knowledge_base_id) {
        void openBasePicker();
      }
    } catch {
      error.value = "没能连上 IMA，请检查 Client ID 与 API Key。";
    } finally {
      connecting.value = false;
    }
  }

  async function openBasePicker() {
    basePickerOpen.value = true;
    loadingBases.value = true;
    basesError.value = "";
    try {
      const res = await fetchImaKnowledgeBases();
      bases.value = res.data || [];
      selectedBaseId.value = status.value?.target_knowledge_base_id || "";
    } catch {
      basesError.value = "读取 IMA 知识库列表失败，请稍后重试。";
    } finally {
      loadingBases.value = false;
    }
  }

  async function saveBase() {
    if (!selectedBaseId.value) return;
    savingBase.value = true;
    basesError.value = "";
    try {
      const res = await saveImaTargetKb(selectedBaseId.value);
      status.value = res.data;
      basePickerOpen.value = false;
      void loadItems();
    } catch {
      basesError.value = "保存目标知识库失败，请稍后重试。";
    } finally {
      savingBase.value = false;
    }
  }

  async function loadItems() {
    loadingItems.value = true;
    itemsError.value = "";
    try {
      const res = await fetchImaKnowledge(
        status.value?.target_knowledge_base_id
      );
      items.value = res.data || [];
    } catch {
      itemsError.value = "读取目标库资料失败，请稍后重试。";
    } finally {
      loadingItems.value = false;
    }
  }

  async function importItem(item: ImaKnowledgeItem) {
    importingId.value = item.media_id;
    itemsError.value = "";
    try {
      await importImaMaterial({
        mediaId: item.media_id,
        knowledgeBaseId: item.knowledge_base_id,
        subjectKey: opts.subjectKey(),
        title: item.title,
        visibility: opts.visibility(),
        storageBackend: opts.storageBackend()
      });
      opts.onImported(item.title || "IMA 资料");
    } catch {
      itemsError.value = "这条资料导入失败，请稍后重试。";
    } finally {
      importingId.value = "";
    }
  }

  function toggle() {
    expanded.value = !expanded.value;
    if (expanded.value && !status.value) void loadStatus();
  }

  watch(
    () => opts.isOpen(),
    open => {
      expanded.value = false;
      basePickerOpen.value = false;
      keyword.value = "";
      items.value = [];
      if (open) void loadStatus();
    }
  );

  return {
    expanded,
    status,
    loadingStatus,
    clientId,
    apiKey,
    connecting,
    error,
    bases,
    basePickerOpen,
    loadingBases,
    basesError,
    selectedBaseId,
    savingBase,
    loadingItems,
    itemsError,
    keyword,
    importingId,
    filteredItems,
    mediaTypeLabel,
    connect,
    openBasePicker,
    saveBase,
    importItem,
    toggle
  };
}
