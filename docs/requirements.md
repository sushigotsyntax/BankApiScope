# Requirements

Functional requirements for BankApiScope v1, traced to tests.
Status key: ✅ implemented + tested.

| ID | Requirement | Test(s) |
|---|---|---|
| BAS-FR-01 | OAuth2 client-credentials token with role scopes | test_negative_security (auth cases) |
| BAS-FR-02 | Consent creation (scoped IBANs or allAccounts) → `received` | test_ais_flows::test_consent_lifecycle |
| BAS-FR-03 | Deterministic SCA simulation: approve → `valid`, deny → `rejected` | test_ais_flows, test_negative_security |
| BAS-FR-04 | AIS accounts list scoped by consent | test_accounts_visible / scoped_to_one |
| BAS-FR-05 | AIS balances with closingBooked amount | test_balances_shape |
| BAS-FR-06 | AIS transactions, paginated, no overlap | test_transactions_pagination |
| BAS-FR-07 | PIS SEPA initiation → `RCVD` with SCA link | test_payment_initiation_starts_rcvd |
| BAS-FR-08 | PIS SCA approve → `ACTC` and debtor debited | test_payment_sca_approve |
| BAS-FR-09 | PIS SCA deny / insufficient funds → `RJCT` | test_payment_sca_deny / insufficient |
| BAS-FR-10 | Confirmation of funds returns boolean only | test_funds_confirmation |
| BAS-FR-11 | Missing/bad token → 401 `UNAUTHORISED` | test_no_token / bad_secret |
| BAS-FR-12 | Scope enforcement AIS≠PIS → 403 `SERVICE_BLOCKED` | test_ais_token_cannot / pis_token_cannot |
| BAS-FR-13 | Unapproved/rejected/revoked consent grants nothing | test_unapproved / sca_denied / revoked |
| BAS-FR-14 | Consent isolation between TPPs | test_consent_of_another_tpp |
| BAS-FR-15 | Malformed IBAN/amount → 400 `FORMAT_ERROR` | parametrised negative tests |
| BAS-FR-16 | Unknown resources → 404/422 `RESOURCE_UNKNOWN` | test_unknown_account / debtor |
| BAS-FR-17 | Idempotency-Key replay returns original payment | test_idempotent_replay |
| BAS-FR-18 | Idempotency conflict → 409 | test_idempotency_conflict |
| BAS-FR-19 | Correlation ID echoed; rate-limit headers present | test_correlation / rate_limit |
| BAS-FR-20 | OpenAPI spec paths all exist in mock | test_openapi_spec_paths |
| BAS-FR-21 | Test reset restores seeded state | fixtures (fresh state per test) |
| BAS-FR-22 | JUnit XML evidence output for QAlytics | examples/evidence sample |
| BAS-FR-24 | Mock ASPSP branded Lilium Bank (fictional, BIC `LILMDEFFXXX`) in health + account payloads | test_health_names_lilium_bank / test_account_payload_carries_lilium_bic |
| BAS-FR-23 | Learning section: PSD2/Open Banking chapters, templates, exercises with answer keys, examples matching mock shapes | docs/learning/ (index + chapters 00–06 + templates) |

Non-functional: standard-library-only runtime; pytest is the only test
dependency (PyYAML optional for the spec test); structured JSON logs with
correlation IDs, metadata only; synthetic data only; British English docs.
