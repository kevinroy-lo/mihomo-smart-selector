import fs from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from './fixtures.mjs'

const runRequest = () => path.join(process.env.MSS_E2E_FEED_DIR, 'managed/run-request.json')

test('publication naturally expires without keeping a green badge or claiming a client sync', async ({
  page,
}) => {
  await page.clock.install()
  await page.route('**/api/v1/subscriptions', async (route) => {
    const response = await route.fetch()
    const body = await response.json()
    const now = Math.floor(Date.now() / 1000)
    await route.fulfill({ response, json: { ...body, at: now - 5, expires: now + 3 } })
  })
  await page.goto('/#/home')
  await expect(page.locator('.home-release-card .status-chip')).toHaveText('发布有效')
  await page.clock.runFor(5000)
  await expect(page.locator('.home-release-card .status-chip')).toHaveText('发布已过期')
  await expect(page.locator('.home-release-card')).toContainText('客户端可能仍用旧节点')
  await expect(page.locator('.home-node-count')).toContainText('—')
  await expect(page.locator('.status-chip.good')).toHaveCount(0)
  await expect(page.locator('.home-subgate-note')).toHaveCount(0)
  await expect(page.locator('#workspace')).not.toContainText('已同步')
})

test('a failed refresh preserves the old snapshot and labels every Steward route as stale', async ({
  page,
}) => {
  await page.goto('/#/home')
  await expect(page.locator('.home-release-card .status-chip')).toHaveText('发布有效')
  await page.route('**/api/v1/subscriptions/sources', async (route) => {
    await route.fulfill({ status: 503, json: { error: 'isolated outage injection' } })
  })
  await page.getByRole('button', { name: '刷新状态', exact: true }).first().click()
  await expect(page.locator('.home-stale-notice')).toContainText('以下不是最新数据')
  await expect(page.locator('.home-source-list')).toContainText('演示主订阅')
  await expect(page.locator('.home-release-card .status-chip')).not.toHaveClass(/good/)
  for (const route of ['sources', 'policies', 'pool', 'publish']) {
    await page.goto('/#/' + route)
    await expect(page.locator('.home-stale-notice')).toContainText('以下不是最新数据')
    await expect(page.locator('.steward-context')).not.toContainText('发布正常')
  }
  await expect(page.locator('.publish-downstream')).toContainText('等待有效发布')
  await page.unroute('**/api/v1/subscriptions/sources')
  await page.getByRole('button', { name: '重试', exact: true }).click()
  await expect(page.locator('.home-stale-notice')).toHaveCount(0)
  await expect(page.locator('.publish-downstream')).toContainText('已发布给 Open-Box')
})

test('an active batch disables policy and node retests and the confirmation rechecks the batch', async ({
  page,
}) => {
  let running = false
  await fs.rm(runRequest(), { force: true })
  await page.route('**/api/v1/policies', async (route) => {
    const response = await route.fetch()
    const body = await response.json()
    if (running) body.batch = { status: 'running', policy_id: 'ALL', total: 12, completed: 4 }
    await route.fulfill({ response, json: body })
  })
  await page.clock.install()
  await page.goto('/#/pool')
  const retest = page.getByRole('button', { name: '复测 JP-Tokyo-01', exact: true })
  await retest.click()
  const dialog = page.getByRole('dialog', { name: '确认复测', exact: true })
  await expect(dialog).toContainText('整批测速')
  running = true
  await page.clock.runFor(20100)
  await expect(dialog.getByRole('button', { name: '开始测速', exact: true })).toBeDisabled()
  await expect(dialog.getByRole('button', { name: '开始测速', exact: true })).toHaveAttribute(
    'title',
    '期间不能提交新批次',
  )
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect(retest).toBeDisabled()
  await page.goto('/#/policies')
  await expect(page.locator('.batch-disabled-note')).toHaveText('期间不能提交新批次')
  for (const button of await page
    .locator('.policy-card footer')
    .getByRole('button', { name: '测速', exact: true })
    .all())
    await expect(button).toBeDisabled()
  await expect(page.getByRole('button', { name: '开始测速', exact: true })).toHaveCount(0)
  let requestExists = true
  try {
    await fs.access(runRequest())
  } catch {
    requestExists = false
  }
  expect(requestExists).toBe(false)
})

test('reduced motion also removes dialog, backdrop and skeleton animation durations', async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/#/sources')
  const trigger = page.getByRole('button', { name: '添加来源', exact: true })
  await trigger.click()
  const dialog = page.getByRole('dialog', { name: '添加订阅源', exact: true })
  const durations = await dialog.evaluate((element) => ({
    animation: getComputedStyle(element).animationDuration,
    transition: getComputedStyle(element).transitionDuration,
    backdrop: getComputedStyle(element, '::backdrop').animationDuration,
  }))
  expect(durations).toEqual({ animation: '0s', transition: '0s', backdrop: '0s' })
  await page.keyboard.press('Escape')
  await expect(trigger).toBeFocused()
  await page.route('**/api/v1/subscriptions/sources', async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 1200))
    await route.continue()
  })
  await page.reload()
  await expect(page.locator('.source-skeleton')).toHaveCount(2)
  expect(
    await page
      .locator('.source-skeleton .skeleton')
      .first()
      .evaluate((element) => getComputedStyle(element).animationDuration),
  ).toBe('0s')
})
