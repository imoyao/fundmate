<!-- frontend/src/views/asset/investment/import/components/FundMatchDrawer.vue -->
<template>
  <el-drawer
    :model-value="visible"
    title="匹配基金代码"
    size="540px"
    direction="rtl"
    destroy-on-close
    @update:model-value="$emit('update:modelValue', $event)"
  >
    <div class="fund-match-body">
      <p class="match-desc">
        以下基金缺少代码，请根据名称搜索匹配。选中后将自动应用到所有同名记录。
      </p>

      <div v-for="item in missingFundNames" :key="item.name" class="match-card">
        <div class="match-card-header">
          <span class="match-fund-name">{{ item.name }}</span>
          <el-tag size="small" type="info">{{ item.count }} 条记录</el-tag>
        </div>

        <!-- 未匹配状态：显示搜索框 -->
        <div v-if="!matchedMap[item.name]" class="match-row">
          <el-select
            :model-value="searchInputs[item.name] || ''"
            filterable
            remote
            reserve-keyword
            placeholder="输入代码或名称搜索"
            :remote-method="(keyword: string) => searchFund(keyword, item.name)"
            :loading="searchLoading[item.name]"
            default-first-option
            class="match-select"
          >
            <!-- 不能只靠 el-select 的 change：用户直接搜代码时，关键字与选项
                 value 相同，change 不会触发，选了跟没选一样（#3614）。 -->
            <el-option
              v-for="fund in searchResults[item.name] || []"
              :key="fund.code"
              :label="`${fund.name} (${fund.code})`"
              :value="fund.code"
              @click="applyMatch(item.name, fund.code)"
            />
          </el-select>
        </div>

        <!-- 已匹配状态：显示结果和清除按钮 -->
        <div v-else class="match-row matched">
          <div class="matched-info">
            <IconifyIconOffline
              icon="ep:circle-check-filled"
              class="matched-icon"
            />
            <span>{{ matchedMap[item.name].code }}</span>
            <span class="matched-name">{{ matchedMap[item.name].name }}</span>
          </div>
          <el-button
            type="danger"
            text
            size="small"
            @click="clearMatch(item.name)"
          >
            <IconifyIconOffline icon="ep:delete" class="mr-1" />
            清除选择
          </el-button>
        </div>
      </div>

      <div v-if="allMatched" class="all-matched-tip">
        <SoftBanner variant="success" icon="ep:circle-check-filled" dense>
          所有基金已匹配完成
        </SoftBanner>
      </div>
    </div>
  </el-drawer>
</template>

<script setup lang="ts">
import { ref, reactive, computed, watch } from "vue";
import { ElMessage } from "element-plus";
import { IconifyIconOffline } from "@/components/ReIcon";
import SoftBanner from "@/components/SoftBanner/index.vue";
import { searchFunds } from "@/api/funds";
import type { FundSearchItem } from "@/api/funds";
import { fillNavForRows, setRowsCode } from "../composables/codeBinding";
import { isMissingCode } from "../composables/previewPredicates";
import type { PreviewRow } from "../composables/previewRow";

interface MissingItem {
  name: string;
  count: number;
}

const props = defineProps<{
  visible: boolean;
  missingFundNames: MissingItem[];
  previewData: PreviewRow[];
}>();

const emit = defineEmits<{
  "update:modelValue": [value: boolean];
  "match-complete": [];
}>();

// 搜索状态
const searchResults = reactive<Record<string, FundSearchItem[]>>({});
const searchLoading = reactive<Record<string, boolean>>({});
const searchInputs = reactive<Record<string, string>>({});

// 已匹配状态: { 基金名称 → 匹配到的基金对象 }
const matchedMap = reactive<
  Record<string, { code: string; name: string } | null>
>({});

const allMatched = computed(() => {
  if (!props.missingFundNames.length) return false;
  return props.missingFundNames.every(item => matchedMap[item.name]);
});

// 使用 computed 双向绑定
const drawerVisible = computed({
  get: () => props.visible,
  set: val => emit("update:modelValue", val)
});

// 搜索基金
async function searchFund(keyword: string, fundName: string) {
  searchInputs[fundName] = keyword;
  if (!keyword || keyword.length < 1) {
    searchResults[fundName] = [];
    return;
  }
  searchLoading[fundName] = true;
  try {
    const res = await searchFunds(keyword);
    searchResults[fundName] = res?.data ?? [];
  } catch {
    searchResults[fundName] = [];
  } finally {
    searchLoading[fundName] = false;
  }
}

// 应用匹配
async function applyMatch(fundName: string, code: string) {
  const selected = (searchResults[fundName] || []).find(f => f.code === code);
  if (!selected) return;

  // 1. 收集同名缺码行；写码与作废指纹走同一实现（见 codeBinding.ts）
  const matchedRows = props.previewData.filter(
    row => row.name === fundName && isMissingCode(row)
  );
  setRowsCode(matchedRows, code);

  // 2. 先落「已匹配」态并刷新向导。净值回填走网络（JSONP），弱网下可能挂很久；
  //    若把成功态压在 await 后面，用户点完选项只会看到输入框变了、卡片没反应。
  matchedMap[fundName] = { code: selected.code, name: selected.name };
  ElMessage.success(
    `已为「${fundName}」匹配 ${selected.code}，应用 ${matchedRows.length} 条`
  );
  emit("match-complete");

  // 3. 净值 / 份额回填是后续补强：写完再刷一次向导，让依赖价格的行回到可勾选态。
  void fillNavForRows(matchedRows).then(() => emit("match-complete"));

  // 检查是否所有缺失基金都已匹配，如果是则自动关闭抽屉
  if (props.missingFundNames.every(item => matchedMap[item.name])) {
    ElMessage.success("所有基金已匹配完成，抽屉即将关闭");
    setTimeout(() => {
      drawerVisible.value = false;
    }, 800);
  }
}
// 清除匹配
function clearMatch(fundName: string) {
  // 只撤本抽屉刚写进去的那个代码：同名行里原本就带码的（用户手工补过、
  // 或券商本来就给了代码）不属于本次匹配，一并清掉会静默改坏身份键。
  const assigned = matchedMap[fundName]?.code;
  // 清码同样改了身份键：若这张已被前一次补码标记过，标记必须留着——
  // 否则「补了又清」会让行回到「旧 hash 看起来仍然有效」的假象（见 codeBinding.ts）
  setRowsCode(
    props.previewData.filter(
      row => row.name === fundName && assigned && row.symbol === assigned
    ),
    ""
  );
  delete matchedMap[fundName];
  searchInputs[fundName] = fundName;
  ElMessage.info(`已清除「${fundName}」的匹配`);
  emit("match-complete");
}

// 打开抽屉时初始化：预填搜索框、清空旧状态
watch(
  () => props.visible,
  val => {
    if (val) {
      // 重置搜索状态
      Object.keys(searchResults).forEach(k => delete searchResults[k]);
      Object.keys(searchLoading).forEach(k => delete searchLoading[k]);
      Object.keys(matchedMap).forEach(k => delete matchedMap[k]);

      // 预填搜索框
      props.missingFundNames.forEach(item => {
        searchInputs[item.name] = item.name;
      });
    }
  }
);

watch(allMatched, val => {
  if (val) {
    ElMessage.success("所有基金已匹配完成");
    // 稍微延迟后关闭，让用户看到所有卡片都已完成
    setTimeout(() => {
      drawerVisible.value = false;
    }, 800);
  }
});
</script>

<style scoped>
.fund-match-body {
  padding: 0 4px;
}

.match-desc {
  margin-bottom: 20px;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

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

.match-select {
  width: 100%;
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
  font-size: var(--text-label);
  color: var(--text-primary);
}

.matched-icon {
  font-size: var(--text-body);
  color: var(--color-success-ink);
}

.matched-name {
  color: var(--text-secondary);
}

.all-matched-tip {
  margin-top: 12px;
}
</style>
