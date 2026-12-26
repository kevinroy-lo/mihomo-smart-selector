import assert from 'node:assert/strict'
import { test } from 'node:test'
import { parsePage } from './pageRoute.ts'

test('home is the canonical default and all existing deep links still resolve', () => {
  for (const hash of ['', '#', '#/', '#/missing', '#subscriptions', '#/subscriptions'])
    assert.equal(parsePage(hash), 'home')
  assert.equal(parsePage('#/governance'), 'governance')
  for (const page of [
    'home',
    'sources',
    'policies',
    'pool',
    'publish',
    'scan',
    'monitor',
    'connectivity',
    'nodes',
    'history',
    'settings',
  ]) {
    assert.equal(parsePage('#/' + page), page)
    assert.equal(parsePage('#' + page), page)
  }
})
