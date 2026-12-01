"""Every signed-in Google Developer Program monthly Cloud credit.

CodexBar's ``googledeveloper`` provider stops at the first account whose
credit is applied to a billing account, so a second grant (another Google
login in the same browser) never reaches aiuse. This collector reads the
same undocumented benefits page CodexBar does, once per ``authuser`` index,
and returns one row per account that has the credit.
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from aiuse.models import AccountUsage, BillingKind, QuotaWindow, utcnow

from .base import CollectorError

_ORIGIN = "https://me.developers.google.com"
_HOST = "me.developers.google.com"
# Google serves a reduced page, without the WIZ_global_data values read below,
# to clients it does not recognise; present as the desktop Chrome the cookies come from.
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_CHROME_ROOT = Path.home() / "Library/Application Support/Google/Chrome"
_MAX_ACCOUNTS = 8
# Benefit type 19 is the monthly Gen AI & Cloud credit (CodexBar's plugin).
_CREDIT_TYPE = 19
_PAGE_VALUE = re.compile(r'"(SNlM0e|oPEP7c)":("(?:[^"\\]|\\.)*")')


_CACHE_SCHEMA = 1
_DEFAULT_CACHE_MAX_AGE_DAYS = 7.0
_UPDATE_HINT = "refresh with `aiuse --update-cache` in a terminal outside Paseo"


def cache_path() -> Path:
    """Where the parsed credit rows are kept between runs.

    Only the parsed result is stored (never a cookie, token or page body).
    """
    override = os.environ.get("AIUSE_GOOGLE_DEVELOPER_CACHE")
    if override:
        return Path(override)
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return base / "aiuse" / "google-developer-credits.json"


def collect_google_developer(
    *,
    timeout: float = 30.0,
    welcome_credits: list[dict[str, Any]] | None = None,
    cache_max_age_days: float = _DEFAULT_CACHE_MAX_AGE_DAYS,
) -> list[AccountUsage]:
    """One ``googledeveloper`` row per signed-in account that holds the credit.

    Also one row per Cloud Billing welcome credit (``gcloud billing``). The
    Developer Program benefits page only has the current monthly grant, so a
    free-trial credit such as the $300 on technoeuphora never appears there.

    A successful Chrome read refreshes the parsed-result cache. When Chrome
    cannot be read (no Full Disk Access, missing library), the cached rows are
    served with their original ``collected_at`` and the error row is kept.
    """
    now = utcnow()
    live, error = _live_accounts(timeout, now)
    found: list[AccountUsage] = []
    if error is not None:
        found.append(_error(error))
        live = _cached_accounts(now, cache_max_age_days)
    elif live:
        _write_cache(live, now)
    seen = {item.account.casefold() for item in live if item.account}
    found.extend(live)
    found.extend(_billing_welcome_credits(seen, now, welcome_credits or []))
    return found


def update_cache(*, timeout: float = 30.0, notes: list[str] | None = None) -> tuple[list[AccountUsage], str | None]:
    """Read Chrome now and rewrite the cache: ``(accounts, error)``.

    Never serves the old cache, so a failure to read Chrome is reported rather
    than hidden. An empty, error-free read leaves the cache untouched. ``notes``
    collects one line per Chrome profile and signed-in account (no cookie
    values), so the operator can see why an account was or was not read.
    """
    now = utcnow()
    live, error = _live_accounts(timeout, now, notes)
    if error is None and live:
        _write_cache(live, now)
    return live, error


def _note(notes: list[str] | None, text: str) -> None:
    if notes is not None:
        notes.append(text)


def _live_accounts(
    timeout: float, now: datetime, notes: list[str] | None = None
) -> tuple[list[AccountUsage], str | None]:
    """Accounts read from the benefits page with Chrome cookies, or an error text."""
    found: list[AccountUsage] = []
    seen: set[str] = set()
    try:
        sessions = _chrome_sessions(notes) or []
    except CollectorError as exc:
        return [], str(exc)
    for number, session in enumerate(sessions, start=1):
        label = f"cookie set {number}"
        for index in range(_MAX_ACCOUNTS):
            page = _get(f"{_ORIGIN}/benefits?authuser={index}", session, timeout=timeout)
            if page is None:
                if index == 0:
                    _note(notes, f"{label}: benefits page could not be fetched")
                break
            token = _page_value(page, "SNlM0e")
            email = _page_value(page, "oPEP7c")
            if not token or not email:
                if index == 0:
                    _note(
                        notes,
                        f"{label}: benefits page shows no signed-in account ({_page_summary(page)}"
                        f"{_osid_summary(session)})",
                    )
                break
            if email.casefold() in seen:
                break
            body = _post_benefits(index, token, session, timeout=timeout)
            credit = _credit_benefit(body) if body else None
            account = _account_from_credit(email, credit, now) if credit else None
            if account is None:
                # Signed in, but no Developer Program credit. A configured Cloud
                # Billing welcome credit for this same email may still apply.
                why = "no benefits response" if not body else "no Developer Program credit found"
                _note(notes, f"{label} authuser={index}: {email}: {why}")
                continue
            seen.add(email.casefold())
            _note(notes, f"{label} authuser={index}: {email}: credit found")
            found.append(account)
    return found, None


def _cache_entry(account: AccountUsage) -> dict[str, Any]:
    window = account.windows[0] if account.windows else None
    raw = window.raw if window is not None and isinstance(window.raw, dict) else {}
    return {
        "email": account.account,
        "balance_usd": account.balance_usd,
        "granted": window.refill_capacity if window is not None else None,
        "currency": raw.get("currency") if window is not None else None,
        "expires_at": account.expires_at.isoformat() if account.expires_at else None,
        "collected_at": account.collected_at.isoformat() if account.collected_at else None,
        "reset_description": window.reset_description if window is not None else None,
    }


def _write_cache(accounts: list[AccountUsage], now: datetime) -> None:
    """Atomically rewrite the cache (0600). A failure to write is never fatal."""
    payload = {
        "schema_version": _CACHE_SCHEMA,
        "written_at": now.isoformat(),
        "accounts": [_cache_entry(item) for item in accounts if item.account],
    }
    target = cache_path()
    tmp_name: str | None = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, target)
        tmp_name = None
    except OSError:
        pass
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _cached_accounts(now: datetime, max_age_days: float) -> list[AccountUsage]:
    """Cached credit rows: not yet expired, ``collected_at`` as originally read."""
    try:
        data = json.loads(cache_path().read_text("utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict) or data.get("schema_version") != _CACHE_SCHEMA:
        return []
    entries = data.get("accounts")
    written = _parse_time(data.get("written_at"))
    if not isinstance(entries, list) or written is None:
        return []
    stale = max_age_days > 0 and now - written > timedelta(days=max_age_days)
    rows: list[AccountUsage] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        email = entry.get("email")
        if not isinstance(email, str) or not email:
            continue
        expires = _parse_time(entry.get("expires_at"))
        if expires is not None and expires <= now:
            continue
        collected = _parse_time(entry.get("collected_at")) or written
        when = collected.date().isoformat()
        if stale:
            note = f"Stale cache from {when} (older than {max_age_days:g} days); {_UPDATE_HINT}."
        else:
            note = f"Cached from {when}; {_UPDATE_HINT}."
        row = _account_from_cache(entry, email, expires, collected)
        row.notes.append(note)
        rows.append(row)
    return rows


def _account_from_cache(
    entry: dict[str, Any], email: str, expires: datetime | None, collected: datetime
) -> AccountUsage:
    left = _money_number(entry.get("balance_usd"))
    granted = _money_number(entry.get("granted"))
    if left is None or granted is None or granted <= 0:
        # Credit that was not applied to a billing account yet.
        return AccountUsage(
            source="google_developer",
            provider="googledeveloper",
            account=email,
            plan="Browser session",
            billing_kind=BillingKind.PREPAID_BALANCE,
            notes=[
                "Google Developer Program monthly Gen AI & Cloud credit.",
                "Credit is not applied to a billing account yet (me.developers.google.com/benefits).",
            ],
            collected_at=collected,
        )
    raw_currency = entry.get("currency")
    currency = raw_currency if isinstance(raw_currency, str) and raw_currency else "USD"
    return _credit_account(email, currency, granted, left, expires, collected)


def _billing_welcome_credits(
    seen: set[str], now: datetime, welcome_credits: list[dict[str, Any]]
) -> list[AccountUsage]:
    """Cloud Billing welcome credits named in config, one row each.

    The Cloud Billing API has no credits method, so the remaining amount is the
    configured figure (operator-recorded from the credits page). ``gcloud`` only
    confirms which account is signed in. A credit whose account is already in
    ``seen`` is skipped.
    """
    if not welcome_credits:
        return []
    signed_in = _gcloud_account()
    rows: list[AccountUsage] = []
    for item in welcome_credits:
        email = str(item.get("account") or signed_in or "").strip()
        if not email or email.casefold() in seen:
            continue
        if signed_in and email.casefold() != signed_in.casefold():
            continue
        left = _money_number(item.get("remaining_usd"))
        original = _money_number(item.get("original_usd"))
        if left is None:
            continue
        if original is None or original <= 0:
            original = left
        label = str(item.get("label") or "Welcome credit")
        expires = _expiry_date(item.get("expires"))
        description = f"${left:.2f} of ${original:.2f} left · {label}"
        if expires is not None:
            description += f" · Expires {expires.date().isoformat()}"
        used = (original - left) / original * 100.0
        billing = str(item.get("billing_account") or "")
        rows.append(
            AccountUsage(
                source="google_developer",
                provider="googledeveloper",
                account=email,
                plan="Cloud Billing",
                billing_kind=BillingKind.PREPAID_BALANCE,
                expires_at=expires,
                windows=[
                    QuotaWindow(
                        label=label,
                        window_id="welcome-credit",
                        used_percent=max(0.0, used),
                        remaining_percent=max(0.0, 100.0 - used),
                        resets_at=expires,
                        reset_description=description,
                        refill_capacity=original,
                        refill_capacity_unit="usd",
                        raw={"billing_account": billing},
                    )
                ],
                balance_usd=left,
                notes=[
                    f"Cloud Billing {label} on {email}" + (f" ({billing})" if billing else "") + ".",
                    "Recorded from the billing credits page; the Cloud Billing API does not list credits.",
                ],
                collected_at=now,
            )
        )
        seen.add(email.casefold())
    return rows


def _expiry_date(value: Any) -> datetime | None:
    """``expires`` from config: ``YYYY-MM-DD``, taken as the end of that UTC day."""
    text = str(value or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return None
    try:
        day = datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return day.replace(hour=23, minute=59, second=59)


def _money_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _gcloud_account() -> str | None:
    """The active ``gcloud`` account, or None when gcloud is absent or unsigned."""
    binary = shutil.which("gcloud")
    if binary is None:
        return None
    try:
        out = subprocess.run(  # noqa: S603 — fixed argv, no shell
            [binary, "config", "get-value", "account"],
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = (out.stdout or "").strip()
    if out.returncode != 0 or "@" not in text or "(unset)" in text:
        return None
    return text.splitlines()[-1].strip()


def _error(message: str) -> AccountUsage:
    return AccountUsage(source="google_developer", provider="googledeveloper", error=message)


def _chrome_sessions(notes: list[str] | None = None) -> list[http.cookiejar.CookieJar] | None:
    """One cookie jar per Chrome profile (Google cookies only), or None.

    The jar, not a fixed ``Cookie`` header, is what a request sends: Google's
    passive sign-in redirects through accounts.google.com and sets the
    host-only ``OSID`` cookie for the benefits host on the way back, which only
    a jar keeps. The jar's own RFC 6265 matching decides which cookies each
    request carries. Nothing is written to disk.

    Raises :class:`CollectorError` when the cookie library is missing, so the
    operator sees why the second account cannot be read.
    """
    try:
        import browser_cookie3
    except ImportError as exc:
        raise CollectorError(
            "browser-cookie3 is not installed; install the chrome-refresh extra to read every "
            "Google Developer Program account"
        ) from exc
    sessions: list[http.cookiejar.CookieJar] = []
    for profile in _chrome_profiles():
        cookie_file = _chrome_cookie_file(profile)
        if cookie_file is None:
            _note(notes, f"profile {profile!r}: no cookie database")
            continue
        try:
            source = browser_cookie3.chrome(cookie_file=str(cookie_file), domain_name="google.com")
        except Exception as exc:
            # A locked or unreadable profile is skipped, not fatal: this collector
            # also runs inside tests and on machines with no Google session, and a
            # profile Chrome currently holds open must not fail the whole collect.
            detail = str(exc).splitlines()[0][:120] if str(exc) else ""
            _note(
                notes,
                f"profile {profile!r}: cookies unreadable ({type(exc).__name__}{': ' + detail if detail else ''})",
            )
            continue
        # One jar per profile: the same cookie name means a different Google
        # account in each profile, so merging them would drop one.
        jar = http.cookiejar.CookieJar()
        for item in source:
            value = item.value or ""
            if any(char in value for char in "\r\n;") or any(char in item.name for char in "\r\n;="):
                continue
            jar.set_cookie(item)
        if len(jar):
            sessions.append(jar)
            applicable = [item for item in jar if _cookie_applies(item.domain)]
            _note(
                notes,
                f"profile {profile!r}: cookie set {len(sessions)} ({len(applicable)} Google cookies; "
                f"{_auth_cookie_summary(applicable)})",
            )
        else:
            _note(notes, f"profile {profile!r}: no Google cookies (not signed in to Google)")
    return sessions or None


def _osid_summary(session: Any) -> str:
    """``, OSID after fetch: yes/no`` for a cookie jar (the benefits host's own session cookie)."""
    if not isinstance(session, http.cookiejar.CookieJar):
        return ""
    held = any(item.name == "OSID" and _cookie_applies(item.domain) for item in session)
    return f", OSID after fetch: {'yes' if held else 'no'}"


def _cookie_applies(domain: str | None) -> bool:
    """Whether a cookie for ``domain`` is sent to the benefits host."""
    cookie_domain = (domain or "").lstrip(".").lower()
    return bool(cookie_domain) and (_HOST == cookie_domain or _HOST.endswith("." + cookie_domain))


_AUTH_COOKIES = ("SID", "__Secure-1PSID", "__Secure-1PSIDTS", "__Secure-3PSIDTS", "SAPISID", "OSID")


def _auth_cookie_summary(items: list[Any]) -> str:
    """Which session cookies are present and decrypted to text: names only, never values."""
    states = []
    for name in _AUTH_COOKIES:
        values = [item.value or "" for item in items if item.name == name]
        if not values:
            states.append(f"{name} missing")
        elif not values[0]:
            states.append(f"{name} empty")
        elif not values[0].isprintable() or not values[0].isascii():
            states.append(f"{name} undecrypted")
        else:
            states.append(f"{name} ok")
    return ", ".join(states)


def _page_summary(page: str) -> str:
    """Why a benefits page had no account: its title and sign-in markers, never its body."""
    match = re.search(r"<title[^>]*>([^<]{0,80})", page, re.IGNORECASE)
    title = " ".join(match.group(1).split()) if match else "no title"
    markers = [
        label
        for label, needle in (
            ("sign-in page", "accounts.google.com"),
            ("WIZ_global_data", "WIZ_global_data"),
            ("SNlM0e", '"SNlM0e"'),
            ("oPEP7c", '"oPEP7c"'),
        )
        if needle in page
    ]
    return f"title {title!r}, {len(page)} bytes, markers: {', '.join(markers) or 'none'}"


def _chrome_profiles() -> list[str]:
    if not _CHROME_ROOT.is_dir():
        return []
    try:
        names = [
            path.name
            for path in _CHROME_ROOT.iterdir()
            if path.is_dir() and (path.name == "Default" or path.name.startswith("Profile "))
        ]
    except OSError as exc:
        # macOS privacy (TCC) denies Chrome's folder to a process without Full
        # Disk Access, e.g. an agent under a daemon rather than the terminal.
        raise CollectorError(
            f"cannot read Chrome profiles ({exc.strerror or exc}); grant this terminal Full Disk Access"
        ) from exc
    names = sorted(set(names) | _local_state_profiles(), key=lambda name: (name != "Default", name))
    return names


def _local_state_profiles() -> set[str]:
    """Profile folders Chrome's ``Local State`` lists, whatever their folder name."""
    try:
        data = json.loads((_CHROME_ROOT / "Local State").read_text("utf-8"))
    except (OSError, ValueError):
        return set()
    cache = data.get("profile", {}).get("info_cache") if isinstance(data, dict) else None
    if not isinstance(cache, dict):
        return set()
    return {
        name
        for name in cache
        if isinstance(name, str)
        and "/" not in name
        and name not in {"System Profile", "Guest Profile"}
        and (_CHROME_ROOT / name).is_dir()
    }


def _chrome_cookie_file(profile: str) -> Path | None:
    for relative in ("Network/Cookies", "Cookies"):
        candidate = _CHROME_ROOT / profile / relative
        if candidate.is_file():
            return candidate
    return None


def _opener(session: Any) -> urllib.request.OpenerDirector:
    """An opener that keeps and sends ``session``'s cookies across redirects, like a browser."""
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(session))


def _get(url: str, session: Any, *, timeout: float) -> str | None:
    request = urllib.request.Request(url, headers={"Accept": "text/html", "User-Agent": _USER_AGENT})
    try:
        with _opener(session).open(request, timeout=timeout) as response:  # nosec B310  # nosemgrep
            if response.status != 200:
                return None
            return response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError:
        return None
    except (urllib.error.URLError, TimeoutError, OSError):
        return None


def _post_benefits(index: int, token: str, session: Any, *, timeout: float) -> str | None:
    query = urllib.parse.urlencode(
        {"rpcids": "Ro0AYc", "source-path": "/benefits", "hl": "en", "authuser": str(index), "rt": "c"}
    )
    form = urllib.parse.urlencode({"f.req": json.dumps([[["Ro0AYc", "[]", None, "generic"]]]), "at": token}).encode()
    request = urllib.request.Request(
        f"{_ORIGIN}/_/GoogleDeveloperProfile/data/batchexecute?{query}",
        data=form,
        headers={
            "User-Agent": _USER_AGENT,
            "Origin": _ORIGIN,
            "Referer": f"{_ORIGIN}/benefits",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    try:
        with _opener(session).open(request, timeout=timeout) as response:  # nosec B310  # nosemgrep
            if response.status != 200:
                return None
            return response.read().decode("utf-8", "replace")
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError):
        return None


def _page_value(html: str, key: str) -> str | None:
    for found, literal in _PAGE_VALUE.findall(html):
        if found != key:
            continue
        try:
            value = json.loads(literal)
        except json.JSONDecodeError:
            return None
        return value if isinstance(value, str) and value else None
    return None


def _credit_benefit(body: str) -> list[Any] | None:
    payload = _rpc_payload(body)
    if not isinstance(payload, list) or not payload or not isinstance(payload[0], list):
        return None
    for benefit in payload[0]:
        if isinstance(benefit, list) and benefit and benefit[0] == _CREDIT_TYPE:
            return benefit
    return None


def _rpc_payload(body: str) -> Any:
    for line in body.splitlines():
        if not line.startswith("["):
            continue
        try:
            chunk = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(chunk, list):
            continue
        for entry in chunk:
            if (
                isinstance(entry, list)
                and len(entry) > 2
                and entry[0] == "wrb.fr"
                and entry[1] == "Ro0AYc"
                and isinstance(entry[2], str)
            ):
                try:
                    return json.loads(entry[2])
                except json.JSONDecodeError:
                    return None
    return None


def _account_from_credit(email: str, credit: list[Any], now: datetime) -> AccountUsage | None:
    offer = credit[9] if len(credit) > 9 and isinstance(credit[9], list) else None
    if offer is None:
        return None
    # offer[0] is the grant, [1] its expiry, [6] the billing account it is applied to:
    # [granted money, remaining money, billing-account name].
    billing = offer[6] if len(offer) > 6 else None
    notes = ["Google Developer Program monthly Gen AI & Cloud credit."]
    if not isinstance(billing, list):
        # Not applied to a billing account yet: still the operator's credit.
        return AccountUsage(
            source="google_developer",
            provider="googledeveloper",
            account=email,
            plan="Browser session",
            billing_kind=BillingKind.PREPAID_BALANCE,
            notes=notes + ["Credit is not applied to a billing account yet (me.developers.google.com/benefits)."],
            collected_at=now,
        )
    granted = _money(billing[0] if billing else None)
    remaining = _money(billing[1] if len(billing) > 1 else None)
    if granted is None or remaining is None or granted[0] != remaining[0] or granted[1] <= 0:
        return None
    expires = _unix_date(offer[1] if len(offer) > 1 else None)
    return _credit_account(email, granted[0], granted[1], max(0.0, remaining[1]), expires, now)


def _credit_account(
    email: str,
    currency: str,
    granted_amount: float,
    left: float,
    expires: datetime | None,
    collected_at: datetime,
) -> AccountUsage:
    notes = ["Google Developer Program monthly Gen AI & Cloud credit."]
    if currency != "USD":
        notes.append(f"Grant currency is {currency}; shown as reported, not converted.")
    description = f"${left:.2f} of ${granted_amount:.2f} left"
    if expires is not None:
        description += f" · Expires {expires.date().isoformat()}"
    used = (granted_amount - left) / granted_amount * 100.0
    window = QuotaWindow(
        label="Cloud credits",
        window_id="cloud-credits",
        used_percent=used,
        remaining_percent=max(0.0, 100.0 - used),
        resets_at=expires,
        reset_description=description,
        refill_capacity=granted_amount,
        refill_capacity_unit="usd",
        raw={"currency": currency},
    )
    return AccountUsage(
        source="google_developer",
        provider="googledeveloper",
        account=email,
        plan="Browser session",
        billing_kind=BillingKind.PREPAID_BALANCE,
        expires_at=expires,
        windows=[window],
        balance_usd=left,
        notes=notes,
        collected_at=collected_at,
    )


def _money(value: Any) -> tuple[str, float] | None:
    if not isinstance(value, list) or not value or not isinstance(value[0], str):
        return None
    currency = value[0]
    if not re.fullmatch(r"[A-Z]{3}", currency):
        return None
    units = value[1] if len(value) > 1 and value[1] is not None else 0
    nanos = value[2] if len(value) > 2 and value[2] is not None else 0
    if not isinstance(units, int) or isinstance(units, bool) or not isinstance(nanos, int) or isinstance(nanos, bool):
        return None
    return currency, units + nanos / 1e9


def _unix_date(value: Any) -> datetime | None:
    seconds = value[0] if isinstance(value, list) and value else None
    if not isinstance(seconds, int) or isinstance(seconds, bool) or seconds <= 0:
        return None
    return datetime.fromtimestamp(seconds, tz=timezone.utc)
