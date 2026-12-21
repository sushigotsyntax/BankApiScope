"""Idempotency, correlation IDs, error shape, spec honesty.

FR: BAS-FR-17..FR-20.
"""

from pathlib import Path

import pytest

from bankapiscope import BankApiError

DEBTOR = "DE89370400440532013000"
CREDITOR = "GB29NWBK60161331926819"
SPEC = Path(__file__).resolve().parents[1] / "openapi.yaml"


def test_idempotent_replay_returns_original(pis_client):
    first = pis_client.initiate_payment(
        DEBTOR, CREDITOR, "X", "10.00", idempotency_key="key-1"
    )
    replay = pis_client.initiate_payment(
        DEBTOR, CREDITOR, "X", "10.00", idempotency_key="key-1"
    )
    assert replay["paymentId"] == first["paymentId"]


def test_idempotency_conflict_on_different_body(pis_client):
    pis_client.initiate_payment(
        DEBTOR, CREDITOR, "X", "10.00", idempotency_key="key-2"
    )
    with pytest.raises(BankApiError) as exc:
        pis_client.initiate_payment(
            DEBTOR, CREDITOR, "X", "11.00", idempotency_key="key-2"
        )
    assert exc.value.status == 409
    assert exc.value.code == "IDEMPOTENCY_CONFLICT"


def test_correlation_id_echoed(bank_client):
    response = bank_client.request(
        "GET", "/health", headers={"X-Request-ID": "corr-123"}, auth=False
    )
    assert response.headers["X-Request-ID"] == "corr-123"


def test_health_names_lilium_bank(bank_client):
    response = bank_client.request("GET", "/health", auth=False)
    assert response.body["bank"] == "Lilium Bank"
    assert response.body["bic"] == "LILMDEFFXXX"  # fictional sample BIC


def test_account_payload_carries_lilium_bic(ais_client, ais_consent):
    accounts = ais_client.accounts(ais_consent)
    assert accounts
    assert all(a["bic"] == "LILMDEFFXXX" for a in accounts)


def test_rate_limit_headers_present(ais_client, ais_consent):
    response = ais_client.request(
        "GET", "/v1/accounts", headers={"Consent-ID": ais_consent}
    )
    assert int(response.headers["X-RateLimit-Limit"]) > 0
    assert int(response.headers["X-RateLimit-Remaining"]) >= 0


def test_error_body_shape(bank_client):
    response = bank_client.request("GET", "/v1/accounts")
    message = response.body["tppMessages"][0]
    assert set(message) == {"category", "code", "text"}
    assert message["category"] == "ERROR"


def test_openapi_spec_paths_exist_in_mock(bank_client):
    yaml = pytest.importorskip("yaml")
    spec = yaml.safe_load(SPEC.read_text())
    assert spec["openapi"].startswith("3.")
    for path, operations in spec["paths"].items():
        for method in operations:
            concrete = (
                path.replace("{consentId}", "x")
                .replace("{accountId}", "x")
                .replace("{paymentId}", "x")
            )
            response = bank_client.request(method.upper(), concrete, {},
                                           auth=False)
            # Route exists if we do not get the router's RESOURCE_UNKNOWN
            # for an unmatched path (auth/format errors are fine).
            messages = response.body.get("tppMessages") or [{}]
            assert not (
                response.status == 404
                and messages[0].get("text", "").startswith("No route")
            ), f"{method.upper()} {path} in spec but not in mock"
