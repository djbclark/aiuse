"""Google Developer Program: every signed-in credit, email in SCOPE."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from aiuse.collectors.google_developer import _account_from_credit, _credit_benefit, _page_value
from aiuse.models import AccountUsage, BillingKind, QuotaWindow, Snapshot, utcnow
from aiuse.report import render_clock_matrix

_NOW = datetime(2026, 11, 30, tzinfo=timezone.utc)


def _credit(granted: float = 100.0, left: float = 100.0) -> list:
    return [
        19,
        *([None] * 8),
        [
            None,
            [int((_NOW + timedelta(days=356)).timestamp())],
            *([None] * 4),
            [["USD", int(granted), 0], ["USD", int(left), 0], "billingAccounts/x"],
        ],
    ]


def test_page_value_reads_wiz_literal():
    html = '"oPEP7c":"djbclark@gmail.com","SNlM0e":"tok\\u003d1"'
    assert _page_value(html, "oPEP7c") == "djbclark@gmail.com"
    assert _page_value(html, "SNlM0e") == "tok=1"


def test_rpc_body_yields_the_credit_benefit():
    import json

    payload = json.dumps([[_credit()]])
    body = f"123\n{json.dumps([['wrb.fr', 'Ro0AYc', payload]])}\n"
    found = _credit_benefit(body)
    assert found is not None and found[0] == 19


def test_applied_credit_is_a_balance_row():
    account = _account_from_credit("djbclark@gmail.com", _credit(100, 87), _NOW)
    assert account is not None
    assert account.account == "djbclark@gmail.com"
    assert account.balance_usd == 87
    assert account.billing_kind == BillingKind.PREPAID_BALANCE
    assert account.windows[0].refill_capacity == 100


def test_unapplied_credit_is_still_reported():
    credit = [19, *([None] * 8), [None, None, None, None, None, None, None]]
    account = _account_from_credit("technoeuphora@gmail.com", credit, _NOW)
    assert account is not None
    assert account.balance_usd is None
    assert any("not applied" in note for note in account.notes)


def test_welcome_credit_adds_the_other_account(monkeypatch):
    import aiuse.collectors.google_developer as collector

    monkeypatch.setattr(collector, "_chrome_cookie_header", lambda: [])
    monkeypatch.setattr(collector, "_gcloud_account", lambda: "technoeuphora@gmail.com")
    rows = collector.collect_google_developer(
        welcome_credits=[
            {
                "account": "technoeuphora@gmail.com",
                "remaining_usd": 300.0,
                "original_usd": 300.0,
                "label": "Welcome credit",
                "billing_account": "01E9EC-6C9CFC-29339E",
            }
        ]
    )
    assert [row.account for row in rows] == ["technoeuphora@gmail.com"]
    assert rows[0].balance_usd == 300.0


def test_welcome_credit_expiry_counts_down(monkeypatch):
    import aiuse.collectors.google_developer as collector

    monkeypatch.setattr(collector, "_gcloud_account", lambda: "other@gmail.com")
    rows = collector._billing_welcome_credits(
        set(),
        _NOW,
        [{"account": "other@gmail.com", "remaining_usd": 300, "original_usd": 300, "expires": "2027-01-28"}],
    )
    assert rows[0].expires_at is not None and rows[0].expires_at.date().isoformat() == "2027-01-28"
    assert rows[0].windows[0].resets_at == rows[0].expires_at
    assert "Expires 2027-01-28" in (rows[0].windows[0].reset_description or "")


def test_welcome_credit_skips_an_account_the_benefits_page_already_has(monkeypatch):
    import aiuse.collectors.google_developer as collector

    monkeypatch.setattr(collector, "_gcloud_account", lambda: "djbclark@gmail.com")
    rows = collector._billing_welcome_credits(
        {"djbclark@gmail.com"},
        _NOW,
        [{"account": "djbclark@gmail.com", "remaining_usd": 10, "original_usd": 10}],
    )
    assert rows == []


def test_matrix_scope_is_the_email_and_both_accounts_show():
    now = utcnow()
    accounts = []
    for email, left in (("djbclark@gmail.com", 100.0), ("technoeuphora@gmail.com", 300.0)):
        accounts.append(
            AccountUsage(
                source="google_developer",
                provider="googledeveloper",
                account=email,
                billing_kind=BillingKind.PREPAID_BALANCE,
                balance_usd=left,
                windows=[
                    QuotaWindow(
                        label="Cloud credits",
                        used_percent=0.0,
                        remaining_percent=100.0,
                        resets_at=now + timedelta(days=356),
                        reset_description=f"${left:.2f} of ${left:.2f} left",
                        refill_capacity=left,
                        refill_capacity_unit="usd",
                    )
                ],
                requires_operator_approval=True,
            )
        )
    text = render_clock_matrix([], snapshot=Snapshot(collected_at=now, accounts=accounts), color=False, width=160)
    assert "djbclark@gmail.com" in text
    assert "technoeuphora@gmail.com" in text
    assert "$300.00" in text
    assert "AI: Do not use without asking operator" in text
