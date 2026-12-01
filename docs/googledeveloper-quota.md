# Google Developer Program credits

Provider id `googledeveloper`. Sources in priority order: the native
`google_developer` collector, then CodexBar, then ACP
(`PROVIDER_SOURCE_PRIORITY` in `src/aiuse/collectors/runner.py`).

## Two kinds of credit

1. **Developer Program monthly credit.** The native collector reads it from
   `me.developers.google.com/benefits` with the Chrome session cookies of
   every signed-in account (`authuser=0..n`). The row has the expiry date in
   `expires_at` and in the window's `resets_at`.
2. **Cloud Billing welcome credit** (free trial). The billing API has no
   credits method, so the operator records it under
   `[[collectors.google_developer.welcome_credits]]` in
   `~/.config/aiuse/config.toml` (`account`, `remaining_usd`,
   `original_usd`, `expires`). The row shows only if `gcloud` is signed in to
   that same account.

The table shows a countdown before the amount, for example
`59d left (2027-01-28) · ↓ $300.00`. The countdown appears only when
`expires_at` is set: a prepaid wallet whose window resets is not an expiring
credit. Gated rows are drawn from the prepaid INFO alert, and that row carries
the countdown too.

## Reading Chrome

- **The `chrome-refresh` extra is required.** It provides `browser-cookie3`.
  The Homebrew formula ships it. A plain `.venv` does not, and
  `./aiuse-test.sh` adds it with `uv run --extra chrome-refresh`. Without it,
  the collector reports an error and returns only the welcome credits.
- **macOS privacy (TCC).** A process without Full Disk Access gets `EPERM` on
  `~/Library/Application Support/Google/Chrome`. That includes an agent running
  under the Paseo daemon (2026-11-30). The collector reports `cannot read Chrome
profiles` and returns only the welcome credits. To check the Developer Program
  row, run the command from the operator's terminal.

## CodexBar fallback

CodexBar's `googledeveloper` row labels its credit with the Google account the
browser has active, not the account that owns the credit. On 2026-11-30 it
labeled the same `$100` benefit `djbclark@gmail.com` and, minutes later,
`technoeuphora@gmail.com`. Source arbitration matches rows by account, so when
the native collector can read Chrome it supersedes CodexBar entirely. When the
native collector fails (error row) but still returns a welcome credit,
CodexBar's rows for the other accounts are kept (`_rows_from_primary`). No
upstream CodexBar issue has been filed, because there is no clean reproduction
yet.
