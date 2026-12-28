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
what PSD2 exists to prevent, right? The frequency limit is enforced:
successful AIS data accesses (accounts, balances, transactions — each
page counts once) are counted per consent per UTC calendar day, and
exceeding the consented multiplicity returns 403 `ACCESS_EXCEEDED`
until the next day. Consent management calls and requests rejected
before data is served don't consume quota.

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
| `ACCESS_EXCEEDED` | Consent's `frequencyPerDay` AIS accesses for today used up (403) |
| `FORMAT_ERROR` | Malformed IBAN/amount/body (400) |
| `RESOURCE_UNKNOWN` | Account/payment/consent doesn't exist (404/422) |
| `IDEMPOTENCY_CONFLICT` | Key reused with a different body (409, extension) |

Assert on codes in tests. Messages change; codes are contract.

## Where this mock simplifies

SCA is a deterministic decision hook, not a redirect; TPP auth is
client-credentials, not mTLS/QWAC + signing; one currency, one payment
product. [ADR 0002](adr/0002-mock-vs-real-scope.md) lists every gap.

## Berlin Group vs UK Open Banking — same bank, two shapes

Lilium Bank speaks both. Lily Luu is the customer in both. Everything
else differs, which is exactly what a tester has to hold in their head:

| | Berlin Group (`/v1/`) | UK Open Banking (`/open-banking/v3.1/`) |
|---|---|---|
| Consent | One AIS consent resource; `access.accounts` IBAN scope, `validUntil`, `frequencyPerDay` | Account-access consent with a **Permissions array** (`ReadAccountsDetail`, `ReadBalances`, …) + `ExpirationDateTime` |
| Consent states | `received → valid / rejected / expired / terminatedByTpp` | `AwaitingAuthorisation → Authorised / Rejected / Revoked` |
| How data calls prove consent | `Consent-ID` header on every AIS call | Access token **bound to the consent** at authorisation; no consent header |
| Payments | Initiate SEPA transfer (`RCVD`) → SCA → `ACTC`/`RJCT` | **Domestic payment consent first**, PSU authorises it, then domestic payment whose Initiation must match the consent exactly; status `AcceptedSettlementCompleted` / `Rejected` |
| Account identity | IBAN (+ BIC `LILMDEFFXXX`) | Sort code + account number (`UK.OBIE.SortCodeAccountNumber`, 04-06-75 + 12345678), GB IBAN alongside |
| Currency | EUR | GBP |
| Envelope | Bare resource JSON, `_links` | `Data` / `Links` / `Meta` wrapper on everything |
| Errors | `tppMessages[]` with `code` (`CONSENT_INVALID`, …) | `Code` + `Errors[]` with `ErrorCode` (`UK.OBIE.Field.Invalid`, `UK.OBIE.Resource.InvalidConsentStatus`, …) and `Path` |
| Idempotency | `Idempotency-Key` header | `x-idempotency-key` header |
| Security profile | OAuth2 + (real world) mTLS/QWAC, signing | FAPI: `x-fapi-financial-id` required, `x-fapi-interaction-id` echoed; real world adds PAR/JAR, private_key_jwt or mTLS client auth, JARM |
| Scopes | `ais` / `pis` / `cbpii` | `accounts` / `payments` (mapped onto the same TPP roles here) |

UK flows in this mock:

**AIS (read):** token → `POST /aisp/account-access-consents` with
Permissions → PSU authorisation (hook) issues a consent-bound token →
`GET /aisp/accounts` → balances → transactions. Permissions are
enforced per endpoint: `ReadBalances` alone does not list accounts, and
basic permissions hide merchant detail and IBAN identification.

**PIS (pay):** token → `POST /pisp/domestic-payment-consents` with the
full Initiation (creditor sort code/account number, GBP amount,
end-to-end id) → PSU authorises → `POST /pisp/domestic-payments` with
the *same* Initiation. Change the amount after authorisation and you
get 400 `UK.OBIE.Resource.ConsentMismatch` — dynamic linking, enforced
by comparison. The consent is single-use; `x-idempotency-key` replay
still returns the original payment.

**FAPI notes:** real UK authorisation is a redirect flow — the TPP
builds a signed request object (JAR, often pushed via PAR), the PSU
authenticates at the ASPSP, and the TPP exchanges the code for a
consent-bound token, authenticating itself with private_key_jwt or mTLS
against the Open Banking directory. This mock keeps the deterministic
decision hook and issues the bound token directly (ADR 0003); the
header discipline and consent binding — the parts tests assert on — are
real.
