"""Errors raised by the command layer.

Every command either completes or raises one of these. The API layer turns
them into the uniform error body: a stable code, a message the employee can
act on, and the current state so the screen can refresh itself.
"""

from typing import Any


class DomainError(Exception):
    """A command was refused. `code` is stable; `message` is shown to the employee."""

    def __init__(self, code: str, message: str, **state: Any) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.state = state


class NotAllowed(DomainError):
    """The actor lacks the role or scope for this command."""


class InvalidState(DomainError):
    """The target is not in a state that allows this command."""


class Conflict(DomainError):
    """The command collides with something that already exists."""


class InvalidInput(DomainError):
    """The request itself is malformed or incomplete."""


class Unauthenticated(DomainError):
    """The caller is not signed in, or the session is no longer valid."""


class RateLimited(DomainError):
    """Too many attempts; the caller must wait."""


class Locked(DomainError):
    """The session is locked: it renews nothing until its owner unlocks it."""
