"""Make fixtures available without installing the package first.

When bankapiscope is pip-installed, the same fixtures arrive via the
pytest11 entry point; this import keeps `pytest` from a bare checkout
working with PYTHONPATH=src (as CI does).
"""

from bankapiscope.fixtures import *  # noqa: F401,F403
