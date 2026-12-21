# Templates and exercises

> ✎ sticky note: steal these. A template you actually use beats a
> perfect format you don't.

Copy-paste starting points for API testing work, then exercises against
Lilium Bank's synthetic accounts (fictional bank, BIC `LILMDEFFXXX`). Seeded data for reference: current
account `acc-current-001` / `DE89370400440532013000` (€4,250.75),
savings `acc-savings-002` / `DE27100777770209299700` (€12,800.00),
owner "Lily Luu"; TPPs `tpp-ais-demo`, `tpp-pis-demo`,
`tpp-full-demo` (synthetic secrets in the README).

## API test-case template

```markdown
# TC-<id> — <one-line behaviour, e.g. "Revoked consent refuses AIS access">

Requirement: <BAS-FR-xx or your ID> · Risk: <what breaks for the user>
Type: happy / negative / contract / security

Preconditions
- TPP: <role + scopes> · Consent: <state, scope, expiry>
- Account state: <balances, seeded data, reset done?>

Steps
1. <call: method, path, key headers (Consent-ID, Idempotency-Key)>
2. <call …>

Expected
- HTTP status + error code (assert codes, not message text)
- Response shape: <fields that must exist / must NOT exist>
- State afterwards: <balance moved? consent state? payment status?>
- Side effects that must NOT happen: <no debit, no data served>

Evidence: <test name / run link / JUnit reference>
```

The "must NOT happen" line is the one people skip and the one that
catches double debits and data-served-after-revoke. Keep it.

## Consent-flow checklist

Run through this for any consent implementation, mock or real:

- [ ] Consent created → `received`, grants nothing before SCA
- [ ] SCA approve → `valid`; SCA deny → `rejected`, data refused
- [ ] Scope exact: consent for one IBAN cannot read another account
- [ ] `validUntil` honoured: expired consent refused cleanly
- [ ] Revocation (PSU or TPP delete) → next call refused, no grace lag
- [ ] Another TPP's consent ID → same refusal as a fake ID
- [ ] Double authorisation refused (payment: 409), no duplicate valid consent
- [ ] `frequencyPerDay` enforced for unattended access
- [ ] Re-authentication journey at expiry (180 days) tested end to end
- [ ] Abandoned SCA: stale `received` consents cleaned up / explained

## Defect report template — API bugs

```markdown
# <one-line summary: behaviour, not blame>

Severity / Priority: <…> · Requirement: <ID>
Environment: <mock/sandbox, build/version, standard flavour>

Scenario (sequence, not single call)
1. <actor, call, headers — redact secrets, keep correlation ID>
2. <…>

Expected: <status, error code, state afterwards>
Actual:   <status, error code, state afterwards>
Evidence: <request/response JSON, X-Request-ID, test name>
User impact: <what Lily sees; money/data at risk?>
Regression? <worked before? which change?>
```

For API defects the correlation ID is gold: it lets the bank side find
the exact request in logs without you pasting sensitive payloads into
a ticket. Include it every time.

## Exercises

Do these against the mock (`bankapiscope serve`, or the pytest
fixtures, or the Sushi Labs demo). Answers collapsed — try first.

**1.** Create a consent scoped to the savings IBAN only, approve SCA,
and list accounts. Then try to read balances for `acc-current-001`.

<details>
<summary>Answer</summary>

The account list contains only the savings account, and the balances
call for the current account is refused — consent scope is exact
(chapter 03). If the current account appears anywhere, that's a
privacy defect, however convenient it feels.

</details>

**2.** Initiate a payment of €5,000 from the current account (balance
€4,250.75). At which step does it fail, and why not earlier?

<details>
<summary>Answer</summary>

Initiation succeeds (`RCVD`) — format is fine — and SCA approval leads
to `RJCT` for insufficient funds. Funds are checked at execution, not
initiation, because the balance can change in between (chapter 04).
Format errors, by contrast, must fail at initiation, before SCA.

</details>

**3.** Using the AIS-only TPP, attempt: (a) create consent, (b) read
accounts with a valid consent, (c) initiate a payment, (d) confirm
funds. Predict each outcome before running it.

<details>
<summary>Answer</summary>

(a) and (b) succeed — that's the AISP role. (c) 403 `SERVICE_BLOCKED`:
payment initiation needs the PIS scope. (d) also refused in this mock:
funds confirmation is the CBPII role, held by `tpp-pis-demo` and
`tpp-full-demo`, not the AIS TPP. Roles are licensed separately;
authentication is not authorisation (chapters 01, 05).

</details>

**4.** A teammate proposes asserting on error message text "because
it's more readable". Talk them out of it in two sentences, then write
the assertion the BankApiScope way.

<details>
<summary>Answer</summary>

Messages get reworded by copy changes and localisation; codes are the
contract consumers code against (chapter 05). The assertion:
`assert exc.value.status == 403 and exc.value.code == "CONSENT_INVALID"`.

</details>

**5.** Design the test that would have caught this production bug:
"After consent expiry, the budgeting app kept showing the last synced
balance as live for three weeks."

<details>
<summary>Answer</summary>

It's a sequence test across the boundary: consent valid → sync succeeds
→ consent expires → sync refused with `CONSENT_INVALID` → app surfaces
"reconnect your bank" and marks data stale. The API half is in this
repo's matrix; the app half needs a client test with a controllable
clock or a short-lived consent. The lesson (chapter 02): the API
behaved perfectly and the product still lied — test the system.

</details>

Previous: [Contract and security testing](06-contract-and-security-testing.md) ·
Back to [learning index](README.md).
