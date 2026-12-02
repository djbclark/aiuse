"""What a null `available_at` means, and the prepaid balance that read as "exhausted" (schema 1.9).

2026-12-02: the codex account showed `usable_now: false`, binding "OpenAI API
credits", `available_at: null` while its weekly subscription window served, and
Venice (a spent prepaid balance) read the same way. Pools were already split by
family in `--available`; the account rollup was not, and a null reset could not
say "never resets by itself" apart from "unknown".
"""

from __future__ import annotations

from datetime import timedelta

from aiuse.analysis.selfdescribe import SEMANTICS, available_pools, enrich_snapshot, unavailable_pools
from aiuse.collectors.codexbar import PREPAID_HINTS, _billing_kind, _slot_label
from aiuse.models import BillingKind, parse_dt, utcnow

NOW = utcnow()


def _weekly(remaining: float) -> dict:
    return {
        "label": "Codex weekly quota (2)",
        "used_percent": 100.0 - remaining,
        "remaining_percent": remaining,
        "resets_at": (NOW + timedelta(days=4)).isoformat(),
        "window_minutes": 10080,
    }


def _credits(remaining: float = 0.0) -> dict:
    return {
        "label": "OpenAI API credits",
        "window_id": "codex-api-credits",
        "used_percent": None,
        "remaining_percent": remaining,
    }


def _account(provider: str, account: str, *windows: dict, billing: str = "subscription_window") -> dict:
    return {
        "provider": provider,
        "account": account,
        "source": "codexbar",
        "billing_kind": billing,
        "collected_at": NOW.isoformat(),
        "windows": list(windows),
    }


def _snap(*accounts: dict) -> dict:
    return enrich_snapshot({"collected_at": NOW.isoformat(), "accounts": list(accounts)}, now=NOW)


def _items(snap: dict) -> dict[str, dict]:
    return {str(i["pool_id"]): i for i in unavailable_pools(snap, now=NOW)}


def test_spent_prepaid_credits_do_not_make_a_healthy_codex_account_read_exhausted():
    snap = _snap(_account("codex", "me", _weekly(93.0), _credits(0.0)))
    (account,) = snap["accounts"]
    assert account["usable_now"] is True
    assert account["binding_window"] == "Codex weekly quota (2)"
    assert account["binding_headroom_percent"] == 93.0
    assert account["available_at"] is None
    # The pool view was already right: subscription usable, credits their own pool.
    assert [p["pool_id"] for p in available_pools(snap)] == ["openai:codex"]
    credits = _items(snap)["openai:openai_api"]
    assert credits["reason"] == "exhausted"
    assert credits["available_at"] is None
    assert credits["recovery"] == "top_up"


def test_near_empty_subscription_with_a_reset_is_reset_not_top_up_and_account_names_the_reset():
    weekly = _weekly(3.0)
    snap = _snap(_account("codex", "me", weekly, _credits(0.0)))
    (account,) = snap["accounts"]
    # The account headline is the subscription window, with its published reset.
    assert account["usable_now"] is False
    assert account["binding_window"] == "Codex weekly quota (2)"
    assert parse_dt(account["available_at"]) == parse_dt(weekly["resets_at"])
    item = _items(snap)["openai:codex"]
    assert item["reason"] == "near_empty"
    assert item["recovery"] == "reset"
    assert parse_dt(item["available_at"]) == parse_dt(weekly["resets_at"])
    # Refused for the 5% rule, and the reason says so: below the floor, not "exhausted".
    assert item["headroom_percent"] == 3.0
    assert item["headroom_above_floor_percent"] < 0


def test_exhausted_subscription_account_still_reads_exhausted_with_its_reset():
    weekly = _weekly(0.0)
    snap = _snap(_account("codex", "me", weekly, _credits(0.0)))
    (account,) = snap["accounts"]
    assert account["usable_now"] is False
    assert parse_dt(account["available_at"]) == parse_dt(weekly["resets_at"])
    assert _items(snap)["openai:codex"]["reason"] == "exhausted"


def test_prepaid_only_account_is_still_judged_by_its_balance():
    snap = _snap(_account("codex", "me", _credits(0.0)))
    (account,) = snap["accounts"]
    assert account["usable_now"] is False
    assert account["binding_window"] == "OpenAI API credits"
    assert account["available_at"] is None


def test_venice_prepaid_balance_with_no_reset_is_top_up():
    snap = _snap(
        _account(
            "venice",
            "codexbar",
            {"label": "Venice prepaid balance", "used_percent": 100.0, "remaining_percent": 0.0},
            billing="prepaid_balance",
        )
    )
    (item,) = unavailable_pools(snap, now=NOW)
    assert item["pool_id"] == "venice:default"
    assert item["reason"] == "exhausted"
    assert item["available_at"] is None
    assert item["recovery"] == "top_up"


def test_undated_window_without_prepaid_basis_stays_unknown():
    snap = _snap(
        _account("clinepass", "me", {"label": "ClinePass weekly", "used_percent": 100.0, "remaining_percent": 0.0})
    )
    (item,) = unavailable_pools(snap, now=NOW)
    assert item["available_at"] is None
    assert item["recovery"] == "unknown"


def test_blocked_pool_recovery_is_operator():
    account = _account("claude", "me", _weekly(50.0))
    account["windows"][0]["label"] = "Claude weekly"
    snap = enrich_snapshot(
        {"collected_at": NOW.isoformat(), "accounts": [account]},
        now=NOW,
        notes=[
            {
                "provider": "claude",
                "reason": "spend limit reached",
                "state": "blocked",
                "refusal_kind": "spend_limit",
                "operator_action_required": True,
                "resets_at": None,
            }
        ],
    )
    items = unavailable_pools(snap, now=NOW)
    blocked = [i for i in items if i.get("state") == "blocked"]
    assert blocked and all(i["recovery"] == "operator" for i in blocked)


def test_every_unavailable_item_carries_a_recovery_from_the_closed_set():
    snap = _snap(_account("codex", "me", _weekly(3.0), _credits(0.0)))
    for item in unavailable_pools(snap, now=NOW):
        assert item["recovery"] in {"reset", "top_up", "operator", "unknown"}
    assert "recovery" in SEMANTICS


def test_venice_is_a_prepaid_provider_with_an_honest_label():
    assert "venice" in PREPAID_HINTS
    assert _billing_kind("venice", None, None) == BillingKind.PREPAID_BALANCE
    assert _slot_label("venice", 1, {"usedPercent": 100}) == "Venice prepaid balance"
