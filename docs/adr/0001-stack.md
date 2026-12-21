# ADR 0001 — Stack: standard-library mock, pytest framework

Status: accepted (v1).

## Context

BankApiScope is a test double plus a test framework. Its value is the
flows and assertions, not framework novelty. Sibling products (QAlytics,
MXscope) are zero-dependency Python; Lilium Bank owns the Bottle/Oracle
stack. CI should be trivial and the mock should run anywhere.

## Decision

- Mock ASPSP (Lilium Bank, fictional): Python 3.11+ standard library WSGI. No Bottle/FastAPI.
- Client: in-process WSGI transport by default, urllib for real HTTP.
  No requests/httpx.
- Framework: pytest (the one dev dependency), fixtures registered via
  the `pytest11` entry point so installing the package wires suites up.
- Money as `Decimal`, amounts on the wire as strings. IBAN mod-97 by hand.
- OpenAPI spec hand-written; a test keeps spec paths honest vs the mock.

## Consequences

Install is `pip install -e ".[test]"` and nothing else; the mock embeds in
any suite without port management, while `live_bank` proves real HTTP.
Trade-off: hand-rolled routing/validation is more code than a framework,
accepted deliberately — it is also the teaching material. If a hosted
demo arrives later, the WSGI app mounts under gunicorn unchanged.
