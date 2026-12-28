"""Mock ASPSP — Lilium Bank (fictional, BIC LILMDEFFXXX): a Berlin Group
NextGenPSD2-flavoured WSGI application.

Inspired by the Berlin Group standard, deliberately not certified and not
a conformance implementation.  See docs/adr/0002-mock-vs-real-scope.md for
exactly where this mock simplifies reality (SCA, mTLS/QWAC, signing).

Standard library only: the mock runs anywhere Python does, and CI needs
nothing but pytest.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Callable
from urllib.parse import parse_qs

from .errors import (
    ApiError,
    UkApiError,
    access_exceeded,
    consent_invalid,
    format_error,
    resource_unknown,
    service_blocked,
    unauthorised,
)
from .state import BANK_BIC, BANK_NAME, BankState, Consent, Payment, Token, utcnow
from .validation import iban_is_valid, normalise_iban, parse_amount

logger = logging.getLogger("bankapiscope.mock")

TOKEN_TTL_SECONDS = 3600
RATE_LIMIT_PER_MINUTE = 1000  # generous; header simulation, not a throttle


def _log(event: str, **fields: object) -> None:
    """Structured JSON log line. Metadata only — never bodies or secrets."""
    logger.info(json.dumps({"event": event, **fields}, default=str))


class MockBank:
    def __init__(
        self,
        state: BankState | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.state = state or BankState()
        # Injectable clock (defaults to real UTC now) so tests can
        # exercise token/consent expiry and the per-calendar-day AIS
        # frequency limit deterministically.  Berlin Group endpoints
        # only; the UK variant keeps its own utcnow() calls.
        self._clock = clock or utcnow

    # -- WSGI plumbing -----------------------------------------------------
    def __call__(self, environ, start_response):
        request_id = environ.get("HTTP_X_REQUEST_ID") or str(uuid.uuid4())
        method = environ["REQUEST_METHOD"]
        path = environ.get("PATH_INFO", "/")
        try:
            status, body, extra = self._dispatch(method, path, environ)
        except (ApiError, UkApiError) as exc:
            status, body, extra = exc.status, exc.to_body(), {}
        except Exception:  # pragma: no cover - defensive
            logger.exception("unhandled error")
            status = 500
            body = {
                "tppMessages": [
                    {"category": "ERROR", "code": "INTERNAL", "text": "Internal error."}
                ]
            }
            extra = {}
        payload = json.dumps(body).encode()
        headers = [
            ("Content-Type", "application/json"),
            ("Content-Length", str(len(payload))),
            ("X-Request-ID", request_id),
            # FAPI: echo the TPP's interaction id, or mint one.
            ("x-fapi-interaction-id",
             environ.get("HTTP_X_FAPI_INTERACTION_ID") or request_id),
            *extra.items(),
        ]
        start_response(f"{status} {_reason(status)}", headers)
        _log("request", method=method, path=path, status=status,
             correlation_id=request_id)
        return [payload]

    def _dispatch(self, method: str, path: str, environ):
        if path.startswith("/open-banking/"):
            from .uk_open_banking import UkOpenBanking

            return UkOpenBanking(self).dispatch(method, path, environ)
        routes = [
            ("GET", r"^/health$", self._health),
            ("POST", r"^/oauth2/token$", self._token),
            ("POST", r"^/test/reset$", self._reset),
            ("POST", r"^/v1/consents$", self._create_consent),
            ("GET", r"^/v1/consents/(?P<id>[^/]+)$", self._get_consent),
            ("DELETE", r"^/v1/consents/(?P<id>[^/]+)$", self._delete_consent),
            ("GET", r"^/v1/consents/(?P<id>[^/]+)/status$", self._consent_status),
            ("POST", r"^/v1/consents/(?P<id>[^/]+)/authorisations$",
             self._authorise_consent),
            ("GET", r"^/v1/accounts$", self._accounts),
            ("GET", r"^/v1/accounts/(?P<id>[^/]+)$", self._account),
            ("GET", r"^/v1/accounts/(?P<id>[^/]+)/balances$", self._balances),
            ("GET", r"^/v1/accounts/(?P<id>[^/]+)/transactions$",
             self._transactions),
            ("POST", r"^/v1/payments/sepa-credit-transfers$",
             self._initiate_payment),
            ("GET", r"^/v1/payments/sepa-credit-transfers/(?P<id>[^/]+)$",
             self._get_payment),
            ("GET", r"^/v1/payments/sepa-credit-transfers/(?P<id>[^/]+)/status$",
             self._payment_status),
            ("POST",
             r"^/v1/payments/sepa-credit-transfers/(?P<id>[^/]+)/authorisations$",
             self._authorise_payment),
            ("POST", r"^/v1/funds-confirmations$", self._funds_confirmation),
        ]
        for route_method, pattern, handler in routes:
            match = re.match(pattern, path)
            if match and route_method == method:
                return handler(environ, **match.groupdict())
        raise resource_unknown(f"No route for {method} {path}.")

    # -- helpers -----------------------------------------------------------
    def _body(self, environ) -> dict:
        length = int(environ.get("CONTENT_LENGTH") or 0)
        raw = environ["wsgi.input"].read(length) if length else b""
        if not raw:
            return {}
        content_type = environ.get("CONTENT_TYPE", "")
        if "application/x-www-form-urlencoded" in content_type:
            parsed = parse_qs(raw.decode())
            return {k: v[0] for k, v in parsed.items()}
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            raise format_error("Request body is not valid JSON.")
        if not isinstance(data, dict):
            raise format_error("Request body must be a JSON object.")
        return data

    def _auth(self, environ, *required_scopes: str) -> Token:
        header = environ.get("HTTP_AUTHORIZATION", "")
        if not header.startswith("Bearer "):
            raise unauthorised()
        token = self.state.tokens.get(header[7:])
        if token is None or token.expires_at < self._clock():
            raise unauthorised("Access token is unknown or expired.")
        missing = [s for s in required_scopes if s not in token.scopes]
        if missing:
            raise service_blocked(
                f"Token lacks required scope(s): {', '.join(missing)}."
            )
        return token

    def _rate_headers(self, client_id: str) -> dict:
        count = self.state.request_counts.get(client_id, 0) + 1
        self.state.request_counts[client_id] = count
        return {
            "X-RateLimit-Limit": str(RATE_LIMIT_PER_MINUTE),
            "X-RateLimit-Remaining": str(max(0, RATE_LIMIT_PER_MINUTE - count)),
        }

    def _consent_for(self, environ, token: Token) -> Consent:
        consent_id = environ.get("HTTP_CONSENT_ID", "")
        if not consent_id:
            raise consent_invalid("Consent-ID header is required for AIS access.")
        consent = self.state.consents.get(consent_id)
        if consent is None or consent.client_id != token.client_id:
            raise consent_invalid("Consent is unknown for this TPP.")
        self._refresh_consent(consent)
        if consent.status != "valid":
            raise consent_invalid(
                f"Consent status is '{consent.status}', not 'valid'."
            )
        return consent

    def _refresh_consent(self, consent: Consent) -> None:
        if consent.status == "valid" and consent.valid_until < self._clock():
            consent.status = "expired"

    def _count_ais_access(self, consent: Consent) -> None:
        """Enforce the consent's frequencyPerDay AIS access limit.

        Counts successful AIS *data* accesses (accounts list/detail,
        balances, transactions — each paginated request counts once)
        per consent per UTC calendar day.  Consent management calls
        (create/status/get/delete/authorise) and requests rejected
        before data is served do not consume quota, so callers invoke
        this as the last step before returning data.  Once the day's
        quota is used up, further accesses fail with Berlin Group
        ACCESS_EXCEEDED until the next calendar day.
        """
        today = self._clock().date()
        if consent.access_day != today:
            consent.access_day = today
            consent.accesses_today = 0
        if consent.accesses_today >= consent.frequency_per_day:
            raise access_exceeded(
                "Access to the account has been exceeding the consented "
                f"multiplicity of {consent.frequency_per_day} per day."
            )
        consent.accesses_today += 1
        _log("ais_access", consent_id=consent.consent_id,
             accesses_today=consent.accesses_today,
             frequency_per_day=consent.frequency_per_day)

    def _account_or_404(self, account_id: str, consent: Consent):
        account = self.state.accounts.get(account_id)
        if account is None:
            raise resource_unknown(f"Account {account_id} is unknown.")
        if consent.access_accounts != ["*"] and account.iban not in (
            consent.access_accounts
        ):
            raise consent_invalid("Consent does not cover this account.")
        return account

    @staticmethod
    def _account_view(account) -> dict:
        return {
            "resourceId": account.account_id,
            "iban": account.iban,
            "bic": account.bic,
            "currency": account.currency,
            "ownerName": account.owner_name,
            "product": account.product,
            "cashAccountType": "CACC",
        }

    # -- endpoints ---------------------------------------------------------
    def _health(self, environ):
        return 200, {
            "status": "ok",
            "service": "bankapiscope-mock-aspsp",
            "bank": BANK_NAME,
            "bic": BANK_BIC,
            "variants": ["berlin-group", "uk-open-banking"],
        }, {}

    def _reset(self, environ):
        self.state.reset()
        _log("test_reset")
        return 200, {"reset": True}, {}

    def _token(self, environ):
        body = self._body(environ)
        if body.get("grant_type") != "client_credentials":
            raise ApiError(400, "UNSUPPORTED_GRANT_TYPE",
                           "Only client_credentials is supported.")
        client = self.state.tpps.get(body.get("client_id", ""))
        if client is None or not secrets.compare_digest(
            client.client_secret, body.get("client_secret", "")
        ):
            raise unauthorised("Unknown TPP client or bad secret.")
        # UK scope names map onto the same TPP roles: accounts→ais,
        # payments→pis (real UK tokens are consent-bound; see ADR 0003).
        aliases = {"accounts": "ais", "payments": "pis"}
        requested = {
            aliases.get(scope, scope)
            for scope in (body.get("scope") or "").split()
        } or set(client.roles)
        scopes = requested & client.roles
        if requested - client.roles:
            raise service_blocked(
                "Requested scope exceeds this TPP's registered roles."
            )
        token = Token(
            value=secrets.token_urlsafe(32),
            client_id=client.client_id,
            scopes=scopes,
            expires_at=self._clock() + timedelta(seconds=TOKEN_TTL_SECONDS),
        )
        self.state.tokens[token.value] = token
        _log("token_issued", client_id=client.client_id, scopes=sorted(scopes))
        return 200, {
            "access_token": token.value,
            "token_type": "Bearer",
            "expires_in": TOKEN_TTL_SECONDS,
            "scope": " ".join(sorted(scopes)),
        }, self._rate_headers(client.client_id)

    def _create_consent(self, environ):
        token = self._auth(environ, "ais")
        body = self._body(environ)
        access = body.get("access") or {}
        if access.get("allAccounts") == "allAccounts":
            accounts = ["*"]
        else:
            raw = access.get("accounts") or []
            accounts = [normalise_iban(a.get("iban")) for a in raw
                        if isinstance(a, dict)]
            if not accounts or any(not iban_is_valid(a) for a in accounts):
                raise format_error(
                    "access.accounts must list valid IBANs, or use "
                    "allAccounts."
                )
        valid_until_raw = body.get("validUntil")
        try:
            valid_until = datetime.fromisoformat(
                str(valid_until_raw).replace("Z", "+00:00")
            )
            if valid_until.tzinfo is None:
                valid_until = valid_until.replace(
                    tzinfo=self._clock().tzinfo)
        except (ValueError, TypeError):
            raise format_error("validUntil must be an ISO 8601 date-time.")
        # frequencyPerDay is enforced on AIS data access (see
        # _count_ais_access), so it must be a usable positive integer.
        # No upper cap: real ASPSPs cap unattended access at 4/day,
        # but the mock lets tests/demos consent to more.
        frequency_raw = body.get("frequencyPerDay", 4)
        try:
            if isinstance(frequency_raw, bool) or not isinstance(
                frequency_raw, (int, str)
            ):
                raise ValueError
            frequency_per_day = int(frequency_raw)
        except ValueError:
            raise format_error("frequencyPerDay must be a positive integer.")
        if frequency_per_day < 1:
            raise format_error("frequencyPerDay must be a positive integer.")
        consent = Consent(
            consent_id=self.state.new_id("consent"),
            client_id=token.client_id,
            access_accounts=accounts,
            recurring=bool(body.get("recurringIndicator", False)),
            valid_until=valid_until,
            frequency_per_day=frequency_per_day,
        )
        self.state.consents[consent.consent_id] = consent
        _log("consent_created", consent_id=consent.consent_id,
             client_id=token.client_id)
        return 201, {
            "consentId": consent.consent_id,
            "consentStatus": consent.status,
            "_links": {
                "scaRedirect": {
                    "href": f"/v1/consents/{consent.consent_id}/authorisations"
                },
                "status": {"href": f"/v1/consents/{consent.consent_id}/status"},
            },
        }, self._rate_headers(token.client_id)

    def _owned_consent(self, token: Token, consent_id: str) -> Consent:
        consent = self.state.consents.get(consent_id)
        if consent is None or consent.client_id != token.client_id:
            raise resource_unknown(f"Consent {consent_id} is unknown.")
        self._refresh_consent(consent)
        return consent

    def _get_consent(self, environ, id):
        token = self._auth(environ, "ais")
        consent = self._owned_consent(token, id)
        return 200, {
            "consentId": consent.consent_id,
            "consentStatus": consent.status,
            "access": {"accounts": [{"iban": a}
                                     for a in consent.access_accounts]},
            "recurringIndicator": consent.recurring,
            "validUntil": consent.valid_until.isoformat(),
            "frequencyPerDay": consent.frequency_per_day,
        }, self._rate_headers(token.client_id)

    def _consent_status(self, environ, id):
        token = self._auth(environ, "ais")
        consent = self._owned_consent(token, id)
        return 200, {"consentStatus": consent.status}, \
            self._rate_headers(token.client_id)

    def _delete_consent(self, environ, id):
        token = self._auth(environ, "ais")
        consent = self._owned_consent(token, id)
        consent.status = "terminatedByTpp"
        _log("consent_terminated", consent_id=id)
        return 200, {"consentStatus": consent.status}, \
            self._rate_headers(token.client_id)

    def _authorise_consent(self, environ, id):
        """Deterministic SCA simulation (test-only decision hook).

        Real SCA is a PSU redirect/decoupled flow at the ASPSP.  Here the
        test states the PSU's decision explicitly so suites are repeatable:
        {"decision": "approve" | "deny"}.
        """
        token = self._auth(environ, "ais")
        consent = self._owned_consent(token, id)
        decision = self._body(environ).get("decision")
        if decision not in ("approve", "deny"):
            raise format_error(
                "SCA simulation requires decision 'approve' or 'deny'."
            )
        if consent.status != "received":
            raise consent_invalid(
                f"Consent in status '{consent.status}' cannot be authorised."
            )
        consent.status = "valid" if decision == "approve" else "rejected"
        _log("consent_sca", consent_id=id, decision=decision)
        return 200, {
            "consentId": id,
            "consentStatus": consent.status,
            "scaStatus": "finalised" if decision == "approve" else "failed",
        }, self._rate_headers(token.client_id)

    def _accounts(self, environ):
        token = self._auth(environ, "ais")
        consent = self._consent_for(environ, token)
        accounts = [
            self._account_view(a) for a in self.state.accounts.values()
            if consent.access_accounts == ["*"]
            or a.iban in consent.access_accounts
        ]
        self._count_ais_access(consent)
        return 200, {"accounts": accounts}, self._rate_headers(token.client_id)

    def _account(self, environ, id):
        token = self._auth(environ, "ais")
        consent = self._consent_for(environ, token)
        account = self._account_or_404(id, consent)
        self._count_ais_access(consent)
        return 200, {"account": self._account_view(account)}, \
            self._rate_headers(token.client_id)

    def _balances(self, environ, id):
        token = self._auth(environ, "ais")
        consent = self._consent_for(environ, token)
        account = self._account_or_404(id, consent)
        self._count_ais_access(consent)
        return 200, {
            "account": {"iban": account.iban},
            "balances": [
                {
                    "balanceType": "closingBooked",
                    "balanceAmount": {
                        "currency": account.currency,
                        "amount": str(account.balance),
                    },
                }
            ],
        }, self._rate_headers(token.client_id)

    def _transactions(self, environ, id):
        token = self._auth(environ, "ais")
        consent = self._consent_for(environ, token)
        account = self._account_or_404(id, consent)
        query = parse_qs(environ.get("QUERY_STRING", ""))
        try:
            page = max(1, int(query.get("page", ["1"])[0]))
            page_size = min(100, max(1, int(query.get("pageSize", ["10"])[0])))
        except ValueError:
            raise format_error("page and pageSize must be integers.")
        all_txs = self.state.transactions[account.account_id]
        start = (page - 1) * page_size
        slice_ = all_txs[start:start + page_size]
        links = {}
        if start + page_size < len(all_txs):
            links["next"] = {
                "href": f"/v1/accounts/{id}/transactions"
                        f"?page={page + 1}&pageSize={page_size}"
            }
        self._count_ais_access(consent)
        return 200, {
            "account": {"iban": account.iban},
            "transactions": {"booked": slice_, "pending": []},
            "page": page,
            "pageSize": page_size,
            "total": len(all_txs),
            "_links": links,
        }, self._rate_headers(token.client_id)

    def _initiate_payment(self, environ):
        token = self._auth(environ, "pis")
        body = self._body(environ)
        debtor = normalise_iban((body.get("debtorAccount") or {}).get("iban"))
        creditor = normalise_iban((body.get("creditorAccount") or {}).get("iban"))
        creditor_name = body.get("creditorName")
        amount_obj = body.get("instructedAmount") or {}
        amount = parse_amount(amount_obj.get("amount"))
        currency = amount_obj.get("currency")
        if not iban_is_valid(debtor):
            raise format_error("debtorAccount.iban is not a valid IBAN.")
        if not iban_is_valid(creditor):
            raise format_error("creditorAccount.iban is not a valid IBAN.")
        if not creditor_name or not isinstance(creditor_name, str):
            raise format_error("creditorName is required.")
        if amount is None or amount <= 0:
            raise format_error(
                "instructedAmount.amount must be a positive amount string "
                "with at most two decimal places."
            )
        if currency != "EUR":
            raise format_error("Only EUR SEPA credit transfers are supported.")
        known_debtors = {a.iban for a in self.state.accounts.values()}
        if debtor not in known_debtors:
            raise ApiError(422, "RESOURCE_UNKNOWN",
                           "Debtor account is not held at this ASPSP.")

        idempotency_key = environ.get("HTTP_IDEMPOTENCY_KEY")
        fingerprint = hashlib.sha256(
            json.dumps(body, sort_keys=True).encode()
        ).hexdigest()
        if idempotency_key:
            existing = self.state.idempotency.get(
                (token.client_id, idempotency_key)
            )
            if existing is not None:
                old_fingerprint, payment_id = existing
                if old_fingerprint != fingerprint:
                    raise ApiError(
                        409, "IDEMPOTENCY_CONFLICT",
                        "Idempotency-Key was already used with a different "
                        "payment body.",
                    )
                payment = self.state.payments[payment_id]
                _log("payment_replayed", payment_id=payment_id)
                return 201, self._payment_view(payment), \
                    self._rate_headers(token.client_id)

        payment = Payment(
            payment_id=self.state.new_id("payment"),
            client_id=token.client_id,
            debtor_iban=debtor,
            creditor_iban=creditor,
            creditor_name=creditor_name,
            amount=amount,
            currency=currency,
            remittance=str(body.get("remittanceInformationUnstructured", "")),
        )
        self.state.payments[payment.payment_id] = payment
        if idempotency_key:
            self.state.idempotency[(token.client_id, idempotency_key)] = (
                fingerprint, payment.payment_id,
            )
        _log("payment_initiated", payment_id=payment.payment_id,
             client_id=token.client_id)
        return 201, self._payment_view(payment), \
            self._rate_headers(token.client_id)

    def _payment_view(self, payment: Payment) -> dict:
        return {
            "paymentId": payment.payment_id,
            "transactionStatus": payment.status,
            "debtorAccount": {"iban": payment.debtor_iban},
            "creditorAccount": {"iban": payment.creditor_iban},
            "creditorName": payment.creditor_name,
            "instructedAmount": {
                "currency": payment.currency,
                "amount": str(payment.amount),
            },
            "_links": {
                "scaRedirect": {
                    "href": "/v1/payments/sepa-credit-transfers/"
                            f"{payment.payment_id}/authorisations"
                },
                "status": {
                    "href": "/v1/payments/sepa-credit-transfers/"
                            f"{payment.payment_id}/status"
                },
            },
        }

    def _owned_payment(self, token: Token, payment_id: str) -> Payment:
        payment = self.state.payments.get(payment_id)
        if payment is None or payment.client_id != token.client_id:
            raise resource_unknown(f"Payment {payment_id} is unknown.")
        return payment

    def _get_payment(self, environ, id):
        token = self._auth(environ, "pis")
        payment = self._owned_payment(token, id)
        return 200, self._payment_view(payment), \
            self._rate_headers(token.client_id)

    def _payment_status(self, environ, id):
        token = self._auth(environ, "pis")
        payment = self._owned_payment(token, id)
        return 200, {"transactionStatus": payment.status}, \
            self._rate_headers(token.client_id)

    def _authorise_payment(self, environ, id):
        token = self._auth(environ, "pis")
        payment = self._owned_payment(token, id)
        decision = self._body(environ).get("decision")
        if decision not in ("approve", "deny"):
            raise format_error(
                "SCA simulation requires decision 'approve' or 'deny'."
            )
        if payment.status != "RCVD":
            raise ApiError(
                409, "PAYMENT_NOT_AUTHORISABLE",
                f"Payment in status {payment.status} cannot be authorised.",
            )
        if decision == "deny":
            payment.status = "RJCT"
        else:
            debtor = next(
                a for a in self.state.accounts.values()
                if a.iban == payment.debtor_iban
            )
            if debtor.balance < payment.amount:
                payment.status = "RJCT"
                _log("payment_rejected_funds", payment_id=id)
                return 200, {
                    "paymentId": id,
                    "transactionStatus": payment.status,
                    "scaStatus": "finalised",
                    "tppMessages": [{
                        "category": "WARNING",
                        "code": "INSUFFICIENT_FUNDS",
                        "text": "Debtor account balance is insufficient.",
                    }],
                }, self._rate_headers(token.client_id)
            debtor.balance -= payment.amount
            payment.status = "ACTC"
        _log("payment_sca", payment_id=id, decision=decision,
             status=payment.status)
        return 200, {
            "paymentId": id,
            "transactionStatus": payment.status,
            "scaStatus": "finalised" if decision == "approve" else "failed",
        }, self._rate_headers(token.client_id)

    def _funds_confirmation(self, environ):
        token = self._auth(environ, "cbpii")
        body = self._body(environ)
        iban = normalise_iban((body.get("account") or {}).get("iban"))
        amount = parse_amount((body.get("instructedAmount") or {}).get("amount"))
        if not iban_is_valid(iban) or amount is None or amount <= 0:
            raise format_error("account.iban and a positive amount are required.")
        account = next(
            (a for a in self.state.accounts.values() if a.iban == iban), None
        )
        if account is None:
            raise resource_unknown("Account is not held at this ASPSP.")
        return 200, {"fundsAvailable": account.balance >= amount}, \
            self._rate_headers(token.client_id)


def _reason(status: int) -> str:
    return {
        200: "OK", 201: "Created", 400: "Bad Request", 401: "Unauthorized",
        403: "Forbidden", 404: "Not Found", 409: "Conflict",
        422: "Unprocessable Entity", 429: "Too Many Requests",
        500: "Internal Server Error",
    }.get(status, "OK")


def create_app(
    state: BankState | None = None,
    clock: Callable[[], datetime] | None = None,
) -> MockBank:
    return MockBank(state, clock=clock)
