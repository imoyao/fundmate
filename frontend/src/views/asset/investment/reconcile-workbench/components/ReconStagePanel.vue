<template>
  <div class="recon-stage">
    <!-- 阶段导航：按 DANGLING_STAGES 固定顺序只渲染有组的段，
         空阶段整段不渲染（不渲染空标题、不渲染占位）。
         聚焦单组后的动作区与返回入口统一由抽屉底部操作栏承载，
         面板自身只负责列表与批量入口。 -->
    <template v-if="focusKey === null">
      <section
        v-for="seg in segments"
        :key="seg.stage"
        class="recon-stage__seg"
      >
        <SectionHeader :title="danglingStageHeading(seg.stage, seg.groups)">
          <!-- 批量只在「重建」段 ≥2 组、或「无归属」段 ≥2 组可补建已清仓持仓时出现：
               1 组走单组弹窗，不给同一数据两套入口。按钮不带组数——准确的组数只有
               预览接口知道（组内可能仍有不可处理的），写一个对不上的数字比不写更糟。
               无归属段默认仍可逐组点开抽屉处理，这里只是给多组加一键入口。 -->
          <template v-if="hasBatchAction(seg)" #action>
            <el-button
              v-if="seg.stage === 'rebuild'"
              size="small"
              @click="batchVisible = true"
            >
              批量重建持仓
            </el-button>
            <el-tooltip
              v-else
              content="把这一阶段里可以补建已清仓持仓的组一次处理完；暂不符合条件的组会跳过并说明原因。也可以继续逐组点开处理。"
              placement="top"
            >
              <el-button size="small" @click="settleBatchVisible = true">
                批量补建已清仓持仓
              </el-button>
            </el-tooltip>
          </template>
        </SectionHeader>
        <p v-if="seg.stage === 'rebuild'" class="recon-stage__scene">
          {{ rebuildScene(seg.groups) }}
        </p>
        <DomainFDanglingRefs
          :groups="seg.groups"
          :loading="loading"
          :error="error"
          @open-item="focusGroup(seg.stage, $event)"
          @retry="emit('retry')"
        />
      </section>
    </template>

    <ReconRebuildBatchDialog
      v-model="batchVisible"
      @rebuilt="emit('refresh', 'rebuilt')"
    />
    <DanglingRefSettleClearedBatchDialog
      v-model="settleBatchVisible"
      @settled="emit('refresh', 'dangling')"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import type { DanglingRefGroup } from "@/api/reconciliation";
import SectionHeader from "@/components/SectionHeader/index.vue";
import type { DanglingStage } from "../utils/danglingRefEnrichScope";
import {
  DANGLING_STAGES,
  groupUniqueKey,
  inspectGroupNeeds,
  unownedOutcome
} from "../utils/danglingRefEnrichScope";
import { danglingStageHeading, danglingStageItem } from "../utils/reconQueue";
import { discrepancySceneSentence } from "../utils/reconDisplay";
import type { ReconQueueItem } from "../utils/reconQueue";
import DomainFDanglingRefs from "./DomainFDanglingRefs.vue";
import DanglingRefSettleClearedBatchDialog from "./DanglingRefSettleClearedBatchDialog.vue";
import ReconRebuildBatchDialog from "./ReconRebuildBatchDialog.vue";

defineOptions({ name: "ReconStagePanel" });

const props = defineProps<{
  /** 非空 = 单阶段面板（点队列聚合项进来）；null = ?domain=F 全量形态 */
  stage: DanglingStage | null;
  /** 全部组按阶段分桶（ReconQueueDetail 用 bucketByStage 算好，本组件不重算） */
  buckets: Record<DanglingStage, DanglingRefGroup[]>;
  loading: boolean;
  error?: string;
}>();

const emit = defineEmits<{
  /** 聚焦单组 / 退回导航时上抛合成队列项，供抽屉头部、轨迹、来龙去脉切换 */
  "update:focusItem": [item: ReconQueueItem | null];
  refresh: [key: string];
  retry: [];
}>();

interface StageSegment {
  stage: DanglingStage;
  groups: DanglingRefGroup[];
}

/** 要渲染的阶段段：单阶段模式只看该阶段；全量模式按固定顺序取有组的段 */
const segments = computed<StageSegment[]>(() => {
  if (props.stage) {
    const groups = props.buckets[props.stage];
    return groups.length ? [{ stage: props.stage, groups }] : [];
  }
  return DANGLING_STAGES.filter(stage => props.buckets[stage].length > 0).map(
    stage => ({ stage, groups: props.buckets[stage] })
  );
});

/** 聚焦的是组的 key（组卡稳定键），合成项由 danglingStageItem 现算 */
const focusKey = ref<string | null>(null);

/** 批量重建弹窗（只有「重建」段 ≥2 组时才开得了） */
const batchVisible = ref(false);
/** 批量补建已清仓持仓弹窗（无归属段有 ≥2 组可补建已清仓持仓时才开得了） */
const settleBatchVisible = ref(false);

/** 无归属组里前端判为「可补建已清仓持仓」的组数（仅决定是否露批量入口，最终以后端为准） */
function settleCandidateCount(groups: DanglingRefGroup[]): number {
  return groups.filter(
    g =>
      unownedOutcome({
        needs: inspectGroupNeeds(g.transactions),
        netUnits: g.net_units,
        flags: g.flags
      }).outcome === "settle"
  ).length;
}

function hasBatchAction(seg: StageSegment): boolean {
  if (seg.stage === "rebuild") return seg.groups.length >= 2;
  if (seg.stage === "unowned") return settleCandidateCount(seg.groups) >= 2;
  return false;
}
function focusGroup(stage: DanglingStage, group: DanglingRefGroup): void {
  focusKey.value = groupUniqueKey(group);
  emit("update:focusItem", danglingStageItem(stage, [group]));
}

/** 返回入口：只清本地聚焦，不动 activeStage（阶段面板还在） */
function clearFocus(): void {
  if (focusKey.value === null) return;
  focusKey.value = null;
  emit("update:focusItem", null);
}

defineExpose({ clearFocus });

/** rebuild 段顶部只露一次场景句：这批流水缺的是持仓行，账本现记为 0 */
function rebuildScene(groups: DanglingRefGroup[]): string {
  const total = groups.reduce((sum, g) => sum + g.net_units, 0);
  return discrepancySceneSentence(total, 0, total);
}

/** 聚焦的组被处理掉（回补 / 删除后 buckets 刷新）就自动退回导航，不留死引用 */
watch(segments, segs => {
  if (
    focusKey.value !== null &&
    !segs.some(seg =>
      seg.groups.some(g => groupUniqueKey(g) === focusKey.value)
    )
  ) {
    clearFocus();
  }
});
</script>

<style scoped>
.recon-stage__seg + .recon-stage__seg {
  margin-top: var(--space-standard);
}

.recon-stage__scene {
  margin: 0 0 var(--space-compact);
  font-size: var(--text-small);
  line-height: 1.7;
  color: var(--text-secondary);
}
</style>
