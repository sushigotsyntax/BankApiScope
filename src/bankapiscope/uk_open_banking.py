"""UK Open Banking flavour of Lilium Bank (OBIE-style, not conformant).

Same fictional bank, different standard. Where Berlin Group has a
consent resource + ``Consent-ID`` header + ``tppMessages``, UK Open
Banking has:

- account-access consents carrying a **Permissions array**
  (``ReadAccountsDetail``, ``ReadBalances``, ...) and an
  ``ExpirationDateTime``;
- **domestic payment consents** separate from domestic payments — the
  payment's Initiation must match the consent's, field for field;
- GBP accounts identified by **sort code + account number**
  (``UK.OBIE.SortCodeAccountNumber``), IBAN alongside;
- ``Data`` / ``Links`` / ``Meta`` envelopes and an OBIE error model
  (``Code`` / ``Errors[].ErrorCode``), not ``tppMessages``;
- FAPI-flavoured headers: ``x-fapi-financial-id`` (required),
  ``x-fapi-interaction-id`` (echoed/generated), ``x-idempotency-key``;
- the PSU-authorised access token is **bound to one consent**. Real UK
  flow: the TPP sends the PSU through redirect SCA and receives an
  authorisation code, exchanging it for a consent-bound token under
  FAPI (PAR/JAR, private_key_jwt or mTLS client auth, JARM). Here the
  deterministic authorisation hook (``{"decision": "approve"|"deny"}``,
  same test-only simplification as Berlin SCA) issues that bound token
  directly. See ADR 0003 for the design choice and ADR 0002 for scope.

Routes live under ``/open-banking/v3.1/`` beside the Berlin ``/v1/``
routes in one mock: one bank, two standards, shared seeded customer
(Lily Luu). Synthetic data only; BIC LILMDEFFXXX is fictional.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from .errors import (
    UkApiError,
    uk_consent_status,
    uk_field_invalid,
    uk_field_missing,
    uk_not_found,
)
from .state import (
    BANK_BIC,
    Token,
    UkAccountAccessConsent,
    UkDomesticPayment,
    UkDomesticPaymentConsent,
    utcnow,
)
from .validation import iban_is_valid, normalise_iban, parse_amount

BASE = "/open-banking/v3.1"
TOKEN_TTL_SECONDS = 3600

KNOWN_PERMISSIONS = {
    "ReadAccountsBasic", "ReadAccountsDetail", "ReadBalances",
    "ReadBeneficiariesBasic", "ReadBeneficiariesDetail",
    "ReadDirectDebits", "ReadOffers", "ReadPAN", "ReadParty",
    "ReadPartyPSU", "ReadProducts", "ReadScheduledPaymentsBasic",
    "ReadScheduledPaymentsDetail", "ReadStandingOrdersBasic",
    "ReadStandingOrdersDetail", "ReadStatementsBasic",
    "ReadStatementsDetail", "ReadTransactionsBasic",
    "ReadTransactionsCredits", "ReadTransactionsDebits",
    "ReadTransactionsDetail",
}

_SORT_CODE_ACCOUNT_RE = re.compile(r"^\d{14}$")  # 6 sort + 8 account


def _iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_datetime(value: object, path: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        raise uk_field_invalid("Must be an ISO 8601 date-time.", path)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


class UkOpenBanking:
    """UK routes, delegated to by MockBank for /open-banking/* paths."""

    def __init__(self, bank) -> None:
        self.bank = bank
        self.state = bank.state

    # -- dispatch ----------------------------------------------------------
    def dispatch(self, method: str, path: str, environ):
        routes = [
            ("POST", rf"^{BASE}/aisp/account-access-consents$",
             self._create_account_consent),
            ("GET", rf"^{BASE}/aisp/account-access-consents/(?P<id>[^/]+)$",
             self._get_account_consent),
            ("DELETE", rf"^{BASE}/aisp/account-access-consents/(?P<id>[^/]+)$",
             self._delete_account_consent),
            ("POST",
             rf"^{BASE}/aisp/account-access-consents/(?P<id>[^/]+)/authorisations$",
             self._authorise_account_consent),
            ("GET", rf"^{BASE}/aisp/accounts$", self._accounts),
            ("GET", rf"^{BASE}/aisp/accounts/(?P<id>[^/]+)$", self._account),
            ("GET", rf"^{BASE}/aisp/accounts/(?P<id>[^/]+)/balances$",
             self._balances),
            ("GET", rf"^{BASE}/aisp/accounts/(?P<id>[^/]+)/transactions$",
             self._transactions),
            ("POST", rf"^{BASE}/pisp/domestic-payment-consents$",
             self._create_payment_consent),
            ("GET", rf"^{BASE}/pisp/domestic-payment-consents/(?P<id>[^/]+)$",
             self._get_payment_consent),
            ("POST",
             rf"^{BASE}/pisp/domestic-payment-consents/(?P<id>[^/]+)/authorisations$",
             self._authorise_payment_consent),
            ("POST", rf"^{BASE}/pisp/domestic-payments$",
             self._create_domestic_payment),
            ("GET", rf"^{BASE}/pisp/domestic-payments/(?P<id>[^/]+)$",
             self._get_domestic_payment),
        ]
        for route_method, pattern, handler in routes:
            match = re.match(pattern, path)
            if match and route_method == method:
                self._require_fapi_headers(environ)
                return handler(environ, **match.groupdict())
        raise uk_not_found(f"No route for {method} {path}.")

    # -- helpers -----------------------------------------------------------
    @staticmethod
    def _require_fapi_headers(environ) -> None:
        # FAPI: every UK Open Banking call carries the ASPSP's financial
        # id. Lilium's is synthetic, like everything else here.
        if not environ.get("HTTP_X_FAPI_FINANCIAL_ID"):
            raise UkApiError(
                400, "UK.OBIE.Header.Missing",
                "x-fapi-financial-id header is required.",
            )

    def _auth(self, environ, role: str) -> Token:
        header = environ.get("HTTP_AUTHORIZATION", "")
        if not header.startswith("Bearer "):
            raise UkApiError(401, "UK.OBIE.Security.InvalidToken",
                             "Missing or invalid access token.")
        token = self.state.tokens.get(header[7:])
        if token is None or token.expires_at < utcnow():
            raise UkApiError(401, "UK.OBIE.Security.InvalidToken",
                             "Access token is unknown or expired.")
        if role not in token.scopes:
            raise UkApiError(
                403, "UK.OBIE.Security.InsufficientScope",
                f"Token lacks the '{role}' scope for this service.",
            )
        return token

    def _bound_account_consent(self, token: Token) -> UkAccountAccessConsent:
        """Data endpoints need a token bound to an Authorised consent."""
        if token.uk_consent_kind != "account-access" or not token.uk_consent_id:
            raise uk_consent_status(
                "Access token is not bound to an account-access consent; "
                "complete PSU authorisation first."
            )
        consent = self.state.uk_account_consents.get(token.uk_consent_id)
        if consent is None or consent.client_id != token.client_id:
            raise uk_consent_status("Consent is unknown for this TPP.")
        self._refresh(consent)
        if consent.status != "Authorised":
            raise uk_consent_status(
                f"Consent status is '{consent.status}', not 'Authorised'."
            )
        return consent

    @staticmethod
    def _refresh(consent: UkAccountAccessConsent) -> None:
        if (
            consent.status == "Authorised"
            and consent.expiration is not None
            and consent.expiration < utcnow()
        ):
            consent.status = "Rejected"  # OBIE: expired consents reject

    def _issue_bound_token(self, client_id: str, scopes: set[str],
                           consent_id: str, kind: str) -> Token:
        token = Token(
            value=secrets.token_urlsafe(32),
            client_id=client_id,
            scopes=scopes,
            expires_at=utcnow() + timedelta(seconds=TOKEN_TTL_SECONDS),
            uk_consent_id=consent_id,
            uk_consent_kind=kind,
        )
        self.state.tokens[token.value] = token
        return token

    @staticmethod
    def _envelope(data: dict, self_href: str) -> dict:
        return {
            "Data": data,
            "Links": {"Self": self_href},
            "Meta": {"TotalPages": 1},
        }

    def _owned_account_consent(self, token, consent_id):
        consent = self.state.uk_account_consents.get(consent_id)
        if consent is None or consent.client_id != token.client_id:
            raise uk_not_found(f"Consent {consent_id} is unknown.")
        self._refresh(consent)
        return consent

    def _owned_payment_consent(self, token, consent_id):
        consent = self.state.uk_payment_consents.get(consent_id)
        if consent is None or consent.client_id != token.client_id:
            raise uk_not_found(f"Consent {consent_id} is unknown.")
        return consent

    @staticmethod
    def _decision(environ, bank) -> str:
        decision = bank._body(environ).get("decision")
        if decision not in ("approve", "deny"):
            raise uk_field_invalid(
                "Authorisation simulation requires decision "
                "'approve' or 'deny'.",
                "decision",
            )
        return decision

    # -- account-access consents -------------------------------------------
    def _account_consent_view(self, consent: UkAccountAccessConsent) -> dict:
        data = {
            "ConsentId": consent.consent_id,
            "Status": consent.status,
            "CreationDateTime": _iso(consent.created_at),
            "StatusUpdateDateTime": _iso(consent.created_at),
            "Permissions": list(consent.permissions),
        }
        if consent.expiration is not None:
            data["ExpirationDateTime"] = _iso(consent.expiration)
        if consent.transaction_from is not None:
            data["TransactionFromDateTime"] = _iso(consent.transaction_from)
        if consent.transaction_to is not None:
            data["TransactionToDateTime"] = _iso(consent.transaction_to)
        return data

    def _create_account_consent(self, environ):
        token = self._auth(environ, "ais")
        body = self.bank._body(environ)
        data = body.get("Data")
        if not isinstance(data, dict):
            raise uk_field_missing("Data object is required.", "Data")
        permissions = data.get("Permissions")
        if not isinstance(permissions, list) or not permissions:
            raise uk_field_missing(
                "At least one permission is required.", "Data.Permissions"
            )
        unknown = [p for p in permissions if p not in KNOWN_PERMISSIONS]
        if unknown:
            raise uk_field_invalid(
                f"Unknown permission(s): {', '.join(map(str, unknown))}.",
                "Data.Permissions",
            )
        expiration = None
        if data.get("ExpirationDateTime") is not None:
            expiration = _parse_datetime(
                data["ExpirationDateTime"], "Data.ExpirationDateTime"
            )
            if expiration <= utcnow():
                raise uk_field_invalid(
                    "ExpirationDateTime must be in the future.",
                    "Data.ExpirationDateTime",
                )
        consent = UkAccountAccessConsent(
            consent_id=self.state.new_id("urn:lilium:consent"),
            client_id=token.client_id,
            permissions=list(permissions),
            expiration=expiration,
            transaction_from=(
                _parse_datetime(data["TransactionFromDateTime"],
                                "Data.TransactionFromDateTime")
                if data.get("TransactionFromDateTime") else None
            ),
            transaction_to=(
                _parse_datetime(data["TransactionToDateTime"],
                                "Data.TransactionToDateTime")
                if data.get("TransactionToDateTime") else None
            ),
        )
        self.state.uk_account_consents[consent.consent_id] = consent
        return 201, self._envelope(
            self._account_consent_view(consent),
            f"{BASE}/aisp/account-access-consents/{consent.consent_id}",
        ), self.bank._rate_headers(token.client_id)

    def _get_account_consent(self, environ, id):
        token = self._auth(environ, "ais")
        consent = self._owned_account_consent(token, id)
        return 200, self._envelope(
            self._account_consent_view(consent),
            f"{BASE}/aisp/account-access-consents/{id}",
        ), self.bank._rate_headers(token.client_id)

    def _delete_account_consent(self, environ, id):
        token = self._auth(environ, "ais")
        consent = self._owned_account_consent(token, id)
        consent.status = "Revoked"
        return 200, self._envelope(
            self._account_consent_view(consent),
            f"{BASE}/aisp/account-access-consents/{id}",
        ), self.bank._rate_headers(token.client_id)

    def _authorise_account_consent(self, environ, id):
        """PSU authorisation simulation; issues the consent-bound token."""
        token = self._auth(environ, "ais")
        consent = self._owned_account_consent(token, id)
        decision = self._decision(environ, self.bank)
        if consent.status != "AwaitingAuthorisation":
            raise uk_consent_status(
                f"Consent in status '{consent.status}' cannot be authorised."
            )
        if decision == "deny":
            consent.status = "Rejected"
            return 200, self._envelope(
                self._account_consent_view(consent),
                f"{BASE}/aisp/account-access-consents/{id}",
            ), self.bank._rate_headers(token.client_id)
        consent.status = "Authorised"
        bound = self._issue_bound_token(
            token.client_id, {"ais"}, consent.consent_id, "account-access"
        )
        view = self._account_consent_view(consent)
        # Test-hook extra: real flow returns via redirect + code exchange.
        view["AccessToken"] = bound.value
        view["TokenType"] = "Bearer"
        view["ExpiresIn"] = TOKEN_TTL_SECONDS
        return 200, self._envelope(
            view, f"{BASE}/aisp/account-access-consents/{id}"
        ), self.bank._rate_headers(token.client_id)

    # -- AISP data -----------------------------------------------------------
    def _account_view(self, account, permissions: list[str]) -> dict:
        identifications = [
            {
                "SchemeName": "UK.OBIE.SortCodeAccountNumber",
                "Identification": account.identification,
                "Name": account.owner_name,
            }
        ]
        if "ReadAccountsDetail" in permissions:
            identifications.append(
                {
                    "SchemeName": "UK.OBIE.IBAN",
                    "Identification": account.iban,
                    "Name": account.owner_name,
                }
            )
        return {
            "AccountId": account.account_id,
            "Status": "Enabled",
            "Currency": account.currency,
            "AccountType": "Personal",
            "AccountSubType": account.account_sub_type,
            "Nickname": account.nickname,
            "Account": identifications,
            # Lilium Bank identity, for cross-standard traceability.
            "Servicer": {"SchemeName": "UK.OBIE.BICFI",
                         "Identification": BANK_BIC},
        }

    def _require_permission(self, consent, *any_of: str) -> None:
        if not any(p in consent.permissions for p in any_of):
            raise UkApiError(
                403, "UK.OBIE.Resource.InvalidConsentStatus",
                "Consent permissions do not include "
                + " or ".join(any_of) + ".",
            )

    def _uk_account_or_404(self, account_id: str):
        account = self.state.uk_accounts.get(account_id)
        if account is None:
            raise uk_not_found(f"Account {account_id} is unknown.")
        return account

    def _accounts(self, environ):
        token = self._auth(environ, "ais")
        consent = self._bound_account_consent(token)
        self._require_permission(
            consent, "ReadAccountsBasic", "ReadAccountsDetail"
        )
        accounts = [
            self._account_view(a, consent.permissions)
            for a in self.state.uk_accounts.values()
        ]
        return 200, self._envelope(
            {"Account": accounts}, f"{BASE}/aisp/accounts"
        ), self.bank._rate_headers(token.client_id)

    def _account(self, environ, id):
        token = self._auth(environ, "ais")
        consent = self._bound_account_consent(token)
        self._require_permission(
            consent, "ReadAccountsBasic", "ReadAccountsDetail"
        )
        account = self._uk_account_or_404(id)
        return 200, self._envelope(
            {"Account": [self._account_view(account, consent.permissions)]},
            f"{BASE}/aisp/accounts/{id}",
        ), self.bank._rate_headers(token.client_id)

    def _balances(self, environ, id):
        token = self._auth(environ, "ais")
        consent = self._bound_account_consent(token)
        self._require_permission(consent, "ReadBalances")
        account = self._uk_account_or_404(id)
        balance = {
            "AccountId": account.account_id,
            "Amount": {"Amount": str(account.balance),
                       "Currency": account.currency},
            "CreditDebitIndicator": "Credit",
            "Type": "InterimAvailable",
            "DateTime": _iso(utcnow()),
        }
        return 200, self._envelope(
            {"Balance": [balance]}, f"{BASE}/aisp/accounts/{id}/balances"
        ), self.bank._rate_headers(token.client_id)

    def _transactions(self, environ, id):
        token = self._auth(environ, "ais")
        consent = self._bound_account_consent(token)
        self._require_permission(
            consent, "ReadTransactionsBasic", "ReadTransactionsDetail",
            "ReadTransactionsCredits", "ReadTransactionsDebits",
        )
        account = self._uk_account_or_404(id)
        txs = list(self.state.uk_transactions[account.account_id])
        if "ReadTransactionsDetail" not in consent.permissions:
            # Basic permissions see amounts, not merchant detail.
            txs = [
                {k: v for k, v in tx.items() if k != "MerchantDetails"}
                for tx in txs
            ]
        return 200, self._envelope(
            {"Transaction": txs}, f"{BASE}/aisp/accounts/{id}/transactions"
        ), self.bank._rate_headers(token.client_id)

    # -- domestic payment consents + payments -------------------------------
    def _validate_initiation(self, initiation: object) -> dict:
        if not isinstance(initiation, dict):
            raise uk_field_missing(
                "Data.Initiation object is required.", "Data.Initiation"
            )
        amount_obj = initiation.get("InstructedAmount") or {}
        amount = parse_amount(amount_obj.get("Amount"))
        if amount is None or amount <= 0:
            raise uk_field_invalid(
                "InstructedAmount.Amount must be a positive amount string "
                "with at most two decimal places.",
                "Data.Initiation.InstructedAmount.Amount",
            )
        if amount_obj.get("Currency") != "GBP":
            raise uk_field_invalid(
                "Domestic payments are GBP only.",
                "Data.Initiation.InstructedAmount.Currency",
            )
        creditor = initiation.get("CreditorAccount") or {}
        scheme = creditor.get("SchemeName")
        identification = str(creditor.get("Identification", ""))
        if scheme == "UK.OBIE.SortCodeAccountNumber":
            if not _SORT_CODE_ACCOUNT_RE.match(
                re.sub(r"[-\s]", "", identification)
            ):
                raise uk_field_invalid(
                    "Creditor identification must be 6-digit sort code + "
                    "8-digit account number.",
                    "Data.Initiation.CreditorAccount.Identification",
                )
        elif scheme == "UK.OBIE.IBAN":
            if not iban_is_valid(normalise_iban(identification)):
                raise uk_field_invalid(
                    "Creditor IBAN is not valid.",
                    "Data.Initiation.CreditorAccount.Identification",
                )
        else:
            raise uk_field_invalid(
                "CreditorAccount.SchemeName must be "
                "UK.OBIE.SortCodeAccountNumber or UK.OBIE.IBAN.",
                "Data.Initiation.CreditorAccount.SchemeName",
            )
        if not creditor.get("Name"):
            raise uk_field_missing(
                "CreditorAccount.Name is required.",
                "Data.Initiation.CreditorAccount.Name",
            )
        if not initiation.get("EndToEndIdentification"):
            raise uk_field_missing(
                "EndToEndIdentification is required.",
                "Data.Initiation.EndToEndIdentification",
            )
        return initiation

    def _payment_consent_view(self, consent: UkDomesticPaymentConsent) -> dict:
        return {
            "ConsentId": consent.consent_id,
            "Status": consent.status,
            "CreationDateTime": _iso(consent.created_at),
            "StatusUpdateDateTime": _iso(consent.created_at),
            "Initiation": consent.initiation,
        }

    def _create_payment_consent(self, environ):
        token = self._auth(environ, "pis")
        body = self.bank._body(environ)
        data = body.get("Data")
        if not isinstance(data, dict):
            raise uk_field_missing("Data object is required.", "Data")
        initiation = self._validate_initiation(data.get("Initiation"))
        consent = UkDomesticPaymentConsent(
            consent_id=self.state.new_id("urn:lilium:payment-consent"),
            client_id=token.client_id,
            initiation=initiation,
        )
        self.state.uk_payment_consents[consent.consent_id] = consent
        return 201, self._envelope(
            self._payment_consent_view(consent),
            f"{BASE}/pisp/domestic-payment-consents/{consent.consent_id}",
        ), self.bank._rate_headers(token.client_id)

    def _get_payment_consent(self, environ, id):
        token = self._auth(environ, "pis")
        consent = self._owned_payment_consent(token, id)
        return 200, self._envelope(
            self._payment_consent_view(consent),
            f"{BASE}/pisp/domestic-payment-consents/{id}",
        ), self.bank._rate_headers(token.client_id)

    def _authorise_payment_consent(self, environ, id):
        token = self._auth(environ, "pis")
        consent = self._owned_payment_consent(token, id)
        decision = self._decision(environ, self.bank)
        if consent.status != "AwaitingAuthorisation":
            raise uk_consent_status(
                f"Consent in status '{consent.status}' cannot be authorised."
            )
        if decision == "deny":
            consent.status = "Rejected"
            return 200, self._envelope(
                self._payment_consent_view(consent),
                f"{BASE}/pisp/domestic-payment-consents/{id}",
            ), self.bank._rate_headers(token.client_id)
        consent.status = "Authorised"
        bound = self._issue_bound_token(
            token.client_id, {"pis"}, consent.consent_id, "domestic-payment"
        )
        view = self._payment_consent_view(consent)
        view["AccessToken"] = bound.value
        view["TokenType"] = "Bearer"
        view["ExpiresIn"] = TOKEN_TTL_SECONDS
        return 200, self._envelope(
            view, f"{BASE}/pisp/domestic-payment-consents/{id}"
        ), self.bank._rate_headers(token.client_id)

    def _payment_view(self, payment: UkDomesticPayment) -> dict:
        return {
            "DomesticPaymentId": payment.payment_id,
            "ConsentId": payment.consent_id,
            "Status": payment.status,
            "CreationDateTime": _iso(payment.created_at),
            "StatusUpdateDateTime": _iso(payment.created_at),
            "Initiation": payment.initiation,
        }

    def _create_domestic_payment(self, environ):
        token = self._auth(environ, "pis")
        body = self.bank._body(environ)
        data = body.get("Data")
        if not isinstance(data, dict):
            raise uk_field_missing("Data object is required.", "Data")
        consent_id = data.get("ConsentId")
        if not consent_id:
            raise uk_field_missing("ConsentId is required.", "Data.ConsentId")
        consent = self._owned_payment_consent(token, consent_id)
        if (
            token.uk_consent_kind != "domestic-payment"
            or token.uk_consent_id != consent_id
        ):
            raise uk_consent_status(
                "Access token is not bound to this payment consent; "
                "complete PSU authorisation first."
            )
        # Idempotent replay before status checks: a consumed consent must
        # still return the original payment on a safe retry.
        idempotency_key = environ.get("HTTP_X_IDEMPOTENCY_KEY")
        fingerprint = hashlib.sha256(
            json.dumps(body, sort_keys=True).encode()
        ).hexdigest()
        if idempotency_key:
            existing = self.state.uk_idempotency.get(
                (token.client_id, idempotency_key)
            )
            if existing is not None:
                old_fingerprint, payment_id = existing
                if old_fingerprint != fingerprint:
                    raise UkApiError(
                        409, "UK.OBIE.Resource.IdempotencyConflict",
                        "x-idempotency-key was already used with a "
                        "different payment body.",
                    )
                payment = self.state.uk_payments[payment_id]
                return 201, self._envelope(
                    self._payment_view(payment),
                    f"{BASE}/pisp/domestic-payments/{payment_id}",
                ), self.bank._rate_headers(token.client_id)
        if consent.status != "Authorised":
            raise uk_consent_status(
                f"Consent status is '{consent.status}', not 'Authorised'."
            )
        initiation = self._validate_initiation(data.get("Initiation"))
        if initiation != consent.initiation:
            raise UkApiError(
                400, "UK.OBIE.Resource.ConsentMismatch",
                "Payment Initiation does not match the authorised "
                "consent Initiation.",
                "Data.Initiation",
            )
        amount = parse_amount(
            initiation["InstructedAmount"]["Amount"]
        ) or Decimal("0")
        debtor = self._debtor_account(initiation)
        status = "AcceptedSettlementCompleted"
        if debtor.balance < amount:
            status = "Rejected"
        else:
            debtor.balance -= amount
        payment = UkDomesticPayment(
            payment_id=self.state.new_id("urn:lilium:payment"),
            client_id=token.client_id,
            consent_id=consent_id,
            initiation=initiation,
            debtor_account_id=debtor.account_id,
            status=status,
        )
        self.state.uk_payments[payment.payment_id] = payment
        consent.status = "Consumed"
        if idempotency_key:
            self.state.uk_idempotency[(token.client_id, idempotency_key)] = (
                fingerprint, payment.payment_id,
            )
        return 201, self._envelope(
            self._payment_view(payment),
            f"{BASE}/pisp/domestic-payments/{payment.payment_id}",
        ), self.bank._rate_headers(token.client_id)

    def _debtor_account(self, initiation: dict):
        debtor = initiation.get("DebtorAccount") or {}
        identification = re.sub(
            r"[-\s]", "", str(debtor.get("Identification", ""))
        )
        if identification:
            for account in self.state.uk_accounts.values():
                if identification in (account.identification, account.iban):
                    return account
            raise UkApiError(
                422, "UK.OBIE.Resource.NotFound",
                "Debtor account is not held at this ASPSP.",
                "Data.Initiation.DebtorAccount.Identification",
            )
        # Default: Lily Luu's UK current account.
        return self.state.uk_accounts["uk-acc-current-001"]

    def _get_domestic_payment(self, environ, id):
        token = self._auth(environ, "pis")
        payment = self.state.uk_payments.get(id)
        if payment is None or payment.client_id != token.client_id:
            raise uk_not_found(f"Payment {id} is unknown.")
        return 200, self._envelope(
            self._payment_view(payment),
            f"{BASE}/pisp/domestic-payments/{id}",
        ), self.bank._rate_headers(token.client_id)
