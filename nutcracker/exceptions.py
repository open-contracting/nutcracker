"""Exceptions raised by this package."""


class NutcrackerError(Exception):
    """Base class for exceptions from within this package."""


class ConversionError(NutcrackerError):
    """Raised if a converter fails, or isn't installed."""


class UnavailableError(ConversionError):
    """Raised if a tool that a conversion needs isn't installed, or doesn't finish in time."""


class TimeoutConversionError(ConversionError):
    """Raised if LibreOffice doesn't finish in time. Unlike :class:`UnavailableError`, its failure is cached."""
