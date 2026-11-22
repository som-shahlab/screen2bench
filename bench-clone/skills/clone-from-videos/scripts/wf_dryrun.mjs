#!/usr/bin/env node
// No-model dry run of a bench-clone workflow script (workflows/build.js, workflows/check.js).
//
//   node wf_dryrun.mjs SCRIPT.js ARGS.json [--fixture FIXTURE.json] [--check]
//
// The Workflow runtime has no dry-run mode, so this file stands in for it: it loads the script body the way the
// runtime does (meta stripped of `export`, body as an async function over agent/parallel/pipeline/phase/log/args),
// and agent() returns canned schema results after a deterministic delay instead of calling a model. Date.now and
// Math.random throw while the script runs, as in the runtime (they would break resume).
// --check only parses the script and validates meta (name, description, phase titles); prints "PARSE OK".
// Output (stdout, JSON): {result, max_active, calls: [{label, phase, agentType, effort, start, end, port, owns}], logs}.
// FIXTURE: {"<label>": result | [result for call 1, call 2, ...]} overrides the canned result for that label
// (null = the agent died; a "<label> (retry)" call takes the next list entry). Unlisted labels get a canned result built from the schema and the label.
import { readFileSync } from 'node:fs'

const argv = process.argv.slice(2)
const flag = n => { const i = argv.indexOf(n); return i >= 0 ? argv.splice(i, 2)[1] : undefined }
const checkOnly = argv.includes('--check') && argv.splice(argv.indexOf('--check'), 1)
const fixturePath = flag('--fixture')
const [scriptPath, argsPath] = argv
if (!scriptPath) { console.error('usage: node wf_dryrun.mjs SCRIPT.js [ARGS.json] [--fixture F.json] [--check]'); process.exit(2) }

const src = readFileSync(scriptPath, 'utf8')
const m = src.match(/^\s*export\s+const\s+meta\s*=\s*/)
if (!m) { console.error('FAIL: the script must start with `export const meta = {...}`'); process.exit(1) }
// meta must be a pure literal: evaluate it with no free variables in scope
const metaStart = m[0].length
let depth = 0, end = -1, inStr = null
for (let i = metaStart; i < src.length; i++) {
  const c = src[i]
  if (inStr) { if (c === '\\') i++; else if (c === inStr) inStr = null; continue }
  if (c === '"' || c === "'" || c === '`') { inStr = c; continue }
  if (c === '{') depth++
  if (c === '}' && --depth === 0) { end = i + 1; break }
}
const metaSrc = src.slice(metaStart, end)
if (/\$\{|\.\.\.|\w\s*\(/.test(metaSrc.replace(/'[^']*'|"[^"]*"/g, "''"))) {
  console.error('FAIL: meta must be a pure literal (no interpolation, spreads or calls)'); process.exit(1)
}
const meta = Function(`"use strict"; return (${metaSrc})`)()
if (!meta.name || !meta.description) { console.error('FAIL: meta needs name and description'); process.exit(1) }
const body = src.slice(end)
const AsyncFunction = (async () => {}).constructor
let fn
try {
  fn = new AsyncFunction('agent', 'parallel', 'pipeline', 'phase', 'log', 'args', 'budget', 'workflow', body)
} catch (e) { console.error(`FAIL: parse error: ${e.message}`); process.exit(1) }
const phaseTitles = new Set((meta.phases || []).map(p => p.title))
const usedPhases = [...body.matchAll(/phase\(\s*'([^']+)'\s*\)/g)].map(x => x[1])
const unknown = usedPhases.filter(t => !phaseTitles.has(t))
if (unknown.length) { console.error(`FAIL: phase() titles missing from meta.phases: ${unknown.join(', ')}`); process.exit(1) }
if (checkOnly) { console.log(`PARSE OK ${meta.name}`); process.exit(0) }

const argsText = argsPath ? readFileSync(argsPath, 'utf8').trim() : ''
const args = argsText ? JSON.parse(argsText) : undefined
const fixture = fixturePath ? JSON.parse(readFileSync(fixturePath, 'utf8')) : {}
const seen = new Map()
let clock = 0, active = 0, maxActive = 0, curPhase = null
const calls = [], logs = []
const hash = s => [...s].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7)
const tick = ms => new Promise(r => setTimeout(r, ms))

function canned(label, schema) {
  const props = (schema && schema.properties) || {}
  const out = {}
  for (const k of (schema && schema.required) || []) {
    const t = props[k] || {}
    out[k] = t.enum ? t.enum[0] : t.type === 'array' ? [] : t.type === 'number' ? 0 : t.type === 'boolean' ? false
      : t.type === 'object' ? {} : ''
  }
  if ('unit' in out) out.unit = label
  if ('status' in out) out.status = 'committed'
  if ('sha' in out) out.sha = (hash(label) % 0xfffffff).toString(16).padStart(7, '0')
  if ('walk' in out) out.walk = 'GREEN'
  if ('result' in out) out.result = 'GREEN'
  if (label === 'catalog') {
    const vids = (args && args.videos) || []
    out.groups = vids.map((v, i) => ({ id: `g${i}`, screens: [{ id: `s${i}a`, route: `/s${i}a` }, { id: `s${i}b`, route: `/s${i}b` }] }))
    out.tasks = vids.map((v, i) => ({ id: `t${i}`, recorded: i % 2 === 0, video: v, t_start: 0, t_end: 10, screens: [`s${i}a`] }))
  }
  return out
}

async function agent(prompt, opts = {}) {
  const label = opts.label || `agent-${calls.length}`
  const key = label.replace(/ \(retry\)$/, '')   // a retry reads the next entry of the same fixture list
  const n = seen.get(key) || 0
  seen.set(key, n + 1)
  const port = (prompt.match(/your port (\d+)/) || [])[1]
  const owns = ((prompt.match(/Your files \(write only these\): ([^\n]+)/) || prompt.match(/your file: (\S+?) \(write only/) || [])[1] || '')
    .split(', ').filter(Boolean)
  const call = { label, phase: opts.phase || curPhase, agentType: opts.agentType || null, effort: opts.effort || null, start: clock++, end: null,
    port: port ? Number(port) : null, owns, prompt_chars: prompt.length, prompt }
  calls.push(call)
  active++; maxActive = Math.max(maxActive, active)
  await tick(2 + (hash(label) % 9))
  active--
  call.end = clock++
  let r
  if (key in fixture) {
    const f = fixture[key]
    r = Array.isArray(f) ? f[Math.min(n, f.length - 1)] : f
  } else r = canned(key, opts.schema)
  return r === null ? null : JSON.parse(JSON.stringify(r))
}
const parallel = thunks => Promise.all(thunks.map(t => Promise.resolve().then(t).catch(() => null)))
const pipeline = (items, ...stages) => Promise.all(items.map(async (it, i) => {
  let v = it
  try { for (const s of stages) v = await s(v, it, i); return v } catch { return null }
}))
const phase = t => { curPhase = t }
const log = msg => { logs.push(msg) }
const budget = { total: null, spent: () => 0, remaining: () => Infinity }
const workflow = () => { throw new Error('workflow() is not stubbed in the dry run') }

const realNow = Date.now, realRandom = Math.random
Date.now = () => { throw new Error('Date.now() is unavailable in workflow scripts') }
Math.random = () => { throw new Error('Math.random() is unavailable in workflow scripts') }
let result, error = null
try { result = await fn(agent, parallel, pipeline, phase, log, args, budget, workflow) } catch (e) { error = e.message }
Date.now = realNow; Math.random = realRandom
console.log(JSON.stringify({ meta: { name: meta.name }, result, error, max_active: maxActive, calls, logs }, null, 1))
process.exitCode = error ? 1 : 0   // not process.exit(): it would cut a large piped stdout short
