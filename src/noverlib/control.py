"""Shared runtime controls for every kind of NoverLib handler."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, TypeVar, cast

F = TypeVar("F", bound=Callable[..., Any])
Check = Callable[[Any], bool]

CONTROL_ATTR = "__nover_control__"
DEFAULT_GROUP = "default"
_GROUP_PATTERN = re.compile(r"[\w.-]{1,64}", re.UNICODE)


def normalize_group(name: str) -> str:
    """Validate and normalize a public hook group name."""

    value = name.strip()
    # имя потом торчит в логах тестах и настройках
    # аля пусть с пробелами кокетничает где нибудь в другом месте
    if (
        not _GROUP_PATTERN.fullmatch(value)
        or value.startswith(".")
        or value.endswith(".")
        or ".." in value
    ):
        raise ValueError(
            "hook group must contain 1-64 letters, digits, underscores, dots or hyphens"
        )
    return value


@dataclass(frozen=True, slots=True)
class HookControl:
    """Static controls shared by high-level, integration and Xposed handlers."""

    group: str = DEFAULT_GROUP
    checks: tuple[Check, ...] = ()
    time_limit_ms: float | None = None
    max_slow: int = 3

    def __post_init__(self) -> None:
        object.__setattr__(self, "group", normalize_group(self.group))
        if any(not callable(check) for check in self.checks):
            raise TypeError("every run_if check must be callable")
        if self.time_limit_ms is not None and (
            not math.isfinite(self.time_limit_ms) or self.time_limit_ms <= 0
        ):
            raise ValueError("time limit must be a finite positive number of milliseconds")
        if self.max_slow < 1:
            raise ValueError("max_slow must be at least 1")


def get_hook_control(function: Callable[..., Any]) -> HookControl:
    """Return immutable control metadata attached to a handler function."""

    return cast(HookControl, getattr(function, CONTROL_ATTR, HookControl()))


def _set_control(function: F, control: HookControl) -> F:
    setattr(function, CONTROL_ATTR, control)
    return function


def hook_group(name: str) -> Callable[[F], F]:
    """Place every registration on a function into one runtime group."""

    normalized = normalize_group(name)

    def decorate(function: F) -> F:
        return _set_control(function, replace(get_hook_control(function), group=normalized))

    return decorate


def run_if(check: Check) -> Callable[[F], F]:
    """Run a handler only when check returns true for its event or call."""

    if not callable(check):
        raise TypeError("run_if check must be callable")

    def decorate(function: F) -> F:
        control = get_hook_control(function)
        return _set_control(function, replace(control, checks=(*control.checks, check)))

    return decorate


def time_limit(milliseconds: float, *, max_slow: int = 3) -> Callable[[F], F]:
    """Disable a handler after consecutive calls exceed its time budget."""

    control = HookControl(time_limit_ms=float(milliseconds), max_slow=max_slow)

    def decorate(function: F) -> F:
        current = get_hook_control(function)
        return _set_control(
            function,
            replace(
                current,
                time_limit_ms=control.time_limit_ms,
                max_slow=control.max_slow,
            ),
        )

    return decorate
