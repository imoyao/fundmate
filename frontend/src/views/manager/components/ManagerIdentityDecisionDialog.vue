<!--
  同名身份候选的轻量裁决入口（#4214 第 3 层）。

  只挂在经理研究报告页页头：官方 ID 已把 123 组同名收敛到 1 组，故不另起后台路由，
  仅当真有 pending 候选时显示一个计数按钮 + 裁决弹窗。证据全来自后端候选组，
  评分仅排序参考、不自动合并；确认/否决经 ElMessageBox 二次确认并留 append-only 审计。
-->
<script setup lang="ts">
import { reactive, ref } from "vue";
import { ElMessageBox } from "element-plus";
import type { IdentityCandidateGroup } from "@/api/products/managerCareer";
import {
  evidenceViewOf,
  useManagerIdentityDecision
} from "../composables/useManagerIdentityDecision";

defineOptions({ name: "ManagerIdentityDecisionDialog" });

const { groups, loading, savingId, error, load, decide } =
  useManagerIdentityDecision();
const open = ref(false);
const notes = reactive<Record<number, string>>({});

function scoreText(score: number | null): string {
  return score != null && Number.isFinite(score) ? score.toFixed(2) : "—";
}

async function submit(
  action: "confirm" | "reject",
  group: IdentityCandidateGroup
) {
  // 文案按「姓名 + 候选数量」表述，**不列内部 mgr_code**（那是剥掉 MGR_ 前缀的
  // 裸哈希，用户看不懂；候选区分靠下方列表的序号 + 公司 / 任职 / 官方 ID）。
  const count = group.mgr_codes.length || evidenceViewOf(group).managers.length;
  const hint =
    action === "confirm"
      ? `确认「${group.name}」的 ${count} 位同名候选为同一自然人？将合并其职业生涯，审计留痕且不可撤销。`
      : `否决「${group.name}」的 ${count} 位同名候选为不同自然人？将保持独立身份，审计留痕且不可撤销。`;
  const choice = await ElMessageBox.confirm(hint, "同名身份裁决", {
    confirmButtonText: action === "confirm" ? "确认同一人" : "否决为不同人",
    cancelButtonText: "返回",
    type: "warning"
  }).catch(() => "cancel");
  if (choice === "cancel") return;
  const ok = await decide(action, group, notes[group.id]);
  if (ok) delete notes[group.id];
}
</script>

<template>
  <template v-if="groups.length">
    <el-button
      type="warning"
      plain
      size="small"
      data-test="identity-decision-trigger"
      @click="open = true"
    >
      身份待裁决 {{ groups.length }}
    </el-button>

    <el-dialog
      v-model="open"
      title="同名身份待裁决"
      :width="'var(--dialog-width-compact)'"
      append-to-body
    >
      <p class="mid-hint">
        官方 ID
        已自动收敛绝大多数同名；以下为仍存疑的候选组。相似度仅作排序参考，
        <b>绝不自动合并</b>；确认或否决均留审计且不可撤销。
      </p>
      <p v-if="loading" class="mid-hint">正在读取候选…</p>
      <p v-if="error" class="mid-error" role="alert">{{ error }}</p>

      <div
        v-for="group in groups"
        :key="group.id"
        class="mid-card"
        data-test="identity-decision-group"
      >
        <header class="mid-card__head">
          <strong>{{ group.name }}</strong>
          <span class="mid-card__score"
            >相似度 {{ scoreText(group.score) }}（仅参考）</span
          >
        </header>

        <!-- 候选按顺序标「候选 N」（不展示 mgr_code —— 它是内部标识，对用户
             没有意义）；靠公司 / 任职起始 / 官方 ID 这些已有事实区分候选人。
             `:key="m.mgrCode"` 只作内部 v-for 标识，不上屏。 -->
        <ul class="mid-card__managers">
          <li v-for="(m, i) in evidenceViewOf(group).managers" :key="m.mgrCode">
            <b>候选 {{ i + 1 }}</b>
            <span>{{ m.companyName || "公司未知" }}</span>
            <span v-if="m.appointmentDate">任职 {{ m.appointmentDate }}</span>
            <span>{{
              m.emManagerId ? `官方 ID ${m.emManagerId}` : "无官方 ID"
            }}</span>
          </li>
        </ul>

        <p class="mid-card__evidence">
          <template v-if="evidenceViewOf(group).sharedFunds.length">
            共管基金：{{ evidenceViewOf(group).sharedFunds.join("、") }}；
          </template>
          <template v-if="evidenceViewOf(group).sameCompany">同公司；</template>
          <template v-if="evidenceViewOf(group).overlapping"
            >任职时间重叠；</template
          >
          <template v-if="evidenceViewOf(group).conflictSignal"
            >存在冲突信号；</template
          >
          <template
            v-if="
              !evidenceViewOf(group).sharedFunds.length &&
              !evidenceViewOf(group).sameCompany &&
              !evidenceViewOf(group).overlapping &&
              !evidenceViewOf(group).conflictSignal
            "
          >
            暂无共管基金或任职重叠证据；
          </template>
          请结合任职事实自行判断。
        </p>

        <el-input
          v-model="notes[group.id]"
          size="small"
          maxlength="200"
          placeholder="裁决说明（可选，写入审计）"
        />
        <div class="mid-card__actions">
          <el-button
            type="primary"
            size="small"
            :loading="savingId === group.id"
            @click="submit('confirm', group)"
          >
            确认同一人
          </el-button>
          <el-button
            size="small"
            :loading="savingId === group.id"
            @click="submit('reject', group)"
          >
            否决为不同人
          </el-button>
        </div>
      </div>

      <p v-if="!loading && !groups.length" class="mid-hint">
        当前无待裁决候选，官方 ID 已覆盖所有同名组。
      </p>

      <template #footer>
        <div class="mid-footer">
          <el-button size="small" @click="open = false">关闭</el-button>
          <el-button size="small" :loading="loading" @click="load"
            >刷新</el-button
          >
        </div>
      </template>
    </el-dialog>
  </template>
</template>

<style scoped lang="scss">
.mid-hint {
  font-size: var(--text-label);
  line-height: 1.6;
  color: var(--text-secondary);
}

.mid-error {
  font-size: var(--text-label);
  color: var(--color-rise-ink);
}

.mid-card {
  padding: var(--space-2);
  margin-top: var(--space-2);
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-xs);
}

.mid-card__head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  align-items: baseline;
  justify-content: space-between;
}

.mid-card__score {
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.mid-card__managers {
  padding-left: var(--space-3);
  margin: var(--space-2) 0;
  font-size: var(--text-label);
}

.mid-card__managers li {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-bottom: 4px;
}

.mid-card__evidence {
  margin: var(--space-2) 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.mid-card__actions,
.mid-footer {
  display: flex;
  gap: var(--space-2);
  margin-top: var(--space-2);
}
</style>
