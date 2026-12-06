<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { Gauge, Settings2 } from '@lucide/vue'
import { count, settingsError } from './presentation'
import type { GovernanceSnapshot, SettingsPatch } from './types'

const props = defineProps<{
  data: GovernanceSnapshot
  busy: string
  editable: boolean
  save: (patch: SettingsPatch) => Promise<boolean>
}>()
const editing = ref(false)
function cancel() {
  reset()
  editing.value = false
}
const dirty = ref(false)
const error = ref('')
const form = reactive({ discovery_seconds: 60, requests_per_minute: 12, candidate_limit: 6 })
function reset() {
  Object.assign(form, {
    discovery_seconds: props.data.settings.discovery_seconds,
    requests_per_minute: props.data.settings.requests_per_minute,
    candidate_limit: props.data.settings.candidate_limit,
  })
  dirty.value = false
  error.value = ''
}
watch(
  () => props.data.settings,
  () => {
    if (!dirty.value) reset()
  },
  { immediate: true },
)
const progress = computed(() =>
  props.data.queue.limit > 0
    ? Math.min(100, Math.max(0, (props.data.queue.used / props.data.queue.limit) * 100))
    : 0,
)
async function submit() {
  error.value = settingsError(form)
  if (error.value) return
  if (await props.save({ ...form })) {
    dirty.value = false
    editing.value = false
    reset()
  }
}
</script>

<template>
  <section
    class="gov-panel gov-budget"
    aria-labelledby="budget-title"
  >
    <div class="gov-section-heading">
      <div>
        <h2 id="budget-title"
          ><Gauge
            :size="18"
            aria-hidden="true"
          />
          验证预算</h2
        >
        <p>自动与手动验证共享滚动窗口，队列有界。</p>
      </div>
      <button
        class="gov-button"
        :aria-expanded="editing"
        @click="editing = !editing"
      >
        <Settings2
          :size="16"
          aria-hidden="true"
        />
        调整预算
      </button>
    </div>
    <div class="gov-budget-layout">
      <div class="gov-budget-meter">
        <div class="gov-between"
          ><span>最近 60 秒实际请求</span
          ><strong
            >{{ count(data.queue.used) }}
            <span class="gov-muted">/ {{ count(data.queue.limit) }}</span></strong
          ></div
        >
        <div
          v-if="data.queue.limit > 0"
          class="gov-progress"
          role="progressbar"
          :aria-valuenow="data.queue.used"
          :aria-valuemax="Math.max(data.queue.limit, data.queue.used)"
          :aria-valuetext="`已用 ${data.queue.used}，预算 ${data.queue.limit} 次`"
          aria-valuemin="0"
          aria-label="滚动请求预算"
        >
          <span :style="{ width: `${progress}%` }"></span>
        </div>
        <p
          v-else
          class="gov-muted"
          >当前未分配请求预算</p
        >
        <small
          >并发上限 {{ count(data.settings.max_inflight) }} · 单次超时
          {{ count(data.settings.probe_timeout_ms) }} ms</small
        >
        <small v-if="data.demand">
          自适应档位 {{ data.demand.tier }} · 代理连接
          {{ count(data.demand.proxied_connections) }} · 实际预算
          {{ count(data.demand.effective_budget) }} 次/分 · 池内成员
          {{ count(data.demand.pool_members) }}
          <template v-if="data.demand.boosted"> · 切换增强中</template>
        </small>
      </div>
      <dl class="gov-queue-stats">
        <div
          ><dt>验证中</dt><dd>{{ count(data.queue.running) }}</dd></div
        >
        <div
          ><dt>排队中</dt><dd>{{ count(data.queue.pending) }}</dd></div
        >
        <div
          ><dt>延后任务</dt><dd>{{ count(data.queue.deferred) }}</dd></div
        >
        <div
          ><dt>最久等待</dt><dd>{{ count(data.queue.oldest_seconds) }}<small> 秒</small></dd></div
        >
      </dl>
    </div>
    <div class="gov-budget-footnote">
      <span
        >Open-Box 后台任务：<strong>{{
          data.queue.openbox_background == null ? '未上报' : count(data.queue.openbox_background)
        }}</strong></span
      >
      <span>独立观测，不计作本轮验证成功数；控制器自身任务不受本页面预算控制。</span>
    </div>
    <form
      v-if="editing"
      class="gov-settings-form"
      @submit.prevent="submit"
      @input="dirty = true"
      @change="dirty = true"
    >
      <fieldset :disabled="!!busy || !editable">
        <legend>治理运行参数</legend>
        <div class="gov-form-grid">
          <label
            >发现间隔（秒）<input
              v-model.number="form.discovery_seconds"
              name="discovery-seconds"
              type="number"
              min="30"
              max="600"
              step="1"
              required
            /><small>30–600，每轮检查来源变化</small></label
          >
          <label
            >每分钟请求预算<input
              v-model.number="form.requests_per_minute"
              name="requests-per-minute"
              type="number"
              min="2"
              max="30"
              step="1"
              required
            /><small>2–30，自动与手动共享</small></label
          >
          <label
            >每策略候选上限<input
              v-model.number="form.candidate_limit"
              name="candidate-limit"
              type="number"
              min="2"
              max="12"
              step="1"
              required
            /><small>2–12，限制推荐候选规模</small></label
          >
        </div>
        <p
          v-if="error"
          class="gov-inline-error"
          role="alert"
          >{{ error }}</p
        >
        <div class="gov-form-actions"
          ><button
            type="submit"
            class="gov-button gov-primary"
            >{{ busy === 'settings' ? '保存并核对中…' : '保存设置' }}</button
          ><button
            type="button"
            class="gov-button"
            @click="cancel"
            >取消</button
          ></div
        >
      </fieldset>
    </form>
  </section>
</template>
