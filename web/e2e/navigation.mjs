import { expect } from '@playwright/test'

// Navigate the visible shell without clicking descendants hidden inside <details>.
export async function navigateTo(page, label) {
  const visibleButton = () =>
    page.getByRole('button', { name: label, exact: true }).filter({ visible: true }).first()
  if (await visibleButton().count()) return visibleButton().click()

  const mobileMore = page
    .getByRole('button', { name: /^(更多工具|More tools)$/, exact: true })
    .filter({ visible: true })
    .first()
  if (await mobileMore.count()) {
    if ((await mobileMore.getAttribute('aria-expanded')) !== 'true') await mobileMore.click()
    return page
      .getByRole('menuitem', { name: label, exact: true })
      .filter({ visible: true })
      .first()
      .click()
  }

  const advanced = page.locator('.advanced-navigation:visible').first()
  if ((await advanced.count()) && !(await advanced.evaluate((element) => element.open))) {
    await advanced.locator(':scope > summary').click()
  }
  return visibleButton().click()
}

export { expect }
