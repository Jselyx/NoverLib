"""Side-effect free NotificationCenter subscription decorators."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar, cast

from noverlib.notification.catalog import get_notification_definition

F = TypeVar("F", bound=Callable[..., Any])
NOTIFICATIONS_ATTR = "__nover_notifications__"
ArgCount = int | tuple[int, int] | None


@dataclass(frozen=True, slots=True)
class NotificationInfo:
    """Static subscription data attached to one decorated function."""

    event: str | int
    account: int | None = None
    min_args: int | None = None
    max_args: int | None = None
    throttle: float | None = None
    max_errors: int = 3

    def __post_init__(self) -> None:
        if isinstance(self.event, bool):
            raise TypeError("notification event must be a known name or integer id")
        if isinstance(self.event, str):
            definition = get_notification_definition(self.event)
            object.__setattr__(self, "event", definition.name.value)
        elif not isinstance(self.event, int):
            raise TypeError("notification event must be a known name or integer id")
        elif self.event < 1:
            raise ValueError("raw notification id must be a positive integer")
        if self.account is not None and self.account < 0:
            raise ValueError("account must be zero or greater")
        if self.min_args is not None and self.min_args < 0:
            raise ValueError("minimum argument count cannot be negative")
        if self.max_args is not None and self.max_args < 0:
            raise ValueError("maximum argument count cannot be negative")
        if (
            self.min_args is not None
            and self.max_args is not None
            and self.min_args > self.max_args
        ):
            raise ValueError("minimum argument count cannot exceed maximum")
        if self.throttle is not None and self.throttle <= 0:
            raise ValueError("throttle must be greater than zero seconds")
        if self.max_errors < 1:
            raise ValueError("max_errors must be at least 1")


def _arg_bounds(value: ArgCount) -> tuple[int | None, int | None]:
    if value is None:
        return None, None
    if isinstance(value, bool):
        raise TypeError("args must be an integer or an inclusive (minimum, maximum) pair")
    if isinstance(value, int):
        return value, value
    if not isinstance(value, tuple) or len(value) != 2:
        raise TypeError("args must be an integer or an inclusive (minimum, maximum) pair")
    minimum, maximum = value
    if isinstance(minimum, bool) or isinstance(maximum, bool):
        raise TypeError("argument bounds must be integers")
    if not isinstance(minimum, int) or not isinstance(maximum, int):
        raise TypeError("argument bounds must be integers")
    return minimum, maximum


def _add_info(function: F, info: NotificationInfo) -> F:
    current = tuple(getattr(function, NOTIFICATIONS_ATTR, ()))
    setattr(function, NOTIFICATIONS_ATTR, (*current, info))
    return function


def get_notification_info(function: Callable[..., Any]) -> tuple[NotificationInfo, ...]:
    """Return immutable decorator metadata for a function."""

    return cast(tuple[NotificationInfo, ...], getattr(function, NOTIFICATIONS_ATTR, ()))


class _Notification:
    """Namespace for declarative NotificationCenter subscriptions."""

    def on(
        self,
        event: str | int,
        *,
        account: int | None = None,
        args: ArgCount = None,
        throttle: float | None = None,
        max_errors: int = 3,
    ) -> Callable[[F], F]:
        minimum, maximum = _arg_bounds(args)
        info = NotificationInfo(
            event=event,
            account=account,
            min_args=minimum,
            max_args=maximum,
            throttle=throttle,
            max_errors=max_errors,
        )
        return lambda function: _add_info(function, info)


notification = _Notification()
