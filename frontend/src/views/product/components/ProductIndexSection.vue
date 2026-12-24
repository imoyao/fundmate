<script setup lang="ts">
import { computed, ref, watch } from "vue";
import CardBlock from "@/components/CardBlock/index.vue";
import SectionHeader from "@/components/SectionHeader/index.vue";
import { getIndexProfile, type IndexProfileResult } from "@/api/products";
import ProductIndexReturns from "./ProductIndexReturns.vue";
import ProductIndexSignals from "./ProductIndexSignals.vue";
import ProductIndexWeights from "./ProductIndexWeights.vue";

/**
 * 详情页「指数资料与估值」区块（#2028 · 设计 §6 品类矩阵二期）。
 *
 * ## 取数
 *
 * `GET /api/products/index-profile/`（本卡新增）一次返回：名录资料（名称 / 发布机构）
 * + 估值（PE / 股息率）+ PE 历史分位。估值优先中证官方（最新一期），官方整块缺失的
 * 主题/行业指数回落本地 Wind 缓存（#3804，口径与来源见返回的 `valuation_metric`）；
 * 分位随之切换口径（官方行 = 乐咕月频窗口现算，Wind 行 = 上游算好的 PE 分位）。
 * 此前指数三张表（`index_catalog` / `index_valuations` /
 * `index_valuation_baselines`）**都没有 API 出口**，详情页只有 3 个数字的薄页。
 *
 * ## 分位的语义边界（勿混）
 *
 * - `pe_percentile === null` 意为「基线样本不足 1 年（<12 点）或该指数乐咕无覆盖」，
 *   **不是**「分位为 0」——两者语义相反。前端显示「—」并附说明，不显示 0%；
 * - 分位口径由后端给（`percentile_metric`）：官方行是乐咕滚动市盈率（与 PE 绝对值
 *   **不同源**），Wind 行是上游 PE 分位；脚注必须同时给出口径名与日期，避免用户拿
 *   PE 绝对值去核对分位（对不上是预期）；
 * - 股息率分位本期**恒为 null**（乐咕无股息率序列，自建日频积累未满 1 年），
 *   不显示占位。
 *
 * ## 降级（设计 §6 诚实降级）
 *
 * 缺官方估值文件的指数（中证只给自有/合作指数发 indicator 文件）：先看本地 Wind 缓存，
 * 仍无数据才逐项降级「—」，名录资料照常展示；整卡不因估值缺失而消失。
 * **0 不是数据**：Wind 对没有 PE 的指数回 0（实测 931151 光伏产业），后端按缺失处理，
 * 前端只可能拿到 null → 「—」，不会渲染成「市盈率 0」。
 *
 * `description`（指数简介）来自中证官网 index-basic-info（后端按需抓+进程内缓存）：
 * `null` = 官网未收录（399 系等）或抓取失败——散文不是指标，**整段隐藏**而不显示「—」。
 *
 * #2278 扩展：同一份 index-basic-info 顺带取快照字段（发布日期 / 样本数 / 加权方式 /
 * 币种）并入上方事实格，逐字段降级「—」；卡内追加两个子区块——阶段性收益
 * （ProductIndexReturns）与十大权重（ProductIndexWeights），各自取数、独立降级，
 * 仅在名录资料就绪后挂载（避免名录外代码白打外部接口）。
 */
const props = defineProps<{
  /** 指数代码（裸 6 位码或带前缀形态，后端归一） */
  symbol: string;
}>();

const DASH = "—";

const loading = ref(false);
const failed = ref(false);
const profile = ref<IndexProfileResult | null>(null);

/** 分位展示文本：null 是「样本不足」不是 0，必须区分 */
const percentileText = computed(() => {
  const p = profile.value?.pe_percentile;
  return p == null ? DASH : `${p.toFixed(0)}%`;
});

/** 分位语言化解读（近似三档，避免精确分档显得比数据更确定） */
const percentileHint = computed(() => {
  const p = profile.value?.pe_percentile;
  if (p == null) return "";
  if (p >= 70) return "处于近 5 年高位";
  if (p <= 30) return "处于近 5 年低位";
  return "处于近 5 年中位区间";
});

const footnotes = computed(() => {
  const p = profile.value;
  if (!p) return [];
  const notes: string[] = [];
  if (p.pe_percentile != null) {
    let note = `分位口径：${p.percentile_metric || "滚动市盈率"}`;
    if (p.percentile_date) note += `，基线截至 ${p.percentile_date}`;
    notes.push(note);
  }
  if (p.valuation_date) {
    notes.push(
      `估值数据截至 ${p.valuation_date}（${p.valuation_metric || "中证指数官方口径"}）`
    );
  }
  return notes;
});

async function load() {
  if (!props.symbol) return;
  loading.value = true;
  failed.value = false;
  profile.value = null;
  try {
    const res = await getIndexProfile(props.symbol);
    profile.value = res.data;
  } catch {
    // 未收录 / 网络异常：整块降级为空态，不影响详情页其余区块
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

watch(() => props.symbol, load, { immediate: true });
</script>

<template>
  <CardBlock class="index-section">
    <SectionHeader title="指数资料" />

    <p v-if="loading" class="index-section__hint">正在读取指数资料…</p>

    <p v-else-if="failed || !profile" class="index-section__hint">
      暂无可展示的指数资料
    </p>

    <template v-else>
      <!-- 身份归页头（#2107 / 设计 §7.8）：指数名称与 headerTitle 同源，
           正文再摆一格「指数名称 {{ profile.name }}」就是同一值说两次，删。
           发布机构是细粒度属性，与页头品类不同值，保留。 -->
      <dl class="facts-grid">
        <div class="facts-grid__cell">
          <dt class="facts-grid__label">发布机构</dt>
          <dd class="facts-grid__value">
            {{ profile.publisher_label || DASH }}
          </dd>
        </div>
        <div class="facts-grid__cell">
          <dt class="facts-grid__label">市盈率 PE</dt>
          <dd class="facts-grid__value">
            <template v-if="profile.pe != null">
              {{ profile.pe.toFixed(2) }}
            </template>
            <template v-else>{{ DASH }}</template>
          </dd>
        </div>
        <div class="facts-grid__cell">
          <dt class="facts-grid__label">股息率</dt>
          <dd class="facts-grid__value">
            <template v-if="profile.dividend_yield != null">
              {{ profile.dividend_yield.toFixed(2) }}%
            </template>
            <template v-else>{{ DASH }}</template>
          </dd>
        </div>
        <div class="facts-grid__cell">
          <dt class="facts-grid__label">PE 历史分位</dt>
          <dd class="facts-grid__value facts-grid__value--strong">
            {{ percentileText }}
            <span v-if="percentileHint" class="index-section__sub">
              {{ percentileHint }}
            </span>
          </dd>
        </div>
        <!-- 快照字段（#2278，来自中证官网 index-basic-info 同一请求）：逐字段降级「—」 -->
        <div class="facts-grid__cell">
          <dt class="facts-grid__label">发布日期</dt>
          <dd class="facts-grid__value">
            {{ profile.publish_date || DASH }}
          </dd>
        </div>
        <div class="facts-grid__cell">
          <dt class="facts-grid__label">样本数</dt>
          <dd class="facts-grid__value">
            {{ profile.cons_number != null ? profile.cons_number : DASH }}
          </dd>
        </div>
        <div class="facts-grid__cell">
          <dt class="facts-grid__label">加权方式</dt>
          <dd class="facts-grid__value">
            {{ profile.weighting_type || DASH }}
          </dd>
        </div>
        <div class="facts-grid__cell">
          <dt class="facts-grid__label">币种</dt>
          <dd class="facts-grid__value">
            {{ profile.currency || DASH }}
          </dd>
        </div>
      </dl>

      <!-- 指数简介（中证官网原文）：散文段落，无简介时整段隐藏而非占位 -->
      <p v-if="profile.description" class="index-section__desc">
        {{ profile.description }}
      </p>

      <!-- 阶段性收益 + 十大权重（#2278）：子组件各自取数、独立降级，
           仅在名录资料就绪后挂载，避免名录外的代码白打外部接口 -->
      <ProductIndexReturns v-if="profile" :symbol="symbol" />
      <!-- 衍生信号（#1944）：ERP 股债性价比 + 估值分位定投回测 + 回撤位置。
           与上面两块同时挂载（同样在名录资料就绪后），各自取数、独立降级。 -->
      <ProductIndexSignals v-if="profile" :symbol="symbol" />
      <ProductIndexWeights v-if="profile" :symbol="symbol" />

      <!-- 样本不足的定调说明：比一排「—」更诚实（告诉用户为什么没有，而不是假装没数据） -->
      <p
        v-if="profile.pe_percentile == null"
        class="section-footnote section-footnote--spaced"
      >
        该指数暂无足够历史样本计算分位（基线需 ≥1
        年月频数据），估值绝对值仍可参考。
      </p>

      <p
        v-for="note in footnotes"
        :key="note"
        class="section-footnote section-footnote--spaced"
      >
        {{ note }}
      </p>
    </template>
  </CardBlock>
</template>

<style scoped>
.index-section__hint {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.index-section__sub {
  font-size: var(--text-label);
  font-weight: 400;
  color: var(--text-tertiary-ink);
}

.index-section__desc {
  margin: var(--space-3) 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

/* 「样本不足」定调说明与脚注同属脚注族，已迁至共享类 .section-footnote--spaced
   （#2320）。原脚注为 space-2，随口径统一为 space-3。 */
</style>
