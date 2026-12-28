"""frequencyPerDay enforcement: daily AIS access limit per consent.

FR traceability: BAS-FR-33 (see docs/requirements.md).

Semantics under test: successful AIS *data* accesses (accounts list,
account detail, balances, transactions — each page counts once) are
counted per consent per UTC calendar day.  Consent management calls
and requests rejected before data is served do not consume quota.
Exceeding the consented multiplicity fails with Berlin Group
403 ACCESS_EXCEEDED until the next calendar day.
"""

from datetime import datetime, timedelta, timezone

import pytest

from bankapiscope import BankApiClient, BankApiError, MockBank

ACCOUNT_ID = "acc-current-001"


def test_accesses_under_limit_are_served(ais_client):
    consent_id = ais_client.valid_consent(frequency_per_day=2)
    assert len(ais_client.accounts(consent_id)) == 2
    assert ais_client.balances(consent_id, ACCOUNT_ID)["balances"]


def test_limit_reached_returns_access_exceeded(ais_client):
    consent_id = ais_client.valid_consent(frequency_per_day=2)
    ais_client.accounts(consent_id)
    ais_client.accounts(consent_id)
    with pytest.raises(BankApiError) as exc:
        ais_client.accounts(consent_id)
    assert exc.value.status == 403
    assert exc.value.code == "ACCESS_EXCEEDED"
    # Berlin Group error shape, like every other mock error.
    message = exc.value.body["tppMessages"][0]
    assert message["category"] == "ERROR"
    assert message["code"] == "ACCESS_EXCEEDED"
    assert "2 per day" in message["text"]


def test_quota_is_shared_across_ais_endpoints(ais_client):
    consent_id = ais_client.valid_consent(frequency_per_day=3)
    ais_client.accounts(consent_id)
    ais_client.balances(consent_id, ACCOUNT_ID)
    ais_client.transactions(consent_id, ACCOUNT_ID, page=1, page_size=5)
    with pytest.raises(BankApiError) as exc:
        ais_client.transactions(consent_id, ACCOUNT_ID, page=2, page_size=5)
    assert exc.value.code == "ACCESS_EXCEEDED"


def test_quota_is_per_consent(ais_client):
    first = ais_client.valid_consent(frequency_per_day=1)
    second = ais_client.valid_consent(frequency_per_day=1)
    ais_client.accounts(first)
    with pytest.raises(BankApiError) as exc:
        ais_client.accounts(first)
    assert exc.value.code == "ACCESS_EXCEEDED"
    # A different consent has its own daily quota.
    assert len(ais_client.accounts(second)) == 2


def test_consent_management_does_not_consume_quota(ais_client):
    consent_id = ais_client.valid_consent(frequency_per_day=1)
    for _ in range(5):
        assert ais_client.consent_status(consent_id) == "valid"
    assert len(ais_client.accounts(consent_id)) == 2


def test_rejected_access_does_not_consume_quota(ais_client):
    consent_id = ais_client.valid_consent(frequency_per_day=1)
    with pytest.raises(BankApiError) as exc:
        ais_client.balances(consent_id, "acc-does-not-exist")
    assert exc.value.code == "RESOURCE_UNKNOWN"
    # The failed request served no data, so the quota is still intact.
    assert len(ais_client.accounts(consent_id)) == 2


def test_next_calendar_day_resets_quota():
    now = [datetime(2026, 12, 28, 23, 30, tzinfo=timezone.utc)]
    client = BankApiClient(app=MockBank(clock=lambda: now[0]))
    client.authenticate("tpp-ais-demo", "ais-demo-secret")
    created = client.request("POST", "/v1/consents", {
        "access": {"allAccounts": "allAccounts"},
        "recurringIndicator": True,
        "validUntil": "2027-06-01T00:00:00+00:00",
        "frequencyPerDay": 1,
    })
    assert created.status == 201
    consent_id = created.body["consentId"]
    client.authorise_consent(consent_id, "approve")

    assert len(client.accounts(consent_id)) == 2
    with pytest.raises(BankApiError) as exc:
        client.accounts(consent_id)
    assert exc.value.code == "ACCESS_EXCEEDED"

    # Next UTC calendar day: quota resets.  The old token has expired
    # by then (1 h TTL), so re-authenticate like a real TPP would.
    now[0] += timedelta(hours=1)  # 2026-12-29 00:30 UTC
    client.authenticate("tpp-ais-demo", "ais-demo-secret")
    assert len(client.accounts(consent_id)) == 2


@pytest.mark.parametrize("frequency", [0, -1, "four", 2.5, True, None])
def test_invalid_frequency_per_day_is_format_error(ais_client, frequency):
    response = ais_client.request("POST", "/v1/consents", {
        "access": {"allAccounts": "allAccounts"},
        "recurringIndicator": True,
        "validUntil": "2027-06-01T00:00:00+00:00",
        "frequencyPerDay": frequency,
    })
    assert response.status == 400
    assert response.body["tppMessages"][0]["code"] == "FORMAT_ERROR"
