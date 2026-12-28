"""Test reset restores pristine seeded state. FR: BAS-FR-21.

Regression cover for the reset-aliasing bug: ``BankState.reset()``
reused the seeded EU ``Account`` objects, so a payment debit mutated
the seed itself and the reduced balance survived every reset (and
leaked into freshly constructed states in the same process).  Reset
must restore seeded balances for both variants and clear consent /
payment / token state, including the ``frequencyPerDay`` daily access
counters (BAS-FR-33).
"""

from decimal import Decimal

import pytest

from bankapiscope import BankApiClient, BankApiError
from bankapiscope.state import SEEDED_ACCOUNTS, SEEDED_UK_ACCOUNTS, BankState

EU_CURRENT = "acc-current-001"
EU_SAVINGS = "acc-savings-002"
EU_DEBTOR = "DE89370400440532013000"
EU_CREDITOR = "GB29NWBK60161331926819"
UK_CURRENT = "uk-acc-current-001"
UK_CREDITOR = "04000412345678"  # synthetic creditor


def _eu_balance(ais_client, consent_id, account_id=EU_CURRENT):
    body = ais_client.balances(consent_id, account_id)
    return body["balances"][0]["balanceAmount"]["amount"]


def test_reset_restores_eu_seeded_balance_after_payment(ais_client, pis_client):
    # Two mutate/reset cycles: the seed must stay pristine every time,
    # not just on the first reset.
    for _ in range(2):
        consent_id = ais_client.valid_consent(frequency_per_day=10)
        assert _eu_balance(ais_client, consent_id) == "4250.75"
        payment = pis_client.initiate_payment(
            EU_DEBTOR, EU_CREDITOR, "Example Creditor", "100.00"
        )
        result = pis_client.authorise_payment(payment["paymentId"], "approve")
        assert result["transactionStatus"] == "ACTC"
        assert _eu_balance(ais_client, consent_id) == "4150.75"

        assert ais_client.reset() == {"reset": True}

        # Tokens/consents were cleared too: re-authenticate like a TPP.
        ais_client.authenticate("tpp-ais-demo", "ais-demo-secret")
        pis_client.authenticate("tpp-pis-demo", "pis-demo-secret")
        consent_id = ais_client.valid_consent(frequency_per_day=10)
        assert _eu_balance(ais_client, consent_id) == "4250.75"
        assert _eu_balance(ais_client, consent_id, EU_SAVINGS) == "12800.00"


def test_reset_restores_uk_seeded_balance_after_payment(uk_client):
    initiation = uk_client.uk_initiation(UK_CREDITOR, "Example Creditor", "25.00")
    consent = uk_client.uk_create_payment_consent(initiation)
    uk_client.uk_authorise_payment_consent(consent["ConsentId"], "approve")
    payment = uk_client.uk_create_domestic_payment(
        consent["ConsentId"], initiation
    )
    assert payment["Status"] == "AcceptedSettlementCompleted"

    reader = BankApiClient(app=uk_client.app)
    reader.authenticate("tpp-ais-demo", "ais-demo-secret")
    reader.uk_valid_account_consent()
    assert reader.uk_balances(UK_CURRENT)[0]["Amount"]["Amount"] == "3185.40"

    assert uk_client.reset() == {"reset": True}

    reader.authenticate("tpp-ais-demo", "ais-demo-secret")
    reader.uk_valid_account_consent()
    assert reader.uk_balances(UK_CURRENT)[0]["Amount"]["Amount"] == "3210.40"


def test_reset_clears_consents_payments_tokens_and_frequency_counters(
    mock_bank, ais_client, pis_client, uk_client
):
    # Exhaust a frequencyPerDay=1 consent, create EU + UK payments and
    # consents, so every kind of mutable state exists before reset.
    consent_id = ais_client.valid_consent(frequency_per_day=1)
    assert len(ais_client.accounts(consent_id)) == 2
    with pytest.raises(BankApiError) as exc:
        ais_client.accounts(consent_id)
    assert exc.value.code == "ACCESS_EXCEEDED"

    payment = pis_client.initiate_payment(
        EU_DEBTOR, EU_CREDITOR, "Example Creditor", "10.00",
        idempotency_key="reset-key",
    )
    pis_client.authorise_payment(payment["paymentId"], "approve")
    uk_client.uk_create_account_consent()
    uk_initiation = uk_client.uk_initiation(
        UK_CREDITOR, "Example Creditor", "10.00"
    )
    uk_client.uk_create_payment_consent(uk_initiation)

    assert ais_client.reset() == {"reset": True}

    state = mock_bank.state
    assert state.tokens == {}
    assert state.consents == {}
    assert state.payments == {}
    assert state.idempotency == {}
    assert state.uk_account_consents == {}
    assert state.uk_payment_consents == {}
    assert state.uk_payments == {}
    assert state.uk_idempotency == {}
    assert state.request_counts == {}

    # The pre-reset token is dead, and the old consent/payment are gone.
    with pytest.raises(BankApiError) as exc:
        ais_client.accounts(consent_id)
    assert exc.value.status == 401
    ais_client.authenticate("tpp-ais-demo", "ais-demo-secret")
    pis_client.authenticate("tpp-pis-demo", "pis-demo-secret")
    with pytest.raises(BankApiError) as exc:
        ais_client.consent_status(consent_id)
    assert exc.value.status == 404
    with pytest.raises(BankApiError) as exc:
        pis_client.payment_status(payment["paymentId"])
    assert exc.value.status == 404

    # Frequency counters reset with the consents that carried them: a
    # fresh frequencyPerDay=1 consent serves one access, then limits.
    fresh_consent = ais_client.valid_consent(frequency_per_day=1)
    assert len(ais_client.accounts(fresh_consent)) == 2
    with pytest.raises(BankApiError) as exc:
        ais_client.accounts(fresh_consent)
    assert exc.value.code == "ACCESS_EXCEEDED"


def test_state_never_aliases_the_seed_objects():
    state = BankState()
    state.accounts[EU_CURRENT].balance -= Decimal("100.00")
    state.uk_accounts[UK_CURRENT].balance -= Decimal("25.00")
    state.tpps["tpp-ais-demo"].roles.add("pis")

    # Mutating live state must not touch the module-level seed...
    assert SEEDED_ACCOUNTS[0].balance == Decimal("4250.75")
    assert SEEDED_UK_ACCOUNTS[0].balance == Decimal("3210.40")

    # ...so a fresh state (and a reset of the mutated one) is pristine.
    for candidate in (BankState(), state):
        if candidate is state:
            candidate.reset()
        assert candidate.accounts[EU_CURRENT].balance == Decimal("4250.75")
        assert candidate.uk_accounts[UK_CURRENT].balance == Decimal("3210.40")
        assert candidate.tpps["tpp-ais-demo"].roles == {"ais"}
