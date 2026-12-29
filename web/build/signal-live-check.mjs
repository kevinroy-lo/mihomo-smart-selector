import { chromium } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import assert from 'node:assert/strict'
const token = execFileSync(
  'python3',
  [
    '-c',
    `import runpy;print(runpy.run_path('/var/apps/com.kevinroy.hermes/var/hermes/scripts/node-steward-alert.py')['token'](),end='')`,
  ],
  { encoding: 'utf8' },
)
const browser = await chromium.launch({ args: ['--disable-gpu'] })
try {
  const page = await browser.newPage()
  const errors = []
  page.setDefaultTimeout(10000)
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('response', (r) => {
    if (r.status() >= 500) errors.push('HTTP ' + r.status() + ' ' + new URL(r.url()).pathname)
  })
  const base = 'http://192.168.3.1:8090'
  await page.route('**/*', async (route) => {
    const req = route.request()
    assert.ok(['GET', 'HEAD'].includes(req.method()), 'Live acceptance is read-only')
    if (new URL(req.url()).origin !== base) return route.abort()
    if (req.url().includes('/api/v1/'))
      return route.continue({ headers: { ...req.headers(), Authorization: 'Bearer ' + token } })
    return route.continue()
  })
  await page.goto(base)
  await page.locator('input[type=password]').waitFor()
  await page.evaluate((t) => localStorage.setItem('mss-api-token', t), token)
  await page.reload()
  await page.locator('[data-screen=overview] h1').waitFor()
  await page.locator('.signal-status[aria-busy=false]').waitFor()
  assert.equal(await page.getByRole('alert').count(), 0)
  const expected = process.env.EXPECTED_ASSET
  if (expected) assert.ok(await page.locator(`script[src*="${expected}"]`).count())
  if (process.env.REMOVED_ID) {
    await page.goto(base + '/#/subscriptions/' + process.env.REMOVED_ID)
    await page.getByRole('heading', { name: '订阅已移除或暂不可用' }).waitFor()
    assert.equal(await page.getByRole('button', { name: '刷新', exact: true }).count(), 0)
    console.log('PASS removed detail has no refresh action')
  }
  for (const width of [320, 390, 1440]) {
    await page.setViewportSize({ width, height: 844 })
    for (const id of ['overview', 'subscriptions', 'nodes', 'publish', 'settings']) {
      await page.goto(base + '/#/' + id)
      await page.locator(`[data-screen=${id}] h1`).waitFor()
      await page.waitForTimeout(250)
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
      assert.equal(overflow, 0, `${width}/${id}`)
      console.log(width, id, 'OK')
    }
  }
  await page.goto(base + '/#/subscriptions')
  await page.locator('tbody tr.click').first().click()
  await page.locator('[data-screen=subscriptions] h1').waitFor()
  assert.equal(await page.getByRole('alert').count(), 0)
  console.log('Live subscription detail OK')
  assert.deepEqual(errors, [])
  console.log(
    'PASS live assets, authenticated APIs, 15 layouts and subscription detail; zero production mutations',
  )
} finally {
  await browser.close()
}
