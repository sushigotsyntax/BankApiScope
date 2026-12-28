# Test design

## Principle

Test **sequences and refusals**, not just endpoints. A 200 on
`GET /v1/accounts` proves little; "denied SCA grants nothing, revoked
consent grants nothing, another TPP's consent grants nothing" proves the
bank (Lilium Bank, the fictional mock ASPSP, BIC `LILMDEFFXXX`) is
doing its job.

## Layers

1. **Flow tests** (`test_ais_flows.py`, `test_pis_flows.py`) — happy paths
   end to end through the client, including balance actually debiting
   after an approved payment, and pagination with no page overlap.
2. **Negative/security matrix** (`test_negative_security.py`) — every
   refusal asserts HTTP status *and* `tppMessages` code.
3. **Contract tests** (`test_idempotency_contract.py`) — idempotent replay
   and conflict, correlation-ID echo, rate-limit headers, error body
   shape, and OpenAPI-spec-vs-mock path honesty.
4. **UK Open Banking tests** (`test_uk_open_banking.py`) — the same
   sequences against the OBIE flavour: permissions enforced per
   endpoint, consent-bound token or nothing, payment Initiation must
   match the authorised consent, FAPI header discipline.

## Negative matrix (extract)

| Scenario | Expect |
|---|---|
| No token | 401 `UNAUTHORISED` |
| Scope beyond TPP role | 403 `SERVICE_BLOCKED` |
| AIS token initiates payment | 403 `SERVICE_BLOCKED` |
| Consent still `received` | 403 `CONSENT_INVALID` |
| SCA denied | consent `rejected`, data refused |
| Consent revoked by TPP | `terminatedByTpp`, data refused |
| Another TPP's consent | 403 `CONSENT_INVALID` (existence not leaked) |
| AIS accesses exceed `frequencyPerDay` | 403 `ACCESS_EXCEEDED`; quota resets next UTC day |
| Amount `10.005` / `-5.00` / float | 400 `FORMAT_ERROR` (amounts are strings) |
| Creditor IBAN bad checksum | 400 `FORMAT_ERROR` |
| Debtor not held at ASPSP | 422 `RESOURCE_UNKNOWN` |
| Double SCA authorisation | 409 |
| Idempotency key, different body | 409 `IDEMPOTENCY_CONFLICT` |
| UK token not bound to a consent | 403 `UK.OBIE.Resource.InvalidConsentStatus` |
| UK permission missing for endpoint | 403 `UK.OBIE.Resource.InvalidConsentStatus` |
| UK payment amount changed after authorisation | 400 `UK.OBIE.Resource.ConsentMismatch` |
| UK missing `x-fapi-financial-id` | 400 `UK.OBIE.Header.Missing` |

## Determinism

Seeded accounts/transactions, per-test fresh state (fixtures rebuild the
mock), SCA decisions stated explicitly by the test. No sleeps, no network
in the default transport, no flaky ordering. The one real-HTTP test uses
an ephemeral port to prove the WSGI app also serves over sockets.

## Evidence

`pytest --junitxml=...` produces standard JUnit XML; a sample is committed
in `examples/evidence/` for QAlytics ingestion. Test names carry the
requirement ids in module docstrings (BAS-FR-xx, see requirements.md).
