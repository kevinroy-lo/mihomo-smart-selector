// The document hash is the route, so a cross-page link cannot name a sub-panel
// that lives further down a page. A short-lived, single-use intent bridges the
// click and the lazily loaded panel that renders after the route changes.
const intentLifetimeMs = 10_000
let pending: { id: string; at: number } | null = null

export const ipIntelligencePanelID = 'ip-intelligence'

export function requestPanelFocus(id: string) {
  pending = { id, at: Date.now() }
}

// The first consumer wins; a stale or mismatched intent is dropped, never replayed.
export function consumePanelFocus(id: string): boolean {
  const intent = pending
  pending = null
  return intent !== null && intent.id === id && Date.now() - intent.at <= intentLifetimeMs
}

// Panels above the target load asynchronously and can grow after mount. Keep
// aligning it while the layout settles so an early page scroll limit cannot
// leave the deep-linked panel below the viewport top.
export function scrollPanelIntoView(target: HTMLElement, timeoutMs = 5000) {
  const deadline = Date.now() + timeoutMs
  function align() {
    const absoluteTop = target.getBoundingClientRect().top + window.scrollY
    window.scrollTo({ left: window.scrollX, top: absoluteTop, behavior: 'auto' })
    if (Math.abs(target.getBoundingClientRect().top) <= 1 || Date.now() >= deadline) return
    target.scrollIntoView({ block: 'start', inline: 'nearest' })
    if (Math.abs(target.getBoundingClientRect().top) > 1) requestAnimationFrame(align)
  }
  requestAnimationFrame(align)
}
