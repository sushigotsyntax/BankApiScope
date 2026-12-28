# 03 — AIS: accounts and transactions

> ✎ sticky note: reading data sounds harmless. Wrong balances and
> duplicated transactions still break people's trust — and budgets.

## What the budgeting app actually receives

Consent approved (chapter 02), Lily Luu's app calls `GET /v1/accounts`
with its token and the `Consent-ID` header. The mock's seeded customer
has two accounts, and a consent scoped to both sees both:

```json
[
  {
    "resourceId": "acc-current-001",
    "iban": "DE89370400440532013000",
    "bic": "LILMDEFFXXX",
    "currency": "EUR",
    "ownerName": "Lily Luu",
    "product": "Current account",
    "cashAccountType": "CACC"
  },
  {
    "resourceId": "acc-savings-002",
    "iban": "DE27100777770209299700",
    "bic": "LILMDEFFXXX",
    "currency": "EUR",
    "ownerName": "Lily Luu",
    "product": "Savings account",
    "cashAccountType": "CACC"
  }
]
```

First test already visible: create a consent scoped to *one* IBAN and
the list must shrink to one. Scope is exact — an app that can see the
savings account Lily didn't share is a privacy defect, however pretty
its charts are.

## Balances: which balance do you mean?

"Balance" is at least three numbers wearing one name: booked (settled),
available (booked minus holds), and expected (including pending). A
budgeting app showing booked balance while a card hold is pending
tells Lily they have money they can't spend. Berlin Group responses name
the type explicitly; the mock returns `closingBooked`:

```http
GET /v1/accounts/acc-current-001/balances

{
  "account": { "iban": "DE89370400440532013000" },
  "balances": [
    { "balanceType": "closingBooked",
      "balanceAmount": { "currency": "EUR", "amount": "4250.75" } }
  ]
}
```

Tester questions: which balance types does this bank return, do they
reconcile (available ≤ booked when holds exist), is the amount a
string (yes — chapter 00), and does the balance move after a payment
in chapter 04 debits the account? That last one — state actually
changing across endpoints — is the test that separates a mock that
*behaves* from one that just *responds*.

## Transactions: pagination and the duplicate problem

Lily's app syncs transactions nightly. The mock seeds 25 entries per
account, newest first, paginated:

```http
GET /v1/accounts/acc-current-001/transactions?page=1&pageSize=2

{
  "account": { "iban": "DE89370400440532013000" },
  "transactions": {
    "booked": [
      { "transactionId": "tx-acc-current-001-001",
        "bookingDate": "2026-12-20", "valueDate": "2026-12-20",
        "transactionAmount": { "currency": "EUR", "amount": "-42.10" },
        "creditorName": "Lilium Grocers",
        "remittanceInformationUnstructured": "Synthetic entry 1" },
      { "transactionId": "tx-acc-current-001-002",
        "bookingDate": "2026-12-19", "valueDate": "2026-12-19",
        "transactionAmount": { "currency": "EUR", "amount": "3100.00" },
        "debtorName": "Employer Payroll",
        "remittanceInformationUnstructured": "Synthetic entry 2" }
    ],
    "pending": []
  },
  "page": 1, "pageSize": 2, "total": 25,
  "_links": { "next": { "href": "/v1/accounts/acc-current-001/transactions?page=2&pageSize=2" } }
}
```

Things to verify, in the order real life breaks them:

1. **No overlap, no gaps.** Page through all 25 with `pageSize=10`:
   10 + 10 + 5, every `transactionId` exactly once. Overlapping pages
   are how budgeting apps double-count a grocery shop; a missing page
   is how rent "disappears".
2. **Stable ordering.** Newest first, consistently. If a transaction
   books mid-sync and ordering shifts, page 2 can repeat page 1's tail.
   Real systems mitigate with date-range queries; testers ask how.
3. **Booking date vs value date.** The day it hit the statement vs the
   day the money counts for interest. They differ over weekends and
   holidays, and apps that sort by the wrong one confuse users.
4. **Booked vs pending.** Pending entries can change amount or vanish
   (card pre-authorisations!). An app that treats pending as final will
   show phantom spending.
5. **Sign convention.** Negative = money out, with `creditorName` for
   debits and `debtorName` for credits. Flip a sign and Lily's salary
   becomes their biggest expense.

```
sync at 02:00 ──▶ page 1 ──▶ page 2 ──▶ page 3
                     │           │
              new tx books ──────┘  ordering shifts?
              page 2 repeats tx-010 ──▶ app double-counts
```

## Frequency limits: the 2 a.m. refresh

Unattended AIS access is capped — the mock's consent carries
`frequencyPerDay: 4`, mirroring the real-world rule, and the mock
enforces it: successful AIS data accesses (accounts, balances,
transactions — each page counts once) are counted per consent per UTC
calendar day, and the access that would exceed the consented
multiplicity gets 403 `ACCESS_EXCEEDED` until the next day. Consent
management calls and requests rejected before data is served don't
consume quota. When Lily is actively using the app, a real ASPSP is
more generous; when the app refreshes in the background, it's rationed,
because the bank's infrastructure isn't the app's free database.
Testers verify the limit is enforced, the error is clean, and the
quota resets on the next calendar day (`tests/test_frequency_limit.py`,
with an injected clock). (The separate per-minute rate-limit headers
are still simulation only — documented simplification, ADR 0002.)

## What goes wrong in real life

- **The vanishing transaction.** Date-range boundaries: a transaction
  booked at 23:59:59 on the last day of the range, excluded by an
  off-by-one. Boundary tests, always.
- **Duplicate sync.** App retries a page fetch after a timeout and
  appends instead of deduplicating on `transactionId`.
- **Currency surprise.** A multi-currency account returns amounts in
  the account currency for some entries and transaction currency for
  others. The `currency` field is per-amount for a reason — assert it.
- **Stale-as-live.** Consent expired (chapter 02), app keeps showing
  the last successful sync as current. The API refused correctly; the
  product lied. Test the whole system, not just your side of it.

## Try it ✎

Fetch all transactions for `acc-current-001` with `pageSize=10`, then
again with `pageSize=7`. Collect the IDs both times.

<details>
<summary>Answer: what must hold</summary>

Both walks return the same 25 IDs, each exactly once, in the same
order; the first takes 3 pages (10/10/5), the second 4 (7/7/7/4), and
the final page has no `next` link. If changing page size changes the
*set* of transactions, pagination is broken in a way users will meet
as missing or duplicated money. This is `test_transactions_pagination`
in the suite.

</details>

Previous: [Consent and SCA](02-consent-and-sca.md) ·
Next: [PIS: payment initiation](04-pis-payment-initiation.md) — moving
the money.
