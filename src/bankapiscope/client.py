"""Typed-ish client for the Lilium Bank mock ASPSP (and, in principle, a real one).

Two transports:
- in-process WSGI (default in tests: fast, no sockets, same code path
  through routing/auth/serialisation as HTTP);
- real HTTP via urllib when base_url is given (smoke checks, demos).

No requests/httpx dependency: the standard library is enough, and one
less dependency is one less thing to break in CI.
"""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone


class BankApiError(Exception):
    """Raised for any non-2xx response; carries the tppMessages code."""

    def __init__(self, status: int, code: str, text: str, body: dict) -> None:
        super().__init__(f"{status} {code}: {text}")
        self.status = status
        self.code = code
        self.text = text
        self.body = body


@dataclass
class Response:
    status: int
    body: dict
    headers: dict = field(default_factory=dict)


class BankApiClient:
    def __init__(self, app=None, base_url: str | None = None) -> None:
        if app is None and base_url is None:
            from .mock_bank import create_app

            app = create_app()
        self.app = app
        self.base_url = base_url.rstrip("/") if base_url else None
        self.access_token: str | None = None

    # -- transport ---------------------------------------------------------
    def request(self, method: str, path: str, body: dict | None = None,
                headers: dict | None = None, auth: bool = True) -> Response:
        headers = dict(headers or {})
        headers.setdefault("X-Request-ID", str(uuid.uuid4()))
        if auth and self.access_token:
            headers.setdefault("Authorization", f"Bearer {self.access_token}")
        payload = json.dumps(body).encode() if body is not None else b""
        if payload:
            headers.setdefault("Content-Type", "application/json")
        if self.base_url:
            return self._http(method, path, payload, headers)
        return self._wsgi(method, path, payload, headers)

    def _wsgi(self, method, path, payload, headers) -> Response:
        path_info, _, query = path.partition("?")
        environ = {
            "REQUEST_METHOD": method,
            "PATH_INFO": path_info,
            "QUERY_STRING": query,
            "CONTENT_TYPE": headers.get("Content-Type", ""),
            "CONTENT_LENGTH": str(len(payload)),
            "wsgi.input": io.BytesIO(payload),
        }
        for name, value in headers.items():
            environ["HTTP_" + name.upper().replace("-", "_")] = value
        captured = {}

        def start_response(status, response_headers):
            captured["status"] = int(status.split()[0])
            captured["headers"] = dict(response_headers)

        raw = b"".join(self.app(environ, start_response))
        return Response(captured["status"], json.loads(raw or b"{}"),
                        captured["headers"])

    def _http(self, method, path, payload, headers) -> Response:
        req = urllib.request.Request(
            self.base_url + path, data=payload or None,
            method=method, headers=headers,
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return Response(resp.status, json.loads(resp.read() or b"{}"),
                                dict(resp.headers))
        except urllib.error.HTTPError as exc:
            return Response(exc.code, json.loads(exc.read() or b"{}"),
                            dict(exc.headers or {}))

    def _call(self, method, path, body=None, headers=None,
              auth=True) -> dict:
        response = self.request(method, path, body, headers, auth=auth)
        if response.status >= 300:
            # Berlin Group: tppMessages[].code; UK OBIE: Errors[].ErrorCode.
            messages = response.body.get("tppMessages") or [{}]
            first = messages[0]
            uk_errors = response.body.get("Errors") or [{}]
            raise BankApiError(
                response.status,
                first.get("code")
                or uk_errors[0].get("ErrorCode", "UNKNOWN"),
                first.get("text")
                or uk_errors[0].get("Message", "Request failed."),
                response.body,
            )
        return response.body

    # -- auth --------------------------------------------------------------
    def authenticate(self, client_id: str, client_secret: str,
                     scope: str | None = None) -> dict:
        body = {
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
        }
        if scope:
            body["scope"] = scope
        result = self._call("POST", "/oauth2/token", body, auth=False)
        self.access_token = result["access_token"]
        return result

    # -- consent (AIS) -----------------------------------------------------
    def create_consent(self, ibans: list[str] | None = None,
                       valid_days: int = 90, recurring: bool = True,
                       frequency_per_day: int = 4) -> dict:
        access = (
            {"accounts": [{"iban": iban} for iban in ibans]}
            if ibans else {"allAccounts": "allAccounts"}
        )
        valid_until = datetime.now(timezone.utc) + timedelta(days=valid_days)
        return self._call("POST", "/v1/consents", {
            "access": access,
            "recurringIndicator": recurring,
            "validUntil": valid_until.isoformat(),
            "frequencyPerDay": frequency_per_day,
        })

    def authorise_consent(self, consent_id: str,
                          decision: str = "approve") -> dict:
        return self._call(
            "POST", f"/v1/consents/{consent_id}/authorisations",
            {"decision": decision},
        )

    def consent_status(self, consent_id: str) -> str:
        return self._call("GET", f"/v1/consents/{consent_id}/status")[
            "consentStatus"
        ]

    def delete_consent(self, consent_id: str) -> dict:
        return self._call("DELETE", f"/v1/consents/{consent_id}")

    def valid_consent(self, ibans: list[str] | None = None,
                      frequency_per_day: int = 4) -> str:
        """Create + SCA-approve a consent; return its id. Test shorthand."""
        consent_id = self.create_consent(
            ibans, frequency_per_day=frequency_per_day)["consentId"]
        self.authorise_consent(consent_id, "approve")
        return consent_id

    # -- AIS ---------------------------------------------------------------
    def accounts(self, consent_id: str) -> list[dict]:
        return self._call("GET", "/v1/accounts",
                          headers={"Consent-ID": consent_id})["accounts"]

    def balances(self, consent_id: str, account_id: str) -> dict:
        return self._call("GET", f"/v1/accounts/{account_id}/balances",
                          headers={"Consent-ID": consent_id})

    def transactions(self, consent_id: str, account_id: str,
                     page: int = 1, page_size: int = 10) -> dict:
        return self._call(
            "GET",
            f"/v1/accounts/{account_id}/transactions"
            f"?page={page}&pageSize={page_size}",
            headers={"Consent-ID": consent_id},
        )

    # -- PIS ---------------------------------------------------------------
    def initiate_payment(self, debtor_iban: str, creditor_iban: str,
                         creditor_name: str, amount: str,
                         currency: str = "EUR", remittance: str = "",
                         idempotency_key: str | None = None) -> dict:
        headers = {}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return self._call("POST", "/v1/payments/sepa-credit-transfers", {
            "debtorAccount": {"iban": debtor_iban},
            "creditorAccount": {"iban": creditor_iban},
            "creditorName": creditor_name,
            "instructedAmount": {"currency": currency, "amount": amount},
            "remittanceInformationUnstructured": remittance,
        }, headers=headers)

    def authorise_payment(self, payment_id: str,
                          decision: str = "approve") -> dict:
        return self._call(
            "POST",
            f"/v1/payments/sepa-credit-transfers/{payment_id}/authorisations",
            {"decision": decision},
        )

    def payment_status(self, payment_id: str) -> str:
        return self._call(
            "GET", f"/v1/payments/sepa-credit-transfers/{payment_id}/status"
        )["transactionStatus"]

    def funds_confirmation(self, iban: str, amount: str,
                           currency: str = "EUR") -> bool:
        return self._call("POST", "/v1/funds-confirmations", {
            "account": {"iban": iban},
            "instructedAmount": {"currency": currency, "amount": amount},
        })["fundsAvailable"]

    # -- UK Open Banking ---------------------------------------------------
    # OBIE-flavoured helpers. Every call carries x-fapi-financial-id
    # (Lilium's synthetic id); authorisation returns a consent-bound
    # token and, by default, swaps it in as the client's token — that
    # binding is the UK model, unlike Berlin's Consent-ID header.
    UK_BASE = "/open-banking/v3.1"
    UK_FINANCIAL_ID = "lilium-bank-uk-synthetic"

    def _uk_call(self, method, path, body=None, headers=None) -> dict:
        merged = {"x-fapi-financial-id": self.UK_FINANCIAL_ID}
        merged.update(headers or {})
        return self._call(method, path, body, headers=merged)

    def uk_create_account_consent(
        self,
        permissions: list[str] | None = None,
        valid_days: int = 90,
    ) -> dict:
        expiration = datetime.now(timezone.utc) + timedelta(days=valid_days)
        return self._uk_call(
            "POST", f"{self.UK_BASE}/aisp/account-access-consents",
            {"Data": {
                "Permissions": permissions or [
                    "ReadAccountsDetail", "ReadBalances",
                    "ReadTransactionsDetail",
                ],
                "ExpirationDateTime": expiration.isoformat(),
            }, "Risk": {}},
        )["Data"]

    def uk_authorise_account_consent(self, consent_id: str,
                                     decision: str = "approve",
                                     adopt_token: bool = True) -> dict:
        result = self._uk_call(
            "POST",
            f"{self.UK_BASE}/aisp/account-access-consents/"
            f"{consent_id}/authorisations",
            {"decision": decision},
        )["Data"]
        if adopt_token and result.get("AccessToken"):
            self.access_token = result["AccessToken"]
        return result

    def uk_valid_account_consent(self, permissions=None) -> str:
        """Create + authorise; client token becomes consent-bound."""
        consent_id = self.uk_create_account_consent(permissions)["ConsentId"]
        self.uk_authorise_account_consent(consent_id, "approve")
        return consent_id

    def uk_get_account_consent(self, consent_id: str) -> dict:
        return self._uk_call(
            "GET",
            f"{self.UK_BASE}/aisp/account-access-consents/{consent_id}",
        )["Data"]

    def uk_delete_account_consent(self, consent_id: str) -> dict:
        return self._uk_call(
            "DELETE",
            f"{self.UK_BASE}/aisp/account-access-consents/{consent_id}",
        )["Data"]

    def uk_accounts(self) -> list[dict]:
        return self._uk_call(
            "GET", f"{self.UK_BASE}/aisp/accounts"
        )["Data"]["Account"]

    def uk_balances(self, account_id: str) -> list[dict]:
        return self._uk_call(
            "GET", f"{self.UK_BASE}/aisp/accounts/{account_id}/balances"
        )["Data"]["Balance"]

    def uk_transactions(self, account_id: str) -> list[dict]:
        return self._uk_call(
            "GET", f"{self.UK_BASE}/aisp/accounts/{account_id}/transactions"
        )["Data"]["Transaction"]

    @staticmethod
    def uk_initiation(creditor_identification: str, creditor_name: str,
                      amount: str, reference: str = "Lily Luu payment",
                      scheme: str = "UK.OBIE.SortCodeAccountNumber",
                      end_to_end: str = "E2E-001") -> dict:
        return {
            "InstructionIdentification": f"INSTR-{end_to_end}",
            "EndToEndIdentification": end_to_end,
            "InstructedAmount": {"Amount": amount, "Currency": "GBP"},
            "CreditorAccount": {
                "SchemeName": scheme,
                "Identification": creditor_identification,
                "Name": creditor_name,
            },
            "RemittanceInformation": {"Reference": reference},
        }

    def uk_create_payment_consent(self, initiation: dict) -> dict:
        return self._uk_call(
            "POST", f"{self.UK_BASE}/pisp/domestic-payment-consents",
            {"Data": {"Initiation": initiation},
             "Risk": {"PaymentContextCode": "EcommerceGoods"}},
        )["Data"]

    def uk_authorise_payment_consent(self, consent_id: str,
                                     decision: str = "approve",
                                     adopt_token: bool = True) -> dict:
        result = self._uk_call(
            "POST",
            f"{self.UK_BASE}/pisp/domestic-payment-consents/"
            f"{consent_id}/authorisations",
            {"decision": decision},
        )["Data"]
        if adopt_token and result.get("AccessToken"):
            self.access_token = result["AccessToken"]
        return result

    def uk_create_domestic_payment(self, consent_id: str, initiation: dict,
                                   idempotency_key: str | None = None) -> dict:
        headers = {}
        if idempotency_key:
            headers["x-idempotency-key"] = idempotency_key
        return self._uk_call(
            "POST", f"{self.UK_BASE}/pisp/domestic-payments",
            {"Data": {"ConsentId": consent_id, "Initiation": initiation}},
            headers=headers,
        )["Data"]

    def uk_get_domestic_payment(self, payment_id: str) -> dict:
        return self._uk_call(
            "GET", f"{self.UK_BASE}/pisp/domestic-payments/{payment_id}"
        )["Data"]

    def reset(self) -> dict:
        return self._call("POST", "/test/reset", {}, auth=False)
