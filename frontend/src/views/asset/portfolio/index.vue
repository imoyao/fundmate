<!-- portfolio/index.vue -->
<template>
  <div
    class="portfolio-page p-4 md:p-6 min-h-full"
    :style="{ backgroundColor: 'var(--bg-page)' }"
  >
    <div class="mb-6 flex justify-between items-center">
      <div>
        <h2
          class="text-2xl font-bold"
          :style="{ color: 'var(--text-primary)' }"
        >
          投资组合
        </h2>
        <p class="text-sm mt-1" :style="{ color: 'var(--text-tertiary-ink)' }">
          管理你的投资策略组合，关联账户进行收益分析
        </p>
      </div>
      <el-button type="primary" @click="openCreateDialog">
        <IconifyIconOffline icon="ep:plus" class="mr-1" /> 新建组合
      </el-button>
    </div>

    <!-- 集合边界（D92）：独立 v-if，放在整条 loading/empty/list 链之前，
         不打断 v-else 链。后端只在确有未归属持仓时置 true。 -->
    <p
      v-if="portfolioTodayPnl?.excludes_unassigned"
      class="portfolio-page__hint"
    >
      当日收益不含未归属持仓
    </p>

    <!-- 加载状态 -->
    <div
      v-if="loading"
      class="text-center py-20"
      :style="{ color: 'var(--text-tertiary-ink)' }"
    >
      <p>加载中...</p>
    </div>

    <!-- 错误态（#3857）：失败≠空，给原因与重试，不再与「暂无组合」共用文案 -->
    <ErrorState
      v-else-if="listError"
      kind="error"
      :message="listErrorMsg"
      hint="请检查网络后重试"
      @retry="fetchList"
    />

    <!-- 空状态 -->
    <div
      v-else-if="portfolios.length === 0"
      class="text-center py-20"
      :style="{ color: 'var(--text-tertiary-ink)' }"
    >
      <IconifyIconOffline
        icon="ep:collection"
        class="text-5xl mb-3 opacity-30"
      />
      <p class="text-lg">暂无投资组合，点击上方按钮创建</p>
    </div>

    <!-- 卡片列表（卡片本体见 components/PortfolioCard.vue，2026-10-30 重设计） -->
    <div v-else class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
      <PortfolioCard
        v-for="item in portfolios"
        :key="item.id"
        :item="item"
        :today-pnl="todayPnlByPortfolio.get(String(item.id)) ?? null"
        @open="openPortfolio"
        @delete="handleDelete"
      />
    </div>

    <!-- 仅保留创建对话框。宽度走 --dialog-width-form（7 个字段 → form 档 600px），
         滚动 / footer 常驻由全局 .form-dialog 承担，口径见
         docs/design/account-dialog-form.md §3 / §4。 -->
    <el-dialog
      v-model="dialogVisible"
      title="新建组合"
      :width="'var(--dialog-width-form)'"
      class="form-dialog"
      align-center
      destroy-on-close
    >
      <!-- .form-controls-full：数字框 150px、日期框 220px 是 EP 写死的宽度，
           字段里的 w-full 会被无层样式压掉，统一在表单根上收口。 -->
      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-width="88px"
        class="form-controls-full"
      >
        <el-form-item label="组合名称" prop="name" required>
          <!-- 重名由后端判定（同家庭未删除组合不允许同名，409 带具体名字）。
               这里只做必填 + 长度约束——把重名规则复制到前端必然与后端漂移。 -->
          <el-input
            ref="nameInputRef"
            v-model="form.name"
            placeholder="如：养老计划"
            maxlength="100"
            show-word-limit
          />
        </el-form-item>
        <el-form-item label="投资目的">
          <el-input v-model="form.purpose" placeholder="如：长期增值" />
        </el-form-item>
        <!-- 风险偏好（#1943 / D202）：组合结构体检用它把「穿透股票仓位」比到目标区间。
             未设即 null（诊断记「数据不足」），不替用户预选一档。 -->
        <el-form-item label="风险偏好">
          <el-select
            v-model="form.risk_profile"
            class="w-full"
            clearable
            placeholder="可选 · 用于组合仓位诊断"
          >
            <el-option
              v-for="item in RISK_PROFILE_OPTIONS"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="描述">
          <el-input
            v-model="form.description"
            type="textarea"
            :rows="2"
            placeholder="可选"
          />
        </el-form-item>
        <!-- 数字字段不挂步进器：控件撑满后右侧那对箭头离数字太远，
             键盘 ↑↓ 仍可调（EP 内建），单位改由 #suffix 常驻显示。 -->
        <el-form-item label="目标收益率">
          <el-input-number
            v-model="form.target_return"
            :min="0"
            :max="100"
            :precision="2"
            :controls="false"
            placeholder="0.00"
          >
            <template #suffix><span class="form-unit">%</span></template>
          </el-input-number>
        </el-form-item>
        <el-form-item label="目标金额">
          <el-input-number
            v-model="form.target_amount"
            :min="0"
            :precision="2"
            :controls="false"
            placeholder="0.00"
          >
            <template #suffix><span class="form-unit">元</span></template>
          </el-input-number>
        </el-form-item>
        <el-form-item label="目标日期">
          <el-date-picker
            v-model="form.target_date"
            type="date"
            placeholder="选择日期"
            value-format="YYYY-MM-DD"
          />
        </el-form-item>
        <el-form-item label="基准指数（可选）">
          <!-- #2685：选项来自后端 BENCHMARK_INDICES，不再硬编码（旧写死的 SPX 必降级） -->
          <!-- #3867：失败≠空。加载失败给显式「重试」，不再静默空列表让用户以为不支持 -->
          <el-select
            v-if="!benchmarkError"
            v-model="form.benchmark"
            class="w-full"
            clearable
            filterable
            :loading="benchmarkLoading"
            :placeholder="benchmarkLoading ? '加载中…' : '选择基准指数'"
          >
            <el-option
              v-for="item in benchmarkOptions"
              :key="item.code"
              :label="item.name"
              :value="item.code"
            />
          </el-select>
          <div v-else class="benchmark-load-error">
            <span>基准指数加载失败</span>
            <el-button link type="primary" class="ml-2" @click="loadBenchmarks">
              重试
            </el-button>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="handleSave"
          >创建</el-button
        >
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { errorMessageOf } from "@/utils/errorMessage";
import { ref, onMounted } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import type { FormInstance, FormRules, InputInstance } from "element-plus";
import { IconifyIconOffline } from "@/components/ReIcon";
import ErrorState from "@/components/ErrorState/index.vue";
import { useTodayPnlGroups } from "@/composables/useTodayPnlGroups";
import PortfolioCard from "@/views/asset/portfolio/components/PortfolioCard.vue";
import {
  getPortfolios,
  createPortfolio,
  deletePortfolio,
  RISK_PROFILE_OPTIONS,
  type PortfolioItem,
  type RiskProfile
} from "@/api/portfolio";
import { getBenchmarks, type BenchmarkOption } from "@/api/summary";

defineOptions({ name: "PortfolioList" });

const router = useRouter();

/** 整卡点击 → 组合详情（路由留在页面，卡片组件只 emit id，便于单测） */
function openPortfolio(id: number) {
  router.push(`/asset/portfolios/${id}`);
}

/** 可选基准清单（#2685）：唯一出口是后端 `BENCHMARK_INDICES` */
const benchmarkOptions = ref<BenchmarkOption[]>([]);
/** #3867：加载中 / 失败两态，失败≠空——不再静默空下拉 */
const benchmarkLoading = ref(false);
const benchmarkError = ref(false);

async function loadBenchmarks() {
  if (benchmarkOptions.value.length) return;
  benchmarkLoading.value = true;
  benchmarkError.value = false;
  try {
    const res = await getBenchmarks();
    benchmarkOptions.value = res.data ?? [];
  } catch {
    benchmarkOptions.value = [];
    benchmarkError.value = true;
  } finally {
    benchmarkLoading.value = false;
  }
}

const portfolios = ref<PortfolioItem[]>([]);
const loading = ref(true);
/** 加载失败标志（#3857）：失败≠空。列表为空只在成功且确实无组合时才是空态 */
const listError = ref(false);
const listErrorMsg = ref("");

// D92 当日收益：一次请求拿全部组合的分组行，卡片按 id 查表，不一张卡发一次。
// `excludes_unassigned` 为 true 时说明家庭里还有未归属持仓——按用户拍板，
// 不单列「未归属」桶，只用页面级一行小字把集合边界讲清楚。
const { byKey: todayPnlByPortfolio, data: portfolioTodayPnl } =
  useTodayPnlGroups({ dimension: "portfolio" });
const dialogVisible = ref(false);
const saving = ref(false);
const formRef = ref<FormInstance>();
const nameInputRef = ref<InputInstance>();

/** #3867：必填校验绑到 form item；trim 后为空才算空（与提交口径一致）。
 *  重名仍由后端 409 判定，前端不复制规则，避免两边漂移。 */
const rules: FormRules = {
  name: [
    {
      validator: (_rule, value, callback) => {
        if (!value || !String(value).trim()) {
          callback(new Error("请输入组合名称"));
        } else {
          callback();
        }
      },
      trigger: "blur"
    }
  ]
};

const defaultForm = {
  name: "",
  purpose: "",
  description: "",
  target_return: undefined as number | undefined,
  target_amount: undefined as number | undefined,
  target_date: "",
  benchmark: "",
  risk_profile: undefined as RiskProfile | undefined
};
const form = ref({ ...defaultForm });

function openCreateDialog() {
  form.value = { ...defaultForm };
  dialogVisible.value = true;
  void loadBenchmarks();
}

async function handleSave() {
  // #3867：校验失败定位到具体字段（EP 自动标红 + 滚动 + 聚焦），不再只弹 toast
  const valid = await formRef.value?.validate().catch(() => false);
  if (!valid) {
    formRef.value?.scrollToField("name");
    nameInputRef.value?.focus();
    return;
  }
  const name = form.value.name.trim();
  saving.value = true;
  try {
    await createPortfolio({
      name,
      purpose: form.value.purpose || undefined,
      risk_profile: form.value.risk_profile ?? null,
      description: form.value.description || undefined,
      target_return: form.value.target_return,
      target_amount: form.value.target_amount,
      target_date: form.value.target_date || undefined,
      benchmark: form.value.benchmark || undefined
    });
    ElMessage.success("组合已创建");
    dialogVisible.value = false;
    await fetchList();
  } catch (e) {
    // 409 = 重名，后端已给出「组合「xxx」已存在」，直接透出，不再包一层泛化文案
    ElMessage.error(errorMessageOf(e) || "创建失败");
  } finally {
    saving.value = false;
  }
}

async function handleDelete(id: number) {
  try {
    await deletePortfolio(id);
    ElMessage.success("组合已删除");
    await fetchList();
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "删除失败");
  }
}

async function fetchList() {
  loading.value = true;
  listError.value = false;
  try {
    const res = await getPortfolios();
    // 兼容不同响应格式
    const raw = (
      res as { data?: PortfolioItem[] | { data?: PortfolioItem[] } } | null
    )?.data;
    portfolios.value = Array.isArray(raw) ? raw : (raw?.data ?? []);
  } catch (e) {
    // #3857：失败不再保留空数组（会被读成「没有组合」诱导重复创建），
    // 置错误态由模板渲染「加载失败 + 重试」；原因取自后端 message。
    listError.value = true;
    listErrorMsg.value = errorMessageOf(e) || "加载组合列表失败";
  } finally {
    loading.value = false;
  }
}

onMounted(() => {
  fetchList();
});
</script>

<style scoped>
.portfolio-page {
  /* 继承全局字体 token，避免与站内其它页面字体不一致（design-tokens.css --font-ui） */
  font-family: var(--font-ui);

  /* 数字等宽对齐：消除金额/计数宽度抖动（design.md「数字等宽对齐」） */
  font-variant-numeric: tabular-nums;
}

/* 卡片外观已随卡片组件迁到 components/PortfolioCard.vue（2026-10-30 重设计，
   样式与结构同处一文件，页面只负责栅格） */

/* 集合边界小字：次级墨色、既有字阶，不与卡片主数字抢层级 */
.portfolio-page__hint {
  margin: 0 0 12px;
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

/* #3867：基准加载失败态——错误文案 + 重试按钮，与「确实无选项」区分 */
.benchmark-load-error {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}
</style>
