<script setup lang="ts">
import { computed } from "vue";
import BasisTip from "@/components/BasisTip/index.vue";
import type {
  ManagerSayDoBlock,
  ManagerSayDoNode
} from "@/api/products/managerDeep";
import { plainBasisText } from "../deepModel";

/**
 * 「说与做」对照（P2，#4037）：最新季报原文可阅读 + 逐行业「观点 / 持仓」左右对照。
 *
 * ## 为什么不展示上游改写摘要
 *
 * 上游 `manager_view` 是对季报「小作文」的改写摘要，实测不是原文子串；把它夹在引句旁
 * 既无法复核，又让同一件事说两遍。这里只用 `quote`（原文可定位的原句）作「观点」，
 * 用 `industries`（持仓占比与增减）作「持仓」，两栏对照直接给出温差证据。
 *
 * ## 原文与出处
 *
 * `report_content` 随同一份 MCP 响应落在快照里，点开即可阅读本期季报；
 * 强制出处标注由主组件页尾统一输出，本块不重复。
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

const basisTip = computed(() => plainBasisText(props.block?.basis));

/** 持仓侧事实：行业 · 占净值 · 增减，全部来自上游结构化字段 */
const holdingText = (node: ManagerSayDoNode): string => {
  const rows = (node.industries || []).filter(
    i => i.name || i.ratio_in_nv != null
  );
  if (!rows.length) return "上游未提供该行业的持仓明细";
  return rows
    .map(i =>
      [
        i.name,
        i.ratio_in_nv == null ? "" : `占净值 ${i.ratio_in_nv}%`,
        i.change_label
      ]
        .filter(Boolean)
        .join(" · ")
    )
    .join("；");
};
</script>

<template>
  <section v-if="block" class="dsay">
    <div class="dsay__head-row">
      <h4 class="dsay__title">说与做</h4>
      <BasisTip :text="basisTip" aria-label="说与做对照口径说明" />
      <span class="dsay__label" :class="labelClass(block.label)">
        {{ block.label }}
      </span>
    </div>

    <template v-if="block.available">
      <p v-if="periodText" class="dsay__period">{{ periodText }}</p>
      <p v-if="block.stale" class="dsay__hint">
        {{ block.reason || "展示的是上次结果" }}
      </p>

      <details v-if="block.report_content" class="dsay__report">
        <summary>阅读{{ block.report_type || "" }}原文</summary>
        <div class="dsay__report-body">{{ block.report_content }}</div>
      </details>

      <ul class="dsay__list">
        <li v-for="(node, idx) in nodes" :key="idx" class="dsay__row">
          <div class="dsay__head">
            <span class="dsay__industry">{{
              node.industry || "未命名行业"
            }}</span>
            <span class="dsay__label" :class="labelClass(node.label)">
              {{ node.label }}
            </span>
          </div>

          <div class="dsay__compare">
            <div class="dsay__col">
              <span class="dsay__col-title">
                <i class="dsay__dot dsay__dot--say" />观点
              </span>
              <blockquote v-if="node.quote" class="dsay__quote">
                「{{ node.quote }}」
                <span v-if="node.quote_matched" class="dsay__match">
                  {{ node.quote_matched }}
                </span>
              </blockquote>
              <p v-else class="dsay__hint">{{ node.quote_reason }}</p>
            </div>

            <span class="dsay__vs" aria-hidden="true">VS</span>

            <div class="dsay__col">
              <span class="dsay__col-title">
                <i class="dsay__dot dsay__dot--do" />持仓
              </span>
              <p class="dsay__holding">{{ holdingText(node) }}</p>
              <p v-if="node.action_tag" class="dsay__tag">
                {{ node.action_tag }}
              </p>
            </div>
          </div>
        </li>
      </ul>
    </template>

    <p v-else class="dsay__hint">{{ block.reason || "暂无说与做对照" }}</p>
  </section>
</template>

<style lang="scss" scoped>
@use "../mgr-base";
@use "@/style/breakpoints" as bp;

.dsay {
  padding: var(--space-4);
  margin-top: var(--space-5);
  background: var(--bg-subtle, var(--bg-card));
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.dsay__head-row {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-2);
  align-items: center;
  margin-bottom: var(--space-1);
}

.dsay__title {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
}

.dsay__period,
.dsay__hint,
.dsay__tag {
  margin: 0;
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dsay__report {
  margin-top: var(--space-2);
  font-size: var(--text-small);
  color: var(--text-secondary);
}

.dsay__report summary {
  color: var(--brand-ink);
  cursor: pointer;
}

.dsay__report-body {
  max-height: 360px;
  padding: var(--space-3);
  margin-top: var(--space-2);
  overflow-y: auto;
  line-height: 1.7;
  white-space: pre-wrap;
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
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
  margin-bottom: var(--space-2);
}

.dsay__industry {
  font-size: var(--text-label);
  font-weight: 600;
  color: var(--text-primary);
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

.dsay__compare {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
  gap: var(--space-3);
  align-items: start;
}

.dsay__col-title {
  display: inline-flex;
  gap: var(--space-1);
  align-items: center;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-secondary);
}

.dsay__dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

.dsay__dot--say {
  background: var(--brand-700);
}

.dsay__dot--do {
  background: var(--text-primary);
}

.dsay__quote {
  padding: 0 0 0 var(--space-2);
  margin: var(--space-1) 0 0;
  font-size: var(--text-small);
  line-height: 1.6;
  color: var(--text-secondary);
  border-left: 2px solid color-mix(in srgb, var(--brand-700) 45%, transparent);
}

.dsay__match {
  margin-left: var(--space-1);
  font-size: var(--text-small);
  color: var(--text-tertiary-ink);
}

.dsay__holding {
  margin: var(--space-1) 0 0;
  font-size: var(--text-small);
  line-height: 1.6;
  color: var(--text-secondary);
}

.dsay__tag {
  margin-top: var(--space-1);
}

.dsay__vs {
  align-self: center;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-tertiary-ink);
}

@include bp.below("sm") {
  .dsay__compare {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-2);
  }

  .dsay__vs {
    display: none;
  }
}
</style>
