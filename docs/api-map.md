# API map — PSD2 / Open Banking, explained plainly

New to this world? Start here. Four actors, three services, one idea:
**the customer owns the data; the bank guards it; third parties ask.**

## The actors

- **PSU** (payment service user) — the customer. You, with a bank account.
- **ASPSP** — the bank holding the account ("account servicing payment
  service provider"). In BankApiScope, **Lilium Bank** plays this role — a fictional bank
  (sample BIC `LILMDEFFXXX`) seeded with Lily Luu's accounts.
- **TPP** (third-party provider) — the app asking for access. Roles:
  - **AISP** — account information: read balances/transactions (budgeting apps).
  - **PISP** — payment initiation: start a payment from the customer's account.
  - **CBPII** — confirmation of funds: "is there enough money?" yes/no only.
- **SCA** (strong customer authentication) — the customer proving it's
  really them, usually in the bank's own app/redirect. No SCA, no access.

## Consent is the whole game

Nothing flows without consent, and consent has a lifecycle:

```
received ──SCA approve──▶ valid ──expiry──▶ expired
    │                       │
    └──SCA deny──▶ rejected └──TPP deletes──▶ terminatedByTpp
```

Only `valid` consents serve data. A consent is scoped (which accounts),
time-boxed (`validUntil`), and frequency-limited (`frequencyPerDay`) —
because "the customer said yes once, forever, to everything" is exactly
what PSD2 exists to prevent, right?

## The flows in this mock

**AIS (read):** token → create consent → PSU approves via SCA →
`GET /v1/accounts` with `Consent-ID` header → balances → paginated
transactions.

**PIS (pay):** token → initiate SEPA credit transfer (status `RCVD`) →
PSU approves via SCA → `ACTC` (accepted, technical validation passed) or
`RJCT` (rejected: SCA denied, insufficient funds, ...). Retrying with the
same `Idempotency-Key` returns the original payment instead of paying
twice — the single most important safety property in payment APIs.

**CBPII (check):** token → `POST /v1/funds-confirmations` → a boolean.
No balance leaks; the answer is yes or no.

## Errors you will meet

Berlin-Group-style `tppMessages` with stable codes. The ones that matter:

| Code | Meaning |
|---|---|
| `UNAUTHORISED` | No/expired/bad token (401) |
| `SERVICE_BLOCKED` | Token scope doesn't cover this service (403) |
| `CONSENT_INVALID` | Consent missing, unapproved, revoked, expired, or not yours (403) |
| `FORMAT_ERROR` | Malformed IBAN/amount/body (400) |
| `RESOURCE_UNKNOWN` | Account/payment/consent doesn't exist (404/422) |
| `IDEMPOTENCY_CONFLICT` | Key reused with a different body (409, extension) |

Assert on codes in tests. Messages change; codes are contract.

## Where this mock simplifies

SCA is a deterministic decision hook, not a redirect; TPP auth is
client-credentials, not mTLS/QWAC + signing; one currency, one payment
product. [ADR 0002](adr/0002-mock-vs-real-scope.md) lists every gap.
