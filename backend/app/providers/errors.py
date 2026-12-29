"""Shared provider exception types so SDK/HTTP errors do not leak into domain services."""


class ProviderError(Exception):
    """Base error raised by external storage, vector, or AI providers."""


class ProviderConfigurationError(ProviderError):
    """Raised when a required provider is unconfigured or set to noop."""


class ProviderTransientError(ProviderError):
    """Raised for retryable provider failures (timeouts, 5xx, 429 rate limits)."""

    def __init__(self, message: str, *, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class ProviderPermanentError(ProviderError):
    """Raised for non-retryable provider rejections or configuration mismatches."""
