<template>
  <!--
    抽屉头部：产品名 + 可跳转账本 + 一句摘要（仅外显必要信息）。
    长解释 / 行动建议收进问号，避免和轨迹、动作区重复。
  -->
  <div class="recon-detail__header">
    <div class="recon-detail__heading">
      <div v-if="product" class="recon-detail__title">
        <ReconProductDisplay :product="product" />
      </div>
      <h2 v-else class="recon-detail__title">{{ title }}</h2>
      <router-link
        v-if="ledgerRoute"
        :to="ledgerRoute"
        class="recon-detail__ledger is-link"
        title="查看账本流水"
      >
        账本：{{ ledgerName }}
      </router-link>
      <span v-else-if="ledgerName" class="recon-detail__ledger">
        账本：{{ ledgerName }}
      </span>
    </div>
    <div v-if="subText || hint" class="recon-detail__meta">
      <p v-if="subText" class="recon-detail__sub">{{ subText }}</p>
      <el-tooltip
        v-if="hint"
        placement="top"
        :popper-class="tipPopperClass"
        :trigger="['hover', 'focus']"
      >
        <span
          class="recon-detail__tip-trigger"
          tabindex="0"
          role="img"
          aria-label="查看说明"
        >
          <IconifyIconOffline icon="ep:question-filled" />
        </span>
        <template #content>{{ hint }}</template>
      </el-tooltip>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted } from "vue";
import { tipPopperClass } from "@/utils/tooltipText";
import { DOMAIN_SOURCE_LABEL } from "../constants/reconTasks";
import type { WorkbenchDomainKey } from "../constants/domainTabs";
import {
  DANGLING_ACTION_LABEL,
  type DanglingStage
} from "../utils/danglingRefEnrichScope";
import { reconItemAsset, reconLedgerRef } from "../utils/reconDrawer";
import { reconProductOf } from "../utils/reconProduct";
import type { ReconQueueItem } from "../utils/reconQueue";
import { ledgerTransactionsRoute } from "../utils/settleClearedTrail";
import { useReconLedger } from "../composables/useReconLedger";
import ReconProductDisplay from "./ReconProductDisplay.vue";

defineOptions({ name: "ReconDetailHeader" });

const props = defineProps<{
  item: ReconQueueItem | null;
  domain: WorkbenchDomainKey | null;
  stage: DanglingStage | null;
}>();

const { ensure, nameOf } = useReconLedger();
onMounted(() => {
  void ensure();
});

/** 产品身份统一走 ReconProductDisplay（内部复用全站 ProductDisplay） */
const product = computed(() => {
  const item = props.item;
  const asset = item?.payload ? reconItemAsset(item.payload) : null;
  return asset?.symbol ? reconProductOf(asset.symbol, asset.name) : null;
});

/** 无产品身份的待办（账本/入口）退回项原标题或来源名 */
const title = computed(() => {
  const item = props.item;
  if (item?.title) return item.title;
  return props.domain ? DOMAIN_SOURCE_LABEL[props.domain] : "待办";
});

const ledgerRef = computed(() =>
  props.item?.payload ? reconLedgerRef(props.item.payload) : null
);

const ledgerId = computed(() => ledgerRef.value?.ledgerId ?? null);
const ledgerName = computed(() => {
  const ref = ledgerRef.value;
  if (!ref) return "";
  if (ref.ledgerName) return ref.ledgerName;
  if (ref.ledgerId == null) return "";
  return nameOf(ref.ledgerId);
});
const ledgerRoute = computed(() => {
  if (ledgerId.value == null) return null;
  const asset = props.item?.payload ? reconItemAsset(props.item.payload) : null;
  return ledgerTransactionsRoute(ledgerId.value, asset?.symbol);
});

/** 头部副标题：阶段导航 = 阶段动作名；单条/单组 = 「来源 · 摘要」 */
const subText = computed(() => {
  const item = props.item;
  if (!item) return props.stage ? DANGLING_ACTION_LABEL[props.stage] : "";
  const summary = item.summary.trim();
  return summary ? `${item.sourceLabel} · ${summary}` : item.sourceLabel;
});

/** 问号只放卡片上没有的长口径（tip 优先；否则退回未外显的 stateReason） */
const hint = computed(() => {
  const item = props.item;
  if (!item) return "";
  const tip = (item.tip ?? "").trim();
  if (tip) return tip;
  const reason = (item.stateReason ?? "").trim();
  if (!reason || reason === "已处理" || reason === item.summary.trim()) {
    return "";
  }
  return reason;
});
</script>

<style scoped>
.recon-detail__header {
  width: 100%;
}

.recon-detail__heading {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  min-width: 0;
}

.recon-detail__title {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 500;
  color: var(--text-primary);
}

.recon-detail__ledger {
  padding: 2px 8px;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-secondary);
  background: var(--bg-soft);
  border-radius: var(--radius-pill);
}

.recon-detail__ledger.is-link {
  color: var(--brand-ink);
  text-decoration: none;
  background: var(--brand-100);
}

.recon-detail__ledger.is-link:hover {
  text-decoration: underline;
}

.recon-detail__ledger.is-link:focus-visible {
  border-radius: var(--radius-pill);
  box-shadow: var(--focus-ring);
}

.recon-detail__meta {
  display: flex;
  gap: 4px;
  align-items: center;
  margin-top: 4px;
}

.recon-detail__sub {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}

.recon-detail__tip-trigger {
  display: inline-flex;
  flex: none;
  align-items: center;
  color: var(--text-tertiary-ink);
  cursor: help;
}

.recon-detail__tip-trigger:focus-visible {
  border-radius: var(--radius-sm);
  box-shadow: var(--focus-ring);
}
</style>
