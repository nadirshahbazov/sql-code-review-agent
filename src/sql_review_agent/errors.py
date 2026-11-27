"""Errors suitable for presenting to users without exposing internal data."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """A short, actionable failure whose message and details are safe to return."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        *,
        retryable: bool = False,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.retryable = retryable
        self.details = [] if details is None else details

    def envelope(self, request_id: str) -> dict[str, Any]:
        return {
            "schema_version": "1.0",
            "code": self.code,
            "message": self.message,
            "details": self.details,
            "request_id": request_id,
            "retryable": self.retryable,
        }
