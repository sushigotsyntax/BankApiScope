"""Console script: `bankapiscope serve` and `bankapiscope smoke`."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from wsgiref.simple_server import make_server

from .client import BankApiClient
from .mock_bank import create_app
from .state import BANK_BIC, BANK_NAME

DEBTOR = "DE89370400440532013000"
CREDITOR = "GB29NWBK60161331926819"


def _serve(args) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    with make_server(args.host, args.port, create_app()) as server:
        print(f"{BANK_NAME} (mock ASPSP, BIC {BANK_BIC}) on "
              f"http://{args.host}:{args.port} (Ctrl+C to stop)")
        server.serve_forever()
    return 0


def _smoke(args) -> int:
    """Consent → SCA → accounts, then payment → SCA → status, in-process."""
    client = BankApiClient(app=create_app())
    print(f"bank: {BANK_NAME} (BIC {BANK_BIC}, fictional)")
    client.authenticate("tpp-full-demo", "full-demo-secret")
    consent_id = client.valid_consent()
    accounts = client.accounts(consent_id)
    print(f"consent {consent_id}: {client.consent_status(consent_id)}")
    print(f"accounts visible: {[a['iban'] for a in accounts]}")
    payment = client.initiate_payment(
        DEBTOR, CREDITOR, "Example Creditor", "25.00",
        remittance="BankApiScope smoke", idempotency_key="smoke-1",
    )
    print(f"payment {payment['paymentId']}: {payment['transactionStatus']}")
    result = client.authorise_payment(payment["paymentId"], "approve")
    print(f"after SCA: {result['transactionStatus']}")
    # UK Open Banking flavour: same bank, OBIE shapes.
    uk = BankApiClient(app=client.app)
    uk.authenticate("tpp-full-demo", "full-demo-secret")
    uk.uk_valid_account_consent()
    uk_accounts = uk.uk_accounts()
    print(f"uk accounts visible: {[a['AccountId'] for a in uk_accounts]}")
    # Bound token is AIS-only now; re-authenticate for the payment leg.
    uk.authenticate("tpp-full-demo", "full-demo-secret")
    initiation = uk.uk_initiation("04000412345678", "Example Creditor", "25.00")
    consent = uk.uk_create_payment_consent(initiation)
    uk.uk_authorise_payment_consent(consent["ConsentId"], "approve")
    uk_payment = uk.uk_create_domestic_payment(
        consent["ConsentId"], initiation, idempotency_key="smoke-uk-1"
    )
    print(f"uk domestic payment: {uk_payment['Status']}")
    print(json.dumps({"smoke": "ok"}, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bankapiscope")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="run the Lilium Bank mock ASPSP over HTTP")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.set_defaults(func=_serve)
    smoke = sub.add_parser("smoke", help="run a consent→payment smoke flow")
    smoke.set_defaults(func=_smoke)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
