# 02 — Consent and SCA

> ✎ sticky note: consent is not a checkbox. It's a scoped, expiring,
> revocable object with a lifecycle — test every state of it.

## Lily says yes, precisely

Lily Luu's budgeting app wants their transactions. It doesn't ask Lily for
their password; it asks their *bank* for a consent:

```http
POST /v1/consents
Authorization: Bearer <tpp-token>

{
  "access": { "accounts": [{ "iban": "DE89370400440532013000" }] },
  "recurringIndicator": true,
  "validUntil": "2027-06-19T00:00:00+00:00",
  "frequencyPerDay": 4
}
```

Read that request like a contract, because it is one: *this* account
(not their savings), recurring access, until *this* date, at most four
unattended refreshes a day. The bank creates the consent in state
`received` — meaning "asked, not yet agreed" — and returns where to
send Lily to approve it:

```json
{
  "consentId": "consent-4255fc78-fb19-49f4-9abf-3ec6410138b5",
  "consentStatus": "received",
  "_links": {
    "scaRedirect": { "href": "/v1/consents/consent-…/authorisations" },
    "status": { "href": "/v1/consents/consent-…/status" }
  }
}
```

A `received` consent grants **nothing**. If the app calls
`GET /v1/accounts` now, it gets 403 `CONSENT_INVALID`. That refusal is
the single most important test in this chapter, because "data served
before the customer approved" is the headline nobody wants.

## The lifecycle

```
received ──SCA approve──▶ valid ──validUntil passes──▶ expired
    │                       │
    └──SCA deny──▶ rejected └──TPP deletes / PSU revokes──▶ terminatedByTpp
```

Only `valid` serves data. Every other state must refuse, and each
refusal is a test: unapproved, denied, expired, revoked, and — the
sneaky one — *someone else's* consent. If TPP-B presents TPP-A's
consent ID, the mock returns the same `CONSENT_INVALID` as if it didn't
exist. Existence is information; don't leak it (chapter 05).

## SCA: proving it's really Lily

Strong customer authentication means two independent factors from:
**knowledge** (password/PIN), **possession** (phone, card reader),
**inherence** (fingerprint, face). For payments, SCA is also
*dynamically linked*: the approval is bound to that amount and that
payee, so a intercepted approval can't be replayed for a different
payment.

How Lily actually experiences it depends on the bank's chosen approach:

- **Redirect** — the app sends Lily to their bank's app/website, they
  approve there, they're sent back. Most common; the mock's
  `scaRedirect` link models this.
- **Decoupled** — Lily approves in their bank app on another device
  ("approve this request?" push notification) while the TPP waits.
- **Embedded** — credentials entered inside the TPP's interface. Largely
  fallen out of favour; it blurs exactly the trust boundary PSD2 built.

In the mock, SCA is a deterministic decision hook — the test states
`approve` or `deny` — because a test double's job is to make both
branches reachable on demand. Real SCA can't be told to deny on cue;
that's precisely why you test against a mock and verify against a
sandbox.

```http
POST /v1/consents/consent-…/authorisations
{ "decision": "approve" }

200 OK
{ "consentId": "consent-…", "consentStatus": "valid", "scaStatus": "finalised" }
```

## The UK version of the same story

Cross the Channel and consent changes shape, not meaning. A UK
account-access consent carries a **Permissions array** — Lily's app
asks for `ReadAccountsDetail`, `ReadBalances`,
`ReadTransactionsDetail`, each permission a separate yes — plus an
`ExpirationDateTime`. States read differently too:
`AwaitingAuthorisation → Authorised / Rejected / Revoked`. And instead
of presenting a `Consent-ID` header on every call, the access token
itself is **bound to the consent** when Lily authorises (real flow:
redirect SCA under the FAPI security profile, authorisation code,
token exchange). No bound token, no data — the mock enforces exactly
that, and enforces permissions per endpoint: a consent with only
`ReadBalances` cannot list accounts, and basic permissions hide
merchant detail. For payments, the UK splits what Berlin joins: a
**domestic payment consent** is authorised first, then the domestic
payment must repeat its Initiation field for field. Change the amount
after Lily approved and the bank refuses with
`UK.OBIE.Resource.ConsentMismatch` — dynamic linking you can test.

## Expiry, renewal, revocation — the 180-day story

AIS consent doesn't last forever. Under the current rules, Lily must
re-authenticate at least every 180 days for account access to continue
(it was 90; the industry lobbied, regulators relented, testers updated
their boundary tests). So one morning the budgeting app's refresh
starts failing with consent errors, and Lily gets a "reconnect your
bank" prompt. If the app handles it well, it's thirty seconds of
tapping. If it handles it badly, it shows them a stale balance labelled
as current — a trust-destroying bug that no endpoint test catches,
because the API behaved perfectly; the *client* ignored the refusal.

Revocation is the mirror: Lily can kill a consent from their bank app at
any time, and the TPP can delete it (`DELETE /v1/consents/{id}` →
`terminatedByTpp`). The test that matters: revoke, then immediately
call `GET /v1/accounts` and demand a refusal. Any grace period is a
finding.

## Exemptions: when SCA is skipped, on purpose

PSD2 allows SCA exemptions — low-value payments, trusted beneficiaries,
recurring payments of the same amount to the same payee, and
transaction-risk-analysis-based exemptions where the bank's fraud
monitoring vouches for the payment. Exemptions are where testers earn
their money: each one is a rule with boundaries (amount thresholds,
counters, first-payment-always-SCA), and each boundary is a test case.
The mock doesn't implement exemptions — it says so in ADR 0002 — but
when you meet them in a real system, test the edges, not the middle.

## What goes wrong in real life

- **The abandoned redirect.** Lily starts SCA, gets a phone call,
  never finishes. Consent stuck in `received`; app spins forever.
  Test timeouts and status polling behaviour.
- **Double authorisation.** Lily double-taps approve, or the app
  retries the authorisation call. Authorising twice must not create two valid consents or crash: the
  mock refuses a second consent authorisation, and a second payment
  authorisation gets 409.
- **Scope creep.** Consent was for the current account; the app asks
  for the savings account too. Refused — consent scope is exact, and
  chapter 03 tests it.
- **The 180-day cliff.** Every consent created at launch expires the
  same week. Support tickets, churn, and a very educational graph.

## Try it ✎

Against the mock (or the Sushi Labs demo), walk the lifecycle:

1. Create a consent. Immediately call `GET /v1/accounts` with it.
2. Deny SCA. Call accounts again.
3. Create a second consent, approve it, call accounts. Then delete the
   consent and call accounts once more.

<details>
<summary>Answer: the four outcomes</summary>

403 `CONSENT_INVALID`; consent `rejected` and still 403; 200 with the
accounts; consent `terminatedByTpp` and 403 again. Four calls, one
lesson: data flows in exactly one state. If any other state served
data, you'd have found the kind of defect that ends up in a regulator's
report. The suite encodes this as `test_unapproved`, `test_sca_denied`
and `test_revoked` — go read them, they're short.

</details>

Previous: [PSD2 and Open Banking](01-psd2-and-open-banking.md) ·
Next: [AIS: accounts and transactions](03-ais-accounts-and-transactions.md)
— reading the money.
