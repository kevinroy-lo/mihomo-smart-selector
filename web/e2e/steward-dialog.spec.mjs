import { test, expect } from './fixtures.mjs'

for (const kind of ['source', 'policy']) {
  test(`${kind} save locks Escape and unsaved discard remains inside native dialogs`, async ({
    page,
  }) => {
    const endpoint = kind === 'source' ? '/subscriptions/sources' : '/policies'
    let pending
    await page.route('**/api/v1' + endpoint, async (route) => {
      if (route.request().method() === 'GET') return route.continue()
      await new Promise((resolve) => {
        pending = { route, resolve }
      })
    })
    await page.goto('/#/' + (kind === 'source' ? 'sources' : 'policies'))
    await expect(
      page.locator(kind === 'source' ? '.source-card' : '.policy-card').first(),
    ).toBeVisible()
    const trigger = page.getByRole('button', {
      name: kind === 'source' ? '添加来源' : '新建策略',
      exact: true,
    })
    await trigger.click()
    const dialog = page.getByRole('dialog', {
      name: kind === 'source' ? '添加订阅源' : '新建测速策略',
      exact: true,
    })
    if (kind === 'source') {
      await dialog.getByLabel('订阅名称').fill('E2E 锁定校验')
      await dialog.getByLabel('订阅链接').fill('https://feeds.example.com/locked.yaml')
    } else {
      await dialog.getByLabel('策略标识', { exact: true }).fill('LOCKED_E2E')
      await dialog.getByLabel('显示名称', { exact: true }).fill('E2E 锁定校验')
    }
    await dialog
      .getByRole('button', { name: kind === 'source' ? '保存订阅' : '保存策略', exact: true })
      .click()
    await expect.poll(() => !!pending).toBe(true)
    await page.keyboard.press('Escape')
    await expect(dialog).toBeVisible()
    await expect(dialog.getByRole('button', { name: '保存中…', exact: true })).toBeDisabled()
    await pending.route.fulfill({ status: 409, json: { error: 'isolated conflict injection' } })
    pending.resolve()
    await expect(dialog.getByRole('alert')).toContainText('已在其他窗口修改')
    await page.keyboard.press('Escape')
    const confirmation = page.getByRole('alertdialog', {
      name: kind === 'source' ? '放弃订阅源修改' : '放弃测速策略修改',
      exact: true,
    })
    await expect(confirmation).toBeVisible()
    await confirmation.getByRole('button', { name: '取消', exact: true }).click()
    await expect(confirmation).toBeHidden()
    await expect(dialog).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(confirmation).toBeVisible()
    await expect(confirmation.getByRole('button', { name: '确认', exact: true })).toBeVisible()
    await confirmation.getByRole('button', { name: '确认', exact: true }).click()
    await expect(dialog).toBeHidden()
    await expect(trigger).toBeFocused()
  })
}
