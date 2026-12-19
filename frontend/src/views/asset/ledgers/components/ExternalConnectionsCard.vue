<!--
  外部账户连接入口卡（#1679）：数据连接页原先只有「头像 → 数据连接」一条路
  （hidden 路由，进不去就不知道有这功能）。本卡放在「账户管理」页顶 —— 用户想
  看「钱放在哪」时一定会到这里，从使用点给入口。

  成熟产品的做法是「设置里管全部、使用点给入口」：这里只做入口 + 已连/未连计数，
  连接 / 断开 / 校验全部留在数据连接页（不在两处各写一套）。

  读不到目录就不渲染（能力入口是旁路，不因为一个只读接口失败而挡住账户页）。
-->
<template>
  <CardBlock v-if="services.length" class="ext-conn">
    <div class="ext-conn__head">
      <div>
        <h3 class="ext-conn__title">外部账户连接</h3>
        <p class="ext-conn__desc">{{ summary }}</p>
      </div>
      <el-button class="btn-ghost-text" @click="goConnect()">
        管理连接
      </el-button>
    </div>
    <ul class="ext-conn__list">
      <li v-for="item in services" :key="item.provider" class="ext-conn__item">
        <span class="ext-conn__name">{{ item.name }}</span>
        <span
          class="ext-conn__state"
          :class="{ 'ext-conn__state--on': item.connected }"
        >
          {{ item.connected ? "已连接" : "未连接" }}
        </span>
        <button
          v-if="!item.connected"
          type="button"
          class="ext-conn__link"
          @click="goConnect(item.provider)"
        >
          去连接
        </button>
      </li>
    </ul>
  </CardBlock>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import CardBlock from "@/components/CardBlock/index.vue";
import { listMcpConnections, listMcpProviders } from "@/api/mcp";

defineOptions({ name: "ExternalConnectionsCard" });

type ServiceRow = { provider: string; name: string; connected: boolean };

const router = useRouter();
const services = ref<ServiceRow[]>([]);

const connectedCount = computed(
  () => services.value.filter(item => item.connected).length
);
const summary = computed(
  () =>
    `已连接 ${connectedCount.value}/${services.value.length} 个外部服务（用你自己的账号与额度）` +
    "，连接后可对账、导入流水，也让账本精灵用上它们的数据。"
);

function goConnect(provider?: string): void {
  void router.push({
    path: "/settings/mcp-connections",
    ...(provider ? { query: { provider } } : {})
  });
}

async function load(): Promise<void> {
  try {
    const [catalog, connections] = await Promise.all([
      listMcpProviders(),
      listMcpConnections()
    ]);
    const connected = new Set(
      (connections.data ?? [])
        .filter(item => item.status === "active")
        .map(item => item.provider)
    );
    services.value = (catalog.data ?? []).map(item => ({
      provider: item.provider,
      name: item.name,
      connected: connected.has(item.provider)
    }));
  } catch {
    // 目录是旁路：读不到就不渲染本卡，不打断账户页
    services.value = [];
  }
}

onMounted(() => {
  void load();
});
</script>

<style scoped>
.ext-conn {
  margin-bottom: var(--space-standard);
}

.ext-conn__head {
  display: flex;
  gap: var(--space-3);
  align-items: flex-start;
  justify-content: space-between;
}

.ext-conn__title {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.ext-conn__desc {
  margin: var(--space-1) 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.ext-conn__list {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  padding: 0;
  margin: var(--space-3) 0 0;
  list-style: none;
}

.ext-conn__item {
  display: inline-flex;
  gap: var(--space-2);
  align-items: center;
  padding: 4px 10px;
  font-size: var(--text-label);
  background-color: var(--bg-soft);
  border-radius: var(--radius-md);
}

.ext-conn__name {
  color: var(--text-primary);
}

.ext-conn__state {
  color: var(--text-tertiary-ink);
}

.ext-conn__state--on {
  color: var(--brand-700);
}

.ext-conn__link {
  padding: 0;
  font: inherit;
  color: var(--brand-700);
  cursor: pointer;
  background: none;
  border: none;
}

.ext-conn__link:focus-visible {
  outline: none;
  box-shadow: var(--focus-ring);
}
</style>
