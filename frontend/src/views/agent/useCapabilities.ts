/**
 * 能力目录加载（#3743）：从后端单一真源 GET /api/agent/capabilities/ 拉取，
 * 供空态目录 / 抽屉 / 对话中浮现共用。
 *
 * 设计纪律：
 * - **失败降级不白屏**：拉取失败时返回空清单，空态退化为「标题 + 输入框」，
 *   用户仍可自由提问（能力目录只是导航，不是提问的前提）。
 * - **模块级缓存**：一次会话内只拉一次；能力清单是注册级的，不随对话变化。
 * - **不硬编码**：本模块不写任何能力名 / 问句，全部来自后端 DTO。
 */
import { onMounted, ref, type Ref } from "vue";
import { getAgentCapabilities, type AgentCapability } from "@/api/agent";

let cached: AgentCapability[] | null = null;
let cachedLabels: Record<string, string> = {};
let loaded = false;

export interface CapabilitiesState {
  capabilities: Ref<AgentCapability[]>;
  groupLabels: Ref<Record<string, string>>;
  loading: Ref<boolean>;
  /** 重新拉取（管理员加能力后可手动刷新；正常一次会话不需） */
  reload: () => Promise<void>;
}

export function useCapabilities(): CapabilitiesState {
  const capabilities = ref<AgentCapability[]>(cached ?? []);
  const groupLabels = ref<Record<string, string>>(cachedLabels);
  const loading = ref(false);

  async function reload(): Promise<void> {
    loading.value = true;
    try {
      const resp = await getAgentCapabilities();
      cached = resp.data?.capabilities ?? [];
      cachedLabels = resp.data?.group_labels ?? {};
      capabilities.value = cached;
      groupLabels.value = cachedLabels;
    } catch {
      // 降级：保留空清单，不让能力目录故障拖垮对话页
      if (cached === null) {
        capabilities.value = [];
        groupLabels.value = {};
      }
    } finally {
      loaded = true;
      loading.value = false;
    }
  }

  onMounted(() => {
    if (!loaded) void reload();
  });

  return { capabilities, groupLabels, loading, reload };
}

/** 供测试复位模块缓存（生产代码不调用）。 */
export function resetCapabilitiesCache(): void {
  cached = null;
  cachedLabels = {};
  loaded = false;
}
