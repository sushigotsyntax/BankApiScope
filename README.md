<p align="center"><img src="assets/logo.svg" width="96" alt="BankApiScope logo"></p>

# BankApiScope

**Banking API testing for PSD2 / Open Banking** — a mock ASPSP
(**Lilium Bank**, a fictional bank, sample BIC `LILMDEFFXXX`) plus a
pytest framework that exercises consent, SCA, AIS and PIS flows end to end.

By Manvi Singh (Sushi), Technical Systems Analyst in Banking, Payments &
FinTech. Sibling products: **QAlytics** (test-evidence analytics with an
explainable release-readiness gate) and **MXscope** (ISO 20022 validator).

> Berlin Group NextGenPSD2-*flavoured* **and** UK Open Banking
> (OBIE)-*flavoured* — one mock bank, two standards — deliberately not
> certified and not a conformance implementation of either. Synthetic
> data only. Where the mock simplifies reality, the docs say so — see
> [ADR 0002](docs/adr/0002-mock-vs-real-scope.md) and
> [ADR 0003](docs/adr/0003-uk-open-banking-variant.md).

## Why

Open Banking bugs rarely live in a single endpoint. They live in the
*sequence*: consent created but never authorised, SCA denied but data
still served, an AIS token quietly initiating a payment, a retried payment
debited twice. BankApiScope makes those sequences testable in milliseconds,
with a bank you control and can reset: Lilium Bank, seeded with Lily
Luu's two EUR accounts. Lilium Bank and its BIC are synthetic — no real
bank, account or money is involved.

## Quickstart

```bash
pip install -e ".[test]"
bankapiscope smoke          # consent → SCA → accounts, payment → SCA → ACTC
python -m pytest -q         # the framework's own suite (76 tests)
bankapiscope serve          # Lilium Bank mock ASPSP on http://127.0.0.1:8765
```

Write a test against the fixtures (auto-registered via pytest entry point):

```python
def test_customer_sees_accounts(ais_client, ais_consent):
    accounts = ais_client.accounts(ais_consent)
    assert accounts and accounts[0]["currency"] == "EUR"

def test_denied_sca_grants_nothing(ais_client):
    consent_id = ais_client.create_consent()["consentId"]
    ais_client.authorise_consent(consent_id, "deny")
    with pytest.raises(BankApiError) as exc:
        ais_client.accounts(consent_id)
    assert exc.value.code == "CONSENT_INVALID"
```

Seeded TPPs (synthetic secrets, printed on purpose — this is a test double):
`tpp-ais-demo` / `ais-demo-secret` (AIS), `tpp-pis-demo` / `pis-demo-secret`
(PIS + funds confirmation), `tpp-full-demo` / `full-demo-secret` (all roles).

## Architecture

```
┌──────────────┐   fixtures    ┌────────────────┐   WSGI / HTTP   ┌──────────────┐
│ pytest suite │ ────────────▶ │ BankApiClient  │ ──────────────▶ │ Lilium Bank  │
│  (your tests)│               │ auth/consent/  │  Bearer token   │ consent·SCA  │
└──────────────┘               │ AIS/PIS helpers│  Consent-ID     │ AIS·PIS·CBPII│
        │                      └────────────────┘  Idempotency-Key└──────┬───────┘
        │ JUnit XML                                                  │ in-memory
        ▼                                                            ▼ seeded state
┌──────────────┐                                             accounts · balances
│   QAlytics   │  evidence → release-readiness gate          transactions · payments
└──────────────┘
```

- **Mock ASPSP — Lilium Bank** (`src/bankapiscope/mock_bank.py`, BIC
  `LILMDEFFXXX`, fictional): standard-library WSGI,
  zero dependencies. OAuth2 client-credentials tokens with scopes, consent
  lifecycle (`received → valid / rejected / expired / terminatedByTpp`),
  deterministic SCA simulation, AIS accounts/balances/paginated
  transactions with `frequencyPerDay` enforcement (403
  `ACCESS_EXCEEDED` once the day's consented multiplicity is used up),
  PIS SEPA credit transfers (`RCVD → ACTC / RJCT`),
  confirmation of funds, idempotency keys, Berlin-Group-style
  `tppMessages` errors, correlation IDs (`X-Request-ID` echoed),
  structured JSON logs (metadata only), rate-limit headers, and test
  reset (`POST /test/reset` restores pristine seeded balances/state for
  both variants and clears consents, payments, tokens and the daily
  `frequencyPerDay` access counters).
- **UK Open Banking flavour** (`src/bankapiscope/uk_open_banking.py`,
  routes under `/open-banking/v3.1/`): account-access consents with a
  Permissions array and `ExpirationDateTime`, domestic payment consents
  + domestic payments (Initiation must match the consent exactly), GBP
  sort-code/account-number identification with GB IBAN alongside,
  consent-bound access tokens, `Data`/`Links`/`Meta` envelopes, OBIE
  `UK.OBIE.*` errors, FAPI headers (`x-fapi-financial-id` required,
  `x-fapi-interaction-id` echoed, `x-idempotency-key`). Same Lilium
  Bank, same Lily Luu — see the comparison table in
  [docs/api-map.md](docs/api-map.md).
- **Client** (`client.py`): in-process WSGI transport for tests, urllib
  HTTP transport for smoke/demos. Errors raise `BankApiError` carrying
  the Berlin `tppMessages` code or UK `UK.OBIE.*` ErrorCode — assert on
  codes, not vibes. UK helpers are `uk_*` methods.
- **Fixtures** (`fixtures.py`): `mock_bank`, `bank_client`, `ais_client`,
  `pis_client`, `ais_consent`, `uk_client`, `uk_account_consent`,
  `live_bank` (real HTTP, ephemeral port).
- **Contract**: hand-written `openapi.yaml`, with a test that every spec
  path exists in the mock, so spec and implementation cannot drift silently.

## Evidence synergy

```bash
python -m pytest --junitxml=examples/evidence/junit-bankapiscope.xml
```

A sample run is committed under `examples/evidence/` in standard JUnit XML,
ready for QAlytics to ingest alongside defect and traceability evidence.

## Docs

- [Learning notes](docs/learning/README.md) — PSD2/Open Banking chapters:
  consent, SCA, AIS, PIS, negative testing, contracts, with exercises.
- [API map](docs/api-map.md) — AIS, PIS, consent and SCA explained plainly.
- [Test design](docs/test-design.md) — how flows are tested, negative matrix.
- [Requirements](docs/requirements.md) — BAS-FR ids traced to tests.
- [ADR 0001](docs/adr/0001-stack.md) — stack: stdlib mock, pytest framework.
- [ADR 0002](docs/adr/0002-mock-vs-real-scope.md) — mock-vs-real scope.
- [ADR 0003](docs/adr/0003-uk-open-banking-variant.md) — UK variant design.

## Honest scope / roadmap

Not implemented, on purpose and in the open: mTLS with QWAC/QSEAL
certificates and request signing, real redirect/decoupled SCA, Berlin
Group or OBIE conformance (field-level optionality, signing profiles),
FAPI PAR/JAR/JARM and directory onboarding, Confirmation of Payee,
variable recurring payments, recurring/periodic payments, bulk
payments, card accounts. Each is a roadmap item, not a silent gap.

## Licence

MIT — see [LICENSE](LICENSE).

The BankApiScope name, logo and artwork in `assets/` are © 2026 Manvi Singh, all rights reserved; the MIT licence covers the code, not the marks.
