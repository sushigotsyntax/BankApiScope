# 04 — PIS: payment initiation

> ✎ sticky note: initiating a payment is easy. Initiating it exactly
> once, for the right amount, with proof — that's the job.

## Lily pays their landlord

Lily Luu's rent is due. Instead of their bank app, they use a payment app
(a PISP) that their landlord's platform embeds. They enter the amount,
the app initiates, and they're redirected to their bank to approve with
SCA. The PISP never holds their money — it carries the instruction to
the bank, and the bank moves the money. That distinction is the whole
regulatory point: initiation is a messaging service, execution stays
with the account-holding bank.

```http
POST /v1/payments/sepa-credit-transfers
Authorization: Bearer <pis-token>
Idempotency-Key: rent-2026-12-lily-001

{
  "debtorAccount":   { "iban": "DE89370400440532013000" },
  "creditorAccount": { "iban": "DE27100777770209299700" },
  "creditorName": "Lily Luu",
  "instructedAmount": { "currency": "EUR", "amount": "25.00" },
  "remittanceInformationUnstructured": "Rent share"
}
```

```json
{
  "paymentId": "payment-310147ce-eccb-4805-ab00-52219c48b5e7",
  "transactionStatus": "RCVD",
  "debtorAccount":   { "iban": "DE89370400440532013000" },
  "creditorAccount": { "iban": "DE27100777770209299700" },
  "creditorName": "Lily Luu",
  "instructedAmount": { "currency": "EUR", "amount": "25.00" },
  "_links": {
    "scaRedirect": { "href": "/v1/payments/sepa-credit-transfers/payment-…/authorisations" },
    "status":      { "href": "/v1/payments/sepa-credit-transfers/payment-…/status" }
  }
}
```

## The status lifecycle

Payment statuses borrow ISO 20022 codes (my sibling product MXscope
lives in that world; the vocabulary overlaps on purpose):

```
RCVD ──SCA approve + funds ok──▶ ACTC ──▶ (execution, settlement…)
  │
  ├──SCA deny───────────────▶ RJCT
  └──insufficient funds─────▶ RJCT
```

- **RCVD** — received. The bank has the instruction; Lily hasn't
  approved yet. No money has moved. An app that shows "paid!" at RCVD
  is lying to its user.
- **ACTC** — accepted, technical validation passed, SCA done, debtor
  debited in the mock. (Real life continues: clearing, settlement,
  possibly **ACSC** when settlement completes — the mock stops at ACTC
  and says so.)
- **RJCT** — rejected. SCA denied, insufficient funds, invalid details.
  The status endpoint is how the PISP learns; webhooks exist in some
  standards, polling is the baseline.

Order of checks matters and is testable: format validation (IBAN
checksum, amount shape) happens *before* SCA — never make Lily
authenticate for a payment that was always going to be rejected — while
funds are checked at execution, because the balance can change between
initiation and approval. Initiate a payment bigger than the balance,
approve SCA, and the mock answers `RJCT`. That ordering is a
requirement, not an implementation detail.

## Idempotency: the retry that must not double-pay

Now the classic. Lily taps pay. The request reaches the bank, the
payment is created — and the response is lost to a network timeout.
The app doesn't know if it worked. Every instinct says retry. Without
protection, the retry creates a second payment and rent leaves twice.

The protection is the `Idempotency-Key` header: a client-generated
unique ID for *this intention to pay*. Same key + same body → the bank
returns the original payment, no new debit. Same key + *different*
body → 409 `IDEMPOTENCY_CONFLICT`, because reusing a key for a
different payment is either a bug or an attack, and both deserve a
loud refusal.

```
app ──POST pay (key=K)──▶ bank creates payment P1
app ◀── ✂ timeout
app ──POST pay (key=K)──▶ bank: "seen K" ──▶ returns P1, no new debit
app ──POST pay (key=K, amount changed)──▶ 409 IDEMPOTENCY_CONFLICT
```

Tester details that matter: how long does the bank remember keys
(hours? days?)? Is the key scoped per TPP (it must be — the mock keys
on `(client_id, key)`)? Does replay return the *current* status of the
original payment, which may have moved to ACTC since? All three are
test cases, and the suite covers replay and conflict directly.

## Confirmation of funds: yes/no, nothing more

Before initiating, a PISP (or card issuer) may ask: "would €100
succeed from this account?" The answer is a boolean —
`{ "fundsAvailable": true }` — never the balance. It's a privacy
design: the asker learns the minimum needed. Test both branches, and
test that an unknown IBAN doesn't get a distinguishable answer that
leaks whether the account exists (chapter 05 again — it keeps coming
back because it keeps mattering).

## What goes wrong in real life

- **The double debit.** Retry without idempotency, or a key generated
  per-attempt instead of per-intention. The single most expensive
  class of payment API bug; chapter and verse above.
- **"Paid" at RCVD.** App shows success on initiation; SCA is then
  denied; landlord never receives rent; Lily has a screenshot saying
  otherwise.
- **Amount as float.** `25.0` accepted somewhere, `25.005` rounded
  somewhere else, reconciliation breaks by a cent. Amounts are
  strings; reject anything else with `FORMAT_ERROR`.
- **Creditor name mismatch.** SEPA doesn't verify the name against the
  IBAN the way Confirmation of Payee does in the UK; a typo'd IBAN
  with a valid checksum pays a stranger. Know which checks your scheme
  does and doesn't do.

## Try it ✎

Initiate the €25 payment above twice with the same idempotency key,
then a third time with the same key but amount `26.00`. Approve SCA on
the original and check the debtor balance (chapter 03).

<details>
<summary>Answer: what must hold</summary>

Both first calls return the same `paymentId` in `RCVD`; the third is
409 `IDEMPOTENCY_CONFLICT`. After SCA approval the payment is `ACTC`
and the current-account balance has dropped by exactly €25.00 — once,
not twice. If the balance dropped €50, you've reproduced the double
debit; if the third call succeeded, the conflict check is missing.
Suite: `test_idempotent_replay`, `test_idempotency_conflict`,
`test_payment_sca_approve`.

</details>

Previous: [AIS: accounts and transactions](03-ais-accounts-and-transactions.md) ·
Next: [Errors and negative testing](05-errors-and-negative-testing.md)
— designing the refusals.
