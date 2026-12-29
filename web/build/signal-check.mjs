import { chromium } from '@playwright/test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { join } from 'node:path'
const browser = await chromium.launch({ args: ['--disable-gpu'] })
try {
  const page = await browser.newPage()
  const errors = []
  const writes = []
  let missing = false,
    deleted = false
  const fixture = JSON.parse(
    await readFile(join(process.env.SNAPSHOT, 'overview.json'), 'utf8'),
  ).subscriptions.filter((s) => s.kind === 'openbox')
  page.setDefaultTimeout(5500)
  page.on('pageerror', (e) => errors.push(e.message))
  let broken = false,
    reads = 0
  await page.route('**/*', async (route) => {
    const u = new URL(route.request().url())
    const path = u.pathname
    if (u.origin !== 'http://signal.test') return route.abort()
    if (path.startsWith('/api/')) {
      if (route.request().method() === 'POST') {
        if (path.endsWith('/delete')) {
          assert.equal(path, `/api/v1/subscriptions/openbox/${fixture[0].id}/delete`)
          assert.equal(route.request().postDataJSON().confirm, fixture[0].name)
          deleted = true
          return route.fulfill({
            json: { id: fixture[0].id, name: fixture[0].name, deleted: true },
          })
        }
        if (missing)
          return route.fulfill({ status: 404, json: { error: 'Open-Box 中没有这条订阅' } })
        assert.match(path, /^\/api\/v1\/subscriptions\/openbox\/[^/]+\/refresh$/)
        writes.push(path)
        if (writes.length === 2)
          return route.fulfill({ status: 502, json: { error: 'isolated failure' } })
        return route.fulfill({ json: { refreshed: true } })
      }
      assert.equal(route.request().method(), 'GET')
      if (path.endsWith('/pool')) {
        reads++
        if (broken) return route.fulfill({ status: 503, json: { error: 'offline' } })
      }
      return route.fulfill({
        json: JSON.parse(
          await readFile(join(process.env.SNAPSHOT, path.split('/').pop() + '.json'), 'utf8'),
        ),
      })
    }
    const file = path === '/' ? 'index.html' : path.slice(1)
    return route.fulfill({ path: join(process.env.DIST, file) })
  })
  await page.goto('http://signal.test/')
  await page.evaluate(() => localStorage.setItem('mss-api-token', 'isolated-test'))
  await page.reload()
  await page.waitForSelector('.signal-status:not([aria-busy=true])', { timeout: 5000 })
  assert.equal(reads, 1)
  broken = true
  await page.locator('.signal-reload').click()
  await page.getByRole('alert').filter({ hasText: '节点池' }).waitFor()
  broken = false
  await page.locator('.signal-reload').click()
  await page.locator('.signal-status:not([aria-busy=true])').waitFor()
  assert.equal(reads, 3)
  for (const width of [320, 390, 1440]) {
    await page.setViewportSize({ width, height: 844 })
    for (const id of ['overview', 'subscriptions', 'nodes', 'publish', 'settings']) {
      await page.goto('http://signal.test/#/' + id)
      await page.waitForSelector(`[data-screen="${id}"]`)
      await page.waitForTimeout(320)
      const audit = await page.evaluate(() => [
        document.documentElement.scrollWidth - innerWidth,
        visualViewport.scale,
        [...document.querySelectorAll('button, .bottom-nav a')]
          .filter((b) => {
            const r = b.getBoundingClientRect()
            return r.width && r.height && (r.width < 44 || r.height < 44)
          })
          .map((b) => b.className)
          .slice(0, 4),
      ])
      console.log(width, id, JSON.stringify(audit))
      if (audit[0] || audit[1] !== 1 || (width < 900 && audit[2].length))
        errors.push(`${width}/${id}`)
    }
  }
  await page.goto('http://signal.test/#/subscriptions/attention')
  await page.getByText(/异常订阅视图/).waitFor()
  await page.getByRole('link', { name: '查看全部' }).click()
  await page.getByText(/异常订阅视图/).waitFor({ state: 'hidden' })
  const sources = page.getByRole('checkbox', { name: /选择刷新 / })
  await sources.nth(0).check()
  await sources.nth(1).check()
  await page.getByRole('button', { name: '确认串行刷新' }).click()
  assert.equal(writes.length, 0)
  await page.getByRole('button', { name: '确认执行' }).click()
  await page.getByRole('button', { name: '重试失败项' }).click()
  await page
    .getByRole('dialog')
    .getByText(/已受理/)
    .nth(1)
    .waitFor()
  assert.equal(writes.length, 3)
  assert.equal(writes[1], writes[2])
  await page.getByRole('button', { name: '关闭', exact: true }).click()
  await page.goto('http://signal.test/#/nodes')
  const nodes = page.getByRole('checkbox', { name: /进行对比/ })
  await nodes.nth(0).check()
  await nodes.nth(1).check()
  await page.getByRole('button', { name: '查看对比' }).click()
  await page.getByRole('heading', { name: '对比节点' }).waitFor()
  console.log(
    'Validated attention route, batch confirm, retry only failed item, and node comparison',
  )
  await page.goto('http://signal.test/#/subscriptions/' + fixture[0].id)
  await page.getByRole('button', { name: '删除', exact: true }).click()
  await page.locator('#confirmName').fill(fixture[0].name)
  await page.getByRole('dialog').getByRole('button', { name: '删除订阅' }).click()
  await page.waitForURL('**/#/subscriptions')
  await page.locator('.signal-status[aria-busy=false]').waitFor()
  assert.ok(deleted)
  assert.equal(
    await page.getByRole('checkbox', { name: '选择刷新 ' + fixture[0].name, exact: true }).count(),
    0,
  )
  missing = true
  await page.goto('http://signal.test/#/subscriptions/' + fixture[1].id)
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await page.waitForURL('**/#/subscriptions')
  await page
    .getByText(/已移出列表/)
    .first()
    .waitFor()
  assert.equal(
    await page.getByRole('checkbox', { name: '选择刷新 ' + fixture[1].name, exact: true }).count(),
    0,
  )
  console.log('PASS deletion with stale snapshot + missing detail recovery')
  await page.emulateMedia({ reducedMotion: 'reduce' })
  assert.equal(
    await page.locator('.signal-reload').evaluate((e) => getComputedStyle(e).transitionDuration),
    '0s',
  )
  assert.deepEqual(errors, [])
} finally {
  await browser.close()
}
