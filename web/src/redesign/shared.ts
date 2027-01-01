import { h, defineComponent, type PropType } from 'vue'
import {
  LayoutGrid,
  Layers3,
  Network,
  Send,
  SlidersHorizontal,
  RefreshCw,
  Trash2,
  Zap,
  Search,
  AlertTriangle,
  ArrowRight,
  ArrowLeft,
  Moon,
  Sun,
  Lock,
  Plus,
  LogOut,
} from '@lucide/vue'

const ICONS: Record<string, unknown> = {
  overview: LayoutGrid,
  subscriptions: Layers3,
  nodes: Network,
  publish: Send,
  settings: SlidersHorizontal,
  refresh: RefreshCw,
  trash: Trash2,
  bolt: Zap,
  search: Search,
  alert: AlertTriangle,
  arrow: ArrowRight,
  back: ArrowLeft,
  moon: Moon,
  sun: Sun,
  lock: Lock,
  plus: Plus,
  logout: LogOut,
}

export const Icon = defineComponent({
  name: 'Icon',
  props: {
    name: { type: String as PropType<string>, required: true },
    size: { type: Number, default: 16 },
  },
  setup(props) {
    return () => {
      const component = ICONS[props.name]
      return component ? h(component as never, { size: props.size }) : null
    }
  },
})

export const STATE_LABEL: Record<string, string> = {
  ok: '可用',
  degraded: '低可用',
  dead: '无可用节点',
  untested: '未测',
  expired: '已过期',
  paused: 'Open-Box 使用中',
}

export const BIZ_ORDER = ['AI', 'YOUTUBE', 'SPOTIFY', 'X']
export const BIZ_LABEL: Record<string, string> = {
  AI: 'AI',
  YOUTUBE: 'YouTube',
  SPOTIFY: 'Spotify',
  X: 'X',
}

export function ago(ts: number, now: number): string {
  if (!ts) return '—'
  const d = now - ts
  if (d < 0) return '刚刚'
  if (d < 60) return '刚刚'
  if (d < 3600) return Math.round(d / 60) + ' 分钟前'
  if (d < 86400) return Math.round(d / 3600) + ' 小时前'
  return Math.round(d / 86400) + ' 天前'
}

export function clock(ts: number): string {
  if (!ts) return '—'
  const d = new Date(ts * 1000)
  return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0')
}

export function pct(a: number, b: number): number {
  return b > 0 ? Math.round((a / b) * 100) : 0
}

export function splitName(name: string): {
  src: string
  region: string
  feat: string
  biz: string
} {
  const [body, biz] = name.split(' · ')
  const parts = body.split('-')
  let feat = ''
  if (parts.length > 1 && !/\d{2}$/.test(parts[parts.length - 1])) feat = parts.pop() || ''
  const region = parts.pop() || ''
  return { src: parts.join('-'), region, feat, biz: biz || '' }
}
