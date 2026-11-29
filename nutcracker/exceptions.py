"""Exceptions raised by this package."""


class NutcrackerError(Exception):
    """Base class for exceptions from within this package."""


class ConversionError(NutcrackerError):
    """Raised if a converter fails, or isn't installed."""
