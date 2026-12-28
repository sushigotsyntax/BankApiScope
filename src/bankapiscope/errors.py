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


def access_exceeded(text: str) -> ApiError:
    """Berlin Group ACCESS_EXCEEDED: consented daily AIS multiplicity used up."""
    return ApiError(403, "ACCESS_EXCEEDED", text)


class UkApiError(Exception):
    """UK Open Banking (OBIE-flavoured) error model.

    Shape differs from Berlin Group on purpose — that difference is the
    lesson::

        {"Code": "400 BadRequest", "Id": "<uuid>",
         "Message": "...",
         "Errors": [{"ErrorCode": "UK.OBIE.Field.Invalid",
                     "Message": "...", "Path": "Data.Permissions"}]}

    Codes are OBIE-flavoured where an equivalent exists; a few are
    documented BankApiScope extensions (see docs/api-map.md).
    """

    def __init__(self, status: int, code: str, message: str,
                 path: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.text = message
        self.path = path

    def to_body(self) -> dict:
        import uuid

        error = {"ErrorCode": self.code, "Message": self.text}
        if self.path:
            error["Path"] = self.path
        return {
            "Code": f"{self.status} {_UK_REASONS.get(self.status, 'Error')}",
            "Id": str(uuid.uuid4()),
            "Message": self.text,
            "Errors": [error],
        }


_UK_REASONS = {
    400: "BadRequest", 401: "Unauthorized", 403: "Forbidden",
    404: "NotFound", 409: "Conflict", 422: "UnprocessableEntity",
}


def uk_field_invalid(message: str, path: str | None = None) -> UkApiError:
    return UkApiError(400, "UK.OBIE.Field.Invalid", message, path)


def uk_field_missing(message: str, path: str | None = None) -> UkApiError:
    return UkApiError(400, "UK.OBIE.Field.Missing", message, path)


def uk_not_found(message: str) -> UkApiError:
    return UkApiError(404, "UK.OBIE.Resource.NotFound", message)


def uk_consent_status(message: str) -> UkApiError:
    return UkApiError(403, "UK.OBIE.Resource.InvalidConsentStatus", message)
