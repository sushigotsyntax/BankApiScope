# 06 — Contract and security testing

> ✎ sticky note: the spec is a promise. Contract tests are how you
> catch the day someone breaks it quietly.

## The integration that broke on a Tuesday

Lily Luu's budgeting app worked for months. Then one Tuesday, syncs start
failing — the bank deployed a change that renamed a field, or made an
optional field mandatory, or started returning amounts with a different
shape. Nobody at the bank meant to break TPPs; nobody at the app
changed anything. The contract drifted, and the first "test" that
noticed was Lily.

Contract testing exists to move that discovery earlier: the API's
shape — paths, fields, types, error codes — is written down (here, a
hand-written `openapi.yaml`), and automated tests verify the
implementation still matches the document, and consumers still match
what they were promised.

## What the mock does, honestly

Three layers, each catching a different drift:

1. **Spec-vs-implementation honesty.** A test loads `openapi.yaml` and
   asserts every documented path actually exists in the mock. Spec
   says it, mock does it — or CI goes red. (The reverse direction,
   undocumented endpoints, is the sneakier drift; check for it too.)
2. **Response-shape assertions.** Balances have `balanceType` and a
   string amount; errors match the `tppMessages` shape; pagination
   carries `page`/`pageSize`/`total` and a `next` link exactly when
   more pages exist.
3. **Behavioural contract.** The negative matrix (chapter 05) *is* a
   contract: status codes and error codes are promises consumers code
   against. Changing `CONSENT_INVALID` to a new code is a breaking
   change, however tidy it looks in a refactor.

```
openapi.yaml ──▶ spec test ──▶ every path exists in mock?
     │
     └──▶ consumer expectations ──▶ shape + code assertions in suite
                                        │
                              drift ──▶ CI red, not Lily's Tuesday
```

## Tokens: the mock vs the real world

The mock authenticates TPPs with OAuth2 client credentials — client ID
and secret exchanged for a scoped bearer token:

```http
POST /oauth2/token
{ "grant_type": "client_credentials",
  "client_id": "tpp-full-demo", "client_secret": "full-demo-secret" }

200 OK
{ "access_token": "…", "token_type": "Bearer",
  "expires_in": 3600, "scope": "ais cbpii pis" }
```

Real PSD2 is stricter, and you should know the shape of it: TPPs hold
**eIDAS certificates** — a **QWAC** for TLS client authentication
(mTLS: the bank verifies the TPP's certificate during the handshake,
not just a secret in a header) and often a **QSEAL** for signing
requests, so the bank can prove a request really came from that TPP
and wasn't altered. The certificate encodes the TPP's licensed roles,
which is how the bank knows an AISP from a PISP before a single API
call. The mock skips all of this — synthetic secrets printed in the
README on purpose — and ADR 0002 lists it as the first gap. A test
double that faked certificates would teach ceremony, not behaviour;
the behaviour (scopes enforced, refusals correct) is what's tested
here.

Token hygiene tests that apply everywhere: expired token refused,
token for the wrong scope refused (chapter 05), token not accepted
over plain HTTP in production, secrets never in URLs or logs.

## Sensitive data: logs are a liability

Bank APIs handle data that must not leak sideways. Rules the mock
follows and your systems should too:

- **Log metadata, not bodies.** The mock's structured JSON logs carry
  method, path, status and correlation ID — never request bodies,
  never tokens, never IBANs in full. A log file with payment details
  is a breach waiting for a reader.
- **Correlation IDs everywhere.** `X-Request-ID` echoed on responses
  so a TPP's support ticket can be matched to bank logs without either
  side sharing sensitive payloads.
- **Synthetic data in tests.** Seeded accounts, invented customers,
  IBANs that pass mod-97 but belong to nobody. The day a test fixture
  contains a real customer's IBAN, you have a compliance incident, not
  a test suite.
- **Minimum disclosure.** Funds confirmation returns a boolean
  (chapter 04); consent errors don't confirm existence (chapter 05).
  Every response should answer the question asked and no more.

## Security testing checklist, banking flavour

- Auth: bad secret, expired token, scope escalation, token replay
  across TPPs.
- Consent: wrong-state access, cross-TPP consent, revoked-consent lag.
- Injection-shaped inputs: oversized bodies, wrong content types,
  amounts as floats/strings-with-spaces/unicode digits.
- Idempotency abuse: key reuse with different body, key flooding.
- Information leakage: distinguishable errors, verbose 500s, headers
  that fingerprint internal versions.

None of this replaces a proper security assessment — it catches the
regressions between assessments, which is where most real holes open.

## What goes wrong in real life

- **The silent field rename.** `remittanceInformationUnstructured`
  becomes something else in a "cleanup"; every TPP's parser breaks.
  Contract tests in the bank's CI would have caught it pre-release.
- **Secrets in logs.** A debug log line prints the Authorization
  header; logs ship to a third-party aggregator. Now the secret lives
  in two places, one of them not yours.
- **Certificate expiry.** Real TPPs have had integrations die because
  a QWAC expired unnoticed. Expiry monitoring is an operational test
  case, not an afterthought.
- **Test data that's real data.** A production dump "anonymised" by
  deleting the name column, IBANs intact. Synthetic means invented,
  not redacted.

## Try it ✎

Break the contract on purpose: rename a path in `openapi.yaml` (say,
`/v1/accounts` → `/v1/account-list`) and run the suite. Then revert.

<details>
<summary>Answer: what should happen</summary>

The spec-honesty test fails, naming the documented path the mock
doesn't serve — CI red before any consumer notices. That's the whole
point in miniature: drift becomes a failing test in *your* pipeline
instead of a support ticket from Lily. If the suite stayed green,
your contract test is decorative; fix the test, not the spec.

</details>

Previous: [Errors and negative testing](05-errors-and-negative-testing.md) ·
Next: [Templates and exercises](templates.md) — copy-paste starting
points and practice against the mock.
