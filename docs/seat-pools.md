# Which pool does a seat spend? (`aiuse pool-of`)

Two long-lived agent seats must never share a pool: pool exhaustion takes both
down at once. They may share a _model_; they must not share a _pool_. aiuse
models every pool already; `aiuse pool-of` is the missing join from a harness
**route** to the pool id aiuse reports, so a script can assert the invariant.

```bash
aiuse pool-of pi/clinepass-t-e/cline-pass/some-model    # -> clinepass:default
aiuse pool-of --distinct "$THOUGHT_ROUTE" "$KEEPER_ROUTE"
aiuse pool-of --json --seat thought-thread --seat keeper --distinct
```

Exit codes: **0** every target resolved (and, with `--distinct`, no two share a
pool); **1** `--distinct` and two targets share a pool (also printed on stderr
as `SHARED POOL <id>: a, b`); **2** a target could not be resolved, or a usage
error. An unresolvable target outranks a collision: it is a finding, never
silence.

## Route grammar

`harness[/provider-or-account[/...]]`, the shape agent harnesses already print.

- **Harness fixes the provider** (`claude`, `codex`, `grok`, `copilot`,
  `cursor`, `devin`, `muse`, `zcode`, `codewhale`, `qwen`): the rest is a model
  id and cannot change the pool. `claude/claude-opus-5-5` is
  `anthropic:subscription` whatever the model, because Claude model caps are
  sublimits of one shared pool.
- **Antigravity** (`agy`, `antigravity`, `gemini`) has two independent pools, so
  the model picks one: `claude-*`/`gpt-*` is `google:claude_gpt`, `gemini-*` is
  `google:gemini`. A bare `agy` is unresolved.
- **Multi-provider harnesses** (`pi`, `omp`, `opencode`, `hermes`, `acp`): the
  second segment names the provider, with an optional account suffix
  (`clinepass-t-e` is `clinepass`). `pi/openai-api/...` is `openai:openai_api`.
- A bare provider id is a fair route (`clinepass`).

The ids are the same `<vendor>:<pool_family>` strings `--available --json`
carries as `pool_id`.

## Named seats

Declare roles in the config and ask by name:

```toml
[seats]
thought-thread = "pi/clinepass-t-e/cline-pass/some-model"
keeper = "claude/claude-opus-5-5"
```

`aiuse pool-of --seat thought-thread --seat keeper --distinct` then fails when
the two collide, or when either is missing from `[seats]` or does not resolve.
`aiuse doctor` validates the table.

## What it does not tell you

- It is static and offline: the pool a route **nominally** draws. No collector
  runs, and it says nothing about headroom (use `--available`).
- Different pool ids can still be correlated. omp's Claude API credits are
  rate-gated by the shared Claude window (`rate_gated_by`,
  [`json-contract.md`](json-contract.md)), so `claude` and `omp` seats fail
  together on a weekly exhaustion even though their ids differ.
- `--distinct` compares nominal pool ids, so a pass proves the routes' nominal
  pools differ, not that the account reports them as separate windows. Gemini
  frontier models (Argon, ...) fold into the shared `google:gemini` pool, since
  only some plans give them an own window and a route cannot show the plan.
- Cursor and other providers with sibling pools resolve to the provider's one
  nominal pool, so two cursor routes read as sharing even when they differ by
  sub-pool: conservative for the never-share invariant.
- It does not read a running harness; the route string is the input. Reading
  live agent lists (`--seats`) is left to the orchestrator that owns them.
