"""Python values delivered by NotificationCenter subscriptions."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Final

_MISSING: Final = object()


@dataclass(frozen=True, slots=True)
class NotificationEvent:
    """One NotificationCenter callback without Java array plumbing."""

    plugin: Any
    name: str | None
    raw_id: int
    account: int | None
    args: tuple[Any, ...] = ()
    data: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.raw_id < 1:
            raise ValueError("raw_id must be a positive integer")
        object.__setattr__(self, "args", tuple(self.args))
        object.__setattr__(self, "data", MappingProxyType(dict(self.data)))

    @property
    def known(self) -> bool:
        """Whether the raw id was resolved from NoverLib's known catalog."""

        return self.name is not None

    @property
    def arg_count(self) -> int:
        return len(self.args)

    def arg(self, index: int, default: Any = _MISSING) -> Any:
        """Read a positional argument with an optional fallback."""

        try:
            return self.args[index]
        except IndexError:
            if default is _MISSING:
                raise
            return default
