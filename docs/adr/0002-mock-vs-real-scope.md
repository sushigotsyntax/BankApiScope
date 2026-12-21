# ADR 0002 — Mock-vs-real scope: inspired by Berlin Group, not conformant

Status: accepted (v1).

## Context

Real PSD2 access involves eIDAS QWAC/QSEAL certificates, mTLS, request
signing, PSU redirect/decoupled SCA at the ASPSP, and scheme conformance
testing. Reproducing all of that in a portfolio test double would bury
the testable behaviour under certificate plumbing, and claiming
conformance we haven't earned would be dishonest.

## Decision

Model the *behavioural contract* faithfully — consent lifecycle, scope
enforcement, SCA outcomes, payment status transitions, idempotency,
error codes, pagination — and simplify the *transport security* openly:

- TPP auth: OAuth2 client-credentials with seeded synthetic secrets
  (real: mTLS + QWAC, signed requests, TPP registry checks).
- SCA: deterministic decision hook `{"decision": "approve"|"deny"}`
  (real: redirect/decoupled/embedded SCA with the PSU at the ASPSP).
- One currency (EUR), one payment product (SEPA credit transfer),
  in-memory state, test-only reset endpoint.
- Error codes Berlin-Group-flavoured; `IDEMPOTENCY_CONFLICT` and
  `INSUFFICIENT_FUNDS` documented as extensions/warnings.

## Consequences

Suites written against BankApiScope test flow logic that transfers to
real sandboxes; they do not prove certificate, signing or conformance
readiness. Roadmap, in order: UK Open Banking variant, decoupled SCA
simulation, mTLS/QWAC simulation with self-signed certs, recurring and
bulk payments, Berlin Group field-level conformance gaps list.
