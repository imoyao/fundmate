<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type {
  ManagerSayDoBlock,
  ManagerSayDoNode
} from "@/api/products/managerDeep";
import { plainBasisText } from "../deepModel";

/**
 * 「说与做」一致性块（P2，#4037）：季报原文 → 可定位引句 → 三档枚举标签。
 *
 * ## 为什么引句与摘要必须分开显示
 *
 * 上游给的 `manager_view` 是**改写摘要**（实测不是季报原文的子串），而季报原文里
 * 又常常没有逐字对应「看好某行业」的句子。把改写当引文展示，用户就无法复核；
 * 所以这里：`quote` 是从原文摘出的原句（可定位、带命中词），`statement` 另起一行并
 * 明确标注「上游摘要 · 改写」。**两者都没有时不留空行**，直接说为什么没有。
 *
 * ## 为什么标签只有三档
 *
 * 一致 / 有温差 / 信息不足。全部由上游结构化字段映射，不经模型——模型参与会让同一份
 * 季报两次输出不同标签，这层就无法回归，用户也无从判断该信哪一次。
 * 「没数据」永远显示「信息不足」，绝不因为查不到就默认「一致」。
 */
const props = defineProps<{ block: ManagerSayDoBlock | null }>();

const nodes = computed<ManagerSayDoNode[]>(() => props.block?.nodes ?? []);

const labelClass = (label: string | null | undefined) => {
  if (label === "一致") return "is-consistent";
  if (label === "有温差") return "is-drift";
  return "is-unknown";
};

const periodText = computed(() => {
  const b = props.block;
  if (!b?.report_date) return "";
  const parts = [b.report_date, b.report_type].filter(Boolean);
  const name = b.fund_name || b.fund_code;
  return name ? `${parts.join(" ")} · ${name}` : parts.join(" ");
});

const quoteText = computed(() => {
  const counts = props.block?.counts;
  if (!counts) return "";
  return `${counts.quote_verbatim}/${counts.total} 条可在季报原文中定位`;
});

const basisTip = computed(() => plainBasisText(props.block?.basis));
</script>

<template>
  <section v-if="block" class="dsay">
    <div class="dsay__head-row">
      <h4 class="dsay__title">说与做</h4>
      <BasisTip :text="basisTip" aria-label="说与做对照口径说明" />
    </div>

    <template v-if="block.available">
      <p class="dsay__lead">
        <span class="dsay__label" :class="labelClass(block.label)">
          {{ block.label }}
        </span>
        <span v-if="periodText" class="dsay__period">{{ periodText }}</span>
        <span v-if="quoteText" class="dsay__period">{{ quoteText }}</span>
      </p>
      <p class="dsay__summary">{{ block.summary }}</p>
      <p v-if="block.stale" class="dsay__hint">
        {{ block.reason || "展示的是上次结果" }}
      </p>

      <ul class="dsay__list">
        <li v-for="(node, idx) in nodes" :key="idx" class="dsay__row">
          <div class="dsay__head">
            <span class="dsay__industry">{{
              node.industry || "未命名行业"
            }}</span>
            <span v-if="node.action_tag" class="dsay__tag">
              {{ node.action_tag }}
            </span>
            <span class="dsay__label" :class="labelClass(node.label)">
              {{ node.label }}
            </span>
          </div>

          <blockquote v-if="node.quote" class="dsay__quote">
            「{{ node.quote }}」
            <span class="dsay__match">命中：{{ node.quote_matched }}</span>
          </blockquote>
          <p v-else class="dsay__hint">{{ node.quote_reason }}</p>

          <p v-if="node.statement" class="dsay__statement">
            上游摘要（{{ node.statement_verbatim ? "原文原句" : "改写" }}）：
            {{ node.statement }}
          </p>
        </li>
      </ul>

      <p class="dsay__foot">
        {{ block.basis
        }}<template v-if="block.source_note">
          · {{ block.source_note }}</template
        >
      </p>
    </template>

    <p v-else class="dsay__hint">{{ block.reason || "暂无说与做对照" }}</p>
  </section>
</template>

<style lang="scss" scoped>
@use "../mgr-base";

.dsay {
  padding: var(--space-4);
  margin-top: var(--space-5);
  background: var(--bg-subtle, var(--bg-card));
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.dsay__head-row {
  display: flex;
  gap: var(--space-2);
  align-items: center;
  margin-bottom: var(--space-1);
}

.dsay__title {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.dsay__lead {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-2);
  align-items: baseline;
  margin: 0;
}

.dsay__period {
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dsay__summary {
  margin: var(--space-1) 0 0;
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dsay__list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: 0;
  margin: var(--space-3) 0 0;
  list-style: none;
}

.dsay__row {
  padding: var(--space-3);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.dsay__head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;
}

.dsay__industry {
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.dsay__tag {
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dsay__label {
  padding: 0 var(--space-2);
  font-size: var(--text-small);
  line-height: 20px;
  border-radius: var(--radius-pill);
}

.dsay__label.is-consistent {
  color: var(--color-rise-ink);
  background: var(--brand-100);
}

.dsay__label.is-drift {
  color: var(--color-fall-ink);
  background: var(--brand-100);
}

.dsay__label.is-unknown {
  color: var(--text-tertiary-ink);
  background: var(--brand-100);
}

.dsay__quote {
  padding: 0 0 0 var(--space-2);
  margin: var(--space-2) 0 0;
  font-size: var(--text-small);
  line-height: 1.6;
  color: var(--text-secondary);
  border-left: 2px solid var(--border-light);
}

.dsay__match {
  margin-left: var(--space-1);
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dsay__statement,
.dsay__hint,
.dsay__foot {
  margin: var(--space-1) 0 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dsay__foot {
  margin-top: var(--space-3);
}
</style>
