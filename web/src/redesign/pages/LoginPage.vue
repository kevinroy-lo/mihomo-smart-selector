<script setup lang="ts">
import { ref } from 'vue'
import { Icon } from '../shared'
import { checkToken } from '../api'

const emit = defineEmits<{ token: [value: string] }>()
const value = ref('')
const error = ref('')
const busy = ref(false)
const show = ref(false)

const CHANNELS = ['来源', '可用', '稳定', '业务']
const BARS = [26, 42, 34, 58, 48, 70, 62, 84]

function barStyle(channel: number, bar: number) {
  return {
    height: BARS[(bar + channel * 2) % BARS.length] + '%',
    opacity: 0.28 + ((bar + channel) % 3) * 0.22,
  }
}
function clearError() {
  if (error.value) error.value = ''
}
async function submit() {
  if (busy.value) return
  const token = value.value.trim()
  if (!token) {
    error.value = '请输入管理令牌'
    return
  }
  busy.value = true
  error.value = ''
  try {
    if (await checkToken(token)) emit('token', token)
    else error.value = '令牌不正确，请重新输入'
  } catch {
    error.value = '无法连接面板，请稍后重试'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="au">
    <section class="au-stage">
      <div class="au-brand">
        <span class="au-mark"
          ><Icon
            name="nodes"
            :size="16"
        /></span>
        <span class="au-brand-text"><b>Node Steward</b><span>Signal Workbench</span></span>
      </div>

      <div class="au-hero">
        <p class="au-eyebrow">Signal · 节点信号台</p>
        <h1>让每一条来源<br />都有可核验的信号。</h1>
        <p class="au-lead"
          >订阅健康、长期稳定、业务可用，收敛成一屏判断。发现异常、选择对象、执行、核验。</p
        >
      </div>

      <div
        class="au-scope"
        aria-hidden="true"
      >
        <div class="au-scope-head">
          <span>Signal dimensions</span>
          <span>示意</span>
        </div>
        <div class="au-chans">
          <div
            v-for="(name, ci) in CHANNELS"
            :key="name"
            class="au-chan"
          >
            <div class="au-bars">
              <i
                v-for="(_, bi) in BARS"
                :key="bi"
                :style="barStyle(ci, bi)"
              ></i>
            </div>
            <span class="au-chan-name">{{ name }}</span>
          </div>
        </div>
        <div class="au-ruler"></div>
      </div>

      <div class="au-foot">Node Steward · 节点治理面板</div>
    </section>

    <section class="au-main">
      <form
        class="au-card"
        autocomplete="off"
        @submit.prevent="submit"
      >
        <p class="au-eyebrow">Sign in</p>
        <h2>进入信号台</h2>
        <p class="au-desc">输入管理令牌。令牌只保存在这台设备，下次可直接进入。</p>

        <div class="au-field">
          <label for="token">管理令牌</label>
          <div
            class="au-input"
            :class="{ invalid: !!error }"
          >
            <Icon
              name="lock"
              :size="15"
            />
            <input
              id="token"
              v-model="value"
              :type="show ? 'text' : 'password'"
              placeholder="•••••••••••••"
              autocomplete="off"
              autocapitalize="off"
              spellcheck="false"
              @input="clearError"
            />
            <button
              type="button"
              class="au-toggle"
              :aria-label="show ? '隐藏令牌' : '显示令牌'"
              :aria-pressed="show"
              @click="show = !show"
            >
              {{ show ? '隐藏' : '显示' }}
            </button>
          </div>
        </div>

        <button
          class="au-submit"
          type="submit"
          :disabled="busy"
        >
          <span>{{ busy ? '正在验证…' : '进入信号台' }}</span>
          <i
            v-if="busy"
            class="au-spinner"
            aria-hidden="true"
          ></i>
          <Icon
            v-else
            name="arrow"
            :size="15"
          />
        </button>

        <div
          v-if="error"
          class="au-err"
          role="alert"
        >
          <Icon
            name="alert"
            :size="14"
          />
          <span>{{ error }}</span>
        </div>

        <p class="au-hint">令牌仅保存在当前浏览器，可在侧栏退出时清除。</p>
      </form>
    </section>
  </div>
</template>

<style scoped>
.au {
  /* Brand stage keeps a fixed deep-sea surface in both themes; the form side
     follows the shared theme variables. */
  --au-deep: #081a29;
  --au-deep-2: #0d2639;
  --au-deep-ink: #e9f3f9;
  --au-deep-muted: rgba(233, 243, 249, 0.66);
  --au-deep-line: rgba(233, 243, 249, 0.16);
  --au-ice: #74d9e8;
  min-height: 100vh;
  display: grid;
  grid-template-columns: minmax(0, 1.05fr) minmax(0, 0.95fr);
  background: var(--paper);
  color: var(--ink);
}

/* ── stage ──────────────────────────────────────────────── */
.au-stage {
  position: relative;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 26px;
  padding: 44px 48px 38px;
  background:
    radial-gradient(120% 90% at 12% 0%, rgba(116, 217, 232, 0.14), transparent 58%),
    linear-gradient(160deg, var(--au-deep-2), var(--au-deep) 62%);
  color: var(--au-deep-ink);
  overflow: hidden;
}
.au-stage::after {
  content: '';
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(var(--au-deep-line) 1px, transparent 1px),
    linear-gradient(90deg, var(--au-deep-line) 1px, transparent 1px);
  background-size: 44px 44px;
  opacity: 0.12;
  pointer-events: none;
  mask-image: linear-gradient(180deg, transparent 40%, #000 100%);
}
.au-stage > * {
  position: relative;
  z-index: 1;
}
.au-brand {
  display: flex;
  align-items: center;
  gap: 10px;
}
.au-mark {
  width: 32px;
  height: 32px;
  border-radius: 9px;
  display: grid;
  place-items: center;
  background: rgba(233, 243, 249, 0.94);
  color: var(--au-deep);
  flex: none;
}
.au-brand-text {
  display: flex;
  flex-direction: column;
  line-height: 1.15;
}
.au-brand-text b {
  font-size: 14px;
  letter-spacing: 0.01em;
  font-weight: 650;
}
.au-brand-text span {
  font-family: var(--font-mono);
  font-size: 9.5px;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: var(--au-deep-muted);
}
.au-hero {
  max-width: 30em;
}
.au-eyebrow {
  font-family: var(--font-mono);
  font-size: 10.5px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--faint);
  margin: 0 0 10px;
}
.au-stage .au-eyebrow {
  color: var(--au-ice);
}
.au-hero h1 {
  font-family: var(--font-display);
  font-weight: 500;
  font-size: clamp(32px, 3.8vw, 52px);
  line-height: 1.1;
  letter-spacing: -0.01em;
  margin: 0 0 16px;
  color: #f4fafd;
}
.au-lead {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--au-deep-muted);
  max-width: 36ch;
}

/* decorative signal dimensions — static, no numbers */
.au-scope {
  border-top: 1px solid var(--au-deep-line);
  padding-top: 14px;
  max-width: 430px;
}
.au-scope-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  font-family: var(--font-mono);
  font-size: 9px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--au-deep-muted);
  margin-bottom: 10px;
}
.au-chans {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}
.au-chan {
  display: flex;
  flex-direction: column;
  gap: 7px;
  min-width: 0;
}
.au-bars {
  display: flex;
  align-items: flex-end;
  gap: 3px;
  height: 46px;
}
.au-bars i {
  flex: 1;
  min-width: 2px;
  border-radius: 2px 2px 1px 1px;
  background: var(--au-ice);
}
.au-chan-name {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--au-deep-muted);
}
.au-ruler {
  height: 8px;
  margin-top: 12px;
  background-image: repeating-linear-gradient(
    90deg,
    var(--au-deep-line) 0,
    var(--au-deep-line) 1px,
    transparent 1px,
    transparent 14px
  );
  border-bottom: 1px solid var(--au-deep-line);
}
.au-foot {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.06em;
  color: var(--au-deep-muted);
}

/* ── form side ──────────────────────────────────────────── */
.au-main {
  display: grid;
  place-items: center;
  padding: 44px 30px;
  background:
    radial-gradient(
      70% 60% at 100% 0%,
      color-mix(in srgb, var(--accent) 7%, transparent),
      transparent 70%
    ),
    var(--paper);
}
.au-card {
  position: relative;
  width: 100%;
  max-width: 396px;
  padding: 30px 28px 24px;
  border: 1px solid var(--line);
  border-radius: 18px;
  background: var(--surface);
  box-shadow: var(--shadow);
}
.au-card::before {
  content: '';
  position: absolute;
  top: -1px;
  left: 26px;
  right: 26px;
  height: 1px;
  background: linear-gradient(90deg, transparent, var(--accent), transparent);
  opacity: 0.6;
}
.au-card h2 {
  font-family: var(--font-display);
  font-weight: 500;
  font-size: 27px;
  line-height: 1.2;
  margin: 0 0 8px;
}
.au-desc {
  margin: 0 0 24px;
  font-size: 12.5px;
  line-height: 1.65;
  color: var(--muted);
}
.au-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 14px;
}
.au-field label {
  font-family: var(--font-mono);
  font-size: 9.5px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--faint);
}
.au-input {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 46px;
  padding: 0 8px 0 12px;
  border: 1px solid var(--line-2);
  border-radius: 10px;
  background: var(--paper);
  color: var(--faint);
  transition:
    border-color 0.15s ease,
    box-shadow 0.15s ease;
}
.au-input:focus-within {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 16%, transparent);
}
.au-input.invalid {
  border-color: color-mix(in srgb, var(--bad) 60%, var(--line));
}
.au-input svg {
  flex: none;
}
.au-input input {
  flex: 1;
  min-width: 0;
  height: 100%;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--ink);
  font-family: var(--font-mono);
  font-size: 14px;
  letter-spacing: 0.05em;
}
.au-input input::placeholder {
  color: var(--faint);
  letter-spacing: 0.08em;
}
.au-toggle {
  flex: none;
  height: 30px;
  padding: 0 8px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--muted);
  font: inherit;
  font-size: 11px;
  white-space: nowrap;
  transition:
    color 0.15s ease,
    background 0.15s ease;
}
.au-toggle:hover {
  color: var(--ink);
  background: var(--surface-2);
}
.au-toggle:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 1px;
}
.au-submit {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  width: 100%;
  height: 46px;
  margin-top: 4px;
  border: 0;
  border-radius: 10px;
  background: var(--accent);
  color: var(--paper);
  font: inherit;
  font-size: 14px;
  font-weight: 600;
  transition:
    filter 0.15s ease,
    transform 0.1s ease,
    opacity 0.15s ease;
}
.au-submit:hover:not(:disabled) {
  filter: brightness(1.06);
}
.au-submit:active:not(:disabled) {
  transform: scale(0.99);
}
.au-submit:disabled {
  opacity: 0.6;
  cursor: progress;
}
.au-submit:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.au-spinner {
  width: 14px;
  height: 14px;
  border-radius: 50%;
  border: 2px solid color-mix(in srgb, var(--paper) 35%, transparent);
  border-top-color: var(--paper);
  animation: au-spin 0.8s linear infinite;
  flex: none;
}
@keyframes au-spin {
  to {
    transform: rotate(360deg);
  }
}
.au-err {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-top: 12px;
  padding: 9px 11px;
  border: 1px solid color-mix(in srgb, var(--bad) 30%, var(--line));
  border-radius: 9px;
  background: color-mix(in srgb, var(--bad) 8%, transparent);
  color: var(--bad);
  font-size: 12.5px;
  line-height: 1.4;
}
.au-err svg {
  flex: none;
}
.au-hint {
  margin: 16px 0 0;
  font-size: 11px;
  line-height: 1.6;
  color: var(--faint);
}

/* ── responsive ─────────────────────────────────────────── */
@media (max-width: 900px) {
  .au {
    grid-template-columns: minmax(0, 1fr);
    min-height: 100vh;
  }
  .au-stage {
    padding: 24px 20px 22px;
    gap: 18px;
  }
  .au-hero h1 {
    font-size: 30px;
    margin-bottom: 10px;
  }
  .au-lead {
    font-size: 13px;
  }
  .au-scope {
    display: none;
  }
  .au-foot {
    display: none;
  }
  .au-main {
    place-items: start center;
    padding: 24px 20px 44px;
  }
  .au-card {
    padding: 24px 20px 20px;
    border-radius: 16px;
  }
  .au-card h2 {
    font-size: 24px;
  }
  .au-input {
    height: 50px;
  }
  .au-input input {
    font-size: 16px;
  }
  .au-toggle {
    height: 40px;
    padding: 0 10px;
  }
  .au-submit {
    height: 50px;
  }
}
@media (max-width: 360px) {
  .au-stage {
    padding: 20px 16px 18px;
  }
  .au-main {
    padding: 20px 14px 36px;
  }
  .au-card {
    padding: 20px 16px 16px;
  }
}
@media (prefers-reduced-motion: reduce) {
  .au *,
  .au *::before,
  .au *::after {
    transition: none !important;
    animation: none !important;
  }
}
</style>
