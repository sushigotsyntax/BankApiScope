"""In-memory state for the mock ASPSP, with seeded synthetic data.

The mock bank is **Lilium Bank**, Manvi's fictional bank.  Its sample BIC
``LILMDEFFXXX`` is invented too (LILM = Lilium, DE = Germany, matching the
seeded DE IBANs, FF = Frankfurt, XXX = head office); no real bank was
found with it.  Everything here is fictional: invented customers, invented
IBANs that happen to pass mod-97, invented balances.  State lives in one
object so tests can reset it deterministically (POST /test/reset).
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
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
            self.tpps = {t.client_id: t for t in SEEDED_TPPS}
            self.accounts = {a.account_id: a for a in SEEDED_ACCOUNTS}
            self.transactions = {
                a.account_id: _seed_transactions(a.account_id)
                for a in SEEDED_ACCOUNTS
            }
            self.tokens: dict[str, Token] = {}
            self.consents: dict[str, Consent] = {}
            self.payments: dict[str, Payment] = {}
            # (client_id, idempotency_key) -> (body_fingerprint, payment_id)
            self.idempotency: dict[tuple[str, str], tuple[str, str]] = {}
            self.request_counts: dict[str, int] = {}

    def new_id(self, prefix: str) -> str:
        return f"{prefix}-{uuid.uuid4()}"
