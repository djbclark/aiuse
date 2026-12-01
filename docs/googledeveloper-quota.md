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
- **Chrome DBSC (`__Secure-*PSIDTS` short-lived rotation, verified 2026-12-01).**
  Chrome on macOS binds Google sessions with Device Bound Session Credentials
  (DBSC), rotating `__Secure-1PSIDTS` / `__Secure-3PSIDTS` on a short server-side
  lifetime even though SQLite records `expires_utc` a year ahead. External cookie
  readers (`aiuse`, `CodexBar`) cannot sign a `RotateBoundCookies` challenge, so
  once a Chrome profile sits idle past that lifetime Google serves the signed-out
  benefits page (title "Google Developer Program", `WIZ_global_data`, no `SNlM0e`
  or `oPEP7c`) — even though every cookie decrypts cleanly. Visiting any Google
  URL in that Chrome profile lets Chrome rotate `PSIDTS`, after which the benefits
  page responds signed in directly (`HTTP 200`, no `OSID` needed). The collector
  still keeps one in-memory `http.cookiejar.CookieJar` per profile (for RFC 6265
  host matching and any passive sign-in redirect), reads `last_update_utc`
  metadata from Chrome's `Cookies` DB (never cookie values), and flags stale
  profiles in `--update-cache` notes with the `PSIDTS` rotation age.

## Cache and `aiuse --update-cache`

Every successful live Chrome read, in any process, merges its results into
`~/.local/state/aiuse/google-developer-credits.json` (`$XDG_STATE_HOME`, or
`$AIUSE_GOOGLE_DEVELOPER_CACHE`; mode 0600; temp file plus `os.replace`). It
holds the **parsed result only**: per account `email`, `balance_usd`,
`granted`, `currency`, `expires_at`, `collected_at`, `reset_description`, plus
`schema_version` and `written_at`. Cookies, the page token and page bodies are
never written: a cookie cache would put live Google session credentials on disk.

Because DBSC cookies go stale per profile when a Chrome profile is idle, cache
writes **merge by account**: freshly read credits replace their entries, signed-in
accounts confirmed to hold no credit are removed, and non-expired cached credits
for profiles that were stale/unread during the run are preserved. When Chrome
cannot be read (e.g. Paseo TCC) or a profile's DBSC cookies are stale, the cached
accounts become rows whose `collected_at` is the time of the live read (so the
usual age marking applies), with the note "Cached from DATE; refresh with
`aiuse --update-cache` in a terminal outside Paseo". When Chrome itself is
unreadable, the error row stays so the cross-check still explains why. A credit
whose `expires_at` has passed is not served. A cache (or individual merged entry)
older than `[collectors.google_developer] cache_max_age_days` (default 7) is still
shown, with a "Stale cache" note. Welcome-credit rows behave as before: an account
that has a row (live or cached) does not also get its welcome credit row.

To refresh a profile, open any Google tab in that Chrome profile (so Chrome
rotates its DBSC `PSIDTS` cookie), then run `aiuse --update-cache` from Terminal
or iTerm with Full Disk Access, not inside a Paseo agent. It reads Chrome live,
updates the cache and prints each newly read account with its expiry date. It
also prints, on stderr, one line per Chrome profile (every `Default` and
`Profile N` folder plus any profile Chrome's `Local State` lists) and per
signed-in account: cookies unreadable and why, no Google cookies, `PSIDTS`
rotation age / DBSC staleness hint, no signed-in account, no credit, or credit
found. Cookie values are never printed. Exit 0 on success, 1 when Chrome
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
