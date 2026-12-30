import { readFileSync } from 'node:fs'
import { strict as assert } from 'node:assert'

const root = new URL('../', import.meta.url)
const read = (path) => readFileSync(new URL(path, root), 'utf8')
const page = read('pages/SubscriptionsPage.vue')
const card = read('components/SubCard.vue')
const detail = read('pages/SubscriptionDetailPage.vue')
for (const [name, source] of [
  ['SubscriptionsPage', page],
  ['SubCard', card],
  ['SubscriptionDetailPage', detail],
]) {
  assert.match(source, /<script setup lang=\"ts\">/, name + ' has script setup')
  assert.match(source, /<template>/, name + ' has template')
}
assert.match(page, /props\.attention/)
assert.match(page, /for .*row of receipts/)
assert.match(page, /retryBatch/)
assert.match(page, /selectedRows/)
assert.match(page, /refreshOpenBoxSubscription\(row\.id\)/)
assert.match(card, /emit\('select', sub\.id\)/)
assert.match(detail, /Feed 重读请求已提交/)
assert.match(page, /row\.status = 'requesting'/)
assert.match(page, /row\.status = 'accepted'/)
assert.match(page, /重试失败项/)
console.log('Signal subscriptions source contract: passed')
