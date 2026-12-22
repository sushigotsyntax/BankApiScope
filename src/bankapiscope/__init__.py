"""BankApiScope — banking API testing for PSD2 / Open Banking.

A mock ASPSP — Lilium Bank, fictional, BIC LILMDEFFXXX (Berlin Group
NextGenPSD2-flavoured and UK Open Banking OBIE-flavoured) — plus a
pytest framework
that exercises consent, SCA, AIS and PIS flows end to end.  Synthetic data
only; inspired by the standard, not certified against it.
"""

from .client import BankApiClient, BankApiError
from .mock_bank import MockBank, create_app
from .state import BANK_BIC, BANK_NAME

__version__ = "0.1.0"
__all__ = ["BANK_BIC", "BANK_NAME", "BankApiClient", "BankApiError",
           "MockBank", "create_app", "__version__"]
