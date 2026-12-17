import assert from 'node:assert/strict'
import { test } from 'node:test'
import { parsePage } from './pageRoute.ts'

test('subscriptions is the canonical default and all existing deep links still resolve', () => {
  for (const hash of ['', '#', '#/', '#/missing']) assert.equal(parsePage(hash), 'subscriptions')
  assert.equal(parsePage('#/governance'), 'governance')
  for (const page of [
    'subscriptions',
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
