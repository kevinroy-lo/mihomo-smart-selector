import fs from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from './fixtures.mjs'

const sourceURL = 'https://feeds.example.com/mobile-disabled.yaml'
const runRequest = () => path.join(process.env.MSS_E2E_FEED_DIR, 'managed/run-request.json')

async function readAPI(page, endpoint) {
  return page.evaluate(
    async ({ endpoint, token }) => {
      const response = await fetch('/api/v1' + endpoint, {
        headers: { Authorization: 'Bearer ' + token },
      })
      if (!response.ok) throw new Error(`Fixture API returned ${response.status}`)
      return response.json()
    },
    { endpoint, token: process.env.MSS_E2E_TOKEN },
  )
}

async function closeDiscard(page, dialog) {
  await page.keyboard.press('Escape')
  const confirm = page.locator('.confirm-card[open]').filter({ hasText: '放弃' })
  if (await confirm.count())
    await confirm.getByRole('button', { name: '确认', exact: true }).click()
  await expect(dialog).toBeHidden()
}

for (const status of [401, 409]) {
  for (const kind of ['source', 'policy']) {
    test(`${kind} form keeps HTTP ${status} inline without leaving the workbench`, async ({
      page,
    }) => {
      await page.setViewportSize({ width: 390, height: 844 })
      const endpoint = kind === 'source' ? '/subscriptions/sources' : '/policies'
      await page.route('**/api/v1' + endpoint, async (route) => {
        if (route.request().method() === 'GET') return route.continue()
        await route.fulfill({
          status,
          contentType: 'text/plain',
          body: status === 401 ? 'unauthorized' : 'conflict',
        })
      })
      await page.goto('/#/' + (kind === 'source' ? 'sources' : 'policies'))
      await expect(page.locator('.source-card, .policy-card').first()).toBeVisible()
      const trigger = page.getByRole('button', {
        name: kind === 'source' ? '添加来源' : '新建策略',
        exact: true,
      })
      await trigger.click()
      const dialog = page.getByRole('dialog', {
        name: kind === 'source' ? '添加订阅源' : '新建测速策略',
        exact: true,
      })
      await expect(dialog).toBeVisible()
      if (kind === 'source') {
        await dialog.getByLabel('订阅名称').fill('手机来源验收')
        await dialog.getByLabel('订阅链接').fill(sourceURL)
      } else {
        await dialog.getByLabel('策略标识', { exact: true }).fill('MOBILE_TEST')
        await dialog.getByLabel('显示名称', { exact: true }).fill('手机策略验收')
      }
      await dialog
        .getByRole('button', { name: kind === 'source' ? '保存订阅' : '保存策略', exact: true })
        .click()
      const alert = dialog.getByRole('alert')
      await expect(alert).toContainText(status === 401 ? '登录已失效' : '已在其他窗口修改')
      await expect(dialog).toBeVisible()
      await expect(page.locator('.access')).toHaveCount(0)
      // A modal intentionally makes the shell language selector inert.
      await page.evaluate(() => {
        localStorage.setItem('mss-locale', 'en')
        window.dispatchEvent(new StorageEvent('storage', { key: 'mss-locale', newValue: 'en' }))
      })
      await expect(page.locator('.steward-drawer[open] [role="alert"]')).toContainText(
        status === 401 ? 'session expired' : 'another window',
      )
    })
  }
}

test('new source can be disabled, saved from its fixed footer, and edited without revealing its URL', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#/sources')
  const trigger = page.getByRole('button', { name: '添加来源', exact: true })
  await trigger.click()
  const dialog = page.getByRole('dialog', { name: '添加订阅源', exact: true })
  const enable = dialog.getByRole('checkbox', { name: '参与筛选和发布', exact: true })
  await expect(enable).toBeChecked()
  await enable.uncheck()
  await dialog.getByLabel('订阅名称').fill('E2E 手机停用来源')
  await dialog.getByLabel('订阅链接').fill(sourceURL)
  await page.evaluate(async () => {
    await Promise.all(
      document
        .getAnimations()
        .filter((animation) => Number.isFinite(animation.effect?.getComputedTiming().endTime))
        .map((animation) => animation.finished.catch(() => {})),
    )
  })
  const geometry = await dialog.evaluate((element) => {
    const form = element.querySelector('form')
    const footer = element.querySelector('footer')
    form.scrollTop = form.scrollHeight
    const box = element.getBoundingClientRect()
    const foot = footer.getBoundingClientRect()
    return {
      width: box.width,
      height: box.height,
      footerBottom: foot.bottom,
      viewportWidth: innerWidth,
      viewportHeight: innerHeight,
    }
  })
  expect(geometry.width).toBe(geometry.viewportWidth)
  expect(geometry.height).toBe(geometry.viewportHeight)
  expect(geometry.footerBottom).toBeLessThanOrEqual(geometry.viewportHeight)
  await expect(dialog.getByRole('button', { name: '保存订阅', exact: true })).toHaveAttribute(
    'form',
    'steward-source-form',
  )
  await dialog.getByRole('button', { name: '保存订阅', exact: true }).click()
  await expect(dialog).toBeHidden()
  const row = page.locator('.source-card').filter({ hasText: 'E2E 手机停用来源' })
  await expect(row).toContainText('已停用')
  const board = await readAPI(page, '/subscriptions/sources')
  expect(board.sources.find((source) => source.name === 'E2E 手机停用来源').enabled).toBe(false)
  await row.getByRole('button', { name: '编辑', exact: true }).click()
  const edit = page.getByRole('dialog', { name: '编辑订阅源', exact: true })
  await expect(edit.getByLabel('订阅链接')).toHaveValue('')
  await expect(edit.getByLabel('订阅链接')).toHaveAttribute('placeholder', '留空保留原地址')
  await expect(edit.getByRole('checkbox', { name: '参与筛选和发布' })).not.toBeChecked()
  await closeDiscard(page, edit)
  await expect(row.getByRole('button', { name: '编辑', exact: true })).toBeFocused()
  await row.getByRole('button', { name: '删除', exact: true }).click()
  await page
    .locator('.confirm-card[open]')
    .getByRole('button', { name: '确认', exact: true })
    .click()
  await expect(row).toHaveCount(0)
})

test('policy steppers, region and service chips save their explicit values', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#/policies')
  await page.getByRole('button', { name: '新建策略', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '新建测速策略', exact: true })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByLabel('策略标识', { exact: true })).toBeVisible()
  await dialog.getByLabel('策略标识', { exact: true }).fill('MOBILE_E2E')
  await dialog.getByLabel('显示名称', { exact: true }).fill('E2E 手机步进器')
  await dialog.getByRole('combobox', { name: '地区范围', exact: true }).selectOption('JP')
  await dialog.getByRole('button', { name: 'YouTube', exact: true }).click()
  await expect(dialog.getByRole('button', { name: 'YouTube', exact: true })).toHaveAttribute(
    'aria-pressed',
    'true',
  )
  for (const [name, initial] of [
    ['保留节点', 6],
    ['单源上限', 6],
    ['每批测试', 12],
  ]) {
    const field = dialog.getByRole('spinbutton', { name, exact: true })
    await expect(field).toHaveValue(String(initial))
    await dialog.getByRole('button', { name: '增加' + name, exact: true }).click()
    await expect(field).toHaveValue(String(initial + 1))
    await dialog.getByRole('button', { name: '减少' + name, exact: true }).click()
    await expect(field).toHaveValue(String(initial))
    await field.press('ArrowUp')
    await expect(field).toHaveValue(String(initial + 1))
  }
  const keep = dialog.getByRole('spinbutton', { name: '保留节点', exact: true })
  await keep.fill('1')
  await expect(dialog.getByRole('button', { name: '减少保留节点', exact: true })).toBeDisabled()
  await keep.fill('128')
  await expect(dialog.getByRole('button', { name: '增加保留节点', exact: true })).toBeDisabled()
  await keep.fill('7')
  await dialog.getByRole('button', { name: '保存策略', exact: true }).click()
  await expect(dialog).toBeHidden()
  const row = page.locator('.policy-card').filter({ hasText: 'E2E 手机步进器' })
  await expect(row).toContainText('日本')
  await expect(row).toContainText('YouTube')
  const board = await readAPI(page, '/policies')
  expect(board.policies.find((policy) => policy.id === 'MOBILE_E2E')).toMatchObject({
    region: 'JP',
    services: ['youtube'],
    keep: 7,
    per_source: 7,
    batch_size: 13,
  })
  await row.getByRole('button', { name: '删除', exact: true }).click()
  await page
    .locator('.confirm-card[open]')
    .getByRole('button', { name: '确认', exact: true })
    .click()
  await expect(row).toHaveCount(0)
})
