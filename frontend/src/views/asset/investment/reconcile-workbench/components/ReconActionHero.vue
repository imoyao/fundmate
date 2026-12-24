<template>
  <!--
    主行动引导（首屏第一块）：只回答「我现在能做什么」。
    - 有 ready：给全量确认处理 CTA + 待核对的次级引导；
    - 无 ready 有 judge：给判断引导（此时分段已自动落到 judge）；
    - 全空：给清空态，不堆三张统计卡。
    导入交割单是动作入口，不是待办，统一收口在本区，不进待办队列。
    2026-12-08：本区的「AI 识别」入口已撤销——AI 识别是导入向导 Step 1 的一种输入方式，
    不再是独立通道。对账中心的职责是「处理账上已有但对不上的」，不在原地开第二条录入链。
  -->
  <section class="recon-action-hero">
    <div v-if="loading" class="recon-action-hero__loading">
      正在检查账上记录…
    </div>

    <template v-else>
      <div class="recon-action-hero__main">
        <h2 class="recon-action-hero__title">
          <template v-if="readyCount > 0"
            >有 {{ readyCount }} 件待确认</template
          >
          <template v-else-if="judgeCount > 0">
            有 {{ judgeCount }} 件待核对
          </template>
          <template v-else>对账中心已清空</template>
        </h2>
        <p class="recon-action-hero__desc">
          <template v-if="readyCount > 0"
            >系统已把归属算清楚，确认一次即可全部处理。</template
          >
          <template v-else-if="judgeCount > 0">
            这几笔对不上，对着交割单逐条核一下再决定。
          </template>
          <template v-else>当前没有需要处理的待办，可以稍后再来。</template>
        </p>
        <el-button
          v-if="readyCount > 0"
          class="recon-action-hero__cta"
          type="primary"
          :disabled="disabled"
          @click="emit('batch')"
        >
          确认处理 {{ readyCount }} 件
        </el-button>
        <!-- 全空态兜底：ready/judge 均为 0 时没有待办可做，这里给直达导入页 -->
        <el-button
          v-else-if="judgeCount === 0"
          class="recon-action-hero__cta"
          @click="emit('goImport')"
        >
          导入交割单
        </el-button>
        <!-- 次级入口：有真实待办时导入不占主 CTA，改为同行文字链
             （全空态主 CTA 已是导入，故此处不重复）。不新起一行——web 右侧放得下且更顺手。 -->
        <button
          v-if="readyCount > 0 || judgeCount > 0"
          type="button"
          class="recon-action-hero__shortcut"
          @click="emit('goImport')"
        >
          导入交割单
        </button>
      </div>
      <!-- 后台刷新未完成：列表可以先看，确认处理要先等最新数据（#3963） -->
      <p v-if="disabled && readyCount > 0" class="recon-action-hero__judge">
        正在核对最新数据，确认处理稍后可用。
      </p>
      <p
        v-if="readyCount > 0 && judgeCount > 0"
        class="recon-action-hero__judge"
      >
        还有 {{ judgeCount }} 件待核对，
        <button
          type="button"
          class="recon-action-hero__judge-link"
          @click="emit('goJudge')"
        >
          去核对
        </button>
      </p>
    </template>
  </section>
</template>

<script setup lang="ts">
defineOptions({ name: "ReconActionHero" });

defineProps<{
  /** 待确认的件数（全量，不受任务筛选影响） */
  readyCount: number;
  /** 待核对的件数（全量） */
  judgeCount: number;
  loading: boolean;
  /** 快照已上屏、后台还在刷（#3963）：数量可以是旧的，动作必须先等刷新完成 */
  disabled?: boolean;
}>();

const emit = defineEmits<{
  /** 确认处理全部 ready 项 */
  batch: [];
  /** 切到「待核对」分段 */
  goJudge: [];
  /** 直达导入交割单页面（全空态为主 CTA，其余态为次级文字链） */
  goImport: [];
}>();
</script>

<style scoped>
.recon-action-hero {
  padding: var(--space-compact) var(--space-standard);
  margin-bottom: var(--space-compact);
  background: var(--bg-subtle);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
}

/* 一句主结论 + 一句解释 + 一个动作：同一行读完，不独占一屏版面。
   文案本来就是「有 N 件要判断」，不是需要大标题唱主角的营销页。 */
.recon-action-hero__main {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  align-items: baseline;
}

.recon-action-hero__title {
  flex: none;
  margin: 0;
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.recon-action-hero__desc {
  flex: 1 1 240px;
  min-width: 0;
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.recon-action-hero__cta {
  flex: none;
  align-self: center;
}

.recon-action-hero__judge {
  margin: var(--space-2) 0 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.recon-action-hero__shortcut,
.recon-action-hero__judge-link {
  padding: 0;
  font-family: var(--font-ui);
  font-size: var(--text-label);
  color: var(--brand-ink);
  cursor: pointer;
  background: transparent;
  border: none;
  border-bottom: 1px dashed currentcolor;
}

/* 并入 __main 后与 CTA 同一基线组，避免虚线下划线随 baseline 抬高 */
.recon-action-hero__shortcut {
  flex: none;
  align-self: center;
}

.recon-action-hero__shortcut:hover,
.recon-action-hero__judge-link:hover {
  color: var(--brand-solid);
}

.recon-action-hero__loading {
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}
</style>
