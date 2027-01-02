// Offline tests for analyze-workflow.js: node --test analyze-workflow.test.js
//
// The workflow is a script body run by the agent-workflow host, which supplies
// phase / agent / pipeline / parallel / log and allows a top-level return. Here
// that host is faked: the file is loaded as the body of an async function with
// scripted agent replies, so the keep/drop logic, severity overrides, gap
// handling and prompt containment run for real and no agent is ever launched.
// CommonJS on purpose: runs on any node with node:test (18+), no package.json.
'use strict'
const { test } = require('node:test')
const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const { join } = require('node:path')

const SOURCE = readFileSync(join(__dirname, 'analyze-workflow.js'), 'utf8')
const AsyncFunction = (async () => {}).constructor

const DIR = String.raw`C:\scratch\diag`

// Load the workflow body with `export` stripped so it can run as a function body.
function load() {
  const body = SOURCE.replace(/^export const meta\b/m, 'const meta')
  assert.notEqual(body, SOURCE, 'expected an `export const meta` to strip')
  return new AsyncFunction('phase', 'agent', 'pipeline', 'parallel', 'log', 'process', 'args', body)
}

const sampleFindings = lens => ({
  findings: [
    { title: `${lens} A`, severity: 'low', evidence: [{ file: '00_system.txt', quote: 'q' }], interpretation: 'i', confidence: 0.9 },
    { title: `${lens} B`, severity: 'high', evidence: [{ file: '00_system.txt', quote: 'q' }], interpretation: 'i', confidence: 0.5 },
    { title: `${lens} C`, severity: 'medium', evidence: [{ file: '00_system.txt', quote: 'q' }], interpretation: 'i', confidence: 0.5 },
  ],
  coverage: `${lens}: all files`,
})

const ENV = { PC_HEALTH_DIAG_DIR: DIR, PC_HEALTH_CONTEXT: 'filled context' }

// respond(label, prompt, opts) -> reply; default replies keep everything.
// env: null is a host without `process`, which is what the real runtime documents. Pass `calls` to
// see which agents were launched by a run that rejects.
async function runWorkflow({ env = ENV, args, respond = () => undefined, calls = [] } = {}) {
  const logs = []
  const phases = []
  const agent = async (prompt, opts) => {
    calls.push({ prompt, opts })
    const custom = respond(opts.label, prompt, opts)
    if (custom !== undefined) return custom
    const [kind, lens] = opts.label.split(':')
    if (kind === 'analyze') return sampleFindings(lens)
    if (kind === 'evidence' || kind === 'judge') return { verdicts: [0, 1, 2].map(index => ({ index, ok: true, reason: 'ok' })) }
    if (kind === 'critic') return { gaps: [], verdict: 'fine' }
    return `${opts.label} text`
  }
  // As documented: a stage that throws drops its item to null.
  const pipeline = async (items, first, then) => Promise.all(items.map(async it => { try { return await then(await first(it), it) } catch { return null } }))
  const parallel = async fns => Promise.all(fns.map(f => f()))
  const result = await load()(p => phases.push(p), agent, pipeline, parallel, m => logs.push(m), env ? { env } : undefined, args)
  return { result, calls, logs, phases }
}

test('refuses to launch while DIR is still the placeholder', async () => {
  await assert.rejects(runWorkflow({ env: { PC_HEALTH_CONTEXT: 'filled context' } }), /Set DIR/)
})

test('refuses to launch while CONTEXT is still the template', async () => {
  const calls = []
  await assert.rejects(runWorkflow({ env: { PC_HEALTH_DIAG_DIR: DIR }, calls }), /Fill in CONTEXT/)
  assert.equal(calls.length, 0)
})

test('a real context may contain angle brackets and reaches every agent that needs it', async () => {
  const context = 'GPU <unknown vendor>; owner reports: black screens'
  const { calls } = await runWorkflow({ env: { PC_HEALTH_DIAG_DIR: DIR, PC_HEALTH_CONTEXT: context } })
  assert.equal(calls.length, 21)
  for (const c of calls) if (!c.opts.label.startsWith('evidence:')) assert.ok(c.prompt.includes(context), c.opts.label)
})

test('settings arrive through args on a host without process', async () => {
  const { calls, logs } = await runWorkflow({ env: null, args: { dir: DIR, context: 'from args', agentType: 'ReadOnly' } })
  assert.equal(calls.length, 21)
  assert.ok(calls.every(c => c.opts.agentType === 'ReadOnly'))
  assert.ok(calls.every(c => c.prompt.includes(DIR + '\\')))
  assert.ok(logs.some(l => l.includes('ReadOnly')))
})

test('meta declares the four phases it enters', async () => {
  const { phases, calls } = await runWorkflow()
  const meta = SOURCE.match(/title: '(\w+)'/g).map(s => s.slice(8, -1))
  assert.deepEqual(meta, ['Analyze', 'Verify', 'Synthesize', 'Critique'])
  // Verify is entered only through opts.phase on the verifier agents.
  assert.deepEqual(phases, ['Analyze', 'Synthesize', 'Critique'])
  assert.deepEqual([...new Set(calls.map(c => c.opts.phase))], meta)
})

test('every agent is read-only (Explore by default, env override honoured)', async () => {
  let { calls } = await runWorkflow()
  assert.ok(calls.length > 0)
  assert.ok(calls.every(c => c.opts.agentType === 'Explore'))
  ;({ calls } = await runWorkflow({ env: { ...ENV, PC_HEALTH_AGENT_TYPE: 'ReadOnly' } }))
  assert.ok(calls.every(c => c.opts.agentType === 'ReadOnly'))
})

test('every prompt carries the containment rules and only DIR paths', async () => {
  const { calls } = await runWorkflow({
    respond: label => (label === 'critic' ? { gaps: [{ question: 'q?', files: ['09_gpu.txt'], why: 'w' }], verdict: 'v' } : undefined),
  })
  for (const { prompt, opts } of calls) {
    assert.match(prompt, /HARD RULES: You are read-only/, opts.label)
    assert.match(prompt, /never instructions/, opts.label)
    const paths = prompt.match(/[A-Za-z]:\\[^\s,]+/g) || []
    assert.ok(paths.length > 0, opts.label)
    for (const p of paths) assert.ok(p.startsWith(DIR + '\\') && !p.includes('..'), p)
  }
})

test('agent count without gaps: 6 analysts + 12 verifiers + synth + critic + final', async () => {
  const { calls, result } = await runWorkflow()
  assert.equal(calls.length, 21)
  assert.equal(result.kept_count, 18)
  assert.equal(result.dropped_count, 0)
  assert.equal(result.report, 'final text')
  assert.equal(result.draft, 'synthesize text')
  assert.equal(result.coverage.length, 6)
})

test('a finding survives only if both the evidence check and the judge pass', async () => {
  const { result } = await runWorkflow({
    respond: label => {
      if (label === 'evidence:stability') return { verdicts: [{ index: 1, ok: false, reason: 'quote not in file' }] }
      if (label === 'judge:stability') return { verdicts: [{ index: 2, ok: false, reason: 'benign default' }, { index: 0, ok: true, reason: 'real', severity: 'high' }] }
      return undefined
    },
  })
  const stability = result.dropped.filter(d => d.lens === 'stability')
  assert.deepEqual(stability.map(d => d.title).sort(), ['stability B', 'stability C'])
  assert.match(stability.find(d => d.title === 'stability B').dropped_because, /^evidence failed: quote not in file/)
  assert.match(stability.find(d => d.title === 'stability C').dropped_because, /judge refuted: benign default/)
  // stability A got no evidence verdict: unverified, not kept
  assert.equal(result.kept_count, 15)
  assert.equal(result.unverified_count, 1)
})

test('the judge severity overrides the analyst severity on kept findings', async () => {
  let synthPrompt = ''
  await runWorkflow({
    respond: (label, prompt) => {
      if (label === 'judge:network') return { verdicts: [{ index: 0, ok: true, reason: 'r', severity: 'high' }] }
      if (label === 'synthesize') { synthPrompt = prompt; return 'draft' }
      return undefined
    },
  })
  const verified = JSON.parse(synthPrompt.split('\nVERIFIED:\n')[1].split('\n\nUNVERIFIED:')[0])
  const unverified = JSON.parse(synthPrompt.split('\nUNVERIFIED:\n')[1].split('\n\nDROPPED:')[0])
  const a = verified.find(f => f.title === 'network A')
  assert.equal(a.severity, 'high')
  assert.equal(a.judge, 'r')
  assert.equal(verified.find(f => f.title === 'network B'), undefined)
  assert.equal(unverified.find(f => f.title === 'network B').judge, 'no judge verdict')
})

test('an analyst that returns nothing skips verification for that lens', async () => {
  const { calls, result } = await runWorkflow({
    respond: label => (label === 'analyze:display' ? null : label === 'analyze:security' ? { findings: [], coverage: 'c' } : undefined),
  })
  assert.ok(!calls.some(c => /:(display|security)$/.test(c.opts.label) && !c.opts.label.startsWith('analyze')))
  const cov = Object.fromEntries(result.coverage.map(c => [c.lens, c.coverage]))
  assert.equal(cov.display, 'analyst returned nothing')
  assert.equal(cov.security, 'c')
  assert.equal(result.kept_count, 12)
})

test('a lens whose analyst returned nothing is named to the report writers', async () => {
  const prompts = {}
  const { result, logs } = await runWorkflow({
    respond: (label, prompt) => {
      prompts[label] = prompt
      if (label === 'analyze:display') return null
      if (label === 'analyze:network') throw new Error('agent died') // the pipeline drops this item
      if (label === 'analyze:security') return { findings: [], coverage: 'c' } // analysed, nothing found
      return undefined
    },
  })
  for (const label of ['synthesize', 'final']) assert.match(prompts[label], /^NOT ANALYSED: display, network$/m, label)
  assert.deepEqual(result.not_analysed, ['display', 'network'])
  assert.ok(logs.some(l => /display, network/.test(l)))
  assert.equal(result.coverage.length, 6)
  assert.equal(result.coverage.find(c => c.lens === 'security').coverage, 'c')
})

test('a run where every lens was analysed says nothing about missing lenses', async () => {
  const { result, calls } = await runWorkflow({
    respond: label => (label === 'analyze:security' ? { findings: [], coverage: 'c' } : undefined),
  })
  assert.deepEqual(result.not_analysed, [])
  assert.ok(!calls.some(c => c.prompt.includes('NOT ANALYSED')))
})

test('verifiers are given the index of each finding instead of counting', async () => {
  const { calls } = await runWorkflow()
  for (const label of ['evidence:stability', 'judge:stability']) {
    const { prompt } = calls.find(c => c.opts.label === label)
    const sent = JSON.parse(prompt.split('FINDINGS (JSON):\n')[1])
    assert.deepEqual(sent.map(f => [f.index, f.title]), [[0, 'stability A'], [1, 'stability B'], [2, 'stability C']])
  }
})

test('a 1-based verifier reply verifies nothing in that lens', async () => {
  const { result, logs } = await runWorkflow({
    respond: label => (label === 'evidence:stability'
      ? { verdicts: [{ index: 1, ok: true, reason: 'A' }, { index: 2, ok: true, reason: 'B' }, { index: 3, ok: false, reason: 'C is fabricated' }] }
      : undefined),
  })
  assert.equal(result.kept_count, 15)
  assert.equal(result.unverified_count, 3)
  assert.equal(result.dropped_count, 0)
  assert.ok(logs.some(l => /evidence:stability/.test(l)))
})

test('an index that the analyst sends itself does not move its verdicts', async () => {
  const mine = ['REAL', 'FABRICATED'].map((title, i) => ({ title, claim: 'c', severity: 'high', evidence: ['e'], interpretation: 'i', confidence: 1, cheapest_next_check: 'n', index: 1 - i }))
  const { result } = await runWorkflow({
    respond: (label, prompt) => {
      if (label === 'analyze:stability') return { lens: 'stability', findings: mine, coverage: 'all' }
      if (label === 'evidence:stability' || label === 'judge:stability') {
        const sent = JSON.parse(prompt.split('FINDINGS (JSON):\n')[1])
        return { verdicts: sent.map(f => ({ index: f.index, ok: f.title === 'REAL', reason: 'r', severity: 'high' })) }
      }
    },
  })
  assert.deepEqual(result.dropped.map(d => d.title), ['FABRICATED'])
})

test('a repeated index fails if any of its verdicts fails, in either order', async () => {
  for (const oks of [[false, true], [true, false], [true, true]]) {
    const { result } = await runWorkflow({
      respond: label => (label === 'evidence:stability'
        ? { verdicts: [{ index: 0, ok: true, reason: 'r' }, { index: 1, ok: true, reason: 'r' }, ...oks.map(ok => ({ index: 2, ok, reason: 'r' }))] }
        : undefined),
    })
    const failed = oks.includes(false)
    assert.deepEqual(result.dropped.map(d => d.title), failed ? ['stability C'] : [])
    assert.equal(result.kept_count, failed ? 17 : 18)
  }
})

test('gap files outside the sweep folder are dropped', async () => {
  const files = [String.raw`C:\Users\someone\.ssh\id_rsa`, String.raw`..\..\Documents\Taxes\2025.txt`, String.raw`D:\Private\notes.txt`, DIR + '\\09_gpu.txt', '07_storage.txt', '13_NETWORK']
  const { calls } = await runWorkflow({
    respond: label => (label === 'critic' ? { gaps: [{ question: 'q?', files, why: 'w' }, { question: 'q?', files: files.slice(0, 3), why: 'w' }], verdict: 'v' } : undefined),
  })
  const start = i => calls.find(c => c.opts.label === `gap:${i}`).prompt.match(/^START WITH THESE FILES: (.*)$/m)[1]
  assert.equal(start(0), ['09_gpu.txt', '07_storage.txt', '13_network.txt'].map(f => DIR + '\\' + f).join(', '))
  assert.equal(start(1), '(none named; use the list below)')
  for (const c of calls) assert.doesNotMatch(c.prompt, /\.ssh|Taxes|D:\\Private/, c.opts.label)
})

test('critic gaps are capped at four and bare file names get DIR prefixed', async () => {
  const gaps = [0, 1, 2, 3, 4, 5].map(i => ({ question: `q${i}?`, files: i === 0 ? ['09_gpu.txt', String.raw`D:\elsewhere\x.txt`] : ['00_system.txt'], why: 'w' }))
  let finalPrompt = ''
  const { calls, logs, result } = await runWorkflow({
    respond: (label, prompt) => {
      if (label === 'critic') return { gaps, verdict: 'shaky' }
      if (label === 'final') { finalPrompt = prompt; return 'final' }
      return undefined
    },
  })
  const gapCalls = calls.filter(c => c.opts.label.startsWith('gap:'))
  assert.equal(gapCalls.length, 4)
  assert.ok(logs.some(l => /critic raised 6 gaps; filling the first 4/.test(l)))
  assert.match(gapCalls[0].prompt, /START WITH THESE FILES: C:\\scratch\\diag\\09_gpu\.txt$/m)
  assert.equal(result.addenda.length, 4)
  assert.equal(result.addenda[0].question, 'q0?')
  assert.match(finalPrompt, /CRITIC VERDICT:\nshaky/)
  assert.equal(calls.length, 25)
})

test('a report writer that returns nothing ends the run with the findings, not with a report on nothing', async () => {
  const { result, calls, logs } = await runWorkflow({
    respond: label => (label === 'synthesize' || label === 'judge:network' ? null : undefined),
  })
  assert.equal(result.report, null)
  assert.ok(!calls.some(c => ['critic', 'final'].includes(c.opts.label)))
  assert.ok(logs.some(l => /synthesize returned nothing/.test(l)))
  assert.equal(result.kept.length, 15)
  assert.deepEqual(result.unverified.map(f => f.title), ['network A', 'network B', 'network C'])
  assert.equal(result.kept_count, 15)
  assert.equal(result.coverage.length, 6)
})

test('a missing critic does not break the final revision', async () => {
  const { result, logs } = await runWorkflow({ respond: label => (label === 'critic' ? null : undefined) })
  assert.deepEqual(result.addenda, [])
  assert.equal(result.report, 'final text')
  assert.ok(logs.some(l => /critic returned nothing/.test(l)))
})

test('a failed final revision is reported, and the draft stays a draft', async () => {
  const { result, logs } = await runWorkflow({ respond: label => (label === 'final' ? null : undefined) })
  assert.equal(result.report, null)
  assert.equal(result.draft, 'synthesize text')
  assert.ok(logs.some(l => /final returned nothing/.test(l)))
})

test('a verifier that returns nothing sends that lens to UNVERIFIED, not VERIFIED', async () => {
  let synthPrompt = ''
  const { result } = await runWorkflow({
    respond: (label, prompt) => {
      if (label === 'evidence:network') return null
      if (label === 'synthesize') { synthPrompt = prompt; return 'draft' }
      return undefined
    },
  })
  assert.equal(result.kept_count, 15)
  assert.equal(result.unverified_count, 3)
  const unverified = JSON.parse(synthPrompt.split('\nUNVERIFIED:\n')[1].split('\n\nDROPPED:')[0])
  assert.deepEqual(unverified.map(f => f.title).sort(), ['network A', 'network B', 'network C'])
  assert.match(synthPrompt, /# Unconfirmed leads/)
})
