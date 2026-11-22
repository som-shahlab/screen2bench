export const meta = {
  name: 'build',
  description: 'bench-clone build: shell + one inventory per video, a catalog, then screen units and one golden -> verifier pipeline per task, all in one shared checkout',
  whenToUse: 'clone-from-videos step 3, after intake and prep. Pass the JSON that next.py --workflow-args prints as args.',
  phases: [
    { title: 'Inventory', detail: 'shell+state unit, one inventory unit per video' },
    { title: 'Catalog', detail: 'catalog unit (screens.md, task plan, nav, routes), then the seed unit' },
    { title: 'Screens', detail: 'one unit per screen group, self-checked, at most 2 fix rounds' },
    { title: 'Tasks', detail: 'per task: golden unit, then a verifier unit writes the task file and evals' },
    { title: 'Ledger', detail: 'one unit merges disabled/empty/unrecorded fragments' },
  ],
}

// ---------------------------------------------------------------------------------------------------------------
// args (next.py --workflow-args prints them): {
//   project: abs path, plugin: abs plugin root, videos: ["<stem>", ...], cap: 8, port_base: 3101, n_tasks: 15,
//   fix_rounds: 2, scripts: {verify, commit_units, prep, refs, template}  (abs; derived from plugin if absent)
// }
// The script has no filesystem: every unit is an agent. Each unit owns disjoint files and its own port, checks
// first whether its commit already exists (so a relaunch replays cheaply), commits only through commit_units.sh,
// and returns small schema JSON. Concurrency is our own semaphore (args.cap), under the runtime's own cap.
// ---------------------------------------------------------------------------------------------------------------
// Fail fast, before any agent starts, with one line naming every missing field. A resume that drops args (seen in
// the sandbox probe: Workflow with resumeFromRunId but no args) must stop here, not fail inside every agent.
const A = (args && typeof args === 'object' && !Array.isArray(args)) ? args : {}
const missing = [
  !(typeof A.project === 'string' && A.project.startsWith('/')) && 'project (absolute path)',
  !(Array.isArray(A.videos) && A.videos.length) && 'videos (list of video stems)',
  !(A.plugin || (A.scripts && A.scripts.verify && A.scripts.commit_units)) && 'plugin (or scripts.verify + scripts.commit_units)',
].filter(Boolean)
if (missing.length) throw new Error(`build: args missing ${missing.join(', ')}; pass the same JSON as at launch (clone/private/run_args.json, from next.py --workflow-args)`)
const P = A.project.replace(/\/+$/, '')
const ROOT = (A.plugin || '').replace(/\/+$/, '')
const S0 = A.scripts || {}
const S = {
  verify: S0.verify || `${ROOT}/skills/verify-benchmark/scripts`,
  commit_units: S0.commit_units || `${ROOT}/skills/verify-benchmark/scripts/commit_units.sh`,
  template: S0.template || `${ROOT}/skills/build-environment/assets/app-template`,
  refs: S0.refs || `${ROOT}/skills/build-environment/references`,
  surrogates: S0.surrogates || `${ROOT}/skills/build-environment/scripts/surrogates.py`,
}
const CAP = Math.max(1, Math.min(64, Number(A.cap) || 8))
const PORT0 = Number(A.port_base) || 3101
const PORT_HI = Number(A.port_hi) >= PORT0 ? Number(A.port_hi) : PORT0 + 99   // the machine may allow only a range
const N_TASKS = Number(A.n_tasks) || 15
const FIX = A.fix_rounds === undefined ? 2 : Number(A.fix_rounds)

// ---- concurrency: a FIFO semaphore around every agent() call -------------------------------------------------
let active = 0
const waiting = []
function slot(fn) {
  return new Promise((resolve, reject) => {
    waiting.push({ fn, resolve, reject })
    pump()
  })
}
function pump() {
  while (active < CAP && waiting.length) {
    const { fn, resolve, reject } = waiting.shift()
    active++
    Promise.resolve().then(fn).then(resolve, reject).finally(() => { active--; pump() })
  }
}

// ---- ports: one per unit id, assigned in plan order (deterministic, so a relaunch gets the same ports) -------
const ports = new Map()
// Past the end of the range a port is reused by a unit planned (range size) units earlier, which has long finished
// in practice; units also check the port is free before starting a server.
let nextIdx = 0
function portOf(id) {
  if (!ports.has(id)) ports.set(id, PORT0 + (nextIdx++ % (PORT_HI - PORT0 + 1)))
  return ports.get(id)
}

const slug = s => String(s).toLowerCase().replace(/[^a-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 48) || 'x'
const q = s => `'${String(s).replace(/'/g, `'\\''`)}'`

// ---- schemas ----------------------------------------------------------------------------------------------------
const STR_ARR = { type: 'array', items: { type: 'string' } }
const UNIT_PROPS = {
  unit: { type: 'string' },
  status: { type: 'string', enum: ['done', 'committed', 'failed', 'blocked'],
    description: 'done = its commit already existed; committed = you committed now; failed/blocked = see notes' },
  sha: { type: 'string', description: 'short sha of the unit commit, or "" if none' },
  questions: { ...STR_ARR, description: 'only what the recordings cannot answer; each one line' },
  notes: { type: 'string', description: '<= 3 sentences; detail goes in clone/notes/reports/<unit>.md' },
}
const UNIT_REQ = ['unit', 'status', 'sha', 'questions', 'notes']
const UNIT = { type: 'object', required: UNIT_REQ, properties: UNIT_PROPS }
const INV = {
  type: 'object', required: [...UNIT_REQ, 'screens', 'flows', 'counts'],
  properties: {
    ...UNIT_PROPS,
    screens: { ...STR_ARR, description: 'packet screen ids this video shows' },
    flows: { type: 'array', items: { type: 'object', required: ['id', 'title', 't_start', 't_end'],
      properties: { id: { type: 'string' }, title: { type: 'string' }, t_start: { type: 'number' }, t_end: { type: 'number' } } } },
    counts: { type: 'object', required: ['controls', 'data_fields'],
      properties: { controls: { type: 'number' }, data_fields: { type: 'number' } } },
  },
}
const CATALOG = {
  type: 'object', required: [...UNIT_REQ, 'groups', 'tasks'],
  properties: {
    ...UNIT_PROPS,
    groups: { type: 'array', items: { type: 'object', required: ['id', 'screens'],
      properties: { id: { type: 'string' }, screens: { type: 'array', minItems: 1, maxItems: 2, items: { type: 'object', required: ['id', 'route'],
        properties: { id: { type: 'string' }, route: { type: 'string' } } } } } } },
    tasks: { type: 'array', items: { type: 'object', required: ['id', 'recorded', 'screens'],
      properties: { id: { type: 'string' }, recorded: { type: 'boolean' },
        video: { type: 'string' }, t_start: { type: 'number' }, t_end: { type: 'number' },
        screens: { ...STR_ARR, description: 'screen ids the task path touches' } } } },
  },
}
const SCREEN = {
  type: 'object', required: [...UNIT_REQ, 'fix_rounds', 'missing_lines'],
  properties: { ...UNIT_PROPS, fix_rounds: { type: 'number' },
    missing_lines: { type: 'number', description: 'checklist lines still missing from the rendered DOM after the last round' } },
}
const VERDICT = {
  type: 'object', required: [...UNIT_REQ, 'walk', 'golden_fault'],
  properties: { ...UNIT_PROPS, walk: { type: 'string', enum: ['GREEN', 'RED', 'NOT_RUN'] },
    golden_fault: { type: 'string', description: 'if the walk is RED because the golden path is wrong: the step and why, else ""' } },
}

// ---- the brief every unit shares (identical text first, so siblings share the prompt cache) ----------------------
const RULES = [
  'Rules for every unit:',
  '- Shared checkout: other units work in this same directory at the same time. No worktree, no branch.',
  '- Write ONLY the files listed as yours. Anything else you need goes in questions[] or notes.',
  '- Never run git add/commit/reset/checkout/stash yourself. Commit only with the commit command below; it prints one verdict line. If it refuses, fix what it names inside your files and run it once more.',
  '- The recordings are the truth: build only what the packets/frames show. Anything unrecorded is a question, never an invention.',
  '- People and identifiers: use only the surrogate names/IDs already in clone/private/ (the surrogate map) or the seed. Never write a real name or ID anywhere, not even in comments, and never make up your own name list. Invented identifiers are fine; the gate flags only values the recordings show.',
  '- Never edit a goal, and never edit evals unless your unit writes them.',
  '- Servers: only on your own port (python3 server.py --port <port> & echo $! > clone/notes/srv-<port>.pid), pass --base-url http://127.0.0.1:<port> to every script, kill that PID when done. Never use another port; if yours is busy (lsof -tiTCP:<port> -sTCP:LISTEN), wait for it to free up rather than taking another.',
  '- Long checks run in the foreground inside your own turn; never leave a job running when you return.',
  '- Put details (<= 40 lines) in clone/notes/reports/<unit>.md (git-ignored). Return only the schema JSON.',
].join('\n')

// Done means ONLY that the unit's commit exists. Files a crashed attempt left behind without a commit are redone.
function brief({ id, kind, port, owns, reads, ref, task, check, hashMarker }) {
  const log1 = `git -C ${q(P)} log -1 --format=%h -E --grep=${q(`(^|[[:space:]])unit:${id}([[:space:]]|$)`)}`
  // with a hash marker, the sha prints only when the committed hash still matches the git-ignored output
  const resume = hashMarker
    ? `s=$(${log1}); [ -n "$s" ] && (cd ${q(P)} && shasum -a 256 -c ${q(hashMarker)} >/dev/null 2>&1) && echo "$s"`
    : log1
  const commitCmd = `cd ${q(P)} && bash ${q(S.commit_units)} ${id} ${owns.map(q).join(' ')}`
  return [
    RULES,
    '',
    `UNIT ${id} (${kind}) · project ${P}${port ? ` · your port ${port}` : ''}`,
    `Scripts: ${S.verify}/`,
    `0. Resume check, before anything else: \`${resume}\`. If it prints a sha, return status "done" with that sha now and do nothing else. If it prints nothing, any of your files already on disk are from an attempt that never committed: do not trust them, redo the unit.`,
    `1. Your files (write only these): ${owns.join(', ')}`,
    `2. Read only: ${reads.join('; ')}.${ref ? ` Your one reference: ${ref} (read it once, only the parts you need).` : ''}`,
    `3. Do: ${task}`,
    `4. Check: ${check}`,
    `5. Commit: \`${commitCmd}\`. Return status "committed" and the sha it prints.`,
  ].join('\n')
}

// one unit = one agent call through the semaphore; one retry on a null/failed result, then report it failed
const results = []
async function unit(id, opts, prompt) {
  let r = await slot(() => agent(prompt, { label: id, ...opts }))
  if (!r || r.status === 'failed') {
    log(`${id}: ${r ? 'failed' : 'no result'}; retrying once`)
    r = await slot(() => agent(`${prompt}\n\nThis is the second attempt; the first ended ${r ? `failed: ${r.notes}` : 'without a result'}. Start with the resume check.`, { label: `${id} (retry)`, ...opts }))
  }
  const out = r || { unit: id, status: 'failed', sha: '', questions: [], notes: 'no result after retry' }
  results.push({ id, status: out.status, sha: out.sha || '', questions: out.questions || [], notes: out.notes || '' })
  return out
}
// construction units at medium effort: at high, single thinking bursts (42-68k tokens) stay in the unit's context and
// push every later request past the 100k price tier; the verifier (evals, wrong answers) keeps the session effort
const B = { agentType: 'bench-clone:builder', effort: 'medium' }
const V = { agentType: 'bench-clone:verifier' }

// ---- wave 1: shell+state and one inventory per video, all at once ------------------------------------------------
phase('Inventory')
const shellP = unit('shell', { ...B, phase: 'Inventory', schema: UNIT }, brief({
  id: 'shell', kind: 'shell+state', port: portOf('shell'),
  owns: ['server.py', 'app/index.html', 'app/app.js', 'app/app.css', 'tests/test_contract.py', 'tools/contract.py', 'tools/bench_common.py'],
  reads: [`the app template ${S.template}/`, 'clone/config.json',
    'clone/private/packets/*/ (layout, colours and sizes only: header, nav, fonts)'],
  ref: `${S.refs}/contract.md`,
  task: 'Copy the template into the project. server.py keeps the contract (/__bench/health|state|reset|clock), auto-discovers app/screens/*.js and actions/*.py, loads data/seed.json (written later by the seed unit; an empty state if absent) and builds state from it plus the seeded RNG only. The shell draws header and nav from app/nav.json at runtime (catalog writes it; empty nav if absent), with the design tokens the packets show as CSS variables. tests/test_contract.py: one contract test (health, reset determinism, clock). tools/contract.py (the external contract; standard library plus jmespath only): `reset BASE_URL` posts /__bench/reset; `eval BASE_URL` prints `<task_id> PASS|FAIL` for each clone/tasks/*.json on GET BASE_URL/__bench/state, using evaluate(task, state) from tools/bench_common.py (copy ' + S.verify + '/bench_common.py there; PASS = score 1.0); `golden TASK_ID BASE_URL` resets and replays that task with tools/walk_golden.py --task TASK_ID --base-url BASE_URL --no-wrong (copied in by the coordinator later; exit 2 with a message if absent) and exits with its code.',
  check: `python3 ${S.verify}/check_env.py --route / --base-url http://127.0.0.1:<port> is GREEN, and python3 -m pytest -q tests/test_contract.py passes.`,
}))

const invPs = A.videos.map(v => {
  const id = `inv-${slug(v)}`
  const file = `clone/private/inv/${slug(v)}.json`
  const marker = `clone/units/${id}.sha256`
  return unit(id, { ...B, phase: 'Inventory', schema: INV }, brief({
    id, kind: 'inventory', owns: [marker],
    // the inventory itself is git-ignored (it may hold recorded values); the committed marker holds only its hash,
    // and a resume trusts the inventory only when that commit exists and the hash still matches
    hashMarker: marker,
    reads: [`the contact sheets clone/frames/${v}/sheet_*.jpg`, `clone/frames/${v}/index.json`,
      'clone/private/packets/*/ (use ONLY these screen ids)', 'clone/private/pd_draft.txt is the personal-data list: never copy those values'],
    task: `One pass over video ${v}. Write ${file} as JSON {"video", "screens": [{"id" (a packet id), "frames", "controls": [{"label" verbatim, "role" (button|link|tab|select|checkbox|textbox|menuitem|row), "enabled", "opens" (what the next frames show after a click)}]}], "flows": [{"id", "title", "t_start", "t_end", "steps": ["<verb> <control label> on <screen id>"]}], "data": [{"entity", "fields", "example" (surrogate values only)}]}. Open a full-size frame only when a sheet cell is unreadable. Do not read the video end to end at frame rate: flows are segments [t_start, t_end] in seconds.`,
    check: `python3 -c "import json;json.load(open('${file}'))" succeeds and every screen id is a dir under clone/private/packets/. Then write the marker: cd ${q(P)} && shasum -a 256 ${file} > ${marker} (your only committed file).`,
  }))
})

// ---- catalog: needs every inventory (genuine cross-video merge) ----------------------------------------------------
const invs = await Promise.all(invPs)
phase('Catalog')
const catOwns = ['clone/trace/screens.md', 'clone/tasks.plan.json', 'app/nav.json', 'clone/config.json', 'clone/units.json']
const cat = await unit('catalog', { ...B, phase: 'Catalog', schema: CATALOG }, brief({
  id: 'catalog', kind: 'catalog', owns: catOwns,
  reads: [`the inventories clone/private/inv/*.json (${invs.filter(Boolean).length} of ${A.videos.length} videos reported)`,
    'clone/private/packets/*/ checklists', 'clone/config.json', 'clone/private/pd_draft.txt (never copy its values)',
    `the surrogate map under clone/private/ (make it with python3 ${S.surrogates} map if absent)`],
  ref: `${S.refs}/tasks.md`,
  task: [
    'Merge the inventories (same screen named twice = one id). Write:',
    '- clone/trace/screens.md: one line per screen `id | route | frames | one-line description` (concrete routes a seeded record makes valid).',
    '- screen groups: 1-2 screens per group (two only when they share data), most-used first (returned in groups[]). Each group is one builder unit, and a unit must finish within a 100k-token prompt: above that every token costs 5x.',
    `- clone/tasks.plan.json: exactly ${N_TASKS} tasks {"id", "goal", "tier", "seed", "start", "recorded" (true only if a recorded flow performs it), "video", "t_start", "t_end" (its flow's segment), "screens" (ids its path touches)}. ${A.task_source ? `The tasks are exactly the files ${A.task_source}/*.json: the same ids, each goal verbatim (identifiers only through the surrogate map), tier from its difficulty; never add, drop or reword a task.` : 'Write the goals from the recorded flows.'}`,
    '- app/nav.json (the nav the frames show), the routes list in clone/config.json, and clone/units.json {"units": [{"id", "kind", "owns", "deps"}]} with ids exactly seed, screen-<group id>, golden-<task id>, verify-<task id> and ledger (ids lower-case, [a-z0-9_-]); deps: seed on catalog, screen-* on shell, catalog and seed, golden-* on catalog (plus its screens when not recorded), verify-* on its golden and its screens, ledger on every screen-*.',
  ].join('\n'),
  check: 'every route in screens.md is in config routes; tasks.plan.json has exactly the task count; python3 -c json.load on every JSON you wrote.',
}))
if (!cat || !cat.groups || !cat.tasks) {
  return { status: 'failed', failed: ['catalog'], units: results, questions: results.flatMap(r => r.questions) }
}

// ---- seed: its own unit after the catalog, so neither one's context carries the other's work past 100k tokens ----
const seedP = unit('seed', { ...B, phase: 'Catalog', schema: UNIT }, brief({
  id: 'seed', kind: 'seed', owns: ['data/seed.json'],
  reads: ['clone/trace/screens.md', 'clone/tasks.plan.json', 'clone/private/packets/*/ checklists',
    'clone/private/pd_draft.txt (never copy its values)', 'the surrogate map under clone/private/'],
  task: 'Write data/seed.json: every entity and field any packet shows, enough records for every route in screens.md and every task in tasks.plan.json, surrogate values only (from the surrogate map). Invented identifiers are fine; the gate flags only values the recordings show. You are the ONLY writer of the seed: make it complete now.',
  check: 'python3 -c json.load on data/seed.json; every concrete route in screens.md names a record the seed has.',
}))

// ports in plan order now, before any unit starts: prompts stay identical across relaunches (resume cache)
for (const g of cat.groups) portOf(`screen-${slug(g.id)}`)
for (const t of cat.tasks.slice(0, N_TASKS)) { portOf(`golden-${slug(t.id)}`); portOf(`verify-${slug(t.id)}`) }

// ---- screens: one unit per group, starting once the catalog and the shell exist --------------------------------
phase('Screens')
const screenDone = new Map()   // screen id -> Promise of its group's result
const groupPs = cat.groups.map(g => {
  const id = `screen-${slug(g.id)}`
  const ids = g.screens.map(s => slug(s.id))
  const owns = ids.flatMap(s => [`app/screens/${s}.js`, `app/screens/${s}.css`, `actions/${s}.py`])
  const routes = g.screens.map(s => s.route)
  const p = Promise.all([shellP, seedP]).then(() => unit(id, { ...B, phase: 'Screens', schema: SCREEN }, brief({
    id, kind: 'screen', port: portOf(id), owns,
    reads: [...ids.map(s => `clone/private/packets/${s}/ (text checklist, colours/sizes; view only the images its packet.json key_frames name, plus at most 2 more frames of that screen when a checklist line is unclear)`),
      'data/seed.json (read-only: use its values, never invent records)',
      'clone/trace/screens.md (your lines only)'],
    ref: `${S.refs}/screens.md`,
    task: `Build screens ${ids.join(', ')} (routes ${routes.join(', ')}) from the shell (app/app.js, app/app.css) and copying every checklist line verbatim. Controls the frames show disabled or empty panels: write fragments clone/notes/frag/${slug(g.id)}.disabled.json / .empty.json (screens.md format: {"<route>": {"<name>": {"evidence": "frame <id>"}}}); interface text no frame shows: clone/notes/frag/${slug(g.id)}.unrecorded.md. A missing seed field is a question, not an edit.`,
    check: `Self-check, at most ${FIX} fix rounds: python3 ${S.verify}/fidelity.py --routes-only --base-url <yours> and read only your routes' rows (missing checklist lines, worst tile); fix only those; stop when nothing is missing or after round ${FIX}. Then python3 ${S.verify}/check_env.py --route R and python3 ${S.verify}/sweep_controls.py --route R for each of your routes (UNCITED for a control in your own fragment is expected until the ledger merges it).`,
  })))
  for (const s of ids) screenDone.set(s, p)
  return p
})
const waitScreens = list => Promise.all((list || []).map(s => screenDone.get(slug(s))).filter(Boolean))

// ---- tasks: one golden unit per task, then one verifier per task; no wave barrier --------------------------------
phase('Tasks')
const taskPs = cat.tasks.slice(0, N_TASKS).map(t => {
  const tid = slug(t.id)
  const goldenFile = `clone/golden/${tid}.json`
  const gBrief = (round, fault) => brief({
    id: round ? `golden-${tid}-r${round}` : `golden-${tid}`, kind: 'golden', port: portOf(`golden-${tid}`),
    owns: [goldenFile],
    reads: t.recorded
      ? [`clone/tasks.plan.json (task ${t.id} only)`, `the frames of video ${t.video} between t=${t.t_start}s and t=${t.t_end}s ONLY (clone/frames/${t.video}/index.json gives each frame's t): read each frame in order`, 'clone/trace/screens.md']
      : [`clone/tasks.plan.json (task ${t.id} only)`, 'clone/trace/screens.md', `the built app on your port (screens ${(t.screens || []).join(', ')})`],
    ref: `${S.refs}/tasks.md`,
    task: `${t.recorded ? 'Transcribe the recorded click order and typed values exactly' : 'This task has no recording: derive the shortest path from the goal and the built app, using only controls the app shows'}. Write ${goldenFile} = {"id", "golden": [steps], "max_steps", "start", "seed"} with control names exactly as the frames show them, each step citing its frame${t.recorded ? '' : ' (or "unrecorded")'}.${fault ? ` Previous walk said the golden path is wrong: ${fault}. Fix that step only.` : ''}`,
    check: `python3 -c json.load on ${goldenFile}; gestures (fill = 2, else 1) <= 80% of max_steps.`,
  })
  const vBrief = (round, g) => brief({
    id: round ? `verify-${tid}-r${round}` : `verify-${tid}`, kind: 'verifier (evals + wrong answers)', port: portOf(`verify-${tid}`),
    owns: [`clone/tasks/${tid}.json`],
    reads: [`clone/tasks.plan.json (task ${t.id} only)`, goldenFile, `GET http://127.0.0.1:<port>/__bench/state after a seeded reset`],
    ref: `${S.refs}/tasks.md (Create mode)`,
    task: `You did not build this task. Write clone/tasks/${tid}.json = its plan entry (goal verbatim) + golden and max_steps copied unchanged from ${goldenFile} + your evals: whole-set checks so a wrong record, a mass edit or a doubled action fails; every typed value read and normalised. Then try to satisfy the evals without doing the task (wrong record, half-filled form, just opening the page); any success is an eval defect: tighten the evals.`,
    check: `python3 ${S.verify}/walk_golden.py --task ${tid} --base-url <yours> (golden passes; empty floor, navigate-only and every generated wrong answer fail). If it is RED because a golden step cannot be performed, set golden_fault to that step and why, and commit only once the evals are right.`,
  })
  const p = (async () => {
    // a recorded task's golden path needs only the catalog; an unrecorded one needs its screens built first
    if (!t.recorded) await waitScreens(t.screens)
    let g = await unit(`golden-${tid}`, { ...B, phase: 'Tasks', schema: UNIT }, gBrief(0))
    await waitScreens(t.screens)
    let v = await unit(`verify-${tid}`, { ...V, phase: 'Tasks', schema: VERDICT }, vBrief(0, g))
    for (let r = 1; r <= 1 && v && v.walk === 'RED' && v.golden_fault; r++) {
      g = await unit(`golden-${tid}-r${r}`, { ...B, phase: 'Tasks', schema: UNIT }, gBrief(r, v.golden_fault))
      v = await unit(`verify-${tid}-r${r}`, { ...V, phase: 'Tasks', schema: VERDICT }, vBrief(r, g))
    }
    return { task: tid, walk: v ? v.walk : 'NOT_RUN' }
  })()
  return p
})
if (cat.tasks.length !== N_TASKS) log(`catalog planned ${cat.tasks.length} tasks, expected ${N_TASKS}`)

// ---- ledger: the one owner of the shared disabled/empty/unrecorded files, after every screen ---------------------
await Promise.all([seedP, ...groupPs])
phase('Ledger')
await unit('ledger', { ...B, phase: 'Ledger', schema: UNIT }, brief({
  id: 'ledger', kind: 'ledger', owns: ['clone/disabled.json', 'clone/empty.json', 'clone/UNRECORDED.md'],
  reads: ['clone/notes/frag/*.disabled.json, *.empty.json, *.unrecorded.md'],
  task: 'Merge the fragments into clone/disabled.json, clone/empty.json (merged by route) and clone/UNRECORDED.md (one line per string). Keep every evidence string as written.',
  check: 'python3 -c json.load on both JSON files.',
}))
const tasks = (await Promise.all(taskPs)).filter(Boolean)

const failed = results.filter(r => r.status === 'failed' || r.status === 'blocked').map(r => r.id)
return {
  status: failed.length ? 'partial' : 'built',
  units: results.map(r => ({ id: r.id, status: r.status, sha: r.sha })),
  failed,
  tasks_green: tasks.filter(t => t.walk === 'GREEN').length,
  tasks_total: cat.tasks.length,
  questions: [...new Set(results.flatMap(r => r.questions))].slice(0, 20),
  next: failed.length ? 'relaunch build with resumeFromRunId (committed units return done), or run next.py' : 'run the check workflow',
}
