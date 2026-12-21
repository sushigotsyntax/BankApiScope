# Learning notes — testing banking APIs, PSD2 and Open Banking

BankApiScope has two halves. The first is a tool: a mock ASPSP — **Lilium Bank**, a fictional bank (sample BIC
`LILMDEFFXXX`) —
plus a pytest framework that exercises consent, SCA, AIS and PIS flows
end to end. This folder is the second half: the notes behind the tool —
what PSD2 and Open Banking actually are, why consent is the whole game,
how payment initiation really behaves when things go wrong, and how I
test all of it.

## Who this is for

- **New testers and QAs** moving into banking or fintech who keep
  hearing "consent", "SCA", "AIS", "PIS" in meetings and want the *why*
  underneath the acronyms.
- **Developers and analysts** integrating with bank APIs who want to
  know which sequences break in production (hint: rarely the happy path).
- **Future me**, when I need to explain a decision instead of just
  remembering that I made one.

Every example runs against Lilium Bank, the mock bank in this repo,
with its seeded synthetic customer ("Lily Luu", who banks with Lilium:
two EUR accounts, BIC `LILMDEFFXXX`) and seeded TPPs. Lilium Bank is
fictional — nothing here touches a real bank, a real account, or real
money. The
mock is Berlin Group NextGenPSD2-*flavoured* — inspired by the standard,
deliberately not a conformance implementation — and each chapter says
where the mock simplifies reality.

## Reading order

| # | Chapter | What you'll get |
|---|---|---|
| 00 | [How I test APIs](00-how-i-test-apis.md) | My consent-first mindset, in first person — read this first |
| 01 | [PSD2 and Open Banking](01-psd2-and-open-banking.md) | XS2A, ASPSP/TPP/AISP/PISP, Berlin Group vs UK vs STET |
| 02 | [Consent and SCA](02-consent-and-sca.md) | Consent lifecycle, scopes, expiry, SCA factors and approaches |
| 03 | [AIS: accounts and transactions](03-ais-accounts-and-transactions.md) | Balances, pagination, booking dates, what to verify |
| 04 | [PIS: payment initiation](04-pis-payment-initiation.md) | RCVD/ACTC/RJCT, funds confirmation, idempotency |
| 05 | [Errors and negative testing](05-errors-and-negative-testing.md) | `tppMessages`, status codes, the negative matrix |
| 06 | [Contract and security testing](06-contract-and-security-testing.md) | OpenAPI contracts, tokens, mTLS/QWAC, sensitive data |

Copy-paste starting points and practice live in
[templates and exercises](templates.md): an API test-case template, a
consent-flow checklist, a defect-report template for API bugs, and
exercises against the mock with collapsed answers.

## How this connects to the tool

- The chapters use the mock's real request/response shapes — if a JSON
  block is shown, the mock actually returns that.
- Chapter 05's negative matrix is the same matrix the test suite runs
  (`tests/test_negative_security.py`); chapter 06's contract checks are
  the ones in `tests/test_idempotency_contract.py`.
- Test runs emit JUnit XML that **QAlytics** (my sibling product) can
  ingest as release evidence. Testing the API is half the job; proving
  what you tested is the other half.

One rule runs through both halves: **test sequences and refusals, not
just endpoints.** A 200 on `GET /v1/accounts` proves little. "Denied SCA
grants nothing, revoked consent grants nothing, another TPP's consent
grants nothing" — that proves the bank is doing its job.

## A note on sources

PSD2, the SCA regulatory technical standards, Berlin Group NextGenPSD2
and UK Open Banking concepts are described in my own words with my own
examples. Where a definition matters, I say what I mean by it in this
repo, because teams argue about words like "consent" and "authorised"
precisely when nobody wrote the definition down.
