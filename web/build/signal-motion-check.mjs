import { chromium } from '@playwright/test'
import assert from 'node:assert/strict'
import { createSignalFixture } from './signal-fixture.mjs'
import { mkdir, writeFile } from 'node:fs/promises'
import { join } from 'node:path'

const origin = process.env.CANDIDATE_ORIGIN || 'http://127.0.0.1:19090'
const browser = await chromium.launch({ args: ['--disable-gpu'] })
const errors = []
const serverFailures = []
let expectedFailureConsole = 0
const requests = []
const layouts = []
let activeWrites = 0,
  maxActiveWrites = 0
const fixture = createSignalFixture()
try {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 } })
  const page = await context.newPage()
  page.setDefaultTimeout(8000)
  page.on('pageerror', (error) => errors.push(`pageerror: ${error.message}`))
  page.on('console', (message) => {
    if (message.type() !== 'error') return
    const location = message.location().url
    if (
      message.text() ===
        'Failed to load resource: the server responded with a status of 502 (Bad Gateway)' &&
      location === origin + '/api/v1/subscriptions/openbox/source-b/refresh'
    ) {
      expectedFailureConsole++
      return
    }
    errors.push(`console: ${message.text()} at ${location}`)
  })
  page.on('response', (response) => {
    if (response.status() >= 500)
      serverFailures.push({ status: response.status(), path: new URL(response.url()).pathname })
  })
  await page.route('**/*', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.origin !== origin) return route.abort()
    if (!url.pathname.startsWith('/api/')) return route.continue()
    if (request.method() !== 'GET') {
      const path = url.pathname
      requests.push(path)
      activeWrites++
      maxActiveWrites = Math.max(maxActiveWrites, activeWrites)
      await new Promise((resolve) => setTimeout(resolve, 150))
      activeWrites--
      if (path.includes('/source-a/refresh')) return route.fulfill({ json: { refreshed: true } })
      if (
        path.includes('/source-b/refresh') &&
        requests.filter((p) => p.includes('/source-b/refresh')).length > 1
      )
        return route.fulfill({ json: { refreshed: true } })
      if (path.includes('/source-b/refresh'))
        return route.fulfill({ status: 502, json: { error: '隔离测试失败' } })
      if (path.endsWith('/delete'))
        return route.fulfill({ json: { id: 'source-a', name: '测试来源 A', deleted: true } })
      if (path.endsWith('/policies/run')) return route.fulfill({ json: { accepted: true } })
      return route.fulfill({ json: { refreshed: true } })
    }
    const data = url.pathname.endsWith('/overview')
      ? fixture.overview
      : url.pathname.endsWith('/pool')
        ? fixture.pool
        : url.pathname.endsWith('/policies')
          ? fixture.policies
          : url.pathname.endsWith('/publication')
            ? fixture.publication
            : { status: 'ok' }
    return route.fulfill({ json: data })
  })
  await page.goto(origin)
  await page.evaluate(() => localStorage.setItem('mss-api-token', 'isolated-test'))
  await page.reload()
  await page.locator('[data-screen="overview"]').waitFor()
  await page.locator('.signal-status[aria-busy="false"]').waitFor()

  const motionCheck = await page.evaluate(async () => {
    await document.fonts.ready
    return {
      count: document.querySelectorAll('number-flow-vue').length,
      view: getComputedStyle(document.querySelector('.motion-view')).opacity,
      shell: document.querySelector('.motion-view')?.getAttribute('data-screen'),
    }
  })
  assert.ok(motionCheck.count > 0, 'dashboard renders NumberFlow custom elements')
  assert.equal(motionCheck.shell, 'overview')
  const metric = page.locator('.ov-facts number-flow-vue').first()
  assert.equal(
    await metric.getAttribute('aria-label'),
    String(fixture.publication.total),
    'NumberFlow exposes the real KPI through its accessible label',
  )
  const normalMotion = await page.evaluate(async () => {
    document.querySelector('.bottom-nav a[href="#/subscriptions"]').click()
    const samples = []
    for (let i = 0; i < 12; i++) {
      await new Promise(requestAnimationFrame)
      const style = getComputedStyle(document.querySelector('.motion-view'))
      samples.push({ opacity: Number(style.opacity), transform: style.transform })
    }
    return samples
  })
  assert.ok(
    normalMotion.some((sample) => sample.opacity < 0.99),
    'normal navigation actually animates',
  )
  await page.waitForTimeout(230)
  assert.equal(
    await page.locator('.motion-view').evaluate((el) => getComputedStyle(el).opacity),
    '1',
  )
  await page.goto(`${origin}/#/overview`)
  await page.locator('[data-screen="overview"] h1').waitFor()
  await metric.evaluate((el) => {
    window.__metricAnimations = 0
    el.addEventListener('animationsstart', () => window.__metricAnimations++)
  })
  fixture.publication.total += 1
  await page.locator('.signal-reload').click()
  await page.waitForFunction(
    () => document.querySelector('.ov-facts number-flow-vue')?.getAttribute('aria-label') === '7',
  )
  assert.ok(
    await page.evaluate(() => window.__metricAnimations > 0),
    'changed KPI animates without remounting the workspace',
  )

  for (const width of [320, 390, 1440]) {
    await page.setViewportSize({ width, height: 844 })
    for (const id of ['overview', 'subscriptions', 'nodes', 'publish', 'settings']) {
      await page.goto(`${origin}/#/${id}`)
      await page.locator(`[data-screen="${id}"] h1`).waitFor()
      await page.waitForTimeout(230)
      const metrics = await page.evaluate(() => ({
        overflow: document.documentElement.scrollWidth - innerWidth,
        scale: visualViewport.scale,
        screen: document.querySelector('[data-screen]')?.getAttribute('data-screen'),
        undersized: [...document.querySelectorAll('button, .bottom-nav a')].filter((e) => {
          const r = e.getBoundingClientRect()
          return r.width > 0 && r.height > 0 && (r.width < 44 || r.height < 44)
        }).length,
        active: document.querySelector('.bottom-nav a[aria-current="page"]')?.textContent?.trim(),
      }))
      assert.equal(metrics.overflow, 0, `${width}/${id} horizontal overflow`)
      assert.equal(metrics.scale, 1, `${width}/${id} visual scale`)
      assert.equal(metrics.screen, id, `${width}/${id} content route`)
      if (width < 900) assert.equal(metrics.undersized, 0, `${width}/${id} undersized controls`)
      if (width < 900) assert.ok(metrics.active, `${width}/${id} current nav item is announced`)
      console.log('layout', width, id, JSON.stringify(metrics))
      layouts.push({ width, id, ...metrics })
    }
  }

  await page.goto(`${origin}/#/subscriptions`)
  const keyboardCheckbox = page.getByRole('checkbox', { name: '选择刷新 测试来源 A', exact: true })
  await keyboardCheckbox.focus()
  await keyboardCheckbox.press('Space')
  assert.equal(await keyboardCheckbox.isChecked(), true)
  assert.equal(
    new URL(page.url()).hash,
    '#/subscriptions',
    'checkbox Space does not activate row navigation',
  )
  await keyboardCheckbox.press('Space')
  assert.equal(await keyboardCheckbox.isChecked(), false)

  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${origin}/#/subscriptions`)
  const first = page.getByRole('checkbox', { name: '选择刷新 测试来源 A', exact: true })
  const second = page.getByRole('checkbox', { name: '选择刷新 测试来源 B', exact: true })
  await first.check()
  await second.check()
  const bar = page.locator('.selection-bar')
  await bar.waitFor()
  const reducedStyle = await bar.evaluate((el) => ({
    transform: getComputedStyle(el).transform,
    transition: getComputedStyle(el).transitionDuration,
  }))
  assert.equal(reducedStyle.transform, 'none')
  assert.match(reducedStyle.transition, /0s/)
  assert.match(await bar.innerText(), /已选 2 条/)
  await page.getByRole('searchbox', { name: '搜索订阅' }).fill('测试来源 A')
  assert.match(await bar.innerText(), /1 条在当前筛选外/)
  await page.getByRole('button', { name: '清空搜索' }).click()
  await page.getByRole('button', { name: '刷新 测试来源 A', exact: true }).click()
  await page.getByRole('dialog', { name: '确认刷新 1 条订阅？' }).waitFor()
  assert.equal(
    requests.length,
    0,
    'single-row confirmation does not expand to existing multi-selection',
  )
  await page.getByRole('button', { name: '关闭', exact: true }).click()
  await page.getByRole('button', { name: '确认串行刷新' }).click()
  const dialog = page.getByRole('dialog', { name: '确认刷新 2 条订阅？' })
  await dialog.waitFor()
  assert.equal(requests.length, 0, 'confirmation has zero writes')
  await page.keyboard.press('Escape')
  await dialog.waitFor({ state: 'hidden' })
  assert.equal(
    await bar
      .getByRole('button', { name: '确认串行刷新' })
      .evaluate((el) => el === document.activeElement),
    true,
    'Escape restores focus to dialog trigger',
  )

  await page.getByRole('button', { name: '确认串行刷新' }).click()
  await page.getByRole('dialog').getByRole('button', { name: '确认执行' }).click()
  await page.getByRole('dialog').getByText('正在请求', { exact: false }).first().waitFor()
  await page.keyboard.press('Escape')
  assert.equal(await dialog.evaluate((el) => el.open), true, 'running batch cannot be dismissed')
  await page.getByText('失败：隔离测试失败').waitFor()
  assert.equal(requests.length, 2, 'batch writes each selected stable ID once before retry')
  await page.getByRole('dialog').getByRole('button', { name: '重试失败项' }).click()
  await page.getByRole('dialog').getByText('已受理（等待后续处理）').nth(1).waitFor()
  assert.equal(requests.length, 3, 'retry writes only failed source ID')
  assert.equal(requests[2], requests[1])
  assert.notEqual(requests[2], requests[0])
  assert.equal(maxActiveWrites, 1, 'batch refreshes are serialized')
  await page.getByRole('button', { name: '关闭', exact: true }).click()

  await page.getByRole('button', { name: '切换深浅色' }).last().click()
  await page.goto(`${origin}/#/nodes`)
  const checkboxes = page.getByRole('checkbox', { name: /进行对比/ })
  await checkboxes.nth(0).check()
  await checkboxes.nth(1).check()
  await page.getByRole('button', { name: '查看对比' }).click()
  await page.getByRole('heading', { name: '对比节点' }).waitFor()
  assert.equal(
    await page.locator('.node-compare').evaluate((el) => getComputedStyle(el).transform),
    'none',
  )
  await page.keyboard.press('Escape').catch(() => {})
  await page.getByRole('button', { name: '关闭对比' }).click()

  await page.goto(`${origin}/#/publish`)
  await page.getByRole('button', { name: /立即测速一轮/ }).click()
  const publishDialog = page.getByRole('dialog', { name: '确认全局测速？' })
  await publishDialog.waitFor()
  assert.equal(
    requests.filter((p) => p.endsWith('/policies/run')).length,
    0,
    'global batch confirmation has zero writes',
  )
  assert.match(await publishDialog.innerText(), /不是单节点复测/)
  await publishDialog.getByRole('button', { name: '取消' }).click()
  await page.getByRole('heading', { name: '发布', exact: true }).waitFor()

  await page.goto(`${origin}/#/subscriptions/source-a`)
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await page.getByRole('status').filter({ hasText: 'Feed 重读请求已提交' }).waitFor()
  assert.match(
    await page.getByRole('status').filter({ hasText: 'Feed 重读请求已提交' }).innerText(),
    /探测与发布/,
  )
  assert.deepEqual(serverFailures, [
    { status: 502, path: '/api/v1/subscriptions/openbox/source-b/refresh' },
  ])
  assert.equal(expectedFailureConsole, 1, 'only the injected failure resource is expected')
  assert.deepEqual(errors, [])
  const reportDir = join(process.env.TMPDIR, 'steward-motion-verification')
  await mkdir(reportDir, { recursive: true })
  await writeFile(
    join(reportDir, 'motion-check.json'),
    JSON.stringify(
      {
        passed: true,
        layoutCount: layouts.length,
        layouts,
        maxActiveWrites,
        requests,
        expectedServerFailures: serverFailures,
        unexpectedErrors: errors,
        normalMotionVerified: true,
        numberFlowVerified: true,
        reducedMotionVerified: true,
      },
      null,
      2,
    ),
  )
  if (process.env.PREVIEW_FILE) {
    const preview = await browser.newPage({ viewport: { width: 390, height: 844 } })
    const previewErrors = []
    preview.on('pageerror', (error) => previewErrors.push(error.message))
    await preview.route(/^https?:\/\//, (route) => {
      previewErrors.push('offline preview attempted network: ' + route.request().url())
      return route.abort()
    })
    await preview.goto('file://' + process.env.PREVIEW_FILE)
    await preview.getByRole('heading', { name: '信号台', exact: true }).waitFor()
    await preview.waitForTimeout(350)
    await preview.screenshot({ path: join(reportDir, 'overview-390-dark.png'), fullPage: true })
    await preview.locator('.bottom-nav a[href="#/subscriptions"]').click()
    await preview.getByRole('heading', { name: '订阅', exact: true }).waitFor()
    await preview.getByRole('checkbox', { name: '选择刷新 测试来源 A', exact: true }).check()
    await preview.waitForTimeout(220)
    await preview.screenshot({
      path: join(reportDir, 'subscriptions-390-dark.png'),
      fullPage: true,
    })
    await preview.getByRole('button', { name: '切换深浅色' }).last().click()
    await preview.screenshot({
      path: join(reportDir, 'subscriptions-390-light.png'),
      fullPage: true,
    })
    await preview.setViewportSize({ width: 1440, height: 960 })
    await preview.locator('.nav a[href="#/"]').click()
    await preview.getByRole('heading', { name: '信号台', exact: true }).waitFor()
    await preview.waitForTimeout(350)
    await preview.screenshot({ path: join(reportDir, 'overview-1440-light.png'), fullPage: true })
    assert.deepEqual(previewErrors, [], 'self-contained preview runs with zero external requests')
    console.log('PASS self-contained preview, mobile selection tray, both themes and screenshots')
    await preview.close()
  }
  console.log(
    'PASS isolated UI interactions, stable-ID writes, retry-only-failed, dialogs, reduced motion, mobile controls and zero page errors',
  )
} finally {
  await browser.close()
}
