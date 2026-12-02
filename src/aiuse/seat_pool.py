"""Which pool does a route (or a named seat) spend? ``aiuse pool-of``.

Two long-lived agent seats must never share a pool: pool exhaustion takes both
down at once. aiuse already models pools; this module is the missing join from
a harness *route* (``pi/clinepass-t-e/cline-pass/...``, ``claude/claude-opus-5-5``)
to the pool id aiuse reports (``clinepass:default``, ``anthropic:subscription``),
so a script can assert the invariant instead of a human checking by eye.

Static and offline by design: no collector runs, no credential is read. The
answer is the pool a route *nominally* draws, from the same provider tables the
rest of aiuse uses. It says nothing about headroom (use ``--available`` for
that) and nothing about whether two *different* pool ids are secretly
correlated (omp's Claude API credits are rate-gated by the shared Claude
window: see ``rate_gated_by`` in ``docs/json-contract.md``).

Exit codes: 0 every target resolved (and, with ``--distinct``, no two share a
pool); 1 ``--distinct`` and two targets share a pool; 2 a target could not be
resolved, or a usage error. An unresolvable target is a finding, never silence.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from typing import Any

from aiuse.analysis.pace import collapse_gemini_family
from aiuse.models import (
    PROVIDER_CLI_BINARIES,
    PROVIDER_DISPLAY_NAMES,
    PROVIDER_VENDORS,
    canonical_provider,
    provider_pool_id,
)
from aiuse.quota_refusals import nominal_pool_family_for_acp_model

# Harnesses whose own name fixes the provider: the route's remaining segments
# are a model id (or nothing) and cannot change the pool.
_HARNESS_PROVIDER: dict[str, str] = {
    "claude": "claude",
    "codex": "codex",
    "grok": "grok",
    "copilot": "copilot",
    "cursor": "cursor",
    "cursor-agent": "cursor",
    "devin": "devin",
    "muse": "muse",
    "zcode": "zai",
    "codewhale": "deepseek",
    "qwen": "qwencloud",
    "agy": "antigravity",
    "antigravity": "antigravity",
    "gemini": "antigravity",
}

# Harnesses that front several providers: the route's second segment names the
# provider (or a provider-plus-account suffix such as ``clinepass-t-e``).
_MULTI_PROVIDER_HARNESSES = frozenset({"pi", "omp", "opencode", "hermes", "acp"})

# Route-segment spellings that are not provider ids in the shared alias table.
_SEGMENT_ALIASES: dict[str, str] = {"go": "opencode-go", "zen": "opencode-zen", "cline-pass": "clinepass"}


@dataclass(frozen=True)
class Resolution:
    name: str
    route: str | None
    resolved: bool
    provider: str | None = None
    pool_family: str | None = None
    pool_id: str | None = None
    reason: str | None = None


def _known_providers() -> frozenset[str]:
    return frozenset(PROVIDER_VENDORS) | frozenset(PROVIDER_DISPLAY_NAMES) | frozenset(PROVIDER_CLI_BINARIES)


def _provider_from_segment(segment: str) -> str | None:
    """``clinepass-t-e`` -> ``clinepass``: longest hyphen-boundary prefix that is a known provider."""
    known = _known_providers()
    parts = segment.strip().lower().split("-")
    for end in range(len(parts), 0, -1):
        candidate = "-".join(parts[:end])
        canon = canonical_provider(_SEGMENT_ALIASES.get(candidate, candidate))
        if canon in known:
            return canon
    return None


def resolve_route(route: str, *, name: str | None = None) -> Resolution:
    """Map one route string to the pool it nominally spends, or say why not."""
    label = name or route
    text = (route or "").strip()
    segments = [s for s in text.split("/") if s.strip()]
    if not segments:
        return Resolution(label, route, False, reason="empty route")
    harness = segments[0].strip().lower()
    rest = segments[1:]

    if harness in _HARNESS_PROVIDER:
        provider = _HARNESS_PROVIDER[harness]
    elif harness in _MULTI_PROVIDER_HARNESSES:
        if not rest:
            return Resolution(
                label, route, False, reason=f"harness {harness!r} fronts several providers; route names none"
            )
        found = _provider_from_segment(rest[0])
        if found is None:
            return Resolution(
                label, route, False, reason=f"unknown provider segment {rest[0]!r} after harness {harness!r}"
            )
        provider = found
        rest = rest[1:]
    else:
        # A bare provider id is a fair route too (``clinepass``, ``claude``).
        found = _provider_from_segment(harness)
        if found is None:
            return Resolution(label, route, False, reason=f"unknown harness or provider {harness!r}")
        provider = found

    family: str | None = None
    if provider == "antigravity":
        # Two independent pools (Claude/GPT vs Gemini): only the model picks one.
        model = rest[-1] if rest else None
        # Fold a Gemini frontier family (gemini_argon, ...) into the shared
        # ``gemini`` pool: a model draws its own pool only on plans that report a
        # per-model window (Pro did; Ultra shares one), and a static route cannot
        # know the plan. Folding errs toward "shared", the safe side of the
        # never-share invariant.
        family = collapse_gemini_family(nominal_pool_family_for_acp_model("antigravity", model), ())
        if family is None:
            return Resolution(
                label,
                route,
                False,
                provider=provider,
                reason="antigravity needs a claude-*/gpt-*/gemini-* model to pick its pool",
            )
    return Resolution(
        label, route, True, provider=provider, pool_family=family, pool_id=provider_pool_id(provider, family)
    )


def resolve_all(targets: list[tuple[str, str | None]]) -> list[Resolution]:
    out: list[Resolution] = []
    for name, route in targets:
        if route is None:
            out.append(Resolution(name, None, False, reason="no route configured"))
        else:
            out.append(resolve_route(route, name=name))
    return out


def shared_pools(results: list[Resolution]) -> dict[str, list[str]]:
    by_pool: dict[str, list[str]] = {}
    for res in results:
        if res.resolved and res.pool_id:
            by_pool.setdefault(res.pool_id, []).append(res.name)
    return {pool: names for pool, names in by_pool.items() if len(names) > 1}


def _seat_route(config: dict[str, Any], seat: str) -> str | None:
    seats = config.get("seats")
    value = seats.get(seat) if isinstance(seats, dict) else None
    if isinstance(value, dict):
        value = value.get("route")
    return value.strip() if isinstance(value, str) and value.strip() else None


def run_pool_of(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="aiuse pool-of",
        description="Print the pool id each route (or configured seat) spends. Exit 2 when one cannot be resolved.",
    )
    parser.add_argument("routes", nargs="*", metavar="ROUTE", help="harness route, e.g. claude/claude-opus-5-5")
    parser.add_argument(
        "--seat", action="append", default=[], metavar="NAME", help="a [seats] entry from the config (repeatable)"
    )
    parser.add_argument("--distinct", action="store_true", help="exit 1 if two targets resolve to the same pool")
    parser.add_argument("--json", action="store_true", help="machine-readable payload")
    parser.add_argument("--config", default=None, help="config file (only read for --seat)")
    args = parser.parse_args(argv)

    targets: list[tuple[str, str | None]] = [(route, route) for route in args.routes]
    if args.seat:
        from aiuse.config import load_config

        try:
            config = load_config(args.config)
        except SystemExit as exc:  # missing/ambiguous config: a finding, not a crash
            print(f"aiuse pool-of: cannot load config: {exc}", file=sys.stderr)
            return 2
        targets += [(f"seat:{seat}", _seat_route(config, seat)) for seat in args.seat]
    if not targets:
        parser.error("give at least one ROUTE or --seat NAME")
    if args.distinct and len(targets) < 2:
        parser.error("--distinct needs at least two targets")

    results = resolve_all(targets)
    shared = shared_pools(results) if args.distinct else {}
    unresolved = [r for r in results if not r.resolved]
    code = 2 if unresolved else 1 if shared else 0

    if args.json:
        payload = {
            "ok": code == 0,
            "results": [asdict(r) for r in results],
            "shared_pools": shared,
        }
        print(json.dumps(payload, indent=1, sort_keys=True))
        return code
    for res in results:
        detail = f" ({res.route})" if res.route and res.name != res.route else ""
        if res.resolved:
            print(f"{res.name}{detail} -> {res.pool_id}")
        else:
            print(f"{res.name}{detail} -> UNRESOLVED: {res.reason}")
    for pool, names in shared.items():
        print(f"aiuse pool-of: SHARED POOL {pool}: {', '.join(names)}", file=sys.stderr)
    return code
