"""In-memory state for the mock ASPSP, with seeded synthetic data.

The mock bank is **Lilium Bank**, Manvi's fictional bank.  Its sample BIC
``LILMDEFFXXX`` is invented too (LILM = Lilium, DE = Germany, matching the
seeded DE IBANs, FF = Frankfurt, XXX = head office); no real bank was
found with it.  Everything here is fictional: invented customers, invented
IBANs that happen to pass mod-97, invented balances.  State lives in one
object so tests can reset it deterministically (POST /test/reset).
"""

from __future__ import annotations

import copy
import threading
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# The mock ASPSP's identity. Fictional/synthetic — see module docstring.
BANK_NAME = "Lilium Bank"
BANK_BIC = "LILMDEFFXXX"


@dataclass
class TppClient:
    client_id: str
    client_secret: str  # synthetic, documented in README; not a real secret
    name: str
    roles: set[str]  # subset of {"ais", "pis", "cbpii"}


@dataclass
class Token:
    value: str
    client_id: str
    scopes: set[str]
    expires_at: datetime
    # UK Open Banking binds the PSU-authorised access token to one consent
    # (real flow: authorisation-code grant after redirect SCA; here the
    # deterministic authorisation hook issues the bound token). Berlin
    # Group tokens leave these None and present Consent-ID per request.
    uk_consent_id: str | None = None
    uk_consent_kind: str | None = None  # "account-access" | "domestic-payment"


@dataclass
class Consent:
    consent_id: str
    client_id: str
    access_accounts: list[str]  # IBANs, or ["*"] for allAccounts
    recurring: bool
    valid_until: datetime
    frequency_per_day: int
    status: str = "received"  # received | valid | rejected | expired | terminatedByTpp
    created_at: datetime = field(default_factory=utcnow)
    # Daily AIS access accounting for frequency_per_day enforcement:
    # successful AIS data accesses counted per UTC calendar day.
    access_day: date | None = None
    accesses_today: int = 0


@dataclass
class Payment:
    payment_id: str
    client_id: str
    debtor_iban: str
    creditor_iban: str
    creditor_name: str
    amount: Decimal
    currency: str
    remittance: str
    status: str = "RCVD"  # RCVD | ACCP | ACTC | RJCT
    created_at: datetime = field(default_factory=utcnow)


@dataclass
class Account:
    account_id: str
    iban: str
    currency: str
    owner_name: str
    product: str
    balance: Decimal
    bic: str = BANK_BIC  # every seeded account is held at Lilium Bank


# Seeded TPPs. Secrets are synthetic and printed in the README on purpose:
# this is a test double, and hiding them would only slow tests down.
SEEDED_TPPS = [
    TppClient("tpp-ais-demo", "ais-demo-secret", "Demo AISP", {"ais"}),
    TppClient("tpp-pis-demo", "pis-demo-secret", "Demo PISP", {"pis", "cbpii"}),
    TppClient(
        "tpp-full-demo", "full-demo-secret", "Demo AISP+PISP", {"ais", "pis", "cbpii"}
    ),
]

SEEDED_ACCOUNTS = [
    Account(
        account_id="acc-current-001",
        iban="DE89370400440532013000",
        currency="EUR",
        owner_name="Lily Luu",
        product="Current account",
        balance=Decimal("4250.75"),
    ),
    Account(
        account_id="acc-savings-002",
        iban="DE27100777770209299700",
        currency="EUR",
        owner_name="Lily Luu",
        product="Savings account",
        balance=Decimal("12800.00"),
    ),
]


# --- UK Open Banking flavour -------------------------------------------
# Same fictional Lilium Bank, UK branch: GBP accounts identified the UK
# way (sort code + account number) with a GB IBAN alongside. Sort code
# 04-06-75 and the account numbers are invented; the IBANs pass mod-97
# and embed LILM, matching the fictional BIC LILMDEFFXXX.
UK_SORT_CODE = "040675"  # displayed 04-06-75


@dataclass
class UkAccount:
    account_id: str
    sort_code: str
    account_number: str
    iban: str
    currency: str
    owner_name: str
    nickname: str
    account_sub_type: str  # CurrentAccount | Savings
    balance: Decimal

    @property
    def identification(self) -> str:
        """UK.OBIE.SortCodeAccountNumber identification: sort+number."""
        return self.sort_code + self.account_number


@dataclass
class UkAccountAccessConsent:
    consent_id: str
    client_id: str
    permissions: list[str]
    expiration: datetime | None
    transaction_from: datetime | None = None
    transaction_to: datetime | None = None
    # AwaitingAuthorisation | Authorised | Rejected | Revoked
    status: str = "AwaitingAuthorisation"
    created_at: datetime = field(default_factory=utcnow)


@dataclass
class UkDomesticPaymentConsent:
    consent_id: str
    client_id: str
    initiation: dict  # stored verbatim; payment must match it exactly
    status: str = "AwaitingAuthorisation"  # | Authorised | Rejected | Consumed
    created_at: datetime = field(default_factory=utcnow)


@dataclass
class UkDomesticPayment:
    payment_id: str
    client_id: str
    consent_id: str
    initiation: dict
    debtor_account_id: str
    # Pending | AcceptedSettlementInProcess |
    # AcceptedSettlementCompleted | Rejected
    status: str = "AcceptedSettlementCompleted"
    created_at: datetime = field(default_factory=utcnow)


SEEDED_UK_ACCOUNTS = [
    UkAccount(
        account_id="uk-acc-current-001",
        sort_code=UK_SORT_CODE,
        account_number="12345678",
        iban="GB26LILM04067512345678",
        currency="GBP",
        owner_name="Lily Luu",
        nickname="Lily's current account",
        account_sub_type="CurrentAccount",
        balance=Decimal("3210.40"),
    ),
    UkAccount(
        account_id="uk-acc-savings-002",
        sort_code=UK_SORT_CODE,
        account_number="87654321",
        iban="GB65LILM04067587654321",
        currency="GBP",
        owner_name="Lily Luu",
        nickname="Lily's savings",
        account_sub_type="Savings",
        balance=Decimal("9400.00"),
    ),
]


def _seed_uk_transactions(account_id: str) -> list[dict]:
    """12 deterministic synthetic GBP transactions, newest first."""
    counterparties = [
        ("Lilium Grocers", "-38.20", "Debit"),
        ("Employer Payroll", "2600.00", "Credit"),
        ("City Transport", "-24.50", "Debit"),
        ("Bookshop Nine Lives", "-16.99", "Debit"),
    ]
    txs = []
    base = datetime(2026, 12, 20, 9, 30, tzinfo=timezone.utc)
    for i in range(12):
        name, amount, indicator = counterparties[i % len(counterparties)]
        when = base - timedelta(days=i)
        txs.append(
            {
                "AccountId": account_id,
                "TransactionId": f"uk-tx-{account_id}-{i + 1:03d}",
                "Amount": {"Amount": amount.lstrip("-"), "Currency": "GBP"},
                "CreditDebitIndicator": indicator,
                "Status": "Booked",
                "BookingDateTime": when.isoformat().replace("+00:00", "Z"),
                "ValueDateTime": when.isoformat().replace("+00:00", "Z"),
                "TransactionInformation": f"Synthetic entry {i + 1}",
                "MerchantDetails": {"MerchantName": name},
            }
        )
    return txs


def _seed_transactions(account_id: str) -> list[dict]:
    """25 deterministic synthetic transactions, newest first."""
    counterparties = [
        ("Lilium Grocers", "-42.10"),
        ("Employer Payroll", "3100.00"),
        ("City Transport", "-29.00"),
        ("Bookshop Nine Lives", "-18.50"),
        ("Utility Co", "-86.40"),
    ]
    txs = []
    base = datetime(2026, 12, 20, tzinfo=timezone.utc)
    for i in range(25):
        name, amount = counterparties[i % len(counterparties)]
        day = base - timedelta(days=i)
        txs.append(
            {
                "transactionId": f"tx-{account_id}-{i + 1:03d}",
                "bookingDate": day.date().isoformat(),
                "valueDate": day.date().isoformat(),
                "transactionAmount": {"currency": "EUR", "amount": amount},
                "creditorName" if amount.startswith("-") else "debtorName": name,
                "remittanceInformationUnstructured": f"Synthetic entry {i + 1}",
            }
        )
    return txs


class BankState:
    """All mutable mock-bank state. One lock; this is a test double."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self.lock:
            # Deep copies of the seed, never the seed objects
            # themselves: payment debits mutate account balances in
            # place, so aliasing SEEDED_ACCOUNTS would let a debit
            # rewrite the seed and survive every reset (and leak into
            # fresh BankState instances).  Same for TPP role sets.
            self.tpps = {t.client_id: copy.deepcopy(t) for t in SEEDED_TPPS}
            self.accounts = {
                a.account_id: copy.deepcopy(a) for a in SEEDED_ACCOUNTS
            }
            self.transactions = {
                a.account_id: _seed_transactions(a.account_id)
                for a in SEEDED_ACCOUNTS
            }
            # All runtime state cleared.  Clearing consents also
            # clears their frequencyPerDay daily access counters,
            # which live on the Consent objects.
            self.tokens: dict[str, Token] = {}
            self.consents: dict[str, Consent] = {}
            self.payments: dict[str, Payment] = {}
            # (client_id, idempotency_key) -> (body_fingerprint, payment_id)
            self.idempotency: dict[tuple[str, str], tuple[str, str]] = {}
            # UK Open Banking state (separate resources, same bank).
            # Deep copies, like the EU accounts above, so payment
            # debits don't mutate the seed list.
            self.uk_accounts = {
                a.account_id: copy.deepcopy(a) for a in SEEDED_UK_ACCOUNTS
            }
            self.uk_transactions = {
                a.account_id: _seed_uk_transactions(a.account_id)
                for a in SEEDED_UK_ACCOUNTS
            }
            self.uk_account_consents: dict[str, UkAccountAccessConsent] = {}
            self.uk_payment_consents: dict[str, UkDomesticPaymentConsent] = {}
            self.uk_payments: dict[str, UkDomesticPayment] = {}
            self.uk_idempotency: dict[tuple[str, str], tuple[str, str]] = {}
            self.request_counts: dict[str, int] = {}

    def new_id(self, prefix: str) -> str:
        return f"{prefix}-{uuid.uuid4()}"
