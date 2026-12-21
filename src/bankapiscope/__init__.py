"""BankApiScope — banking API testing for PSD2 / Open Banking.

A mock ASPSP (Berlin Group NextGenPSD2-flavoured) plus a pytest framework
that exercises consent, SCA, AIS and PIS flows end to end.  Synthetic data
only; inspired by the standard, not certified against it.
"""

from .client import BankApiClient, BankApiError
from .mock_bank import MockBank, create_app

__version__ = "0.1.0"
__all__ = ["BankApiClient", "BankApiError", "MockBank", "create_app",
           "__version__"]
