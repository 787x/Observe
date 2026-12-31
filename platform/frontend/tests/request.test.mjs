import {applyHealth} from '../src/aiHealth.ts'
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {createRequest, recentBars, safeUrl} from '../src/request.ts'
import {buildSelectedDraft, buildPreviewSpec} from '../src/aiPreview.ts'

test('concurrent challenges share verification and retry once', async t => {
  let prompts = 0
  const calls = t.mock.method(globalThis, 'fetch', async (_, init) => {
    assert.equal(init.headers.get('X-Observe-Browser'), '1')
    assert.equal(init.credentials, 'same-origin')
    return new Response(null, {status:428})
  })
  const request = createRequest(async () => { prompts++ }, assert.fail)
  const results = await Promise.all(['object/a','ai/test','monitor/data'].map(path => request(path)))
  assert.equal(prompts, 1)
  assert.equal(calls.mock.callCount(), 6)
  assert.ok(results.every(r => r.status === 428))
})

test('cancel rejects all waiters and an expired download ends the session', async t => {
  let prompts = 0, expired = false
  const calls = t.mock.method(globalThis, 'fetch', async () => new Response(null,{status:428}))
  const request = createRequest(async () => { prompts++; throw Error('cancel') }, () => { expired = true })
  const results = await Promise.allSettled([request('ai/test'), request('object/a')])
  assert.ok(results.every(r => r.reason.message === 'cancel'))
  assert.equal(prompts, 1)
  calls.mock.mockImplementation(async () => new Response(null,{status:401}))
  await request('object/a')
  assert.ok(expired)
})

test('limit chart and navigation', () => {
  assert.equal(recentBars([]).length,60)
  assert.deepEqual(recentBars(Array.from({length:61},(_,i)=>i)),Array.from({length:60},(_,i)=>i+1))
  for (const url of ['javascript:alert(1)','data:text/html,x','//host','file:///x']) assert.equal(safeUrl(url),undefined)
  assert.equal(safeUrl('https://example.org'),'https://example.org/')
})

test('workflow branches follow retained steps', () => {
  const draft = {config:{steps:[{}, {kind:'condition',otherwise:4}, {}, {}]}}
  const select = (...ids) => buildSelectedDraft('workflow',draft,new Set(ids))
  assert.equal(select('step:1','step:3').config.steps[0].otherwise,2)
  assert.throws(()=>select('step:1','step:2'))
  assert.equal(draft.config.steps[1].otherwise,4)
})

test('explicit alarm preferences remain distinct from omitted options', () => {
  const draft = {suppress:{offline:false,heartbeat:true}}
  const rows = buildPreviewSpec('device_schedule',draft).rows
  assert.equal(rows.find(r=>r.id==='sup:offline').defaultChecked,true)
  const result = buildSelectedDraft('device_schedule',draft,new Set(['sup:offline']))
  assert.deepEqual(result.suppress,{offline:false})
})

test('delayed row and batch results never restore removed or overwritten settings', async () => {
  const row = (id, model, last_checked) => ({id,model,health:{last_checked}})
  const old = {active_id:'a',configs:[row('a','old',9),row('b','old',9),row('c','same',9)]}
  const current = structuredClone(old)
  const pending = Promise.resolve(old).then(result => applyHealth(current,result,['a','b','c']))
  current.active_id = 'b'
  current.configs = [row('b','new',1),row('c','same',10)]
  await pending
  assert.deepEqual(current,{active_id:'b',configs:[row('b','new',1),row('c','same',10)]})
  applyHealth(current,{configs:[row('c','same',11)]},['c'])
  assert.equal(current.configs[1].health.last_checked,11)
})
