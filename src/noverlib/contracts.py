"""Typed values shared by every hook backend."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Generic, TypeVar

T = TypeVar("T")


class Action(StrEnum):
    """What the host should do after a handler returns."""

    KEEP = "keep"
    CANCEL = "cancel"
    CHANGE = "change"
    CHANGE_FINAL = "change_final"


@dataclass(frozen=True, slots=True)
class Decision(Generic[T]):
    """A backend-neutral hook result."""

    # отдельно пишем че делать а не гадаем по none как дед в подвале
    action: Action = Action.KEEP
    value: T | None = None
    reason: str | None = None


def keep() -> Decision[Any]:
    """Continue without changing the payload."""

    return Decision()


def cancel(reason: str | None = None) -> Decision[Any]:
    """Cancel the current host operation."""

    return Decision(action=Action.CANCEL, reason=reason)


def change(value: T) -> Decision[T]:
    """Replace the payload and continue with remaining plugins."""

    return Decision(action=Action.CHANGE, value=value)


def change_final(value: T) -> Decision[T]:
    """Replace the payload and stop further plugin processing."""

    return Decision(action=Action.CHANGE_FINAL, value=value)


@dataclass(slots=True)
class Event:
    """Common context received by declarative handlers."""

    plugin: Any
    name: str
    account: int | None = None

    def keep(self) -> Decision[Any]:
        return keep()

    def cancel(self, reason: str | None = None) -> Decision[Any]:
        return cancel(reason)

    def change(self, value: T) -> Decision[T]:
        return change(value)

    def change_final(self, value: T) -> Decision[T]:
        return change_final(value)


@dataclass(slots=True)
class RequestEvent(Event):
    request: Any = None


@dataclass(slots=True)
class ResponseEvent(Event):
    response: Any = None
    error: Any = None


@dataclass(slots=True)
class UpdateEvent(Event):
    update: Any = None


@dataclass(slots=True)
class UpdatesEvent(Event):
    updates: Any = None


@dataclass(slots=True)
class SendEvent(Event):
    params: Any = None


@dataclass(slots=True)
class AppEvent(Event):
    event: str = ""
