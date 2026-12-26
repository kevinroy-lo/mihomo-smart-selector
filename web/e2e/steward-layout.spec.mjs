import fs from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { test, expect, monitorFixture } from './fixtures.mjs'

const routes = {
  home: '.home-view',
  sources: '.source-panel',
  policies: '.policy-grid',
  pool: '.pool-panel',
  publish: '.publish-card',
  governance: '.governance',
  scan: '.scan-workbench',
  monitor: '.monitor-hub',
  connectivity: '.connectivity-page',
  nodes: '.catalog',
  history: '.history-page',
  settings: '.settings-workspace',
}

async function settled(page) {
  await page.evaluate(async () => {
    await document.fonts.ready
    for (let pass = 0; pass < 3; pass++) {
      const finite = document.getAnimations().filter((animation) => {
        const timing = animation.effect?.getComputedTiming()
        return timing && Number.isFinite(timing.endTime)
      })
      if (!finite.length) break
      await Promise.all(finite.map((animation) => animation.finished.catch(() => {})))
    }
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))
  })
}

async function layoutReport(page, mobile) {
  return page.evaluate((mobile) => {
    const visible = (element) => {
      const box = element.getBoundingClientRect()
      return (
        element.checkVisibility({ checkVisibilityCSS: true, checkOpacity: true }) &&
        box.width > 0 &&
        box.height > 0
      )
    }
    const boxes = [...document.querySelectorAll('button')].filter(visible).map((element) => {
      const box = element.getBoundingClientRect()
      return {
        label: element.getAttribute('aria-label') || element.textContent.trim(),
        width: box.width,
        height: box.height,
      }
    })
    const nav = [...document.querySelectorAll('.mobile-navigation-capsule button')].filter(visible)
    const alpha = (color) => {
      if (color.startsWith('rgba(')) return parseFloat(color.split(',')[3])
      if (color.includes('/')) return parseFloat(color.split('/')[1])
      return color === 'transparent' ? 0 : 1
    }
    const accentProbe = document.createElement('span')
    accentProbe.style.color = 'var(--accent)'
    document.body.append(accentProbe)
    const accent = getComputedStyle(accentProbe).color
    accentProbe.remove()
    const active = [
      ...document.querySelectorAll(
        '.mobile-navigation-capsule button.active, .segmented button.selected, .service-pills button.selected',
      ),
    ]
      .filter(visible)
      .map((element) => {
        const style = getComputedStyle(element)
        return {
          label: element.textContent.trim(),
          alpha: alpha(style.backgroundColor),
          color: style.color,
          accent,
        }
      })
    const inputs = [
      ...document.querySelectorAll(
        '#workspace input:not([type=checkbox]), #workspace select, dialog[open] input:not([type=checkbox]), dialog[open] select',
      ),
    ]
      .filter(visible)
      .map((element) => ({
        name: element.name || element.id || element.getAttribute('aria-label'),
        fontSize: parseFloat(getComputedStyle(element).fontSize),
      }))
    const offenders = [...document.querySelectorAll('#workspace *')]
      .filter(visible)
      .filter((element) => element.getBoundingClientRect().right > innerWidth)
      .map((element) => {
        const box = element.getBoundingClientRect()
        return {
          tag: element.tagName,
          className: element.className,
          right: box.right,
          width: box.width,
          text: element.textContent.trim().slice(0, 100),
        }
      })
    return {
      overflow:
        Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) - innerWidth,
      undersized: mobile ? boxes.filter((box) => box.width < 44 || box.height < 44) : [],
      buttonCount: boxes.length,
      navCount: nav.length,
      navTops: nav.map((element) => element.getBoundingClientRect().top),
      active,
      smallInputs: mobile ? inputs.filter((input) => input.fontSize < 16) : [],
      viewportScale: visualViewport?.scale || 1,
      offenders,
    }
  }, mobile)
}

function assertLayout(report, key, mobile) {
  expect(report.overflow, key + ' horizontal overflow').toBeLessThanOrEqual(0)
  expect(report.undersized, key + ' undersized controls').toEqual([])
  expect(report.smallInputs, key + ' inputs may trigger iOS zoom').toEqual([])
  expect(report.viewportScale, key + ' zoom').toBe(1)
  if (mobile) {
    expect(report.navCount, key + ' navigation count').toBe(5)
    expect(
      new Set(report.navTops.map((top) => Math.round(top))).size,
      key + ' navigation wraps',
    ).toBe(1)
  }
  for (const active of report.active) {
    expect(active.color, key + ' active text uses accent').not.toBe(active.accent)
    expect(active.alpha, key + ' opaque active background').toBeLessThan(0.2)
  }
}

for (const locale of ['zh-CN', 'en']) {
  test(`${locale}: all twelve routes fit 320, 390 and 1440 with strict mobile controls`, async ({
    page,
  }, info) => {
    test.setTimeout(180000)
    // Isolated UI fixture: the development controller has no governance service.
    await page.route('**/api/v1/governance', async (route) => {
      await route.fulfill({
        json: {
          enabled: false,
          mode: 'observe',
          connected: false,
          updated_at: new Date().toISOString(),
          settings: {
            enabled: false,
            discovery_seconds: 60,
            requests_per_minute: 12,
            max_inflight: 1,
            candidate_limit: 6,
            probe_timeout_ms: 3500,
          },
          summary: {
            subscriptions: 0,
            nodes: 0,
            healthy: 0,
            unknown: 0,
            cooling: 0,
            removed: 0,
            policies: 0,
          },
          queue: { running: 0, pending: 0, used: 0, limit: 12, deferred: 0, oldest_seconds: 0 },
          subscriptions: [],
          nodes: [],
          policies: [],
          groups: [],
          events: [],
          capabilities: { controller_read: false, candidate_probe: false, production_write: false },
        },
      })
    })
    await monitorFixture(page)
    await page.addInitScript((value) => localStorage.setItem('mss-locale', value), locale)
    const errors = []
    let current = ''
    page.on('console', (message) => {
      if (message.type() === 'error') errors.push({ route: current, error: message.text() })
    })
    page.on('pageerror', (error) => errors.push({ route: current, error: error.message }))
    page.on('response', (response) => {
      if (response.status() >= 500)
        errors.push({ route: current, status: response.status(), url: response.url() })
    })
    const reportPath = path.join(os.tmpdir(), `node-steward-layout-${locale}.json`)
    const reports = []
    const issues = []
    try {
      for (const width of [320, 390, 1440]) {
        const mobile = width < 500
        await page.setViewportSize({ width, height: mobile ? 844 : 1000 })
        for (const [route, selector] of Object.entries(routes)) {
          current = `${locale}/${width}/${route}`
          await page.goto('/#/' + route)
          await expect(page.locator(selector)).toBeVisible()
          await expect(page.locator('html')).toHaveAttribute('lang', locale)
          await settled(page)
          const report = { locale, width, route, ...(await layoutReport(page, mobile)) }
          reports.push(report)
          await fs.writeFile(reportPath, JSON.stringify({ reports, errors }, null, 2))
          if (report.overflow > 0) issues.push({ route: current, overflow: report.overflow })
          if (report.undersized.length)
            issues.push({ route: current, undersized: report.undersized })
          if (report.smallInputs.length)
            issues.push({ route: current, smallInputs: report.smallInputs })
          if (report.viewportScale !== 1)
            issues.push({ route: current, zoom: report.viewportScale })
          if (
            mobile &&
            (report.navCount !== 5 ||
              new Set(report.navTops.map((top) => Math.round(top))).size !== 1)
          )
            issues.push({ route: current, navCount: report.navCount, navTops: report.navTops })
          for (const active of report.active)
            if (active.alpha >= 0.2 || active.color === active.accent)
              issues.push({ route: current, active })
        }
      }
      expect(reports).toHaveLength(Object.keys(routes).length * 3)
      expect(issues, 'all route layout violations').toEqual([])
      expect(errors, 'unexpected console, JS or HTTP errors').toEqual([])
      await info.attach('layout-report', { path: reportPath, contentType: 'application/json' })
    } finally {
      await fs.writeFile(reportPath, JSON.stringify({ reports, errors }, null, 2))
    }
  })
}

test('more tools and both full-screen forms fit narrow mobile screens', async ({ page }) => {
  for (const width of [320, 390]) {
    await page.setViewportSize({ width, height: 844 })
    await page.goto('/#/home')
    const more = page
      .getByRole('button', { name: '更多工具', exact: true })
      .filter({ visible: true })
      .first()
    await more.click()
    const sheet = page.getByRole('dialog', { name: '更多工具', exact: true })
    await expect(sheet).toBeVisible()
    await settled(page)
    assertLayout(await layoutReport(page, true), `${width}/more`, true)
    expect(await sheet.getByRole('menuitem').count()).toBe(8)
    const targets = await sheet
      .getByRole('menuitem')
      .evaluateAll((items) => items.map((item) => item.getBoundingClientRect().height))
    for (const height of targets) expect(height).toBeGreaterThanOrEqual(52)
    await page.keyboard.press('Escape')
    await expect(more).toBeFocused()
    for (const [route, triggerName, dialogName] of [
      ['sources', '添加来源', '添加订阅源'],
      ['policies', '新建策略', '新建测速策略'],
    ]) {
      await page.goto('/#/' + route)
      await expect(
        page.locator(route === 'sources' ? '.source-panel' : '.policy-grid'),
      ).toBeVisible()
      const trigger = page.getByRole('button', { name: triggerName, exact: true })
      await trigger.click()
      const dialog = page.getByRole('dialog', { name: dialogName, exact: true })
      await expect(dialog).toBeVisible()
      await settled(page)
      assertLayout(await layoutReport(page, true), `${width}/${route}-form`, true)
      await page.keyboard.press('Escape')
      await expect(dialog).toBeHidden()
      await expect(trigger).toBeFocused()
    }
  }
})

test('the legacy subscription hash canonicalizes to the proposal home', async ({ page }) => {
  await page.goto('/#/subscriptions')
  await expect(page).toHaveURL(/#\/home$/)
  await expect(page.locator('.home-view')).toBeVisible()
})
