# 00 — How I test APIs

> ✎ sticky note: in banking APIs, the endpoint is never the hard part.
> The sequence is. Test the sequence, and especially the refusals.

Hi, I'm Manvi — Sushi, if we've met. I'm an analyst test engineer in
banking and payments, ISTQB CTFL-certified. My sibling product QAlytics
has a chapter on how I work in general; this one is narrower: how my
brain approaches a banking API, and why BankApiScope is built the way
it is.

## Consent first, always

Every Open Banking interaction starts with a person saying yes to
something specific: "this budgeting app may read my current account
transactions for the next 180 days." Not "this app may do banking
things." Specific account, specific purpose, specific expiry.

So my first questions about any API feature are consent questions. Who
agreed to what, exactly? When does that agreement expire? What happens
the second after it expires — a clean error, or silently stale data in
someone's budgeting app? If the customer revokes consent in their bank
app at 9:00, does the third party's next call at 9:01 fail, or does a
cached token keep serving data until lunch?

That last one is not hypothetical flavour text. Revocation lag is one
of the classic production complaints in Open Banking: the customer did
the right thing, the bank recorded it, and the data kept flowing
because some layer cached an authorisation decision. You only catch
that by testing the *sequence* — grant, use, revoke, use again — not by
testing each endpoint once with a valid token.

## The happy path is a rumour

A budgeting app connecting to a bank looks like this in the demo:
tap "connect", redirect to bank app, approve, done, charts appear.
In real life it looks like: tap "connect", redirect, get distracted by
a notification, come back twenty minutes later to an expired session,
retry, approve on the second attempt, and now there are *two* consents,
one orphaned. Or: approve, but the app's callback times out, so the app
thinks it failed while the bank thinks it succeeded.

None of those are endpoint bugs. Every individual call returned
something defensible. The *system* still misbehaved. That's why this
repo's mock bank, Lilium Bank, models lifecycles — consent `received → valid /
rejected / expired / terminatedByTpp`, payment `RCVD → ACTC / RJCT` —
and why the tests walk those lifecycles including the ugly exits.

```
demo world:    consent ──▶ SCA ──▶ data        (3 calls, all green)
real world:    consent ──▶ SCA ──▶ timeout ──▶ retry ──▶ 2 consents
                       └──▶ deny ──▶ app shows "try again" forever
                       └──▶ approve ──▶ revoke ──▶ cached token?!
```

## Refusals are features

In most software, an error response is a failure. In a bank API, a
correct refusal *is the product working*: the expired consent refused,
the AIS token refused when it tries to initiate a payment, the payment
refused because the money isn't there. When I review an API test suite,
I count the refusal tests first. A suite with forty happy paths and
three negatives tells me the team tested the demo, not the bank.

And I assert on error *codes*, not messages. Messages get reworded by
copywriters; codes are contract. In this mock that's Berlin-Group-style
`tppMessages`:

```json
{
  "tppMessages": [
    {
      "category": "ERROR",
      "code": "SERVICE_BLOCKED",
      "text": "Token lacks required scope(s): pis."
    }
  ]
}
```

That response — an account-information token trying to start a payment,
refused with 403 — is worth more than a page of happy-path assertions.
Chapter 05 is built around exactly this.

## Money makes vagueness expensive

"Amounts are numbers" is a sentence that has caused real incidents.
JSON numbers are floating point; `0.1 + 0.2` is not `0.3`; a payment of
`10.005` EUR is not a thing. That's why banking APIs send amounts as
strings — `"amount": "25.00"` — and why this mock rejects a float
amount, a negative amount and a three-decimal amount with
`FORMAT_ERROR`. When a requirement says "invalid amounts are rejected",
my job is to make it finish its sentence: invalid how, rejected with
what code, and does the rejection happen before or after SCA? (Before.
Always before. Never make a customer authenticate for a payment you
were going to reject on format.)

## Evidence over vibes, again

I don't trust "the integration works, we tested it in the sandbox."
Which sandbox, which build, which scenarios, recorded where? This
repo's suite emits JUnit XML precisely so the evidence can travel —
into QAlytics, into a release decision, into an argument I can win
with data. If someone asks "can we ship the consent changes?", the
honest answer is a list: these flows have passing evidence, this
refusal case has none, here's the risk you'd be accepting.

## What goes wrong in real life

- **The orphaned consent.** Customer abandons SCA halfway; consent sits
  in `received` forever; support can't explain why the app shows
  "pending". Test: what cleans up stale consents, and what does the
  status endpoint say meanwhile?
- **The double debit.** Network retry after a timeout; without an
  idempotency key, rent gets paid twice. Chapter 04.
- **The helpful error.** An error message that confirms an account
  exists at the bank, leaking information to whoever is probing.
  Chapter 05.
- **The silent expiry.** Consent expires after 180 days; the budgeting
  app shows last month's balance as if it were live. Chapter 02.

## Try it ✎

Run the smoke flow and watch the sequence, not the endpoints:

```bash
pip install -e ".[test]"
bankapiscope smoke
```

<details>
<summary>What you should see, and what to ask about it</summary>

Consent created (`received`), SCA approved, accounts listed, payment
initiated (`RCVD`), SCA approved, payment `ACTC`. Now ask: what would
each step return if the customer had denied SCA? If the consent had
expired between creation and use? Those questions *are* the test plan —
the rest of these chapters answer them one by one.

</details>

Next: [PSD2 and Open Banking](01-psd2-and-open-banking.md) — the
regulation, the actors, and why there are three standards instead of one.
