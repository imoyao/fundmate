<!--
  扫码登录弹窗（cli_login）：展示后端会话二维码 → 按 interval 轮询确认状态。

  连接入口仍留在卡片（owner 拍板），这里只承接「一次扫码会话」的生命周期：
  发起 → 倒计时 → 轮询 → 成功通知父级刷新连接列表；关闭 / 卸载即停表，避免
  后台轮询继续消耗上游配额或写回已关闭的弹窗。
  关闭入口只用 el-dialog 自带 ×（design.md「关闭入口唯一」）。
-->
<template>
  <el-dialog
    :model-value="visible"
    :width="'var(--dialog-width-compact)'"
    align-center
    destroy-on-close
    @update:model-value="onVisibleChange"
    @closed="stopAll"
  >
    <template #header>
      <div class="cli-login__head">
        <h2 class="cli-login__title">扫码登录 {{ serviceName }}</h2>
        <p class="cli-login__sub">使用 {{ serviceName }} App 扫码确认</p>
      </div>
    </template>

    <div class="cli-login">
      <template v-if="phase === 'loading'">
        <div class="cli-login__placeholder" role="status">正在生成二维码…</div>
      </template>

      <template v-else-if="phase === 'waiting' && session && qr">
        <div
          class="cli-login__qr"
          role="img"
          :aria-label="`${serviceName}扫码登录二维码`"
        >
          <svg
            class="cli-login__qr-svg"
            :viewBox="`0 0 ${qr.size} ${qr.size}`"
            shape-rendering="crispEdges"
            aria-hidden="true"
          >
            <path :d="qr.path" fill="currentColor" />
          </svg>
        </div>
        <p class="cli-login__hint">请用 App 扫描二维码并确认登录</p>
        <p class="cli-login__count">二维码有效期剩余 {{ countdownText }}</p>
        <p v-if="pollError" class="cli-login__warn">{{ pollError }}</p>
        <div class="cli-login__actions">
          <el-button :disabled="retrying" @click="start">刷新二维码</el-button>
          <a
            class="cli-login__link"
            :href="session.verification_uri_complete"
            target="_blank"
            rel="noopener noreferrer"
            >在浏览器打开授权页</a
          >
        </div>
      </template>

      <template v-else>
        <SoftBanner dense variant="danger" icon="ep:warning-filled">
          {{ message }}
        </SoftBanner>
        <div class="cli-login__actions cli-login__actions--center">
          <el-button type="primary" :loading="retrying" @click="start">
            刷新二维码
          </el-button>
        </div>
      </template>
    </div>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, onScopeDispose, ref, watch } from "vue";
import SoftBanner from "@/components/SoftBanner/index.vue";
import {
  pollMcpCliLogin,
  startMcpCliLogin,
  type McpCliLoginStart
} from "@/api/mcp";
import { errorMessageOf } from "@/utils/errorMessage";
import {
  cliLoginCountdown,
  cliLoginPollText,
  cliLoginQrSvg
} from "../cliLogin";

defineOptions({ name: "McpCliLoginDialog" });

const props = defineProps<{
  visible: boolean;
  provider: string;
  serviceName: string;
}>();

const emit = defineEmits<{
  "update:visible": [value: boolean];
  connected: [provider: string];
}>();

type Phase = "loading" | "waiting" | "failed";

const phase = ref<Phase>("loading");
const session = ref<McpCliLoginStart | null>(null);
const message = ref("");
const pollError = ref("");
const remainingSeconds = ref(0);
const retrying = ref(false);

let pollTimer: number | null = null;
let countdownTimer: number | null = null;
let sessionToken = 0;
let deadlineMs = 0;

const qr = computed(() => {
  const url = session.value?.verification_uri_complete;
  return url ? cliLoginQrSvg(url) : null;
});
const countdownText = computed(() => cliLoginCountdown(remainingSeconds.value));

function clearTimers(): void {
  if (pollTimer != null) {
    window.clearTimeout(pollTimer);
    pollTimer = null;
  }
  if (countdownTimer != null) {
    window.clearInterval(countdownTimer);
    countdownTimer = null;
  }
}

function stopAll(): void {
  sessionToken += 1;
  clearTimers();
}

function fail(text: string): void {
  clearTimers();
  phase.value = "failed";
  message.value = text;
}

function tickCountdown(token: number): void {
  if (token !== sessionToken) return;
  remainingSeconds.value = Math.max(
    0,
    Math.ceil((deadlineMs - Date.now()) / 1000)
  );
  if (remainingSeconds.value <= 0) fail("二维码已过期，请刷新后重试");
}

function schedulePoll(token: number, intervalMs: number): void {
  pollTimer = window.setTimeout(() => {
    void pollOnce(token);
  }, intervalMs);
}

async function pollOnce(token: number): Promise<void> {
  const current = session.value;
  if (!current || token !== sessionToken) return;
  try {
    const response = await pollMcpCliLogin(props.provider, current.session_id);
    if (token !== sessionToken) return;
    pollError.value = "";
    const status = response.data?.status ?? "error";
    if (status === "pending") {
      const seconds = Number(current.interval) || 3;
      schedulePoll(token, Math.max(1, seconds) * 1000);
      return;
    }
    if (status === "connected") {
      clearTimers();
      phase.value = "waiting";
      emit("connected", props.provider);
      emit("update:visible", false);
      return;
    }
    fail(cliLoginPollText(status));
  } catch (error) {
    if (token !== sessionToken) return;
    const status = (error as { response?: { status?: number } })?.response
      ?.status;
    if (status === 404) {
      fail("登录会话已失效，请刷新二维码后重试");
      return;
    }
    // 网络抖动不打断等待：下一轮继续查（上游配额按请求次数计，间隔由 interval 控制）
    pollError.value = "状态查询失败，正在重试…";
    const seconds = Number(current.interval) || 3;
    schedulePoll(token, Math.max(1, seconds) * 1000);
  }
}

async function start(): Promise<void> {
  stopAll();
  const token = sessionToken;
  phase.value = "loading";
  session.value = null;
  message.value = "";
  pollError.value = "";
  remainingSeconds.value = 0;
  retrying.value = true;
  try {
    const response = await startMcpCliLogin(props.provider);
    if (token !== sessionToken) return;
    const next = response.data;
    if (!next || !next.verification_uri_complete) {
      fail("二维码获取失败，请稍后重试");
      return;
    }
    session.value = next;
    phase.value = "waiting";
    const expiresIn = Number(next.expires_in) || 600;
    deadlineMs = Date.now() + expiresIn * 1000;
    remainingSeconds.value = expiresIn;
    countdownTimer = window.setInterval(() => tickCountdown(token), 1000);
    const seconds = Number(next.interval) || 3;
    schedulePoll(token, Math.max(1, seconds) * 1000);
  } catch (error) {
    if (token !== sessionToken) return;
    fail(errorMessageOf(error) || "获取二维码失败，请稍后重试");
  } finally {
    if (token === sessionToken) retrying.value = false;
  }
}

function onVisibleChange(value: boolean): void {
  if (!value) stopAll();
  emit("update:visible", value);
}

watch(
  () => props.visible,
  open => {
    if (open) void start();
    else stopAll();
  },
  { immediate: true }
);

onScopeDispose(stopAll);
</script>

<style scoped>
.cli-login__head {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.cli-login__title {
  margin: 0;
  font-size: var(--text-heading);
  font-weight: 600;
  color: var(--text-primary);
}

.cli-login__sub {
  margin: 0;
  font-size: var(--text-label);
  color: var(--text-secondary);
}

.cli-login {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  align-items: center;
  padding: var(--space-2) 0 var(--space-3);
}

.cli-login__placeholder {
  display: grid;
  place-items: center;
  width: 200px;
  height: 200px;
  font-size: var(--text-label);
  color: var(--text-secondary);
  background-color: var(--bg-subtle);
  border-radius: var(--radius-md);
}

.cli-login__qr {
  padding: var(--space-3);
  color: var(--text-primary);
  background-color: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
}

.cli-login__qr-svg {
  display: block;
  width: 200px;
  height: 200px;
}

.cli-login__hint,
.cli-login__count,
.cli-login__warn {
  margin: 0;
  font-size: var(--text-label);
  line-height: 1.5;
  color: var(--text-secondary);
  text-align: center;
}

.cli-login__count {
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary-ink);
}

.cli-login__warn {
  color: var(--color-warning-ink);
}

.cli-login__actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  align-items: center;
  justify-content: center;
  margin-top: var(--space-2);
}

.cli-login__actions--center {
  width: 100%;
}

.cli-login__link {
  font-size: var(--text-label);
  color: var(--brand-700);
  text-decoration: none;
}

.cli-login__link:hover {
  text-decoration: underline;
}
</style>
