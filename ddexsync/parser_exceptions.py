"""This module contains custom exceptions for the parser."""


class ParsingError(Exception):
    """Base exception class for errors in parsing PDF content."""

    def __init__(self, message="Error occurred while parsing PDF content.",
                 value=None):
        """Initialize the ParsingError class."""
        self.message = message
        self.value = value
        super().__init__(self.message)

    def __str__(self):
        """Return the error message."""
        if self.value is not None:
            return f"{self.message} Details: {self.value}"
        return self.message


class NoLinesError(ParsingError):
    """Exception raised for missing line data.."""

    def __init__(self, value=None):
        """Initialize the MissingLineDataError class."""
        super().__init__(message="No lines found.", value=value)


class NoExamError(ParsingError):
    """Exception raised for missing Exam/QA sequences."""

    def __init__(self, value=None):
        """Initialize the NoExamError class."""
        super().__init__(message="No QA sequences found.", value=value)


class PageMismatchError(ParsingError):
    """Exception raised for mismatched page numbers."""

    def __init__(self, value=None):
        """Initialize the PageMismatchError class."""
        super().__init__(message="Page numbers do not match.", value=value)


class AttorneyReError(ParsingError):
    def __init__(self, value=None):
        """Initialize the PageMismatchError class."""
        super().__init__(message="ATTORNEY_RE failed to detect attorney.", value=value)


class ExamReError(ParsingError):
    def __init__(self, value=None):
        super().__init__(message="EXAM_RE failed to detect start of exam.", value=value)


class NoTextError(ParsingError):
    def __init__(self, value=None):
        super().__init__(message="PDF missing text.", value=value)

class MissingExamError(ParsingError):
    def __init__(self, value):
        super().__init__(message="Failed to detect exam change.", value=value)

class ExtraExamError(ParsingError):
    def __init__(self, value):
        super().__init__(message="Detected start of exam not in given index.", value=value)
