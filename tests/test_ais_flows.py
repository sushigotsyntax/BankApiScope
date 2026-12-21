"""Happy-path AIS: consent → SCA → accounts → balances → transactions.

FR traceability: BAS-FR-01..FR-06 (see docs/requirements.md).
"""

DEBTOR_IBAN = "DE89370400440532013000"


def test_consent_lifecycle_received_then_valid(ais_client):
    created = ais_client.create_consent()
    assert created["consentStatus"] == "received"
    assert ais_client.consent_status(created["consentId"]) == "received"
    result = ais_client.authorise_consent(created["consentId"], "approve")
    assert result["consentStatus"] == "valid"
    assert result["scaStatus"] == "finalised"


def test_accounts_visible_under_valid_consent(ais_client, ais_consent):
    accounts = ais_client.accounts(ais_consent)
    assert len(accounts) == 2
    assert {a["currency"] for a in accounts} == {"EUR"}
    assert DEBTOR_IBAN in {a["iban"] for a in accounts}


def test_consent_scoped_to_one_account(ais_client):
    consent_id = ais_client.valid_consent([DEBTOR_IBAN])
    accounts = ais_client.accounts(consent_id)
    assert [a["iban"] for a in accounts] == [DEBTOR_IBAN]


def test_balances_shape(ais_client, ais_consent):
    account_id = ais_client.accounts(ais_consent)[0]["resourceId"]
    body = ais_client.balances(ais_consent, account_id)
    balance = body["balances"][0]
    assert balance["balanceType"] == "closingBooked"
    assert balance["balanceAmount"]["currency"] == "EUR"
    float(balance["balanceAmount"]["amount"])  # parses as a number string


def test_transactions_pagination(ais_client, ais_consent):
    account_id = ais_client.accounts(ais_consent)[0]["resourceId"]
    page1 = ais_client.transactions(ais_consent, account_id, page=1, page_size=10)
    assert page1["total"] == 25
    assert len(page1["transactions"]["booked"]) == 10
    assert "next" in page1["_links"]
    page3 = ais_client.transactions(ais_consent, account_id, page=3, page_size=10)
    assert len(page3["transactions"]["booked"]) == 5
    assert "next" not in page3["_links"]
    ids = {t["transactionId"] for t in page1["transactions"]["booked"]}
    ids |= {t["transactionId"] for t in page3["transactions"]["booked"]}
    assert len(ids) == 15  # no overlap between pages


def test_live_http_round_trip(live_bank):
    from bankapiscope import BankApiClient

    client = BankApiClient(base_url=live_bank)
    client.authenticate("tpp-ais-demo", "ais-demo-secret")
    consent_id = client.valid_consent()
    assert len(client.accounts(consent_id)) == 2
