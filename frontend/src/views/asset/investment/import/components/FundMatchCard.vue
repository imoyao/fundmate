<!-- frontend/src/views/asset/investment/import/components/FundMatchCard.vue -->
<template>
  <div class="match-card">
    <div class="match-card-header">
      <span class="match-fund-name">{{ card.name }}</span>
      <el-tag v-if="card.matched" size="small" type="success">
        已应用 {{ card.matched.applied }} 条
      </el-tag>
      <el-tag v-else size="small" type="info"> {{ card.count }} 条记录 </el-tag>
    </div>

    <!-- 手填态：搜不到的产品（银行理财 / 养老保障 / 私募）唯一的出口；
         #3647 起兼作「记为投顾组合」输入态，占位 / 校验 / 文案随 manualMode 切换 -->
    <div v-if="card.manualOpen" class="match-row">
      <el-input
        v-model="manualCode"
        :placeholder="manualPlaceholder"
        :maxlength="manualMaxLen"
        clearable
        class="match-input"
        @keyup.enter="emit('confirm-manual')"
      />
      <el-button type="primary" @click="emit('confirm-manual')">
        {{ isPortfolioMode ? "记为组合" : "填入" }}
      </el-button>
      <el-button text @click="emit('cancel-manual')"> 取消 </el-button>
    </div>
    <p v-if="card.manualOpen" class="match-manual-hint">
      {{ manualHint }}
    </p>

    <!-- 未匹配状态：显示搜索框（「换一个」时也走这里，但旧码保留在 matchedMap 里） -->
    <template v-else-if="!card.matched || card.rebinding">
      <div class="match-row">
        <el-select
          :model-value="card.keyword"
          filterable
          remote
          reserve-keyword
          :placeholder="MATCH_SEARCH_PLACEHOLDER"
          :remote-method="onSearch"
          :loading="card.loading"
          default-first-option
          class="match-select"
        >
          <!-- 不能只靠 el-select 的 change：用户直接搜代码时，关键字与选项
               value 相同，change 不会触发，选了跟没选一样（#3614）。 -->
          <el-option
            v-for="fund in card.results"
            :key="`${fund.asset_type}:${fund.code}`"
            :label="`${fund.name} (${fund.code})${
              fund.asset_type === 'bank_wealth'
                ? ' · 银行理财'
                : fund.asset_type === 'portfolio'
                  ? ' · 投顾组合'
                  : ''
            }`"
            :value="fund.code"
            @click="emit('apply', fund.code)"
          >
            <!-- 代码前置 + 份额类别单独成 chip：A/C 类名称往往只差最后一个字，
                 并排的纯文本名称是「点错」的主要来源（#3625） -->
            <div class="match-opt">
              <span class="match-opt-code">{{ fund.code }}</span>
              <span class="match-opt-name">{{ fund.name }}</span>
              <span v-if="shareClassOf(fund.name)" class="match-opt-class">
                {{ shareClassOf(fund.name) }}类
              </span>
              <span
                v-if="fund.asset_type === 'portfolio'"
                class="match-opt-class"
              >
                投顾组合
              </span>
              <span
                v-else-if="fund.asset_type === 'bank_wealth'"
                class="match-opt-class"
              >
                银行理财
              </span>
              <!-- #3643 后续：候选来自名称记忆（系统按上次确认过的映射补上），
                   成功态 chip 表明这是自动匹配结果而非用户输入 -->
              <span
                v-if="fund.extra?.alias"
                class="match-opt-class match-opt-alias"
              >
                曾自动匹配
              </span>
              <!-- 名称猜测（按名称相似度推测）：只在置信够高时提示「建议」，
                   且**仍需用户点选**——猜测值绝不自动落库（owner 2026-12-18 裁定） -->
              <span
                v-else-if="fund.extra?.guess === 'suggest'"
                class="match-opt-class match-opt-guess"
              >
                建议
              </span>
            </div>
          </el-option>
        </el-select>
      </div>
      <!-- 搜过且 0 条才提示：静默空结果会被读成「搜索坏了 / 系统支持这类产品」 -->
      <p v-if="showNoMatch" class="match-no-result">
        {{ NO_MATCH_HINT_TEXT }}
      </p>
      <div class="manual-entry-row">
        <el-button text class="manual-entry" @click="emit('open-manual')">
          <IconifyIconOffline icon="ep:edit-pen" class="mr-1" />
          {{ MANUAL_ENTRY_TEXT }}
        </el-button>
        <!-- #3647：理财通「一起投」这类组合不在任何名录里，第二个出口 -->
        <el-button text class="manual-entry" @click="emit('open-portfolio')">
          <IconifyIconOffline icon="ep:coin" class="mr-1" />
          {{ PORTFOLIO_ENTRY_TEXT }}
        </el-button>
      </div>
    </template>

    <!-- 已匹配状态：显示结果，并保留「换一个 / 撤回」——
         匹配后卡片不会消失，否则点错 A/C 类就再也改不回来（#3625） -->
    <div v-else class="match-row matched">
      <div class="matched-info">
        <IconifyIconOffline
          icon="ep:circle-check-filled"
          class="matched-icon"
        />
        <span class="matched-code">{{ card.matched.code }}</span>
        <span class="matched-name">{{ card.matched.name }}</span>
        <span
          v-if="card.matched.portfolio"
          class="match-opt-class match-opt-portfolio"
          title="投顾组合按余额记账：买入累加市值、卖出扣减市值"
        >
          组合
        </span>
        <span
          v-if="card.matched.manual"
          class="match-opt-class"
          title="手填代码，未经名录校验"
        >
          手填
        </span>
        <span
          v-else-if="shareClassOf(card.matched.name)"
          class="match-opt-class"
        >
          {{ shareClassOf(card.matched.name) }}类
        </span>
      </div>
      <div class="matched-actions">
        <el-button text @click="emit('rebind')">换一个</el-button>
        <el-button type="danger" text @click="emit('clear')">
          <IconifyIconOffline icon="ep:refresh-left" class="mr-1" />
          撤回
        </el-button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";

import { IconifyIconOffline } from "@/components/ReIcon";

import type { MatchCardView } from "../composables/useFundMatchDrawer";
import {
  MANUAL_CODE_MAX,
  MANUAL_ENTRY_TEXT,
  MANUAL_HINT_TEXT,
  MANUAL_INPUT_PLACEHOLDER,
  MATCH_SEARCH_PLACEHOLDER,
  NO_MATCH_HINT_TEXT,
  PORTFOLIO_CODE_MAX,
  PORTFOLIO_ENTRY_TEXT,
  PORTFOLIO_HINT_TEXT,
  PORTFOLIO_INPUT_PLACEHOLDER,
  shareClassOf,
  shouldShowNoMatchHint
} from "../composables/matchHints";

const props = defineProps<{ card: MatchCardView }>();

const emit = defineEmits<{
  search: [keyword: string];
  apply: [code: string];
  rebind: [];
  clear: [];
  "open-manual": [];
  "open-portfolio": [];
  "cancel-manual": [];
  "confirm-manual": [];
  "update:manualCode": [value: string];
}>();

const manualCode = computed({
  get: () => props.card.manualCode,
  set: value => emit("update:manualCode", value)
});

const isPortfolioMode = computed(() => props.card.manualMode === "portfolio");

const manualPlaceholder = computed(() =>
  isPortfolioMode.value ? PORTFOLIO_INPUT_PLACEHOLDER : MANUAL_INPUT_PLACEHOLDER
);

const manualHint = computed(() =>
  isPortfolioMode.value ? PORTFOLIO_HINT_TEXT : MANUAL_HINT_TEXT
);

const manualMaxLen = computed(() =>
  isPortfolioMode.value ? PORTFOLIO_CODE_MAX : MANUAL_CODE_MAX
);

const showNoMatch = computed(() => {
  // 手填态下不再喊「未搜到」：用户已经走到出口，提示只会变成噪音
  if (props.card.manualOpen) return false;
  return shouldShowNoMatchHint(props.card.results, props.card.searched);
});

function onSearch(keyword: string) {
  emit("search", keyword);
}
</script>

<style scoped>
.match-card {
  padding: 16px;
  margin-bottom: 14px;
  background: var(--bg-card);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-panel);
}

.match-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.match-fund-name {
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-primary);
}

.match-row {
  display: flex;
  gap: 10px;
  align-items: center;
}

.match-select,
.match-input {
  flex: 1;
  min-width: 0;
}

/* 「搜过且 0 条」：用警示色，与「搜索框还有候选」区分开 */
.match-no-result {
  margin: 8px 2px 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--el-color-warning);
}

/* 手填入口：常驻在搜索框下方右对齐，不抢主操作（搜索）的注意力 */
.manual-entry-row {
  display: flex;
  justify-content: flex-end;
  margin-top: 6px;
}

.manual-entry {
  padding: 0 2px;
  color: var(--text-secondary);
}

.manual-entry:hover {
  color: var(--el-color-primary);
}

.match-manual-hint {
  margin: 8px 2px 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.matched {
  justify-content: space-between;
  padding: 8px 12px;
  background: var(--bg-muted);
  border-radius: var(--radius-sm);
}

.matched-info {
  display: flex;
  gap: 8px;
  align-items: center;
  min-width: 0;
  font-size: var(--text-label);
  color: var(--text-primary);
}

.matched-icon {
  flex: none;
  font-size: var(--text-body);
  color: var(--color-success-ink);
}

.matched-name {
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--text-secondary);
  white-space: nowrap;
}

.matched-code {
  flex: none;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.matched-actions {
  display: flex;
  flex: none;
  gap: 4px;
  align-items: center;
}

/* 候选行：代码前置 + 名称 + 份额类别，靠三列对齐让 A/C 类一眼可分 */
.match-opt {
  display: flex;
  gap: 8px;
  align-items: center;
  min-width: 0;
}

.match-opt-code {
  flex: none;
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

.match-opt-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.match-opt-class {
  flex: none;
  padding: 0 6px;
  font-size: var(--text-label);
  line-height: 18px;
  color: var(--text-secondary);
  background: var(--bg-subtle);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-xs);
}

/* #3643 后续「曾自动匹配」chip：成功色（与系统自动匹配补码同一语义，区别于份额/渠道的中性 chip） */
.match-opt-alias {
  color: var(--color-success-ink);
  background: var(--color-success-20);
  border-color: var(--color-success-20);
}

/* 名称猜测的「建议」chip：用品牌墨色而非成功色——它不是「已经匹配好了」，
   只是「可能是这只」，配色必须与成功态区分开，避免用户误以为已经补过码。 */
.match-opt-guess {
  color: var(--brand-ink);
  background: var(--bg-subtle);
}

/* #3647「组合」chip：成功色文字 + 中性底，提示这是余额记账品类 */
.match-opt-portfolio {
  color: var(--color-success-ink);
  background: var(--bg-subtle);
}
</style>
