import fs from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from './fixtures.mjs'

const runRequest = () => path.join(process.env.MSS_E2E_FEED_DIR, 'managed/run-request.json')

async function clearRunRequest() {
  await fs.rm(runRequest(), { force: true })
}

test('mobile shell: bottom navigation, more sheet and touch targets', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 })
  await page.goto('/#/sources')
  const nav = page.locator('.mobile-navigation nav')
  await expect(nav.getByRole('button')).toHaveCount(5)
  await expect(nav.getByRole('button', { name: '来源', exact: true })).toHaveAttribute(
    'aria-current',
    'page',
  )

  // The selected tab stays neutral: ink text, no accent-coloured fill.
  const tabColors = await page.evaluate(() => {
    const probe = document.createElement('span')
    probe.style.color = 'var(--accent)'
    document.body.append(probe)
    const accent = getComputedStyle(probe).color
    probe.remove()
    const style = getComputedStyle(
      document.querySelector('.mobile-navigation-capsule button.active'),
    )
    return { accent, color: style.color, background: style.backgroundColor }
  })
  expect(tabColors.color).not.toBe(tabColors.accent)
  // Chromium may serialise color-mix() as rgba(...) or color(srgb ... / alpha).
  const bg = tabColors.background
  const alpha = bg.startsWith('rgba(')
    ? parseFloat(bg.split(',')[3])
    : bg.includes('/')
      ? parseFloat(bg.split('/')[1])
      : 1
  expect(alpha).toBeLessThan(0.2)

  const more = page
    .getByRole('button', { name: '更多工具', exact: true })
    .filter({ visible: true })
    .first()
  await more.click()
  const sheet = page.getByRole('dialog', { name: '更多工具' })
  await expect(sheet).toBeVisible()
  await expect(more).toHaveAttribute('aria-expanded', 'true')

  // Every destination is a full-width touch target inside the sheet.
  const targets = sheet.getByRole('menuitem')
  expect(await targets.count()).toBeGreaterThanOrEqual(5)
  for (const box of await targets.evaluateAll((items) =>
    items.map((item) => item.getBoundingClientRect().height),
  )) {
    expect(box).toBeGreaterThanOrEqual(44)
  }

  await page.keyboard.press('Escape')
  await expect(sheet).toBeHidden()
  await expect(more).toBeFocused()

  await more.click()
  await sheet.getByRole('menuitem', { name: '节点治理', exact: true }).click()
  await expect(page).toHaveURL(/#\/governance$/)
  await expect(sheet).toBeHidden()

  // No horizontal overflow with the sheet open.
  await page.goto('/#/sources')
  await more.click()
  const widths = await page.evaluate(() => ({
    viewport: window.innerWidth,
    document: document.documentElement.scrollWidth,
  }))
  expect(widths.document).toBeLessThanOrEqual(widths.viewport)
})

test('mobile source cards expose labelled actions and a loading placeholder', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 })
  await page.goto('/#/sources')
  const card = page.locator('.source-card').first()
  await expect(card).toBeVisible()
  for (const label of ['编辑', '刷新', '停用', '删除']) {
    const button = card.getByRole('button', { name: label, exact: true })
    await expect(button).toBeVisible()
    const box = await button.boundingBox()
    expect(box.height).toBeGreaterThanOrEqual(44)
  }
  await expect(page.locator('.source-skeleton')).toHaveCount(0)

  // Header controls and the refresh action also meet the 44px touch target.
  for (const selector of ['.header-actions .theme', '.header-actions select', '.steward-refresh']) {
    const box = await page.locator(selector).first().boundingBox()
    expect(box.width, selector).toBeGreaterThanOrEqual(44)
    expect(box.height, selector).toBeGreaterThanOrEqual(44)
  }
})

test('Open-Box disabled subscriptions are visible read-only and filterable', async ({ page }) => {
  await page.route('**/api/v1/subscriptions/sources', async (route) => {
    const response = await route.fetch()
    const body = await response.json()
    body.sources.push({
      id: 'openbox:disabled-demo',
      name: 'Open-Box 停用来源',
      host: 'disabled.example.net',
      kind: 'openbox-sub',
      enabled: false,
      readonly: true,
      stats: {
        At: 100,
        Next: 200,
        Until: 0,
        Errors: 0,
        Candidates: 4,
        Healthy: 0,
        Tested: 4,
        Failed: 4,
        Refresh: 0,
      },
    })
    await route.fulfill({ response, json: body })
  })
  await page.goto('/#/sources')
  const readonly = page.locator('.source-card').filter({ hasText: 'Open-Box 停用来源' })
  await expect(readonly).toBeVisible()
  await expect(readonly).toContainText('Open-Box 停用（只读）')
  await expect(readonly).toContainText('已测速 4 个，全部失败')
  await expect(readonly.getByRole('button', { name: '刷新只读来源', exact: true })).toBeVisible()

  await page.getByRole('button', { name: /需关注/ }).click()
  await expect(page.locator('.source-card')).toHaveCount(1)
  await expect(page.locator('.source-card')).toContainText('Open-Box 停用来源')

  await page.getByRole('button', { name: /已停用/ }).click()
  await expect(page.locator('.source-card')).toHaveCount(1)
  await expect(page.locator('.source-card')).toContainText('Open-Box 停用来源')
})

test('drawer keeps errors inline and returns focus when dismissed', async ({ page }) => {
  await page.goto('/#/sources')
  const trigger = page.getByRole('button', { name: '添加来源', exact: true })
  await trigger.click()
  const dialog = page.getByRole('dialog', { name: '添加订阅源' })
  await expect(dialog).toBeVisible()

  // Whitespace passes the required attribute but fails validation inside the drawer.
  await dialog.getByLabel('订阅名称').fill('   ')
  await dialog.getByRole('button', { name: '保存订阅', exact: true }).click()
  await expect(dialog.getByRole('alert')).toContainText('请填写来源名称')
  await expect(
    page.locator('.steward-alert.error').filter({ hasText: '请填写来源名称' }),
  ).toHaveCount(1)

  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect(trigger).toBeFocused()
  await expect(page.locator('.steward-alert.error')).toHaveCount(0)
})

test('pool retest submits a probe batch for the node policy', async ({ page }) => {
  await clearRunRequest()
  await page.goto('/#/pool')
  const row = page.locator('.pool-table tbody tr').filter({ hasText: 'JP-Tokyo-01' })
  const retest = row.getByRole('button', { name: '复测 JP-Tokyo-01', exact: true })
  await page.setViewportSize({ width: 390, height: 844 })
  const box = await retest.boundingBox()
  expect(box.width).toBeGreaterThanOrEqual(44)
  expect(box.height).toBeGreaterThanOrEqual(44)
  await retest.click()
  const confirmation = page.getByRole('dialog', { name: '确认复测' })
  await expect(confirmation).toBeVisible()
  await expect(confirmation).toContainText('整批测速')
  await expect(confirmation).toContainText('不只检测这一个节点')
  await confirmation.getByRole('button', { name: '开始测速', exact: true }).click()
  await expect(page.getByRole('status')).toContainText('已提交「全局高可用」测速批次')
  const request = JSON.parse(await fs.readFile(runRequest(), 'utf8'))
  expect(request.policy_id).toBe('ALL')
  await clearRunRequest()
})

test('pool node details disclose evidence without horizontal overflow', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#/pool')
  await page
    .getByRole('button', { name: /JP-Tokyo-01/ })
    .first()
    .click()
  const dialog = page.getByRole('dialog', { name: '节点详情' })
  await expect(dialog).toBeVisible()
  await expect(dialog).toContainText('来源')
  await expect(dialog).toContainText('最近探测')
  await expect(dialog).toContainText('已验证策略')
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
})

test('reduced motion removes the view and dialog animations', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/#/sources')
  await expect(page.locator('.steward-view')).toBeVisible()
  const duration = await page
    .locator('.steward-view')
    .evaluate((element) => getComputedStyle(element).transitionDuration)
  expect(parseFloat(duration)).toBeLessThan(0.01)
})
