# 05 — Errors and negative testing

> ✎ sticky note: assert on codes, not vibes. Messages get reworded;
> codes are contract.

## Why bank errors look unhelpful on purpose

A consumer app might say "that account doesn't exist." A bank API
often won't — and that's deliberate. Every distinguishable error is an
oracle an attacker can query: *does this IBAN exist at this bank? is
this consent ID real?* So banks return generic errors that confirm as
little as possible, and the mock follows suit: another TPP's consent
ID gets the same `CONSENT_INVALID` as a made-up one. Existence is
information; don't leak it.

The flip side is real too: errors so generic that legitimate TPPs
can't debug integrations, and support tickets multiply. Good API design
threads the needle — precise about *your* request (format, scope,
state), silent about *other people's* resources. As a tester, that
line is exactly what you probe.

## The error model

Berlin-Group-style `tppMessages`: a list (yes, a list — a request can
fail in more than one way) of category/code/text:

```json
{
  "tppMessages": [
    { "category": "ERROR",
      "code": "SERVICE_BLOCKED",
      "text": "Token lacks required scope(s): pis." }
  ]
}
```

| HTTP | Code | Meaning | Real-life scene |
|---|---|---|---|
| 401 | `UNAUTHORISED` | No/bad/expired token | App's token expired overnight; refresh logic broken |
| 403 | `SERVICE_BLOCKED` | Token scope doesn't cover this service | AIS-only app tries to initiate a payment |
| 403 | `CONSENT_INVALID` | Consent missing, unapproved, revoked, expired, or not yours | 180-day expiry hits the budgeting app |
| 403 | `ACCESS_EXCEEDED` | Consent's `frequencyPerDay` AIS accesses for today used up | Background refresh loop polls every minute (chapter 03) |
| 400 | `FORMAT_ERROR` | Malformed IBAN/amount/body | Amount sent as `10.005` or as a JSON float |
| 404/422 | `RESOURCE_UNKNOWN` | Account/payment/consent not found | Debtor IBAN not held at this bank |
| 409 | `IDEMPOTENCY_CONFLICT` | Key reused with a different body | Retry bug or tampering (chapter 04) |

Note the discipline: 401 vs 403 is *authentication vs authorisation*
(who are you vs what may you do). Suites that lump them as "error"
miss the day the wall between them falls down.

## The negative matrix

This is the matrix the suite runs (`tests/test_negative_security.py`),
and it's the shape your own should take — every refusal asserts HTTP
status **and** error code:

| Scenario | Expect |
|---|---|
| No token | 401 `UNAUTHORISED` |
| Bad client secret | 401 `UNAUTHORISED` |
| Scope beyond TPP role | 403 `SERVICE_BLOCKED` |
| AIS token initiates payment | 403 `SERVICE_BLOCKED` |
| Consent still `received` | 403 `CONSENT_INVALID` |
| SCA denied | consent `rejected`, data refused |
| Consent revoked by TPP | `terminatedByTpp`, data refused |
| Another TPP's consent | 403 `CONSENT_INVALID` (existence not leaked) |
| Amount `10.005` / `-5.00` / float | 400 `FORMAT_ERROR` (amounts are strings) |
| Creditor IBAN bad checksum | 400 `FORMAT_ERROR` |
| Debtor not held at ASPSP | 422 `RESOURCE_UNKNOWN` |
| Double payment SCA authorisation | 409 |
| Idempotency key, different body | 409 `IDEMPOTENCY_CONFLICT` |

How to build one for a new API: walk every state machine and ask
"what if I call this in the wrong state?"; walk every permission and
ask "what if the wrong role calls this?"; walk every field and ask
"what if it's malformed, missing, oversized, the wrong type?" Then
rank by blast radius — data served without consent and money moved
twice go first, cosmetic format errors last.

## Worked example: the scope wall

```python
def test_ais_token_cannot_initiate_payment(ais_client):
    with pytest.raises(BankApiError) as exc:
        ais_client.initiate_payment(
            debtor_iban="DE89370400440532013000",
            creditor_iban="DE27100777770209299700",
            creditor_name="Lily Luu",
            amount="25.00",
        )
    assert exc.value.status == 403
    assert exc.value.code == "SERVICE_BLOCKED"
```

Three lines of assertion, one regulatory wall verified. The client
raises `BankApiError` carrying status and code precisely so tests
assert on contract, not on parsing JSON by hand every time.

## What goes wrong in real life

- **The helpful 404.** "Consent not found" for fake IDs but "consent
  belongs to another TPP" for real ones — an enumeration oracle. The
  mock deliberately returns identical responses; test that yours does.
- **500s in the matrix.** A malformed amount crashing the handler
  instead of returning `FORMAT_ERROR`. Every 500 in negative testing
  is a defect, full stop — invalid input is *expected* input.
- **Error after SCA.** Format checks running after authentication, so
  Lily approves a payment that then fails validation. Order is a
  requirement (chapter 04).
- **Retry storms.** Client retries a 400 forever because it treats all
  errors as transient. 4xx means "fix your request"; only some 5xx and
  timeouts deserve retries — and payment retries need idempotency keys.

## Try it ✎

Pick three rows from the matrix and reproduce them against the mock or
the Sushi Labs demo: no token, AIS token initiating a payment, and an
amount of `10.005`.

<details>
<summary>Answer: what to check beyond the status code</summary>

401/`UNAUTHORISED`, 403/`SERVICE_BLOCKED`, 400/`FORMAT_ERROR` — and
then the deeper checks: the error body matches the `tppMessages`
shape, no stack trace or internal detail leaks, the correlation ID
(`X-Request-ID`) is echoed so support can find the request in logs,
and — for the payment attempt — no payment was created and no balance
moved. A refusal that still changes state is the worst kind.

</details>

Previous: [PIS: payment initiation](04-pis-payment-initiation.md) ·
Next: [Contract and security testing](06-contract-and-security-testing.md)
— keeping the spec honest.
