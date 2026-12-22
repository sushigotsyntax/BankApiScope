"""Pytest fixtures, registered via the pytest11 entry point.

Installing bankapiscope makes these available in any suite:

- ``mock_bank``   — fresh in-process Lilium Bank mock ASPSP (state reset per test)
- ``bank_client`` — unauthenticated client bound to that mock
- ``ais_client``  — authenticated as the seeded demo AISP
- ``pis_client``  — authenticated as the seeded demo PISP
- ``ais_consent`` — a valid (SCA-approved) consent id for ais_client
- ``live_bank``   — mock served over real HTTP on an ephemeral port
- ``uk_client`` / ``uk_account_consent`` — UK Open Banking flavour
"""

from __future__ import annotations

import threading
from wsgiref.simple_server import WSGIServer, make_server

import pytest

from .client import BankApiClient
from .mock_bank import create_app


@pytest.fixture()
def mock_bank():
    return create_app()


@pytest.fixture()
def bank_client(mock_bank):
    return BankApiClient(app=mock_bank)


@pytest.fixture()
def ais_client(bank_client):
    bank_client.authenticate("tpp-ais-demo", "ais-demo-secret")
    return bank_client


@pytest.fixture()
def pis_client(mock_bank):
    client = BankApiClient(app=mock_bank)
    client.authenticate("tpp-pis-demo", "pis-demo-secret")
    return client


@pytest.fixture()
def ais_consent(ais_client):
    return ais_client.valid_consent()


@pytest.fixture()
def live_bank(mock_bank):
    server: WSGIServer = make_server("127.0.0.1", 0, mock_bank)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join(timeout=5)


@pytest.fixture()
def uk_client(mock_bank):
    """Authenticated as demo AISP+PISP, ready for UK Open Banking calls.

    Note the UK model: after authorising a consent the client's token
    becomes consent-bound (see client.uk_authorise_*), so one fixture
    client carries one consent at a time — like a real TPP session.
    """
    client = BankApiClient(app=mock_bank)
    client.authenticate("tpp-full-demo", "full-demo-secret")
    return client


@pytest.fixture()
def uk_account_consent(uk_client):
    """Authorised UK account-access consent id (token now bound to it)."""
    return uk_client.uk_valid_account_consent()
