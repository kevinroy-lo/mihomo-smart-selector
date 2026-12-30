import { createApp, h } from 'vue'
import { MotionConfig } from 'motion-v'
import App from './redesign/App.vue'
import './redesign/styles.css'

createApp({
  render: () => h(MotionConfig, { reducedMotion: 'user' }, { default: () => h(App) }),
}).mount('#app')
