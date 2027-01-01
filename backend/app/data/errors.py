"""Errors raised by external data clients, independent of the web framework."""


class DataSourceError(Exception):
    """Base error for failures talking to an external data provider."""

    def __init__(self, source: str, message: str) -> None:
        super().__init__(message)
        self.source = source
        self.message = message


class TickerNotFoundError(DataSourceError):
    """The provider has no company for the requested ticker."""

    def __init__(self, source: str, ticker: str) -> None:
        super().__init__(source, f"No company found for ticker '{ticker}' ({source}).")
        self.ticker = ticker


class RateLimitError(DataSourceError):
    """The provider rejected the request because a rate limit or quota was reached."""


class UpstreamError(DataSourceError):
    """The provider failed, rejected the request, or returned an unusable response."""
