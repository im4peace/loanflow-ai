from loanflow.domain.errors import LoanFlowError


class DocumentError(LoanFlowError):
    """A document was rejected. ``code`` is a stable machine-readable reason."""

    code = "DOCUMENT_REJECTED"


class InvalidFilenameError(DocumentError):
    code = "INVALID_FILENAME"


class UnsupportedFileTypeError(DocumentError):
    code = "UNSUPPORTED_FILE_TYPE"


class FileTooLargeError(DocumentError):
    code = "FILE_TOO_LARGE"


class MalformedDocumentError(DocumentError):
    code = "MALFORMED_DOCUMENT"


class UnsafeDocumentError(DocumentError):
    code = "UNSAFE_DOCUMENT_FEATURES"


class DocumentLimitError(DocumentError):
    code = "DOCUMENT_LIMIT_EXCEEDED"


class DocumentPolicyError(LoanFlowError):
    """Raised when something would send raw document text to a disallowed destination."""
