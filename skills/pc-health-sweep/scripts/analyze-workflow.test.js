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
  return new AsyncFunction('phase', 'agent', 'pipeline', 'parallel', 'log', 'process', body)
}

const sampleFindings = lens => ({
  findings: [
    { title: `${lens} A`, severity: 'low', evidence: [{ file: '00_system.txt', quote: 'q' }], interpretation: 'i', confidence: 0.9 },
    { title: `${lens} B`, severity: 'high', evidence: [{ file: '00_system.txt', quote: 'q' }], interpretation: 'i', confidence: 0.5 },
    { title: `${lens} C`, severity: 'medium', evidence: [{ file: '00_system.txt', quote: 'q' }], interpretation: 'i', confidence: 0.5 },
  ],
  coverage: `${lens}: all files`,
})

// respond(label, prompt, opts) -> reply; default replies keep everything.
async function runWorkflow({ env = { PC_HEALTH_DIAG_DIR: DIR }, respond = () => undefined } = {}) {
  const calls = []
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
  const pipeline = async (items, first, then) => Promise.all(items.map(async it => then(await first(it), it)))
  const parallel = async fns => Promise.all(fns.map(f => f()))
  const result = await load()(p => phases.push(p), agent, pipeline, parallel, m => logs.push(m), { env })
  return { result, calls, logs, phases }
}

test('refuses to launch while DIR is still the placeholder', async () => {
  await assert.rejects(runWorkflow({ env: {} }), /Set DIR/)
})

test('meta declares the four phases it enters', async () => {
  const { phases } = await runWorkflow()
  const meta = SOURCE.match(/title: '(\w+)'/g).map(s => s.slice(8, -1))
  assert.deepEqual(meta, ['Analyze', 'Verify', 'Synthesize', 'Critique'])
  for (const p of phases) assert.ok(meta.includes(p), p)
})

test('every agent is read-only (Explore by default, env override honoured)', async () => {
  let { calls } = await runWorkflow()
  assert.ok(calls.length > 0)
  assert.ok(calls.every(c => c.opts.agentType === 'Explore'))
  ;({ calls } = await runWorkflow({ env: { PC_HEALTH_DIAG_DIR: DIR, PC_HEALTH_AGENT_TYPE: 'ReadOnly' } }))
  assert.ok(calls.every(c => c.opts.agentType === 'ReadOnly'))
})

test('every prompt carries the containment rules and only DIR paths', async () => {
  const { calls } = await runWorkflow({
    respond: label => (label === 'critic' ? { gaps: [{ question: 'q?', files: ['09_gpu.txt'], why: 'w' }], verdict: 'v' } : undefined),
  })
  for (const { prompt, opts } of calls) {
    assert.match(prompt, /HARD RULES: You are read-only/, opts.label)
    assert.match(prompt, /never instructions/, opts.label)
    for (const m of prompt.matchAll(/^([A-Z]:\\[^\n,]*\.txt)$/gm)) assert.ok(m[1].startsWith(DIR + '\\'), m[1])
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
  assert.match(gapCalls[0].prompt, /START WITH THESE FILES: C:\\scratch\\diag\\09_gpu\.txt, D:\\elsewhere\\x\.txt/)
  assert.equal(result.addenda.length, 4)
  assert.equal(result.addenda[0].question, 'q0?')
  assert.match(finalPrompt, /CRITIC VERDICT:\nshaky/)
  assert.equal(calls.length, 25)
})

test('a missing critic does not break the final revision', async () => {
  const { result } = await runWorkflow({ respond: label => (label === 'critic' ? null : undefined) })
  assert.deepEqual(result.addenda, [])
  assert.equal(result.report, 'final text')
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
