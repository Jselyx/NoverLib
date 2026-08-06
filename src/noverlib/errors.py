"""Public exception hierarchy with stable machine-readable codes."""

from __future__ import annotations

from typing import Any


class NoverError(Exception):
    """Base error raised by NoverLib."""

    code = "NOVER_ERROR"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def __str__(self) -> str:
        return self.message


class ConfigError(NoverError):
    """The plugin declaration is invalid."""

    code = "CONFIG_ERROR"


class SdkError(NoverError):
    """The host SDK cannot provide a requested feature."""

    code = "SDK_ERROR"


class RegisterError(NoverError):
    """A handler could not be registered."""

    code = "REGISTER_ERROR"


class FindError(NoverError):
    """A Java class, method, constructor, or field could not be found."""

    code = "FIND_ERROR"


class HandlerError(NoverError):
    """A user handler failed while running."""

    code = "HANDLER_ERROR"


class StateError(NoverError):
    """Persisted state is invalid or inaccessible."""

    code = "STATE_ERROR"


class DevServerError(NoverError):
    """The ExteraGram development server rejected or lost a request."""

    code = "DEV_SERVER_ERROR"
