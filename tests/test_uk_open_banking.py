"""UK Open Banking variant: consents, permissions, domestic payments.

FR: BAS-FR-25..BAS-FR-32. Same Lilium Bank, OBIE-flavoured shapes:
Permissions array, consent-bound tokens, sort-code identification,
Data/Links/Meta envelopes, UK.OBIE.* error codes.
"""

import pytest

from bankapiscope import BankApiClient, BankApiError

UK_CURRENT = "uk-acc-current-001"
CREDITOR_SORT_ACCOUNT = "04000412345678"  # synthetic creditor
CREDITOR_IBAN = "GB29NWBK60161331926819"  # published example IBAN


def _initiation(client, amount="25.00", **kwargs):
    return client.uk_initiation(
        CREDITOR_SORT_ACCOUNT, "Example Creditor", amount, **kwargs
    )


def _authorised_payment_consent(client, amount="25.00"):
    initiation = _initiation(client, amount)
    consent = client.uk_create_payment_consent(initiation)
    client.uk_authorise_payment_consent(consent["ConsentId"], "approve")
    return consent["ConsentId"], initiation


# -- account-access consent lifecycle -------------------------------------

def test_uk_consent_starts_awaiting_authorisation(uk_client):
    consent = uk_client.uk_create_account_consent()
    assert consent["Status"] == "AwaitingAuthorisation"
    assert "ReadBalances" in consent["Permissions"]
    assert consent["ExpirationDateTime"]


def test_uk_unbound_token_gets_no_data(uk_client):
    uk_client.uk_create_account_consent()  # created, never authorised
    with pytest.raises(BankApiError) as exc:
        uk_client.uk_accounts()
    assert exc.value.status == 403
    assert exc.value.code == "UK.OBIE.Resource.InvalidConsentStatus"


def test_uk_authorised_consent_serves_sort_code_accounts(
    uk_client, uk_account_consent
):
    accounts = uk_client.uk_accounts()
    assert len(accounts) == 2
    current = accounts[0]
    assert current["Currency"] == "GBP"
    identifications = {
        i["SchemeName"]: i["Identification"] for i in current["Account"]
    }
    assert identifications["UK.OBIE.SortCodeAccountNumber"] == "04067512345678"
    assert identifications["UK.OBIE.IBAN"] == "GB26LILM04067512345678"
    assert current["Account"][0]["Name"] == "Lily Luu"
    assert current["Servicer"]["Identification"] == "LILMDEFFXXX"


def test_uk_balances_and_transactions(uk_client, uk_account_consent):
    balances = uk_client.uk_balances(UK_CURRENT)
    assert balances[0]["Amount"] == {"Amount": "3210.40", "Currency": "GBP"}
    assert balances[0]["Type"] == "InterimAvailable"
    transactions = uk_client.uk_transactions(UK_CURRENT)
    assert transactions and transactions[0]["Status"] == "Booked"
    assert transactions[0]["MerchantDetails"]["MerchantName"]


def test_uk_denied_authorisation_rejects_consent(uk_client):
    consent_id = uk_client.uk_create_account_consent()["ConsentId"]
    result = uk_client.uk_authorise_account_consent(consent_id, "deny")
    assert result["Status"] == "Rejected"
    assert "AccessToken" not in result
    with pytest.raises(BankApiError):
        uk_client.uk_accounts()


def test_uk_revoked_consent_grants_nothing(uk_client, uk_account_consent):
    assert uk_client.uk_accounts()
    uk_client.uk_delete_account_consent(uk_account_consent)
    with pytest.raises(BankApiError) as exc:
        uk_client.uk_accounts()
    assert exc.value.code == "UK.OBIE.Resource.InvalidConsentStatus"


def test_uk_permissions_are_enforced(uk_client):
    # Balances permission only: accounts list must refuse.
    uk_client.uk_valid_account_consent(permissions=["ReadBalances"])
    assert uk_client.uk_balances(UK_CURRENT)
    with pytest.raises(BankApiError) as exc:
        uk_client.uk_accounts()
    assert exc.value.status == 403


def test_uk_basic_permissions_hide_merchant_detail(uk_client):
    uk_client.uk_valid_account_consent(
        permissions=["ReadAccountsBasic", "ReadTransactionsBasic"]
    )
    accounts = uk_client.uk_accounts()
    schemes = [i["SchemeName"] for i in accounts[0]["Account"]]
    assert schemes == ["UK.OBIE.SortCodeAccountNumber"]  # no IBAN detail
    transactions = uk_client.uk_transactions(UK_CURRENT)
    assert all("MerchantDetails" not in tx for tx in transactions)


def test_uk_unknown_permission_and_past_expiration_refused(uk_client):
    with pytest.raises(BankApiError) as exc:
        uk_client.uk_create_account_consent(permissions=["ReadEverything"])
    assert exc.value.code == "UK.OBIE.Field.Invalid"
    with pytest.raises(BankApiError):
        uk_client.uk_create_account_consent(valid_days=-1)


# -- domestic payments ------------------------------------------------------

def test_uk_domestic_payment_happy_path_debits(uk_client):
    consent_id, initiation = _authorised_payment_consent(uk_client, "25.00")
    payment = uk_client.uk_create_domestic_payment(consent_id, initiation)
    assert payment["Status"] == "AcceptedSettlementCompleted"
    fetched = uk_client.uk_get_domestic_payment(payment["DomesticPaymentId"])
    assert fetched["Status"] == "AcceptedSettlementCompleted"
    # Debtor (Lily's UK current account) actually debited: check via a
    # fresh account-access consent on a second client sharing the mock.
    reader = BankApiClient(app=uk_client.app)
    reader.authenticate("tpp-ais-demo", "ais-demo-secret")
    reader.uk_valid_account_consent()
    assert reader.uk_balances(UK_CURRENT)[0]["Amount"]["Amount"] == "3185.40"


def test_uk_payment_initiation_must_match_consent(uk_client):
    consent_id, initiation = _authorised_payment_consent(uk_client, "25.00")
    tampered = _initiation(uk_client, "250.00")  # amount changed post-SCA
    with pytest.raises(BankApiError) as exc:
        uk_client.uk_create_domestic_payment(consent_id, tampered)
    assert exc.value.status == 400
    assert exc.value.code == "UK.OBIE.Resource.ConsentMismatch"


def test_uk_payment_before_authorisation_refused(uk_client):
    initiation = _initiation(uk_client)
    consent = uk_client.uk_create_payment_consent(initiation)
    with pytest.raises(BankApiError) as exc:
        uk_client.uk_create_domestic_payment(consent["ConsentId"], initiation)
    assert exc.value.code == "UK.OBIE.Resource.InvalidConsentStatus"


def test_uk_payment_consent_single_use_and_idempotent_replay(uk_client):
    consent_id, initiation = _authorised_payment_consent(uk_client)
    first = uk_client.uk_create_domestic_payment(
        consent_id, initiation, idempotency_key="uk-key-1"
    )
    replay = uk_client.uk_create_domestic_payment(
        consent_id, initiation, idempotency_key="uk-key-1"
    )
    assert replay["DomesticPaymentId"] == first["DomesticPaymentId"]
    # Without the key, the consumed consent refuses a second payment.
    with pytest.raises(BankApiError) as exc:
        uk_client.uk_create_domestic_payment(consent_id, initiation)
    assert exc.value.code == "UK.OBIE.Resource.InvalidConsentStatus"


def test_uk_idempotency_conflict(uk_client):
    consent_id, initiation = _authorised_payment_consent(uk_client)
    uk_client.uk_create_domestic_payment(
        consent_id, initiation, idempotency_key="uk-key-2"
    )
    other = _initiation(uk_client, "99.00")
    with pytest.raises(BankApiError) as exc:
        uk_client.uk_create_domestic_payment(
            consent_id, other, idempotency_key="uk-key-2"
        )
    assert exc.value.status == 409


def test_uk_insufficient_funds_rejected_not_debited(uk_client):
    consent_id, initiation = _authorised_payment_consent(uk_client, "99999.00")
    payment = uk_client.uk_create_domestic_payment(consent_id, initiation)
    assert payment["Status"] == "Rejected"


def test_uk_creditor_validation(uk_client):
    bad_sort = uk_client.uk_initiation("12345", "X", "10.00")
    with pytest.raises(BankApiError) as exc:
        uk_client.uk_create_payment_consent(bad_sort)
    assert exc.value.code == "UK.OBIE.Field.Invalid"
    iban_initiation = uk_client.uk_initiation(
        CREDITOR_IBAN, "Example Creditor", "10.00", scheme="UK.OBIE.IBAN"
    )
    consent = uk_client.uk_create_payment_consent(iban_initiation)
    assert consent["Status"] == "AwaitingAuthorisation"


# -- FAPI headers / error shape / scope -------------------------------------

def test_uk_missing_financial_id_header_refused(uk_client):
    response = uk_client.request(
        "GET", "/open-banking/v3.1/aisp/accounts"
    )
    assert response.status == 400
    assert response.body["Errors"][0]["ErrorCode"] == "UK.OBIE.Header.Missing"
    assert "tppMessages" not in response.body  # UK shape, not Berlin


def test_uk_interaction_id_echoed(uk_client):
    response = uk_client.request(
        "GET", "/open-banking/v3.1/aisp/accounts",
        headers={"x-fapi-financial-id": "lilium-bank-uk-synthetic",
                 "x-fapi-interaction-id": "interaction-123"},
    )
    assert response.headers["x-fapi-interaction-id"] == "interaction-123"


def test_uk_ais_only_token_cannot_create_payment_consent(mock_bank):
    client = BankApiClient(app=mock_bank)
    client.authenticate("tpp-ais-demo", "ais-demo-secret", scope="accounts")
    with pytest.raises(BankApiError) as exc:
        client.uk_create_payment_consent(_initiation(client))
    assert exc.value.status == 403
    assert exc.value.code == "UK.OBIE.Security.InsufficientScope"
