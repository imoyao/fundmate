<!--
  ResearchMaterialCard · 研究档案素材卡（#4084，设计稿 §9.11.3）

  断链预期态：原件不可用时**只替换原件位**为派生占位文案，标题、AI 摘要、
  我的备注和关联判断一律保留；不暗示任何删除态，也不给判断快照加存储状态字段。
  沿用特别关注研究档案的珊瑚红品牌令牌与冷中性 AI 摘要底色，文案分层不混同。
-->
<script setup lang="ts">
import { computed } from "vue";
import {
  buildMaterialCardView,
  type ResearchJudgmentView,
  type ResearchMaterialView
} from "./model";

defineOptions({ name: "ResearchMaterialCard" });

const props = withDefaults(
  defineProps<{
    material: ResearchMaterialView;
    judgments?: ResearchJudgmentView[];
  }>(),
  { judgments: () => [] }
);

const view = computed(() =>
  buildMaterialCardView(props.material, props.judgments)
);
</script>

<template>
  <article class="research-material-card">
    <h3 class="research-material-card__title">{{ view.title }}</h3>

    <div
      v-if="view.showOriginalPlaceholder"
      class="research-material-card__original research-material-card__original--broken"
      role="status"
    >
      {{ view.originalPlaceholderText }}
    </div>
    <div v-else class="research-material-card__original">
      <a
        v-if="view.downloadUrl"
        :href="view.downloadUrl"
        target="_blank"
        rel="noopener noreferrer"
        class="research-material-card__link"
      >
        查看原件 ↗
      </a>
      <span v-else-if="view.visibilityHint">{{ view.visibilityHint }}</span>
    </div>

    <div v-if="view.aiSummary" class="research-material-card__ai">
      <div class="research-material-card__label">
        AI 摘要
        <span class="research-material-card__badge">AI 生成 · 待核对</span>
      </div>
      <p>{{ view.aiSummary }}</p>
    </div>

    <div v-if="view.note" class="research-material-card__note">
      <div class="research-material-card__label">我的备注</div>
      <p>{{ view.note }}</p>
    </div>

    <div v-if="view.judgments.length" class="research-material-card__judgments">
      <div class="research-material-card__label">关联判断</div>
      <ul>
        <li
          v-for="(item, index) in view.judgments"
          :key="`${item.occurredAt ?? index}-${item.title}`"
        >
          <span v-if="item.occurredAt" class="research-material-card__date">{{
            item.occurredAt
          }}</span>
          {{ item.title }}
        </li>
      </ul>
    </div>
  </article>
</template>

<style scoped>
.research-material-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 18px;
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-card);
}

.research-material-card__title {
  margin: 0;
  font-size: var(--text-heading);
  font-weight: 600;
  line-height: 1.5;
  color: var(--text-primary);
}

.research-material-card__original {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.research-material-card__original--broken {
  padding: 10px 12px;
  color: var(--brand-ink);
  background: var(--brand-bg);
  border: 1px dashed var(--brand-border);
  border-radius: var(--radius-sm);
}

.research-material-card__link {
  font-weight: 600;
  color: var(--brand-ink);
  text-decoration: none;
}

.research-material-card__link:hover {
  text-decoration: underline;
}

.research-material-card__ai {
  padding: 10px 12px;
  color: var(--text-secondary);
  background: var(--bg-muted);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
}

.research-material-card__note {
  padding: 10px 12px;
  color: var(--text-primary);
  background: var(--brand-bg);
  border: 1px solid var(--brand-border);
  border-radius: var(--radius-sm);
}

.research-material-card__ai p,
.research-material-card__note p {
  margin: 6px 0 0;
  font-size: var(--text-label);
  line-height: 1.7;
}

.research-material-card__label {
  display: flex;
  gap: 6px;
  align-items: center;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-secondary);
}

.research-material-card__badge {
  padding: 1px 6px;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--color-info-ink);
  background: var(--bg-card);
  border-radius: var(--radius-sm);
}

.research-material-card__judgments ul {
  padding-left: 18px;
  margin: 6px 0 0;
  font-size: var(--text-label);
  line-height: 1.8;
  color: var(--text-secondary);
}

.research-material-card__date {
  margin-right: 6px;
  color: var(--text-tertiary-ink);
}
</style>
