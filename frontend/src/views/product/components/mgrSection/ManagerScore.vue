<script setup lang="ts">
import { computed, ref, watch } from "vue";
import {
  getManagerScore,
  type HtbrScorePayload,
  type ManagerScoreSource,
  type TtfundPayload
} from "@/api/products";
import ManagerScoreRadar from "./ManagerScoreRadar.vue";
import ManagerScoreTtfund from "./ManagerScoreTtfund.vue";
import { connectPath, MANAGER_SCORE_TIP } from "./mgrModel";

/**
 * 经理透视区块（2026-12-22 · 详情页「投资档案」内）。
 *
 * ## 单列流，不做 Tab 切换
 *
 * 用户走查反馈「切 Tab 用户根本不会点」——故「经理评分」与「画像」同时展示。
 * 2026-12-22 二次修订：原先两栏并列在宽屏下**左长右短**（评分约 700px、画像约
 * 380px），右侧下方空出一大片，看起来不平衡；拉高背景块或加间距只是把空白摊开。
 * 改为**单列流**：两块都占满宽度上下相接，「左右不平衡」这个问题在结构上消失。
 * 宽容器下各自内部再分栏（雷达 + 子弹图并排、业绩概览 + 风险表并排），
 * 判据是**容器宽度**（`@container mgr-score`，见子组件），不是视口宽度——
 * 区块嵌在详情页卡片里，两者并不等价。
 * - 上块「经理评分」= 华泰两张 KPI + 6 轴雷达 + 子弹图（通道：华泰柏瑞ETF，
 *   底层数据商：恒生聚源）；
 * - 下块「画像」= 天天基金业绩概览 + 1·3·5 年风险指标（档案 facts 与首屏重复，已删）。
 *
 * ## 数据通道：走用户自己的服务
 *
 * 用户**没连接**对应服务时，后端返回 `status='not_connected'` 且不给数据；只在
 * 那一栏给「去连接」入口，不显示分数、不显示假数据。两源都没连时整块降级成引导；
 * 接口本身失败（404 / 网络 / 后端未部署新端点）时**区块始终保留**，显示明确降级
 * 提示与「重试」入口——绝不因接口异常把整块 v-if 掉（用户走查反馈「区块都没了」）。
 *
 * ## 持久化与刷新
 *
 * 后端已把每次成功拉取的结果持久化（不过期），本组件默认只读快照；右上角「刷新」
 * 传 `refresh=1` 重拉一次（消耗用户额度，故不自动刷新）。
 *
 * 展示细节拆在两个子组件里（单文件 ≤ 400 行）：
 * - `ManagerScoreRadar.vue` —— 华泰 7 轴雷达图（顶点标百分位）+ 右侧名次条；
 * - `ManagerScoreTtfund.vue` —— 天天基金业绩概览 + 1·3·5 年风险指标表。
 */
const props = defineProps<{ mgrCode: string }>();

const loading = ref(false);
const refreshing = ref(false);
const failed = ref(false);
const sources = ref<ManagerScoreSource[]>([]);

const connectedSources = computed(() => sources.value.filter(s => s.connected));
const htbrSource = computed(
  () => sources.value.find(s => s.provider === "htbr") ?? null
);
const ttSource = computed(
  () => sources.value.find(s => s.provider === "ttfund") ?? null
);
const htbrPayload = computed<HtbrScorePayload | null>(() =>
  htbrSource.value?.status === "ok"
    ? (htbrSource.value.payload as HtbrScorePayload)
    : null
);
const ttPayload = computed<TtfundPayload | null>(() =>
  ttSource.value?.status === "ok"
    ? (ttSource.value.payload as TtfundPayload)
    : null
);

function needsConnect(src: ManagerScoreSource): boolean {
  return src.status === "not_connected" || src.status === "auth_required";
}

async function load(force = false) {
  if (!props.mgrCode) return;
  if (force) refreshing.value = true;
  else loading.value = true;
  try {
    const res = await getManagerScore({
      mgr_code: props.mgrCode,
      refresh: force
    });
    sources.value = res.data?.sources ?? [];
    failed.value = false;
  } catch {
    // 接口失败（404 / 网络 / 后端未部署）：保留区块，给出降级提示 + 重试入口。
    // 不再用 v-if 把整块藏掉——用户走查时「区块都没了」即源于此。
    if (!sources.value.length) failed.value = true;
  } finally {
    loading.value = false;
    refreshing.value = false;
  }
}

watch(
  () => props.mgrCode,
  () => {
    sources.value = [];
    failed.value = false;
    load();
  },
  { immediate: true }
);
</script>

<template>
  <section class="mgr-score">
    <div class="mgr-score__head">
      <h3 class="mgr-score__title">
        经理透视
        <el-tooltip
          :content="MANAGER_SCORE_TIP"
          placement="top"
          :trigger="['hover', 'focus']"
        >
          <span
            class="mgr-score__tip"
            tabindex="0"
            role="img"
            :aria-label="MANAGER_SCORE_TIP"
          >
            <IconifyIconOffline icon="ep:question-filled" />
          </span>
        </el-tooltip>
      </h3>
      <button
        v-if="connectedSources.length"
        type="button"
        class="mgr-score__refresh"
        :disabled="loading || refreshing"
        @click="load(true)"
      >
        {{ refreshing ? "刷新中…" : "刷新" }}
      </button>
    </div>

    <p v-if="loading" class="mgr-score__hint">正在读取经理评分…</p>

    <!-- 接口失败（404 / 网络）：区块保留，给明确提示 + 重试，不再整块消失 -->
    <div v-else-if="failed" class="mgr-score__gate">
      <p class="mgr-score__gate-text">评分数据暂时无法加载，请稍后重试。</p>
      <div class="mgr-score__gate-links">
        <button type="button" class="mgr-score__gate-link" @click="load()">
          重试
        </button>
      </div>
    </div>

    <!-- 一个源都没连接：降级为连接引导，不显示任何分数 -->
    <div v-else-if="!connectedSources.length" class="mgr-score__gate">
      <p class="mgr-score__gate-text">
        连接数据服务后可查看经理评分与画像（走你自己的额度）。
      </p>
      <div class="mgr-score__gate-links">
        <router-link
          v-for="s in sources"
          :key="s.provider"
          class="mgr-score__gate-link"
          :to="connectPath(s.connect_card)"
        >
          连接{{ s.label }}
        </router-link>
      </div>
    </div>

    <div v-else class="mgr-score__cols">
      <!-- 左栏：经理评分（华泰） -->
      <div class="mgr-score__col">
        <h4 class="mgr-score__col-title">经理评分</h4>
        <ManagerScoreRadar v-if="htbrPayload" :payload="htbrPayload" />
        <div v-else class="mgr-score__col-gate">
          <p class="mgr-score__col-hint">
            {{
              htbrSource?.connected
                ? htbrSource.message || "暂无该经理的评分数据"
                : "连接华泰经理评分后可查看（走你自己的额度）"
            }}
          </p>
          <router-link
            v-if="htbrSource && needsConnect(htbrSource)"
            class="mgr-score__state-link"
            :to="connectPath(htbrSource.connect_card)"
          >
            去连接
          </router-link>
        </div>
      </div>

      <!-- 右栏：画像（天天基金） -->
      <div class="mgr-score__col">
        <h4 class="mgr-score__col-title">画像</h4>
        <ManagerScoreTtfund v-if="ttPayload" :payload="ttPayload" />
        <div v-else class="mgr-score__col-gate">
          <p class="mgr-score__col-hint">
            {{
              ttSource?.connected
                ? ttSource.message || "暂无该经理的画像数据"
                : "连接天天基金后可查看业绩与风险画像（走你自己的额度）"
            }}
          </p>
          <router-link
            v-if="ttSource && needsConnect(ttSource)"
            class="mgr-score__state-link"
            :to="connectPath(ttSource.connect_card)"
          >
            去连接
          </router-link>
        </div>
      </div>
    </div>
  </section>
</template>

<style lang="scss" scoped>
.mgr-score {
  margin-top: var(--space-loose);

  &__head {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-3);
    align-items: center;
    margin-bottom: var(--space-3);
  }

  &__title {
    display: inline-flex;
    gap: var(--space-1);
    align-items: center;
    margin: 0;
    font-size: var(--text-small);
    font-weight: 600;
    color: var(--text-primary);
  }

  &__tip {
    display: inline-flex;
    align-items: center;
    font-size: var(--text-label);
    color: var(--text-tertiary-ink);
    cursor: help;
  }

  &__refresh {
    padding: 0 var(--space-2);
    margin-left: auto;
    font-size: var(--text-label);
    line-height: 22px;
    color: var(--brand-ink);
    cursor: pointer;
    background: var(--brand-100);
    border: 0;
    border-radius: var(--radius-pill);

    &:disabled {
      color: var(--text-tertiary-ink);
      cursor: default;
      background: var(--bg-muted);
    }

    &:focus-visible {
      outline: 2px solid var(--brand-700);
      outline-offset: 2px;
    }
  }

  &__hint,
  &__note {
    margin: var(--space-3) 0 0;
    font-size: var(--text-label);
    line-height: 1.6;
    color: var(--text-tertiary-ink);
  }

  &__note {
    color: var(--text-secondary);
  }

  &__gate {
    padding: var(--space-3) var(--space-4);
    background: var(--bg-soft);
    border-radius: var(--radius-md);
  }

  &__gate-text {
    margin: 0 0 var(--space-2);
    font-size: var(--text-label);
    line-height: 1.6;
    color: var(--text-secondary);
  }

  &__gate-links {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  &__gate-link,
  &__state-link {
    padding: 0 var(--space-2);
    font-size: var(--text-label);
    line-height: 22px;
    color: var(--brand-ink);
    text-decoration: none;
    background: var(--brand-100);
    border-radius: var(--radius-pill);

    &:hover {
      background: var(--brand-200, var(--brand-100));
    }

    &:focus-visible {
      outline: 2px solid var(--brand-700);
      outline-offset: 2px;
    }
  }

  &__state {
    margin: 0;
    font-size: var(--text-label);
    line-height: 1.6;
    color: var(--text-secondary);
  }

  &__cols {
    /* 单列流：评分与画像各占满宽、上下相接。宽容器下的内部分栏在子组件里
       用 `@container mgr-score` 处理，这里只负责「不要并排」。 */
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-4);

    /* 子组件的容器查询锚点：判据取本区块的实际可用宽度，而非视口宽度。 */
    container-name: mgr-score;
    container-type: inline-size;
  }

  &__col {
    min-width: 0;
    padding: var(--space-3) var(--space-4);
    background: var(--bg-soft);
    border-radius: var(--radius-md);
  }

  &__col-title {
    margin: 0 0 var(--space-3);
    font-size: var(--text-label);
    font-weight: 600;
    color: var(--text-primary);
  }

  &__col-gate {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: center;
    justify-content: space-between;
    min-height: 120px;
  }

  &__col-hint {
    flex: 1 1 200px;
    margin: 0;
    font-size: var(--text-label);
    line-height: 1.6;
    color: var(--text-secondary);
  }
}
</style>
