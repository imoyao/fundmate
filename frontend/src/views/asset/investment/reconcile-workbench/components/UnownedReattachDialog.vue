<template>
  <!--
    无归属组「核对并挂回」的二次确认（#3126 写路径的临门一脚）。

    旧实现是 `ElMessageBox.confirm` + 四行字符串拼接：标题只说「核对并挂回」，正文把
    笔数、份额前后值、流水净额、差额、预估值说明挤成一坨，读不出「按下去会发生什么」；
    数据不自洽时还把「取消」刷成实心红——危险动作与安全动作的视觉权重被反过来
    （2026-12-14 用户截图：「普通用户看不懂这段话到底是想干嘛」）。

    重排判据（`frontend/design.md`「对账抽屉信息层级」+「先删，再重排」）：
    数字进事实格、正文只说结论与下一步、后果贴在它描述的那个值旁边；
    后端 warnings 不整体铺进界面（同 `DanglingRefRebuildDialog` 的口径）。
  -->
  <el-dialog
    class="recon-dialog"
    :model-value="modelValue"
    title="核对并挂回"
    :width="'var(--dialog-width-confirm)'"
    append-to-body
    @update:model-value="close"
  >
    <p v-if="loading" class="ura__loading">正在核对这笔流水…</p>
    <p v-else-if="error" class="ura__error" role="alert">{{ error }}</p>

    <template v-else-if="preview">
      <dl class="ura__facts">
        <dt>挂回持仓</dt>
        <dd>{{ targetLabel }}</dd>
        <dt>流水</dt>
        <dd>{{ preview.txn_count }} 笔</dd>
        <dt>挂回后份额</dt>
        <dd>
          {{ reconQuantity(preview.quantity_before) }}
          <span class="ura__arrow">→</span>
          {{ reconQuantity(preview.quantity_if_recomputed) }}
        </dd>
      </dl>

      <SoftBanner v-if="!preview.safe" variant="warning" icon="ep:warning">
        <p class="ura__risk-title">这批流水和持仓的份额对不上</p>
        <p class="ura__risk">
          流水净额 {{ reconQuantity(preview.delta) }}，持仓现在
          {{ reconQuantity(preview.quantity_before) }}，多半缺了几笔买入或卖出。
        </p>
        <p v-if="preview.quantity_if_recomputed < 0" class="ura__risk">
          按现在这个数重算，持仓份额会变成负数。
        </p>
        <p class="ura__risk">先回到「投资轨迹」核对，补齐流水再挂回。</p>
      </SoftBanner>

      <p class="ura__note">
        份额是预估值：挂回后按该持仓的全部流水重算，结果可能与上面不同。
      </p>
    </template>

    <template #footer>
      <el-button @click="close(false)">取消</el-button>
      <!-- 不自洽时只把「确认」染成危险色，取消保持中性：危险动作不该成为默认落点 -->
      <el-button
        v-if="preview"
        :type="preview.safe ? 'primary' : 'danger'"
        :plain="!preview.safe"
        :loading="submitting"
        @click="submit"
      >
        {{ preview.safe ? "确认挂回并重算" : "仍然挂回并重算" }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, toRef, watch } from "vue";
import { ElMessage } from "element-plus";
import SoftBanner from "@/components/SoftBanner/index.vue";
import {
  previewUnownedReattach,
  reattachUnowned,
  type DanglingRefGroup,
  type DanglingRefPreview
} from "@/api/reconciliation";
import { errorMessageOf } from "@/utils/errorMessage";
import { useNestedDialog } from "../composables/useNestedDialog";
import { unownedReattachTarget } from "../composables/useUnownedReattach";
import { reconGroupTitle, reconQuantity } from "../utils/reconDisplay";

defineOptions({ name: "UnownedReattachDialog" });

const props = defineProps<{
  modelValue: boolean;
  group: DanglingRefGroup | null;
}>();

const emit = defineEmits<{
  "update:modelValue": [value: boolean];
  done: [];
}>();

/** 抽屉内弹窗：关掉抽屉那层遮罩，只留这一层（见 useNestedDialog） */
useNestedDialog(toRef(props, "modelValue"));

const loading = ref(false);
const submitting = ref(false);
const error = ref("");
const preview = ref<DanglingRefPreview | null>(null);

const transactionIds = computed(
  () => props.group?.transactions.map(t => t.id) ?? []
);

/** 目标持仓名称走 reconDisplay 契约；编码只作「名称 · 代码」的次要事实 */
const targetLabel = computed(() => {
  const target = preview.value?.target_position;
  if (!target) return "—";
  return reconGroupTitle(target.symbol, target.name, true);
});

/** 每次打开都重新预览：份额是写前快照，不能拿上次的结果凑数 */
watch(
  () => props.modelValue,
  open => {
    if (open) void load();
  },
  { immediate: true }
);

async function load(): Promise<void> {
  preview.value = null;
  error.value = "";
  submitting.value = false;
  const targetId = unownedReattachTarget(props.group);
  if (targetId === null) {
    error.value =
      "同账本同标的的持仓不止一条，系统不替你选。先补全标的或删除。";
    return;
  }
  loading.value = true;
  try {
    const res = await previewUnownedReattach({
      transaction_ids: transactionIds.value,
      target_position_id: targetId
    });
    preview.value = res.data;
  } catch (e) {
    error.value = errorMessageOf(e) || "核对失败，关闭后重试。";
  } finally {
    loading.value = false;
  }
}

async function submit(): Promise<void> {
  const targetId = unownedReattachTarget(props.group);
  if (targetId === null || !preview.value) return;
  submitting.value = true;
  try {
    await reattachUnowned({
      transaction_ids: transactionIds.value,
      target_position_id: targetId,
      reason: "对账工作台核对后挂回"
    });
    ElMessage.success("已挂回并按流水重算份额");
    close(false);
    emit("done");
  } catch (e) {
    ElMessage.error(errorMessageOf(e) || "挂回失败，核对后重试");
  } finally {
    submitting.value = false;
  }
}

function close(value: boolean): void {
  emit("update:modelValue", value);
}
</script>

<style scoped>
.ura__loading {
  margin: 0;
  font-size: var(--text-small);
  line-height: 1.7;
  color: var(--text-secondary);
}

.ura__error {
  margin: 0;
  font-size: var(--text-small);
  line-height: 1.7;
  color: var(--color-danger-ink);
}

/* 事实格：标签列 max-content，值列吃满剩余宽度；份额行允许折行，不横向溢出 */
.ura__facts {
  display: grid;
  grid-template-columns: max-content 1fr;
  gap: 6px var(--space-3);
  padding: var(--space-compact);
  margin: 0 0 var(--space-3);
  background: var(--bg-soft);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
}

.ura__facts dt {
  font-size: var(--text-label);
  color: var(--text-tertiary-ink);
}

.ura__facts dd {
  margin: 0;
  font-size: var(--text-small);
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.ura__arrow {
  padding: 0 4px;
  color: var(--text-tertiary-ink);
}

.ura__risk-title {
  margin: 0 0 4px;
  font-size: var(--text-small);
  font-weight: 600;
  color: var(--text-primary);
}

.ura__risk {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.7;
  color: var(--text-secondary);
}

.ura__risk + .ura__risk {
  margin-top: 4px;
}

.ura__note {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-tertiary-ink);
}
</style>
