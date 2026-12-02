---
schema_version: 1
handoff_id: fx58
parent_handoff_ids: []
lineage: deterministic
repo: aiuse
workspace: aiuse-false-exhaustion-wt
branch: fix/false-exhaustion
created_at: 2026-12-02T00:55:00+00:00
writer: Claude (aiuse lead slice for the techno-euphoria lead)
---

# Handoff — false-exhaustion investigation, schema 1.9, release 5.8.0

Operator ask (djbclark, 2026-12-01): "work with aiuse LEAD to fix it and do a new
release". Trigger: a report of two pools "exhausted with no reset time".

## Verdicts

1. **#68 (codex "exhausted" while serving): the reading was true when taken.**
   Snapshots at 2026-11-29T22:00:28Z and 22:02:24Z read the weekly window 100%
   used (reset 2026-12-01T10:48:10Z). The next window's anchor is
   `resets_at 2026-12-06T22:02:39Z` minus 7 days = 2026-11-29T22:02:39Z, the
   moment a limit-reset credit was applied (CodexBar reports `resetCredits`,
   two still available on 2026-12-02). The 22:12Z snapshot reads 2% used. No
   collector defect; the probe a minute later passed because the reset had
   landed. A reading cannot know about a reset that has not happened yet.
2. **`available_at: null` on a spent prepaid balance is correct but was
   unlabelled.** No clock exists, so no reset can be named; the contract called
   null "unknown, re-collect", which is wrong for a prepaid balance. Fixed with
   `unavailable[].recovery` (schema 1.9).
3. **`near_empty` at 3% with a 5% floor agrees with its refusal.** The refusal is
   `window_depleted` (under `NEAR_EMPTY_BELOW`, 5%), the reason is `near_empty`
   when no depleted window is `exhausted`/`blocked`, and `available_at` is the
   published reset. It does not read as exhausted. (The floor is advisory; the
   5% rule is the hard one, and they happen to be equal on this plan.)

## The real defect found

The **account** rollup in `accounts[]` let codex's prepaid "OpenAI API credits"
window (`pool_family openai_api`) decide the account headline: `usable_now:
false`, `binding_window: "OpenAI API credits"`, `available_at: null`, even with
the weekly window at 7% used (snapshot 2026-11-29T23:32Z). The pool view
(`--available`) already split the families correctly. Fix: `enrich_account`
judges an account with subscription windows by those windows; a prepaid-only
account is judged by its balance.

## Evidence

- `~/.cache/aiuse/snapshots/2026-11-29T220224*.json` (100%, pre-reset) and
  `2026-11-29T221248*.json` (2%, post-reset).
- `codexbar usage --provider codex --format json` on 2026-12-02: `resetCredits
{available: 2}`, `secondary.usedPercent 97`, `resetsAt 2026-12-06T22:02:39Z`.

## Left open

- aiuse reports reset credits only as a note ("Codex limit-reset credits
  available: 2"). A structured field would let a router see that an operator
  action could restore a near-empty codex pool today. Not done: whether to spend
  a reset credit is an operator decision, and the field's shape needs one.
- The three suggestions in #68 (expiry independent of the window, a confirmation
  probe, a row with no `collected_at` claiming exhaustion) are unaddressed. The
  first two cost a model call or a policy choice; the third could not be
  reproduced (`unavailable[]` items carry no `collected_at` or `fresh` at all
  today, while every `accounts[]` entry has both).
