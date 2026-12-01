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


def test_welcome_credit_survives_a_missing_cookie_library(monkeypatch):
    """No browser-cookie3 still reports the configured welcome credit and its expiry."""
    import aiuse.collectors.google_developer as collector
    from aiuse.collectors.base import CollectorError

    def no_cookies() -> list[str]:
        raise CollectorError("browser-cookie3 is not installed")

    monkeypatch.setattr(collector, "_chrome_cookie_header", no_cookies)
    monkeypatch.setattr(collector, "_gcloud_account", lambda: "technoeuphora@gmail.com")
    rows = collector.collect_google_developer(
        welcome_credits=[{"account": "technoeuphora@gmail.com", "remaining_usd": 300.0, "expires": "2027-01-28"}]
    )
    assert [row.error is not None for row in rows] == [True, False]
    assert rows[1].account == "technoeuphora@gmail.com"
    assert rows[1].expires_at is not None and rows[1].expires_at.date().isoformat() == "2027-01-28"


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


def test_unreadable_chrome_folder_is_a_collector_error(monkeypatch, tmp_path):
    """macOS TCC EPERM on Chrome's folder must not hide the welcome credit."""
    import pytest

    import aiuse.collectors.google_developer as collector
    from aiuse.collectors.base import CollectorError

    class Denied(type(tmp_path)):
        def iterdir(self):
            raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(collector, "_CHROME_ROOT", Denied(tmp_path))
    with pytest.raises(CollectorError, match="Full Disk Access"):
        collector._chrome_profiles()


def test_gated_credit_keeps_its_countdown_at_110_columns():
    """The date and amount survive the operator notice at the operator's width."""
    now = utcnow()
    account = AccountUsage(
        source="google_developer",
        provider="googledeveloper",
        account="technoeuphora@gmail.com",
        billing_kind=BillingKind.PREPAID_BALANCE,
        balance_usd=300.0,
        expires_at=now + timedelta(days=59, hours=1),
        requires_operator_approval=True,
    )
    text = render_clock_matrix([], snapshot=Snapshot(collected_at=now, accounts=[account]), color=False, width=110)
    expiry = (now + timedelta(days=59, hours=1)).date().isoformat()
    assert f"59d left ({expiry}) · ↓ $300.00" in text


def test_prepaid_alert_row_keeps_the_countdown():
    """The real CLI draws the prepaid INFO alert's row, not the inventory row."""
    from aiuse.models import Urgency, UseOrLoseAlert

    now = utcnow()
    expires = now + timedelta(days=59, hours=1)
    account = AccountUsage(
        source="google_developer",
        provider="googledeveloper",
        account="technoeuphora@gmail.com",
        billing_kind=BillingKind.PREPAID_BALANCE,
        balance_usd=300.0,
        expires_at=expires,
        requires_operator_approval=True,
    )
    alert = UseOrLoseAlert(
        urgency=Urgency.INFO,
        provider="googledeveloper",
        account="technoeuphora@gmail.com",
        window_label="↓ $300.00",
        remaining_percent=0.0,
        days_until_reset=None,
        plan=None,
        message="googledeveloper: ↓ $300.00 prepaid balance",
        source="google_developer",
        score=0.0,
        kind="prepaid",
        requires_operator_approval=True,
    )
    snapshot = Snapshot(collected_at=now, accounts=[account])
    text = render_clock_matrix([alert], snapshot=snapshot, color=False, width=110)
    assert f"59d left ({expires.date().isoformat()}) · ↓ $300.00" in text


def test_codexbar_account_survives_when_native_cannot_read_chrome():
    """Native: error + welcome credit. CodexBar's other account must still show."""
    from aiuse.collectors.runner import _rows_from_primary

    welcome = AccountUsage(
        source="google_developer", provider="googledeveloper", account="t@example.com", balance_usd=300.0
    )
    native_error = AccountUsage(source="google_developer", provider="googledeveloper", error="cannot read Chrome")
    codexbar_same = AccountUsage(
        source="codexbar", provider="googledeveloper", account="t@example.com", balance_usd=1.0
    )
    codexbar_other = AccountUsage(
        source="codexbar", provider="googledeveloper", account="d@example.com", balance_usd=100.0
    )
    by_source = {"google_developer": [native_error, welcome], "codexbar": [codexbar_same, codexbar_other]}
    rows = _rows_from_primary("googledeveloper", "google_developer", by_source, [])
    assert rows == [welcome, codexbar_other]
    # A clean native read stays authoritative.
    by_source["google_developer"] = [welcome]
    assert _rows_from_primary("googledeveloper", "google_developer", by_source, []) == [welcome]


def test_benefit_credit_carries_its_expiry_for_the_countdown():
    account = _account_from_credit("djbclark@gmail.com", _credit(), _NOW)
    assert account is not None
    assert account.expires_at is not None
    assert account.expires_at == account.windows[0].resets_at


def test_narrow_matrix_pool_labels_are_short_and_distinct():
    """At 110 columns the two Google Developer POOL labels fit opencode-go's width."""
    from aiuse.models import Urgency, UseOrLoseAlert

    now = utcnow()
    expires = now + timedelta(days=59, hours=1)
    djb = AccountUsage(
        source="google_developer",
        provider="googledeveloper",
        account="djbclark@gmail.com",
        billing_kind=BillingKind.PREPAID_BALANCE,
        balance_usd=100.0,
        expires_at=now + timedelta(days=355, hours=1),
        requires_operator_approval=True,
    )
    welcome = AccountUsage(
        source="google_developer",
        provider="googledeveloper",
        account="technoeuphora@gmail.com",
        billing_kind=BillingKind.PREPAID_BALANCE,
        balance_usd=300.0,
        expires_at=expires,
        requires_operator_approval=True,
    )
    go = AccountUsage(
        source="codexbar",
        provider="opencode-go",
        account="djbclark",
        billing_kind=BillingKind.SUBSCRIPTION_WINDOW,
        windows=[QuotaWindow(label="monthly", used_percent=53, remaining_percent=47, window_minutes=43200)],
    )
    alerts = [
        UseOrLoseAlert(
            urgency=Urgency.INFO,
            provider="googledeveloper",
            account=acct.account,
            window_label=f"↓ ${acct.balance_usd:.2f}",
            remaining_percent=0.0,
            days_until_reset=None,
            plan=None,
            message="prepaid",
            source="google_developer",
            score=0.0,
            kind="prepaid",
            requires_operator_approval=True,
        )
        for acct in (djb, welcome)
    ]
    snapshot = Snapshot(collected_at=now, accounts=[djb, welcome, go])
    text = render_clock_matrix(alerts, snapshot=snapshot, color=False, width=110)
    lines = [line for line in text.splitlines() if "googledev" in line]
    assert len(lines) == 2, text
    labels = []
    for line in lines:
        label = next(tok for tok in line.split() if tok.startswith("googledev"))
        assert len(label) <= len("opencode-go/djbclark")
        labels.append(label)
    assert labels[0] != labels[1]
    assert sorted(labels) == ["googledev/djbclark", "googledev/t-e"]
    assert f"59d left ({expires.date().isoformat()}) · ↓ $300.00" in text
    assert "@" not in "".join(lines).split("left")[0]
