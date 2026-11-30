"""Domain exception hierarchy.

Services raise these; the API layer translates them to HTTP responses in a
single place (see ``app.main``). This keeps business logic free of HTTP
concerns and makes error handling consistent across endpoints.
"""

from __future__ import annotations


class TestPilotError(Exception):
    """Base class for all expected, handled application errors."""

    __test__ = False  # stop pytest trying to collect this as a test class

    status_code: int = 500
    error_code: str = "internal_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class InvalidSourceError(TestPilotError):
    """The submitted source code or filename failed validation."""

    status_code = 422
    error_code = "invalid_source"


class SourceTooLargeError(TestPilotError):
    """The submitted source exceeds the configured size limit."""

    status_code = 413
    error_code = "source_too_large"


class AnalysisError(TestPilotError):
    """Analysis could not be completed due to an internal failure."""

    status_code = 500
    error_code = "analysis_failed"
