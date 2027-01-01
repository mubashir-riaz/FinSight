"""Typed errors raised by AI agents."""


class AgentError(Exception):
    """Raised when an agent fails to produce a valid structured result."""

    def __init__(self, agent_name: str, message: str, *, cause: Exception | None = None) -> None:
        super().__init__(message)
        self.agent_name = agent_name
        self.message = message
        self.cause = cause
