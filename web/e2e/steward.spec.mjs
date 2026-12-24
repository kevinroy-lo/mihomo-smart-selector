import fs from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from './fixtures.mjs'

const workbenchRoutes = ['subscriptions', 'policies', 'pool', 'publish']

async function api(page, endpoint, init = {}) {
  return page.evaluate(
    async ({ endpoint, init, token }) => {
      const headers = new Headers(init.headers || {})
      headers.set('Authorization', `Bearer ${token}`)
      if (init.body) headers.set('Content-Type', 'application/json')
      const response = await fetch('/api/v1' + endpoint, { ...init, headers })
      const text = await response.text()
      let body = text
      try {
        body = JSON.parse(text)
      } catch {
        // Keep plain text response bodies available to the assertion.
      }
      return { status: response.status, body }
    },
    { endpoint, init, token: process.env.MSS_E2E_TOKEN },
  )
}

async function expectNoHorizontalOverflow(page) {
  const metrics = await page.evaluate(() => ({
    viewport: window.innerWidth,
    documentWidth: document.documentElement.scrollWidth,
    bodyWidth: document.body.scrollWidth,
  }))
  expect(
    metrics.documentWidth <= metrics.viewport,
    `Steward page overflows horizontally: ${JSON.stringify(metrics)}`,
  ).toBe(true)
}

test('Steward workbench reads and writes the isolated feed contract', async ({
  page,
  context,
}, info) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'], {
    origin: process.env.MSS_E2E_BASE_URL,
  })

  await page.goto('/#/subscriptions')
  await expect(page.getByRole('heading', { name: '订阅源', exact: true })).toBeVisible()
  await expect(page.locator('.source-card')).toHaveCount(1)

  await page.getByRole('button', { name: '添加订阅', exact: true }).click()
  const sourceDialog = page.getByRole('dialog', { name: '添加订阅源' })
  await expect(sourceDialog).toBeVisible()
  await sourceDialog.getByLabel('订阅名称').fill('E2E 第二来源')
  await sourceDialog.getByLabel('订阅链接').fill('https://feeds.example.com/demo-secondary.yaml')
  await sourceDialog.getByRole('button', { name: '保存订阅', exact: true }).click()
  const addedSource = page.locator('.source-card').filter({ hasText: 'E2E 第二来源' })
  await expect(addedSource).toBeVisible()
  const sourcesAfterAdd = await api(page, '/subscriptions/sources')
  expect(sourcesAfterAdd.status).toBe(200)
  expect(sourcesAfterAdd.body.sources.map((source) => source.name)).toContain('E2E 第二来源')

  await addedSource.getByRole('button', { name: '删除', exact: true }).click()
  const deleteDialog = page.locator('.confirm-card').filter({ hasText: '删除订阅源' })
  await expect(deleteDialog).toBeVisible()
  await deleteDialog.getByRole('button', { name: '确认', exact: true }).click()
  await expect(addedSource).toHaveCount(0)
  const sourcesAfterDelete = await api(page, '/subscriptions/sources')
  expect(sourcesAfterDelete.status).toBe(200)
  expect(sourcesAfterDelete.body.sources.map((source) => source.name)).not.toContain('E2E 第二来源')

  await page.goto('/#/policies')
  await expect(page.getByRole('heading', { name: '策略测速', exact: true })).toBeVisible()
  await expect(page.locator('.policy-card')).toHaveCount(9)
  await page.getByRole('button', { name: '新建策略', exact: true }).click()
  const policyDialog = page.locator('.steward-drawer[aria-labelledby="policy-drawer-title"]')
  await expect(policyDialog).toBeVisible()
  await policyDialog.getByRole('textbox', { name: '策略标识', exact: true }).fill('E2E')
  await policyDialog.getByRole('textbox', { name: '显示名称', exact: true }).fill('E2E 按批次')
  await policyDialog.getByRole('combobox', { name: '地区范围', exact: true }).selectOption('JP')
  await policyDialog.getByRole('spinbutton', { name: '保留节点', exact: true }).fill('2')
  await policyDialog.getByRole('spinbutton', { name: '单源上限', exact: true }).fill('1')
  await policyDialog.getByRole('spinbutton', { name: '每批测试', exact: true }).fill('2')
  await policyDialog.getByRole('button', { name: '保存策略', exact: true }).click()
  const addedPolicy = page.locator('.policy-card').filter({ hasText: 'E2E 按批次' })
  await expect(addedPolicy).toBeVisible()
  const policiesAfterSave = await api(page, '/policies')
  expect(policiesAfterSave.status).toBe(200)
  expect(policiesAfterSave.body.policies.find((policy) => policy.id === 'E2E')).toMatchObject({
    name: 'E2E 按批次',
    region: 'JP',
    keep: 2,
    per_source: 1,
    batch_size: 2,
  })

  await addedPolicy.getByRole('button', { name: '测速', exact: true }).click()
  await expect(page.getByRole('status')).toContainText('已提交「E2E 按批次」测速批次')
  const runRequest = JSON.parse(
    await fs.readFile(path.join(process.env.MSS_E2E_FEED_DIR, 'managed/run-request.json'), 'utf8'),
  )
  expect(runRequest.policy_id).toBe('E2E')

  await addedPolicy.getByRole('button', { name: '删除', exact: true }).click()
  const policyDeleteDialog = page.locator('.confirm-card').filter({ hasText: '删除测速策略' })
  await expect(policyDeleteDialog).toBeVisible()
  await policyDeleteDialog.getByRole('button', { name: '确认', exact: true }).click()
  await expect(addedPolicy).toHaveCount(0)
  const policiesAfterDelete = await api(page, '/policies')
  expect(policiesAfterDelete.status).toBe(200)
  expect(policiesAfterDelete.body.policies.map((policy) => policy.id)).not.toContain('E2E')

  await page.goto('/#/pool')
  await expect(page.getByRole('heading', { name: '高可用节点', exact: true })).toBeVisible()
  await expect(page.locator('.pool-table tbody tr')).toHaveCount(2)
  const poolFilter = page.getByRole('group', { name: '节点策略筛选' })
  await poolFilter.getByRole('button', { name: '日本', exact: true }).click()
  await expect(page.locator('.pool-table tbody tr')).toHaveCount(1)
  await expect(page.locator('.pool-table tbody')).toContainText('JP-Tokyo-01')
  await expect(page.locator('.pool-table tbody')).not.toContainText('HK-Central-02')

  await page.goto('/#/publish')
  await expect(page.getByRole('heading', { name: '发布到 Open-Box', exact: true })).toBeVisible()
  const openboxCard = page.locator('.publish-card').filter({ hasText: 'Open-Box' })
  await openboxCard.getByRole('button', { name: '复制订阅地址', exact: true }).click()
  await expect(page.getByRole('status')).toContainText('Open-Box 订阅地址已复制')
  await expect
    .poll(() => page.evaluate(() => navigator.clipboard.readText()))
    .toBe('http://192.168.1.100:8090/sub/v1/openbox/e2e-openbox-key-012345678901234567890123')

  await page.setViewportSize({ width: 1440, height: 1000 })
  for (const route of workbenchRoutes) {
    await page.goto('/#/' + route)
    await expect(page.locator('main.work > header h1')).not.toBeEmpty()
    await expectNoHorizontalOverflow(page)
    await page.screenshot({
      path: info.outputPath(`steward-${route}-desktop.png`),
      fullPage: true,
      animations: 'disabled',
    })
  }

  await page.setViewportSize({ width: 375, height: 812 })
  for (const route of workbenchRoutes) {
    await page.goto('/#/' + route)
    await expect(page.locator('main.work > header h1')).not.toBeEmpty()
    await expectNoHorizontalOverflow(page)
    await page.screenshot({
      path: info.outputPath(`steward-${route}-mobile.png`),
      fullPage: true,
      animations: 'disabled',
    })
  }
})
