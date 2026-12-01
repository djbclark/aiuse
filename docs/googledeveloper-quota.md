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
  under the Paseo daemon (2026-11-30). The collector then reports `cannot read
Chrome profiles` and serves the cache below.
- **Passive sign-in needs a cookie jar (2026-11-30).** Every profile decrypted
  fine (`SID`, `__Secure-1PSID`, `__Secure-1PSIDTS`, `SAPISID` all present) yet
  each benefits page came back signed out: title "Google Developer Program",
  `WIZ_global_data` but no `SNlM0e` / `oPEP7c`. The host-only `OSID` cookie for
  `me.developers.google.com` was missing in every profile. Chrome gets it from
  Google's passive sign-in: the benefits host redirects to accounts.google.com,
  which redirects back with a parameter whose response `Set-Cookie`s `OSID`, and
  `/benefits` is then served signed in. A fixed `Cookie:` header follows the
  redirects but drops that `Set-Cookie`. The collector now keeps one
  `http.cookiejar.CookieJar` per profile (all `google.com` cookies, including
  accounts.google.com's host-only ones) and fetches with `HTTPCookieProcessor`,
  so the jar's own RFC 6265 matching picks cookies per request and the minted
  `OSID` carries over to `authuser=1..7` and the data POST. The jar lives in
  memory only. A page that still has no account notes `OSID after fetch: yes/no`.

## Cache and `aiuse --update-cache`

Every successful live Chrome read, in any process, rewrites
`~/.local/state/aiuse/google-developer-credits.json` (`$XDG_STATE_HOME`, or
`$AIUSE_GOOGLE_DEVELOPER_CACHE`; mode 0600; temp file plus `os.replace`). It
holds the **parsed result only**: per account `email`, `balance_usd`,
`granted`, `currency`, `expires_at`, `collected_at`, `reset_description`, plus
`schema_version` and `written_at`. Cookies, the page token and page bodies are
never written: a cookie cache would put live Google session credentials on disk.

When Chrome cannot be read, the cached accounts become rows whose
`collected_at` is the time of the live read (so the usual age marking applies),
with the note "Cached from DATE; refresh with `aiuse --update-cache` in a
terminal outside Paseo". The error row stays so the cross-check still explains
why. A credit whose `expires_at` has passed is not served. A cache older than
`[collectors.google_developer] cache_max_age_days` (default 7) is still shown,
with a "Stale cache" note. Welcome-credit rows behave as before: an account that
has a row (live or cached) does not also get its welcome credit row.

To refresh, run `aiuse --update-cache` from Terminal or iTerm with Full Disk
Access, not inside a Paseo agent. It reads Chrome live, rewrites the cache and
prints each account with its expiry date. It also prints, on stderr, one line per
Chrome profile (every `Default` and `Profile N` folder plus any profile Chrome's
`Local State` lists) and per signed-in account: cookies unreadable and why, no
Google cookies, no signed-in account, no credit, or credit found. Cookie values
are never printed. Exit 0 on success, 1 when Chrome
cannot be read, no credit is found, or the collector is disabled
(`[disabled_services]` is honoured, never overridden). It writes no snapshot,
ledger or `latest.json`.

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
