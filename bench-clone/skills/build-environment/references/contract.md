# Environment contract v1

Any stack works if it serves these four endpoints on the app's own origin.

| Endpoint | Request | Behaviour |
|---|---|---|
| `GET /__bench/health` | — | `{"contract": "1", "sha": "<git sha being served>", "app": "<name>"}`. Read the sha from an env var (`BUILD_SHA`) so every log names the build it tested. |
| `GET /__bench/state` | — | The whole app state as JSON: what evals read. Key order doesn't matter. |
| `POST /__bench/reset` | `{"seed": int, "task_id": str or null}` | Replace **all** state (records, logs, drafts, UI preferences) with the seeded initial state. Same seed gives identical state. Returns `{"ok": true}`. |
| `POST /__bench/clock` | `{"iso": "2026-01-15T09:00:00Z"}` | Set the app clock. App code reads "today" and "now" only from it. |

Every episode, golden walk and check starts with clock → reset → clock, at the task's `clock`, else the config's `clock`. Setting the clock twice works whether the app seeds dates from the clock or its reset restores a clock.

## What the checks prove about it

- Reset three times with one seed gives one state hash; act, then reset, gives that hash again.
- No wall-clock reads or unseeded randomness in `source_globs` (`Date.now`, `new Date()`, `Math.random`, `performance.now`, `crypto.randomUUID`, `datetime.now`, `uuid4`, unseeded `random.*`).
- Every URL parameter in `debug_params` changes nothing on screen. Debug, capture or prefill code is off unless an env var turns it on.
- No two elements on a page share a `data-testid` or `data-bench-id`.

## Minimal Next.js version (app router)

`app/__bench/[op]/route.ts`:

```ts
import { getState, resetState, setClock } from "@/lib/benchState"; // one module owns all mutable state
export async function GET(_: Request, { params }: { params: { op: string } }) {
  if (params.op === "health") return Response.json({ contract: "1", sha: process.env.BUILD_SHA ?? "dev", app: "my-clone" });
  if (params.op === "state") return Response.json(getState());
  return new Response("not found", { status: 404 });
}
export async function POST(req: Request, { params }: { params: { op: string } }) {
  const body = await req.json();
  if (params.op === "reset") { resetState(body.seed, body.task_id); return Response.json({ ok: true }); }
  if (params.op === "clock") { setClock(body.iso); return Response.json({ ok: true }); }
  return new Response("not found", { status: 404 });
}
```

Express, Django and Rails: the same four routes. Keep every piece of mutable state behind one module so reset can replace it whole.

## Apps that keep state in the browser

The bundled scripts read state over HTTP only. If the app keeps state in `localStorage` (as many single-page apps do), have the page post its state to a small server endpoint on every change and serve that from `/__bench/state`; reset then writes the seeded state back and reloads.

**Porting to a harness that reads browser storage:** if the clone's internal state is richer, add a bridge that writes, on every change, the subset upstream evals read, under the upstream key and in the upstream shape. Upstream evals then run byte-identical and score the clone exactly as they score the original.
