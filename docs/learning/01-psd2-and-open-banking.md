# 01 — PSD2 and Open Banking

> ✎ sticky note: the customer owns the data; the bank guards it;
> third parties ask. Everything else is plumbing.

## A budgeting app walks into a bank

Meet Lily Luu. They bank with **Lilium Bank** (fictional, sample BIC
`LILMDEFFXXX` — the mock bank in this repo) and have a budgeting app
that promises to show their money in one place. Before Open Banking, that app had
two options, both bad: ask Lily for their bank passwords and scrape the
website pretending to be them (screen scraping), or don't exist.

PSD2 — the EU's second Payment Services Directive — changed the deal.
It says: if Lily consents, their bank *must* give a licensed third party
access to their account data and payment initiation, through a dedicated
interface, with strong customer authentication. That access right is
called **XS2A** (access to account). The bank doesn't get to say "we'd
rather they used our app." The customer's consent is the key, and the
bank is the lock-keeper, not the owner.

That's the whole idea. Everything in this repo — consent lifecycles,
SCA, scopes, error codes — is plumbing built to make that one idea
safe.

## The actors

| Role | Who | In Lily's story |
|---|---|---|
| **PSU** | Payment service user — the customer | Lily |
| **ASPSP** | Account servicing PSP — the bank holding the account | Lilium Bank |
| **TPP** | Third-party provider — the app asking for access | The budgeting app |
| **AISP** | Account information service provider (reads) | The budgeting app, reading balances |
| **PISP** | Payment initiation service provider (pays) | An app Lily uses to pay their landlord |
| **CBPII** | Card-based payment instrument issuer (funds check) | A card issuer asking "is there enough money?" — yes/no only |

One TPP can hold several roles, but the roles are licensed and scoped
separately — an AISP licence does not let you initiate payments. In
this mock that's literal: three seeded TPPs (`tpp-ais-demo`,
`tpp-pis-demo`, `tpp-full-demo`) with different role scopes, and a token
that tries to exceed its scope gets 403 `SERVICE_BLOCKED`. Try it in
chapter 05.

```
        Lily (PSU)
          │  consents + SCA
          ▼
   ┌─────────────┐   AIS: read accounts/txs    ┌──────────────┐
   │ Budgeting   │ ──────────────────────────▶ │ Bank (ASPSP) │
   │ app (AISP)  │ ◀────────────────────────── │  mock here   │
   └─────────────┘   balances, transactions    └──────────────┘
   ┌─────────────┐   PIS: initiate payment           ▲
   │ Pay app     │ ──────────────────────────────────┘
   │ (PISP)      │   RCVD → SCA → ACTC/RJCT
   └─────────────┘
```

## Why there are three standards, not one

PSD2 is a directive: it states the *right* of access and the security
requirements, but deliberately doesn't dictate one API. So the market
built several:

- **Berlin Group NextGenPSD2** — the most widely adopted in the EU,
  built by a European standards initiative. Consent resource, `Consent-ID`
  header, `tppMessages` errors, `_links` for SCA redirect. This mock is
  flavoured after it.
- **UK Open Banking** — mandated by the UK competition authority, with
  its own detailed specification: consent is an "account access consent"
  with permissions arrays, errors look different, and the directory/
  trust framework is centralised. Same idea, different shapes — code
  written for Berlin Group does not just work against a UK bank. This
  mock now speaks both: Lilium Bank's UK flavour lives under
  `/open-banking/v3.1/`, with Lily Luu's GBP accounts identified by
  sort code + account number (04-06-75, 12345678) and a GB IBAN
  alongside. The comparison table in `docs/api-map.md` is the cheat
  sheet; chapter 02 walks the consent differences.
- **STET** — the French standard, another flavour again.

In practice this means a TPP integrating across Europe maintains
adapters per standard *and* per bank, because every ASPSP interprets
optionality slightly differently: which fields are mandatory, which SCA
approach is supported, how errors are phrased. As a tester, "works
against the standard" is never the claim to verify — "works against
*this bank's implementation* of the standard" is. That's also why this
mock is honest about being "flavoured, not conformant": a test double
that pretended to be the standard would teach you the wrong thing.

## The three services, in real life

**AIS (read).** Lily's budgeting app creates a consent, Lily approves
it in their bank app, the app reads accounts, balances and transactions.
It refreshes a few times a day when Lily isn't looking — PSD2 allows
limited unattended access (the mock's `frequencyPerDay: 4` mirrors the
real rule of thumb) — and after 180 days Lily must re-authenticate.
Chapter 03.

**PIS (pay).** Lily pays their landlord through a PISP instead of their
bank app. The PISP initiates, Lily authenticates in their bank app, the
bank executes. The PISP never touches the money; it carries the
instruction. Chapter 04.

**CBPII (check).** A card issuer asks the bank one question: "would a
payment of €X succeed?" The bank answers a boolean. No balance leaks.
In the mock:

```http
POST /v1/funds-confirmations
{ "account": { "iban": "DE89370400440532013000" },
  "instructedAmount": { "currency": "EUR", "amount": "100.00" } }

200 OK
{ "fundsAvailable": true }
```

## What goes wrong in real life

- **"PSD2-compliant" marketing, unusable API.** Early dedicated
  interfaces were sometimes so unreliable that TPPs fell back to screen
  scraping, and regulators had to set availability requirements. Test
  the boring stuff: uptime, response times, error rates under load.
- **Per-bank drift.** A field that's optional in the standard is
  mandatory at Bank A and forbidden at Bank B. Integration tests per
  ASPSP are not paranoia; they're the job.
- **Consent confusion.** Lily approves access in their bank app but the
  TPP never gets the callback, so they have a live consent and a broken
  app. Sequence testing, chapter 02.

## Try it ✎

Start the mock and ask it who it is:

```bash
bankapiscope serve   # http://127.0.0.1:8765
curl http://127.0.0.1:8765/health
```

Then get a token as the AIS-only TPP and try to initiate a payment
with it (the client example in chapter 05 shows how).

<details>
<summary>Answer: what should happen, and why it matters</summary>

403 with code `SERVICE_BLOCKED`. The TPP is authenticated — the bank
knows exactly who it is — but its licence scope is account information,
not payment initiation. Authentication ("who are you?") and
authorisation ("what may you do?") are different questions, and PSD2
scopes the second one by role. A test suite that only checks "valid
token gets 200" would never notice if this wall fell down.

</details>

Previous: [How I test APIs](00-how-i-test-apis.md) ·
Next: [Consent and SCA](02-consent-and-sca.md) — the lifecycle at the
centre of everything.
