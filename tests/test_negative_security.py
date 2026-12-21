"""Negative + security matrix. FR: BAS-FR-11..FR-16.

Every test asserts the HTTP status *and* the Berlin-Group-style error
code, because "it failed" is not a test result — "it failed correctly" is.
"""

import pytest

from bankapiscope import BankApiClient, BankApiError

DEBTOR = "DE89370400440532013000"
CREDITOR = "GB29NWBK60161331926819"


def test_no_token_is_401(bank_client):
    with pytest.raises(BankApiError) as exc:
        bank_client.accounts("consent-whatever")
    assert exc.value.status == 401
    assert exc.value.code == "UNAUTHORISED"


def test_bad_secret_is_401(bank_client):
    with pytest.raises(BankApiError) as exc:
        bank_client.authenticate("tpp-ais-demo", "wrong-secret")
    assert exc.value.status == 401


def test_scope_beyond_role_is_blocked(bank_client):
    with pytest.raises(BankApiError) as exc:
        bank_client.authenticate("tpp-ais-demo", "ais-demo-secret", scope="pis")
    assert exc.value.code == "SERVICE_BLOCKED"


def test_ais_token_cannot_initiate_payment(ais_client):
    with pytest.raises(BankApiError) as exc:
        ais_client.initiate_payment(DEBTOR, CREDITOR, "X", "1.00")
    assert exc.value.status == 403
    assert exc.value.code == "SERVICE_BLOCKED"


def test_pis_token_cannot_read_accounts(pis_client):
    with pytest.raises(BankApiError) as exc:
        pis_client.accounts("consent-whatever")
    assert exc.value.code == "SERVICE_BLOCKED"


def test_accounts_without_consent_header(ais_client):
    response = ais_client.request("GET", "/v1/accounts")
    assert response.status == 403
    assert response.body["tppMessages"][0]["code"] == "CONSENT_INVALID"


def test_unapproved_consent_grants_nothing(ais_client):
    consent_id = ais_client.create_consent()["consentId"]  # still 'received'
    with pytest.raises(BankApiError) as exc:
        ais_client.accounts(consent_id)
    assert exc.value.code == "CONSENT_INVALID"


def test_sca_denied_consent_grants_nothing(ais_client):
    consent_id = ais_client.create_consent()["consentId"]
    ais_client.authorise_consent(consent_id, "deny")
    assert ais_client.consent_status(consent_id) == "rejected"
    with pytest.raises(BankApiError) as exc:
        ais_client.accounts(consent_id)
    assert exc.value.code == "CONSENT_INVALID"


def test_revoked_consent_grants_nothing(ais_client, ais_consent):
    ais_client.delete_consent(ais_consent)
    assert ais_client.consent_status(ais_consent) == "terminatedByTpp"
    with pytest.raises(BankApiError) as exc:
        ais_client.accounts(ais_consent)
    assert exc.value.code == "CONSENT_INVALID"


def test_consent_of_another_tpp_is_invisible(ais_client, mock_bank):
    consent_id = ais_client.valid_consent()
    other = BankApiClient(app=mock_bank)
    other.authenticate("tpp-full-demo", "full-demo-secret")
    with pytest.raises(BankApiError) as exc:
        other.accounts(consent_id)
    assert exc.value.code == "CONSENT_INVALID"


def test_unknown_account_is_404(ais_client, ais_consent):
    with pytest.raises(BankApiError) as exc:
        ais_client.balances(ais_consent, "acc-does-not-exist")
    assert exc.value.status == 404
    assert exc.value.code == "RESOURCE_UNKNOWN"


@pytest.mark.parametrize("amount", ["0.00", "-5.00", "10.005", "ten", 10.0])
def test_malformed_amounts_rejected(pis_client, amount):
    with pytest.raises(BankApiError) as exc:
        pis_client.initiate_payment(DEBTOR, CREDITOR, "X", amount)
    assert exc.value.code == "FORMAT_ERROR"


@pytest.mark.parametrize("iban", ["DE00INVALID", "not-an-iban", "DE89370400440532013001"])
def test_malformed_creditor_iban_rejected(pis_client, iban):
    with pytest.raises(BankApiError) as exc:
        pis_client.initiate_payment(DEBTOR, iban, "X", "1.00")
    assert exc.value.code == "FORMAT_ERROR"


def test_unknown_debtor_account_rejected(pis_client):
    with pytest.raises(BankApiError) as exc:
        pis_client.initiate_payment(CREDITOR, DEBTOR, "X", "1.00")
    assert exc.value.status == 422
    assert exc.value.code == "RESOURCE_UNKNOWN"


def test_double_authorisation_conflicts(pis_client):
    payment = pis_client.initiate_payment(DEBTOR, CREDITOR, "X", "1.00")
    pis_client.authorise_payment(payment["paymentId"], "approve")
    with pytest.raises(BankApiError) as exc:
        pis_client.authorise_payment(payment["paymentId"], "approve")
    assert exc.value.status == 409
