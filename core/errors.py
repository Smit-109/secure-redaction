"""Machine-readable error codes and structured exceptions."""

from __future__ import annotations

from enum import StrEnum


class ErrorCode(StrEnum):
    INVALID_INPUT_PATH = "INVALID_INPUT_PATH"
    SYMLINK_REJECTED = "SYMLINK_REJECTED"
    UNSUPPORTED_FORMAT = "UNSUPPORTED_FORMAT"
    MALFORMED_PDF = "MALFORMED_PDF"
    ENCRYPTED_PDF_UNSUPPORTED = "ENCRYPTED_PDF_UNSUPPORTED"
    RESOURCE_LIMIT_EXCEEDED = "RESOURCE_LIMIT_EXCEEDED"
    WORKER_FAILED = "WORKER_FAILED"
    WORKER_TIMEOUT = "WORKER_TIMEOUT"
    STALE_PLAN = "STALE_PLAN"
    INVALID_PLAN = "INVALID_PLAN"
    INVALID_POLICY = "INVALID_POLICY"
    UNREVIEWED_SUGGESTIONS = "UNREVIEWED_SUGGESTIONS"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"
    VERIFIER_DISAGREEMENT = "VERIFIER_DISAGREEMENT"
    RECEIPT_INVALID = "RECEIPT_INVALID"
    ATOMIC_EXPORT_FAILED = "ATOMIC_EXPORT_FAILED"
    UNAUTHORIZED = "UNAUTHORIZED"
    FORBIDDEN = "FORBIDDEN"
    NOT_FOUND = "NOT_FOUND"


EXIT_CODES: dict[ErrorCode, int] = {
    ErrorCode.INVALID_INPUT_PATH: 2,
    ErrorCode.SYMLINK_REJECTED: 2,
    ErrorCode.UNSUPPORTED_FORMAT: 3,
    ErrorCode.MALFORMED_PDF: 4,
    ErrorCode.ENCRYPTED_PDF_UNSUPPORTED: 5,
    ErrorCode.RESOURCE_LIMIT_EXCEEDED: 6,
    ErrorCode.WORKER_FAILED: 7,
    ErrorCode.WORKER_TIMEOUT: 7,
    ErrorCode.STALE_PLAN: 8,
    ErrorCode.INVALID_PLAN: 8,
    ErrorCode.INVALID_POLICY: 8,
    ErrorCode.UNREVIEWED_SUGGESTIONS: 9,
    ErrorCode.VERIFICATION_FAILED: 10,
    ErrorCode.VERIFIER_DISAGREEMENT: 10,
    ErrorCode.RECEIPT_INVALID: 11,
    ErrorCode.ATOMIC_EXPORT_FAILED: 12,
    ErrorCode.UNAUTHORIZED: 13,
    ErrorCode.FORBIDDEN: 13,
    ErrorCode.NOT_FOUND: 14,
}


class RedactionError(Exception):
    """Structured domain error carrying a stable machine-readable code."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        details: dict[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    @property
    def exit_code(self) -> int:
        return EXIT_CODES.get(self.code, 1)

    def to_dict(self) -> dict[str, object]:
        return {
            "error_code": self.code.value,
            "message": self.message,
            "details": self.details,
        }
