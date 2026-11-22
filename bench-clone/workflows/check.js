export const meta = {
  name: 'check',
  description: 'bench-clone check: privacy gate, the full background check and one blind audit on HEAD, then fix units grouped by file, then a final re-check',
  whenToUse: 'clone-from-videos step 4, after the build workflow returns. Pass the JSON that next.py --workflow-args prints as args.',
  phases: [
    { title: 'Gate', detail: 'privacy_gate.sh, ci_watch.sh --once, one blind verifier audit, in parallel' },
    { title: 'Fix', detail: 'one fix unit per file group' },
    { title: 'Recheck', detail: 'privacy gate and full check on the fixed commit' },
  ],
}

// args: the same object build.js takes ({project, plugin, scripts, cap, port_base, rounds, max_fix_units}).
// Findings never carry an identifier's value: file, line, check and category only.
const A = (args && typeof args === 'object' && !Array.isArray(args)) ? args : {}
const missing = [
  !(typeof A.project === 'string' && A.project.startsWith('/')) && 'project (absolute path)',
  !(A.plugin || (A.scripts && A.scripts.verify && A.scripts.commit_units)) && 'plugin (or scripts.verify + scripts.commit_units)',
].filter(Boolean)
if (missing.length) throw new Error(`check: args missing ${missing.join(', ')}; pass the same JSON as at launch (clone/private/run_args.json, from next.py --workflow-args)`)
const P = A.project.replace(/\/+$/, '')
const ROOT = (A.plugin || '').replace(/\/+$/, '')
const S0 = A.scripts || {}
const VER = S0.verify || `${ROOT}/skills/verify-benchmark/scripts`
const S = {
  verify: VER,
  commit_units: S0.commit_units || `${VER}/commit_units.sh`,
  privacy_gate: S0.privacy_gate || `${VER}/privacy_gate.sh`,
  refs: S0.refs || `${ROOT}/skills/build-environment/references`,
  checks_ref: S0.checks_ref || `${ROOT}/skills/verify-benchmark/references/checks.md`,
  audit_ref: S0.audit_ref || `${ROOT}/skills/verify-benchmark/references/audit.md`,
}
const CAP = Math.max(1, Math.min(64, Number(A.cap) || 8))
// the build has finished when check runs, so check reuses the same port range from its start
const PORT0 = Number(A.port_base) || 3101
const SPAN = (Number(A.port_hi) >= PORT0 ? Number(A.port_hi) : PORT0 + 99) - PORT0 + 1
const port = i => PORT0 + (i % SPAN)
const ROUNDS = A.rounds === undefined ? 1 : Number(A.rounds)
const MAX_FIX = Number(A.max_fix_units) || 16
const q = s => `'${String(s).replace(/'/g, `'\\''`)}'`
const slug = s => String(s).toLowerCase().replace(/[^a-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 48) || 'x'

let active = 0
const waiting = []
function slot(fn) { return new Promise((resolve, reject) => { waiting.push({ fn, resolve, reject }); pump() }) }
function pump() {
  while (active < CAP && waiting.length) {
    const { fn, resolve, reject } = waiting.shift()
    active++
    Promise.resolve().then(fn).then(resolve, reject).finally(() => { active--; pump() })
  }
}

const FINDING = { type: 'object', required: ['file', 'check', 'what'],
  properties: { file: { type: 'string', description: 'project-relative path a fix touches' }, line: { type: 'number' },
    check: { type: 'string', description: 'privacy | ci:<script> | audit' },
    what: { type: 'string', description: 'one line; never the identifier value itself' } } }
const GATE = { type: 'object', required: ['result', 'sha', 'log', 'findings'],
  properties: { result: { type: 'string', enum: ['GREEN', 'RED', 'ERROR'] }, sha: { type: 'string' },
    log: { type: 'string', description: 'path of the log with the RESULT line' },
    findings: { type: 'array', items: FINDING } } }
const FIXED = { type: 'object', required: ['unit', 'status', 'sha', 'notes'],
  properties: { unit: { type: 'string' }, status: { type: 'string', enum: ['done', 'committed', 'failed', 'blocked'] },
    sha: { type: 'string' }, notes: { type: 'string' }, questions: { type: 'array', items: { type: 'string' } } } }

const COMMON = [
  `Project ${P} (shared checkout; no worktree). Scripts: ${S.verify}/.`,
  'Never print or copy an identifier value from a log into your answer: name the file, line and category only.',
  'Never run git add/commit/reset/checkout/stash yourself. Write only the files your brief names.',
  'Servers only on your own port; kill that PID when done. Return only the schema JSON.',
].join('\n')

const privacy = (tag) => slot(() => agent([COMMON,
  `PRIVACY GATE (${tag}). Run in the foreground: cd ${q(P)} && bash ${q(S.privacy_gate)} . It runs the full-tree and history deid scan, carry_over and the surrogate-origin check and prints a RESULT line with its log path.`,
  'Return result, the HEAD short sha, the log path, and one finding per RED line (file, line, check "privacy", category in what).',
].join('\n'), { label: `privacy-${tag}`, phase: tag === 'final' ? 'Recheck' : 'Gate', schema: GATE, agentType: 'bench-clone:verifier' }))

const fullCheck = (tag) => slot(() => agent([COMMON,
  `FULL CHECK (${tag}) of HEAD. If clone/evidence/ci/<HEAD short sha>.txt already exists, use it. Otherwise start, with run_in_background, from ${q(P)}:`,
  `  bash ${q(`${S.verify}/ci_watch.sh`)} --project ${q(P)} --once --min-gap 0 --ports "${port(0)} ${port(1)} ${port(2)} ${port(3)} ${port(4)}" > clone/evidence/ci/watch-${tag}.log 2>&1`,
  'and check for the result file with one short command per turn (no sleep loops: the guard blocks them). It covers pytest, check_env, walk_golden, check_tasks and sweep_controls.',
  `Return result (the file's first RESULT line), sha, the file path, and one finding per RED line: the file a fix touches (a route -> its app/screens/<id>.js from clone/trace/screens.md; a task -> clone/tasks/<id>.json for eval faults or clone/golden/<id>.json for a golden step), check "ci:<script>". Triage only by ${S.checks_ref} when a RED line is unclear.`,
].join('\n'), { label: `full-check-${tag}`, phase: tag === 'final' ? 'Recheck' : 'Gate', schema: GATE, agentType: 'bench-clone:verifier' }))

const audit = () => slot(() => agent([COMMON,
  `BLIND AUDIT of HEAD, whole build, port ${port(5)}. You did not build any of it. If clone/notes/reports/audit-<HEAD short sha>.json exists, return its content.`,
  'Mode screen-check for every route in clone/trace/screens.md: python3 check_env.py --route R --base-url <yours> saves a screenshot; compare it with the screen\'s key frames in clone/private/packets/<id>/ (and its text checklist). List MISSING / WRONG / EXTRA items; EXTRA (in no frame) is a defect even if helpful.',
  `Also run python3 ${S.verify}/fidelity.py --routes-only --base-url <yours> and add its worst pairs.`,
  'Group findings by the file a fix touches. Save them as clone/notes/reports/audit-<sha>.json, then return them (check "audit").',
].join('\n'), { label: 'audit', phase: 'Gate', schema: GATE, agentType: 'bench-clone:verifier' }))

// ---- gate: all three at once; the barrier is real (fix groups need every finding) ---------------------------------
phase('Gate')
let [pg, ci, au] = await parallel([() => privacy('gate'), () => fullCheck('gate'), () => audit()])
const history = []
for (let round = 1; round <= ROUNDS; round++) {
  const findings = [pg, ci, au].filter(Boolean).flatMap(g => g.findings || [])
  if (!findings.length && pg && pg.result === 'GREEN' && ci && ci.result === 'GREEN') break
  const byFile = new Map()
  for (const f of findings) {
    const k = f.file || '(unknown)'
    if (!byFile.has(k)) byFile.set(k, [])
    byFile.get(k).push(f)
  }
  let groups = [...byFile.entries()]
  if (groups.length > MAX_FIX) {
    log(`${groups.length} file groups, fixing the first ${MAX_FIX}; the rest stay open`)
    groups = groups.slice(0, MAX_FIX)
  }
  phase('Fix')
  const fixes = await parallel(groups.map(([file, fs], i) => () => {
    const id = `fix${round}-${slug(file)}`
    const isTask = /^clone\/tasks\//.test(file)
    const ref = isTask ? `${S.refs}/tasks.md` : /^clone\/golden\//.test(file) ? `${S.refs}/tasks.md` : `${S.refs}/screens.md`
    return slot(() => agent([COMMON,
      `UNIT ${id} · your port ${port(6 + i)} · your file: ${file} (write only this file).`,
      `0. Resume check: git -C ${q(P)} log -1 --format=%h -E --grep=${q(`(^|[[:space:]])unit:${id}([[:space:]]|$)`)} ; if it prints a sha, return status "done" with it.`,
      `1. Findings for this file:\n${fs.map(f => `   - [${f.check}]${f.line ? ` line ${f.line}` : ''} ${f.what}`).join('\n')}`,
      `2. Fix the app (or the eval, if this is a task file and the fault is the eval), never a check, never a goal. Your one reference: ${ref}. Privacy findings: replace the value with one from the surrogate map, never a made-up name. Invented identifiers are fine; the gate flags only values the recordings show.`,
      `3. Re-run only what the change touches (check_env/sweep_controls --route, or walk_golden --task) on your port.`,
      `4. Commit: cd ${q(P)} && bash ${q(S.commit_units)} ${id} ${q(file)} ; return its sha.`,
    ].join('\n'), { label: id, phase: 'Fix', schema: FIXED, agentType: isTask ? 'bench-clone:verifier' : 'bench-clone:builder' }))
  }))
  history.push({ round, groups: groups.length, committed: fixes.filter(f => f && (f.status === 'committed' || f.status === 'done')).length })
  phase('Recheck')
  ;[pg, ci] = await parallel([() => privacy('final'), () => fullCheck('final')])
  au = null
}

const open = [pg, ci, au].filter(Boolean).flatMap(g => g.findings || [])
const green = !!(pg && pg.result === 'GREEN' && ci && ci.result === 'GREEN')
return {
  gate: green ? 'GREEN' : 'RED',
  sha: (ci && ci.sha) || (pg && pg.sha) || '',
  privacy: pg ? `${pg.result} ${pg.log}` : 'no result',
  check: ci ? `${ci.result} ${ci.log}` : 'no result',
  rounds: history,
  open_findings: open.slice(0, 20).map(f => `${f.file}${f.line ? `:${f.line}` : ''} [${f.check}] ${f.what}`),
  next: green ? 'write clone/CONTRACT.json and clone/REPORT.md, then done_check' : 'relaunch check (fixed units return done) or fix the open findings',
}
