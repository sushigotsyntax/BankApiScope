"""Berlin-Group-style error model.

Every error response from the mock ASPSP has the shape::

    {"tppMessages": [{"category": "ERROR", "code": "...", "text": "..."}]}

Codes are Berlin Group NextGenPSD2 flavoured where a direct equivalent
exists (CONSENT_INVALID, FORMAT_ERROR, RESOURCE_UNKNOWN, ...).  A small
number of codes are documented BankApiScope extensions (for example
IDEMPOTENCY_CONFLICT); see docs/api-map.md.
"""

from __future__ import annotations


class ApiError(Exception):
    """An error that maps directly onto an HTTP response."""

    def __init__(self, status: int, code: str, text: str) -> None:
        super().__init__(text)
        self.status = status
        self.code = code
        self.text = text

    def to_body(self) -> dict:
        return {
            "tppMessages": [
                {"category": "ERROR", "code": self.code, "text": self.text}
            ]
        }


def format_error(text: str) -> ApiError:
    return ApiError(400, "FORMAT_ERROR", text)


def unauthorised(text: str = "Missing or invalid access token.") -> ApiError:
    return ApiError(401, "UNAUTHORISED", text)


def consent_invalid(text: str) -> ApiError:
    return ApiError(403, "CONSENT_INVALID", text)


def resource_unknown(text: str) -> ApiError:
    return ApiError(404, "RESOURCE_UNKNOWN", text)


def service_blocked(text: str) -> ApiError:
    return ApiError(403, "SERVICE_BLOCKED", text)
