"""Happy-path PIS + funds confirmation. FR: BAS-FR-07..FR-10."""

DEBTOR = "DE89370400440532013000"
CREDITOR = "GB29NWBK60161331926819"


def _initiate(pis_client, amount="25.00", **kwargs):
    return pis_client.initiate_payment(
        DEBTOR, CREDITOR, "Example Creditor", amount, **kwargs
    )


def test_payment_initiation_starts_rcvd(pis_client):
    payment = _initiate(pis_client)
    assert payment["transactionStatus"] == "RCVD"
    assert payment["instructedAmount"] == {"currency": "EUR", "amount": "25.00"}
    assert "scaRedirect" in payment["_links"]


def test_payment_sca_approve_reaches_actc_and_debits(pis_client, ais_client):
    consent_id = ais_client.valid_consent()
    before = ais_client.balances(consent_id, "acc-current-001")
    payment = _initiate(pis_client, "100.00")
    result = pis_client.authorise_payment(payment["paymentId"], "approve")
    assert result["transactionStatus"] == "ACTC"
    assert pis_client.payment_status(payment["paymentId"]) == "ACTC"
    after = ais_client.balances(consent_id, "acc-current-001")
    assert (
        float(before["balances"][0]["balanceAmount"]["amount"])
        - float(after["balances"][0]["balanceAmount"]["amount"])
        == 100.00
    )


def test_payment_sca_deny_rejects(pis_client):
    payment = _initiate(pis_client)
    result = pis_client.authorise_payment(payment["paymentId"], "deny")
    assert result["transactionStatus"] == "RJCT"
    assert result["scaStatus"] == "failed"


def test_payment_insufficient_funds_rejects(pis_client):
    payment = _initiate(pis_client, "999999.00")
    result = pis_client.authorise_payment(payment["paymentId"], "approve")
    assert result["transactionStatus"] == "RJCT"
    assert result["tppMessages"][0]["code"] == "INSUFFICIENT_FUNDS"


def test_funds_confirmation(pis_client):
    assert pis_client.funds_confirmation(DEBTOR, "100.00") is True
    assert pis_client.funds_confirmation(DEBTOR, "999999.00") is False
