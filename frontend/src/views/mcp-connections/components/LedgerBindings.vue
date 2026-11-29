<!--
  账本绑定区块（#3322）：上游账户 → 本地账本，带解绑入口。

  为什么放在「连接信息」里：对账只列差异、不判断绑定对不对。差异大得可疑时，
  用户的自救动作是「核对绑定 → 解绑/换绑」，这条路不能埋在「同步数据 → 选账户」
  两层之后。换绑不需要单独的接口——走一次对账（选另一个账本）就覆盖了，
  所以这里只提供「去对账」和「解绑」两个动作。
-->
<template>
  <section class="bindings">
    <div class="bindings__head">
      <h3 class="bindings__title">账本绑定</h3>
      <span class="bindings__count">{{ links.length }}</span>
    </div>
    <p class="bindings__hint">
      每个上游账户对应一个本地账本；对账只和这里的账本比对。
    </p>

    <p v-if="loading" class="bindings__empty">正在读取绑定…</p>
    <p v-else-if="!links.length" class="bindings__empty">
      还没有绑定。第一次对账时会按你选的账本建立绑定。
    </p>
    <ul v-else class="bindings__list">
      <li
        v-for="link in links"
        :key="`${link.group}:${link.upstream_account_id}`"
        class="bindings__row"
      >
        <div class="bindings__account">
          <span class="bindings__group">{{ link.group_label }}</span>
          <span class="bindings__id">{{ link.upstream_account_id }}</span>
        </div>
        <div class="bindings__ledger">
          <span class="bindings__arrow" aria-hidden="true">→</span>
          <span>{{
            link.ledger_name || `账本 #${link.ledger_id ?? "?"}`
          }}</span>
        </div>
        <div class="bindings__actions">
          <el-button
            link
            type="primary"
            size="small"
            @click="emit('reconcile', link)"
          >
            对账
          </el-button>
          <el-button
            link
            type="danger"
            size="small"
            :disabled="pending"
            @click="emit('unbind', link.group, link.upstream_account_id)"
          >
            解绑
          </el-button>
        </div>
      </li>
    </ul>

    <el-button
      v-if="links.length"
      class="bindings__resync"
      @click="emit('reconcile')"
    >
      对账（可换绑到别的账本）
    </el-button>
  </section>
</template>

<script setup lang="ts">
import type { McpProviderLink } from "@/api/mcp";

defineOptions({ name: "McpLedgerBindings" });

defineProps<{
  links: McpProviderLink[];
  loading: boolean;
  /** 解绑请求在途：禁用按钮，避免连点 */
  pending: boolean;
}>();

const emit = defineEmits<{
  unbind: [group: string, upstreamAccountId: string];
  /** 对账：不带参 = 让调用方自己判断（只有一个绑定时直接进）；
   *  带某个 link = 对这一个账户（多账户时避免"选了再选"） */
  reconcile: [link?: McpProviderLink];
}>();
</script>

<style scoped>
.bindings {
  padding: var(--space-3);
  background-color: var(--bg-subtle);
  border-radius: var(--radius-md);
}

.bindings__head {
  display: flex;
  gap: var(--space-2);
  align-items: center;
}

.bindings__title {
  margin: 0;
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.bindings__count {
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.bindings__hint,
.bindings__empty {
  margin: var(--space-1) 0 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.bindings__list {
  padding: 0;
  margin: var(--space-2) 0 0;
  list-style: none;
}

.bindings__row {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: center;
  padding: var(--space-2) 0;
}

.bindings__row + .bindings__row {
  border-top: 1px solid var(--border-subtle);
}

.bindings__account {
  display: flex;
  gap: var(--space-1);
  align-items: baseline;
  font-size: var(--text-label);
  color: var(--text-primary);
}

.bindings__group {
  font-weight: 500;
}

.bindings__id {
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.bindings__ledger {
  display: flex;
  gap: var(--space-1);
  align-items: baseline;
  margin-left: auto;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.bindings__arrow {
  color: var(--text-tertiary-ink);
}

.bindings__actions {
  display: flex;
  gap: var(--space-1);
  align-items: center;
}

.bindings__resync {
  margin-top: var(--space-2);
}
</style>
