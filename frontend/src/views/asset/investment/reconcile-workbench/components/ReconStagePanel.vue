<template>
  <div class="recon-stage">
    <!-- 单组执行区（漏斗 §3.4）：区块标题 + 返回路径 + 动作。动作唯一入口在执行区，
         面板自身不做任何写操作；差异 / 重建 / 改挂的弹窗由 ReconItemAction 自包含，
         无归属组的「核对并挂回」由本面板持有（`@reattach` 递组进来）。
         返回控件进 `SectionHeader` 的操作槽（与「投资轨迹」的「刷新流水」同一位置）：
         旧写法是标题下方一枚裸文字按钮，读起来像正文断了一行。 -->
    <template v-if="focusedItem">
      <SectionHeader title="处理动作">
        <template #action>
          <el-button size="small" type="primary" link @click="clearFocus">
            <IconifyIconOffline icon="ep:arrow-left" class="mr-1" />
            返回阶段列表
          </el-button>
        </template>
      </SectionHeader>
      <ReconItemAction
        :item="focusedItem"
        @fix-dangling="emit('fixDangling', $event)"
        @reattach="openReattach"
        @refresh="emit('refresh', $event)"
      />
      <UnownedReattachDialog
        v-model="reattachVisible"
        :group="reattachGroup"
        @done="emit('refresh', 'dangling')"
      />
    </template>

    <!-- 阶段导航：按 DANGLING_STAGES 固定顺序只渲染有组的段，
         空阶段整段不渲染（不渲染空标题、不渲染占位）。 -->
    <template v-else>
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
import { IconifyIconOffline } from "@/components/ReIcon";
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
import ReconItemAction from "./ReconItemAction.vue";
import DanglingRefSettleClearedBatchDialog from "./DanglingRefSettleClearedBatchDialog.vue";
import ReconRebuildBatchDialog from "./ReconRebuildBatchDialog.vue";
import UnownedReattachDialog from "./UnownedReattachDialog.vue";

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
  fixDangling: [group: DanglingRefGroup];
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
const focusedItem = computed<ReconQueueItem | null>(() => {
  if (focusKey.value === null) return null;
  for (const seg of segments.value) {
    const group = seg.groups.find(g => groupUniqueKey(g) === focusKey.value);
    if (group) return danglingStageItem(seg.stage, [group]);
  }
  return null;
});

function focusGroup(stage: DanglingStage, group: DanglingRefGroup): void {
  focusKey.value = groupUniqueKey(group);
  emit("update:focusItem", danglingStageItem(stage, [group]));
}

/** 返回阶段列表：只清本地聚焦，不动 activeStage（阶段面板还在） */
function clearFocus(): void {
  if (focusKey.value === null) return;
  focusKey.value = null;
  emit("update:focusItem", null);
}

/** 核对挂回弹窗：目标持仓与份额预览都在弹窗里现算，这里只持有「给哪一组开」 */
const reattachVisible = ref(false);
const reattachGroup = ref<DanglingRefGroup | null>(null);

function openReattach(group: DanglingRefGroup): void {
  reattachGroup.value = group;
  reattachVisible.value = true;
}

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
