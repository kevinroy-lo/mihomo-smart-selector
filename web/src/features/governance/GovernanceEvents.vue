<script setup lang="ts">
import { computed, ref } from 'vue'
import { Clock3, ChevronLeft, ChevronRight, ArrowUpRight } from '@lucide/vue'
import { count, eventLevel, formatTime, pageSlice, timestamp } from './presentation'
import type { GovernanceEvent } from './types'

const props = defineProps<{ events: GovernanceEvent[]; preview?: boolean }>()
const emit = defineEmits<{ all: [] }>()
const level = ref('')
const page = ref(1)
const levels = computed(() => [...new Set(props.events.map((event) => event.level))].sort())
const filtered = computed(() =>
  props.events
    .filter((event) => !level.value || event.level === level.value)
    .slice()
    .sort((a, b) => (timestamp(b.at) ?? 0) - (timestamp(a.at) ?? 0)),
)
const result = computed(() => pageSlice(filtered.value, page.value, props.preview ? 5 : 30))
</script>

<template>
  <section
    class="gov-panel"
    :aria-labelledby="preview ? 'recent-events-title' : 'events-title'"
  >
    <div class="gov-section-heading"
      ><div
        ><h2 :id="preview ? 'recent-events-title' : 'events-title'"
          ><Clock3
            :size="18"
            aria-hidden="true"
          />{{ preview ? '最近事件' : '治理事件' }}</h2
        ><p>{{
          preview ? '来源发现、验证与策略变化的实际记录。' : '按时间倒序展示服务保留的治理记录。'
        }}</p></div
      ><button
        v-if="preview"
        class="gov-button"
        @click="emit('all')"
        >全部事件<ArrowUpRight
          :size="15"
          aria-hidden="true" /></button
      ><label
        v-else
        class="gov-inline-label"
        >级别<select
          v-model="level"
          name="event-level"
          @change="page = 1"
          ><option value="">全部级别</option
          ><option
            v-for="value in levels"
            :key="value"
            :value="value"
            >{{ eventLevel(value) }}</option
          ></select
        ></label
      ></div
    >
    <ol
      v-if="result.total"
      class="gov-timeline"
    >
      <li
        v-for="event in result.items"
        :key="event.id"
        :class="['gov-event', `level-${event.level.toLowerCase()}`]"
      >
        <div
          class="gov-event-marker"
          aria-hidden="true"
        ></div>
        <div class="gov-event-body"
          ><div class="gov-event-meta"
            ><span class="gov-event-level">{{ eventLevel(event.level) }}</span
            ><span class="gov-event-kind">{{ event.kind }}</span
            ><time :datetime="event.at || undefined">{{
              formatTime(event.at, '时间未上报')
            }}</time></div
          ><p>{{ event.message }}</p
          ><span
            v-if="event.node_name || event.subscription"
            class="gov-cell-secondary"
            >{{ [event.subscription, event.node_name].filter(Boolean).join(' · ') }}</span
          ></div
        >
      </li>
    </ol>
    <div
      v-else
      class="gov-empty"
      ><Clock3
        :size="26"
        aria-hidden="true"
      /><h3>{{ events.length ? '此级别暂无事件' : '暂无治理事件' }}</h3
      ><p>重新发现与验证执行后，真实事件将在这里显示。</p></div
    >
    <div
      v-if="!preview && result.total"
      class="gov-pagination"
      ><span>当前保留 {{ count(events.length) }} 条 · 筛选后 {{ count(result.total) }} 条</span
      ><div class="gov-pagination-buttons"
        ><button
          class="gov-button"
          aria-label="上一页事件"
          :disabled="result.page <= 1"
          @click="page = result.page - 1"
          ><ChevronLeft
            :size="18"
            aria-hidden="true" /></button
        ><span>{{ result.page }} / {{ result.pages }}</span
        ><button
          class="gov-button"
          aria-label="下一页事件"
          :disabled="result.page >= result.pages"
          @click="page = result.page + 1"
          ><ChevronRight
            :size="18"
            aria-hidden="true" /></button></div
    ></div>
  </section>
</template>
