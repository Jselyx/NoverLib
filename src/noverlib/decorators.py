"""Side-effect free decorators used by NoverPlugin discovery."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, TypeVar, cast

F = TypeVar("F", bound=Callable[..., Any])
HANDLERS_ATTR = "__nover_handlers__"


class HookKind(StrEnum):
    LOAD = "load"
    UNLOAD = "unload"
    APP = "app"
    REQUEST = "request"
    RESPONSE = "response"
    UPDATE = "update"
    UPDATES = "updates"
    SEND = "send"


@dataclass(frozen=True, slots=True)
class HandlerInfo:
    """Static registration data attached to a decorated function."""

    kind: HookKind
    names: tuple[str, ...] = ()
    priority: int = 0
    match_substring: bool = False
    app_event: str | None = None
    max_errors: int = 3

    def __post_init__(self) -> None:
        if self.max_errors < 1:
            raise ValueError("max_errors must be at least 1")
        if any(not name for name in self.names):
            raise ValueError("hook names cannot be empty")


def _add_info(function: F, info: HandlerInfo) -> F:
    # декор пока ток бумажку на функцию приклеил никуда не лезем
    current = tuple(getattr(function, HANDLERS_ATTR, ()))
    setattr(function, HANDLERS_ATTR, (*current, info))
    return function


def get_handler_info(function: Callable[..., Any]) -> tuple[HandlerInfo, ...]:
    """Return immutable decorator metadata for a function."""

    return cast(tuple[HandlerInfo, ...], getattr(function, HANDLERS_ATTR, ()))


class _On:
    """Namespace containing every high-level event decorator."""

    def load(self, function: F | None = None, *, max_errors: int = 3) -> F | Callable[[F], F]:
        return self._plain(HookKind.LOAD, function, max_errors=max_errors)

    def unload(self, function: F | None = None, *, max_errors: int = 3) -> F | Callable[[F], F]:
        return self._plain(HookKind.UNLOAD, function, max_errors=max_errors)

    def start(self, function: F) -> F:
        return _add_info(function, HandlerInfo(HookKind.APP, app_event="start"))

    def stop(self, function: F) -> F:
        return _add_info(function, HandlerInfo(HookKind.APP, app_event="stop"))

    def pause(self, function: F) -> F:
        return _add_info(function, HandlerInfo(HookKind.APP, app_event="pause"))

    def resume(self, function: F) -> F:
        return _add_info(function, HandlerInfo(HookKind.APP, app_event="resume"))

    def app(self, event: str, *, max_errors: int = 3) -> Callable[[F], F]:
        normalized = event.strip().lower()
        if normalized not in {"start", "stop", "pause", "resume"}:
            raise ValueError(f"unknown app event: {event}")
        return lambda function: _add_info(
            function,
            HandlerInfo(HookKind.APP, app_event=normalized, max_errors=max_errors),
        )

    def request(
        self,
        *names: str,
        priority: int = 0,
        match_substring: bool = False,
        max_errors: int = 3,
    ) -> Callable[[F], F]:
        return self._named(HookKind.REQUEST, names, priority, match_substring, max_errors)

    def response(
        self,
        *names: str,
        priority: int = 0,
        match_substring: bool = False,
        max_errors: int = 3,
    ) -> Callable[[F], F]:
        return self._named(HookKind.RESPONSE, names, priority, match_substring, max_errors)

    def update(
        self,
        *names: str,
        priority: int = 0,
        match_substring: bool = False,
        max_errors: int = 3,
    ) -> Callable[[F], F]:
        return self._named(HookKind.UPDATE, names, priority, match_substring, max_errors)

    def updates(
        self,
        *names: str,
        priority: int = 0,
        match_substring: bool = False,
        max_errors: int = 3,
    ) -> Callable[[F], F]:
        return self._named(HookKind.UPDATES, names, priority, match_substring, max_errors)

    def send(self, *, priority: int = 0, max_errors: int = 3) -> Callable[[F], F]:
        return lambda function: _add_info(
            function,
            HandlerInfo(HookKind.SEND, priority=priority, max_errors=max_errors),
        )

    @staticmethod
    def _plain(
        kind: HookKind,
        function: F | None,
        *,
        max_errors: int,
    ) -> F | Callable[[F], F]:
        def decorate(fn: F) -> F:
            return _add_info(fn, HandlerInfo(kind, max_errors=max_errors))

        return decorate(function) if function else decorate

    @staticmethod
    def _named(
        kind: HookKind,
        names: tuple[str, ...],
        priority: int,
        match_substring: bool,
        max_errors: int,
    ) -> Callable[[F], F]:
        if not names:
            raise ValueError(f"{kind.value} needs at least one name")
        # пробелы обрежу
        # пустое имя не хук а воздух
        # потом хост молчит и ты такой а ничо тот факт что я все написал
        normalized = tuple(name.strip() for name in names)
        info = HandlerInfo(kind, normalized, priority, match_substring, max_errors=max_errors)
        return lambda function: _add_info(function, info)


on = _On()
