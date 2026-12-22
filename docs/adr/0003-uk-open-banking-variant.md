# ADR 0003 — UK Open Banking variant: one mock, two standards

Status: accepted.

## Context

BankApiScope v1 modelled Berlin Group NextGenPSD2 only. UK Open Banking
(OBIE) is the other shape a banking tester will actually meet: different
consent model, different envelopes, different errors, sort codes instead
of IBANs, FAPI security profile. The roadmap promised it; the design
question was how to add it without forking the product.

Options considered:

1. **Variant switch** — `MockBank(variant="berlin"|"uk")`, one route set
   whose shapes change. Rejected: the two standards differ in resource
   model, not just serialisation. A switch would tangle every handler
   with conditionals and make "which standard am I testing?" a runtime
   accident.
2. **Separate module, separate app** — a second WSGI app with its own
   state. Rejected: two banks means two seeded customers drifting apart,
   and the teaching point is precisely that it is *the same bank*
   (Lilium Bank, Lily Luu) wearing two standards.
3. **Separate module, mounted routes, shared state** — chosen.

## Decision

- UK routes live in `src/bankapiscope/uk_open_banking.py`, mounted by
  `MockBank` under `/open-banking/v3.1/` beside Berlin's `/v1/`. One
  process, one `BankState`, one reset.
- UK resources are their own dataclasses (`UkAccountAccessConsent`,
  `UkDomesticPaymentConsent`, `UkDomesticPayment`, `UkAccount`) — no
  attempt to unify consent models that genuinely differ.
- The UK access token is **bound to one consent**, issued by the
  authorisation hook. This mirrors the real FAPI authorisation-code
  flow (redirect SCA → code → consent-bound token) with the same
  deterministic-decision simplification ADR 0002 already accepts for
  SCA. Berlin keeps its `Consent-ID` header; the contrast is the lesson.
- Errors use the OBIE shape (`Code`, `Errors[].ErrorCode` = `UK.OBIE.*`)
  via a separate `UkApiError`; the client parses both shapes into
  `BankApiError.code`.
- FAPI surface modelled: `x-fapi-financial-id` required,
  `x-fapi-interaction-id` echoed/minted, `x-idempotency-key` on payment
  creation. Not modelled: PAR/JAR/JARM, private_key_jwt / mTLS client
  authentication, request signing, Confirmation of Payee, VRPs,
  domestic scheduled/standing-order payments, event notifications.
- UK accounts are GBP, sort code 04-06-75 (invented), with GB IBANs
  embedding LILM alongside `UK.OBIE.SortCodeAccountNumber`
  identification. BIC stays the fictional `LILMDEFFXXX`.

## Consequences

A suite can test the same customer journey against both standards and
assert where they diverge: permissions array vs account scope,
consent-bound token vs Consent-ID header, payment-consent-then-payment
vs initiate-then-authorise, `UK.OBIE.*` codes vs `tppMessages`.
Neither flavour claims conformance; both are "flavoured, not certified"
per ADR 0002. Sushi Labs vendoring and learning-content sync are
parent-handled follow-ups.
