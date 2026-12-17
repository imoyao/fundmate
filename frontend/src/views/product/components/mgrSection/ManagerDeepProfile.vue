<script setup lang="ts">
import { computed } from "vue";
import type {
  ManagerDeepProfileResult,
  ManagerDeepSection
} from "@/api/products";
import {
  isTabular,
  opinionMeta,
  platformEntries,
  profileFacts,
  sectionTable
} from "./managerDeepModel";

/**
 * 见基行事「深画像」卡片（2026-12-17，用户自付费积分源）。
 *
 * 数据来源见基行事 MCP，两区口径严格分离：
 * - **客观 section**（经理画像 / 分年度业绩 / 换手率）：结构化事实，默认展示；
 * - **定期报告观点**：经理本人在法定报告里的原话默认展示；见基行事用 AI 抽的
 *   定性标签（沟通态度 / 投资理念 / 行业买卖倾向等）是**平台判断**，折叠起来，
 *   用户点开才显示，并明确标注「平台判断，仅供参考」——不让 fundmate 背书评价。
 *
 * 出处标注与免责声明在卡片底部显著位置原样保留（上游强制契约）。
 */
const props = defineProps<{
  profile: ManagerDeepProfileResult | null;
}>();

/** 有内容才渲染：降级 / 空数据整块不出现，不给用户一个空壳卡片。加载态由父组件管 */
const visible = computed(
  () =>
    !!props.profile &&
    !props.profile.degraded &&
    (props.profile.sections.length > 0 || props.profile.opinions.length > 0)
);

interface SectionView {
  label: string;
  facts: ReturnType<typeof profileFacts>;
  table: ReturnType<typeof sectionTable>;
}

/** 客观 section 归一：list 走表格，dict 走键值对 */
const sectionViews = computed<SectionView[]>(() =>
  (props.profile?.sections ?? []).map((s: ManagerDeepSection) => ({
    label: s.label,
    facts: isTabular(s) ? [] : profileFacts(s.data),
    table: isTabular(s) ? sectionTable(s.data) : null
  }))
);

/** 观点条目：原话默认 + 元数据 + 折叠的平台标签 */
const opinions = computed(() =>
  (props.profile?.opinions ?? []).map(op => ({
    quote: op.public.opinion,
    meta: opinionMeta(op),
    platform: platformEntries(op)
  }))
);
</script>

<template>
  <div v-if="visible" class="deep-profile">
    <h4 class="deep-profile__title">见基行事深画像</h4>

    <template v-if="profile">
      <!-- 客观 section -->
      <div
        v-for="(sec, i) in sectionViews"
        :key="`${sec.label}-${i}`"
        class="deep-profile__section"
      >
        <h5 class="deep-profile__subtitle">{{ sec.label }}</h5>
        <dl v-if="sec.facts.length" class="deep-profile__facts">
          <div v-for="f in sec.facts" :key="f.label" class="deep-profile__fact">
            <dt>{{ f.label }}</dt>
            <dd>{{ f.value }}</dd>
          </div>
        </dl>
        <!-- table-col-allow: 核心 3-4 列，#/年度是窄列，余量给文本列（#3210） -->
        <el-table
          v-if="sec.table"
          :data="sec.table.rows"
          size="small"
          class="deep-profile__table"
        >
          <el-table-column
            v-for="(col, ci) in sec.table.columns"
            :key="col"
            :label="col"
            :align="ci === 0 ? 'left' : 'right'"
            min-width="90"
          >
            <template #default="{ row }">{{ row[ci] }}</template>
          </el-table-column>
        </el-table>
      </div>

      <!-- 定期报告观点 -->
      <div v-if="opinions.length" class="deep-profile__opinions">
        <h5 class="deep-profile__subtitle">定期报告观点</h5>
        <article
          v-for="(op, i) in opinions"
          :key="i"
          class="deep-profile__opinion"
        >
          <p class="deep-profile__quote">“{{ op.quote }}”</p>
          <p class="deep-profile__meta">
            <template v-for="(m, mi) in op.meta" :key="m.label">
              <span v-if="mi > 0" class="deep-profile__sep">·</span>
              {{ m.label }} {{ m.value }}
            </template>
          </p>
          <el-collapse v-if="op.platform.length" class="deep-profile__platform">
            <el-collapse-item name="platform">
              <template #title>
                <span class="deep-profile__platform-title">
                  平台研判标签（点击展开）
                </span>
              </template>
              <p class="deep-profile__platform-notice">
                以下为见基行事平台基于公开报告自动生成的判断，仅供参考，不代表
                fundmate 观点，也不构成投资建议。
              </p>
              <dl class="deep-profile__facts">
                <div
                  v-for="e in op.platform"
                  :key="e.label"
                  class="deep-profile__fact"
                >
                  <dt>{{ e.label }}</dt>
                  <dd>{{ e.value }}</dd>
                </div>
              </dl>
            </el-collapse-item>
          </el-collapse>
        </article>
      </div>

      <!-- 出处 + 免责声明（上游强制，显著位置原样保留） -->
      <p v-if="profile.opinion_disclaimer" class="deep-profile__disclaimer">
        {{ profile.opinion_disclaimer }}
      </p>
      <p class="deep-profile__source">
        {{ profile.opinion_attribution || profile.attribution }}
      </p>
    </template>
  </div>
</template>

<style lang="scss" scoped>
@use "./mgr-base";

.deep-profile {
  padding-top: var(--space-4);
  margin-top: var(--space-5);
  border-top: 1px solid var(--border-subtle);

  &__title {
    margin: 0 0 var(--space-3);
    font-size: var(--text-small);
    font-weight: 600;
    color: var(--text-primary);
  }

  &__section,
  &__opinions {
    margin-top: var(--space-4);
  }

  &__subtitle {
    margin: 0 0 var(--space-2);
    font-size: var(--text-label);
    font-weight: 600;
    color: var(--text-secondary);
  }

  &__facts {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-5);
    margin: 0;
  }

  &__fact {
    display: flex;
    gap: var(--space-1);
    font-size: var(--text-label);

    dt {
      color: var(--text-tertiary);
    }

    dd {
      margin: 0;
      font-weight: 600;
      font-variant-numeric: tabular-nums;
      color: var(--text-primary);
    }
  }

  &__opinion {
    padding: var(--space-3) 0;

    & + & {
      border-top: 1px solid var(--border-subtle);
    }
  }

  &__quote {
    margin: 0 0 var(--space-2);
    font-size: var(--text-label);
    line-height: 1.7;
    color: var(--text-primary);
  }

  &__meta {
    margin: 0;
    font-size: var(--text-label);
    color: var(--text-tertiary);
  }

  &__sep {
    margin: 0 var(--space-1);
  }

  &__platform {
    margin-top: var(--space-2);
  }

  &__platform-title {
    font-size: var(--text-label);
    color: var(--text-secondary);
  }

  &__platform-notice {
    margin: 0 0 var(--space-2);
    font-size: var(--text-label);
    line-height: 1.6;
    color: var(--text-tertiary);
  }

  &__disclaimer,
  &__source {
    margin: var(--space-3) 0 0;
    font-size: var(--text-label);
    line-height: 1.6;
  }

  &__disclaimer {
    color: var(--text-secondary);
  }

  &__source {
    color: var(--text-tertiary);
  }
}
</style>
