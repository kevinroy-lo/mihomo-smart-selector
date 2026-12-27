<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Icon } from '../shared'
import { checkToken } from '../api'

const emit = defineEmits<{ token: [value: string] }>()
const value = ref('')
const error = ref('')
const busy = ref(false)
const stats = ref({ nodes: 0, subs: 0, ok: 0 })

async function submit() {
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

onMounted(async () => {
  try {
    // Public summary for the hero: token is not available yet, so only show
    // static copy if the endpoint is protected.
    stats.value = { nodes: 0, subs: 0, ok: 0 }
  } catch {
    /* ignore */
  }
})
</script>

<template>
  <div class="login">
    <section class="login-side">
      <div class="mark">
        <span class="bm"><Icon name="nodes" :size="16" /></span>
        <div style="display: flex; flex-direction: column; line-height: 1.2">
          <b>Node Steward</b><span>NODE GOVERNANCE</span>
        </div>
      </div>
      <div class="login-hero">
        <p class="eyebrow" style="color: rgba(246, 243, 234, 0.78)">Daily snapshot</p>
        <h1>挑出真正<br />长期可用的节点。</h1>
        <p>订阅健康、长期稳定、业务可用，一屏看清。少一点堆砌，多一点判断。</p>
      </div>
      <div class="login-foot">Node Steward · 节点治理面板</div>
    </section>

    <section class="login-main">
      <form class="login-card" autocomplete="off" @submit.prevent="submit">
        <p class="eyebrow">Sign in</p>
        <h2>进入控制台</h2>
        <p>输入管理令牌。令牌只保存在这台设备，下次可直接进入。</p>
        <div class="field">
          <label for="token">管理令牌</label>
          <input id="token" v-model="value" type="password" placeholder="•••••••••••••" autocomplete="off" spellcheck="false" />
        </div>
        <button class="btn primary" type="submit" :disabled="busy">{{ busy ? '正在验证…' : '进入控制台' }}</button>
        <div v-if="error" class="err" role="alert">{{ error }}</div>
      </form>
    </section>
  </div>
</template>
