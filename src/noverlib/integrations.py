"""Declarative menu, Android intent and file-open integrations."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, TypeVar, cast

from noverlib.contracts import Event

F = TypeVar("F", bound=Callable[..., Any])
INTEGRATIONS_ATTR = "__nover_integrations__"


class IntegrationKind(StrEnum):
    MENU = "menu"
    INTENT_BEFORE = "intent_before"
    INTENT_AFTER = "intent_after"
    FILE = "file"


class MenuPlace(StrEnum):
    MESSAGE = "message"
    DRAWER = "drawer"
    MAIN = "main"
    CHAT = "chat"
    PROFILE = "profile"


class FilePlace(StrEnum):
    UNKNOWN = "UNKNOWN"
    CHAT = "ChatActivity"
    SEARCH = "FilteredSearchView"
    SHARED_MEDIA = "SharedMediaLayout"
    DOWNLOADS = "SearchDownloadsContainer"
    ADMIN_LOG = "ChannelAdminLogActivity"


@dataclass(frozen=True, slots=True)
class MenuInfo:
    place: MenuPlace
    text: str
    item_id: str | None = None
    icon: str | None = None
    subtext: str | None = None
    condition: str | None = None
    priority: int = 0
    max_errors: int = 3
    kind: IntegrationKind = field(default=IntegrationKind.MENU, init=False)

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("menu text cannot be empty")
        _check_max_errors(self.max_errors)


@dataclass(frozen=True, slots=True)
class IntentInfo:
    before: bool
    scheme: str | None = None
    host: str | None = None
    path: str | None = None
    required_query: tuple[str, ...] = ()
    priority: int = 0
    action: str | None = None
    allow_flags: tuple[int, ...] = ()
    deny_flags: tuple[int, ...] = ()
    mime_type: str | None = None
    categories: tuple[str, ...] = ()
    max_errors: int = 3

    @property
    def kind(self) -> IntegrationKind:
        return IntegrationKind.INTENT_BEFORE if self.before else IntegrationKind.INTENT_AFTER

    def __post_init__(self) -> None:
        if self.allow_flags and self.deny_flags:
            # include и exclude вместе это ты уже сам с собой споришь
            raise ValueError("allow_flags and deny_flags cannot be used together")
        if any(not item for item in self.required_query):
            raise ValueError("required query names cannot be empty")
        _check_max_errors(self.max_errors)


@dataclass(frozen=True, slots=True)
class FileInfo:
    extension: str
    only_places: tuple[FilePlace, ...] = ()
    except_places: tuple[FilePlace, ...] = ()
    icon: Callable[[], Any] | None = None
    max_errors: int = 3
    kind: IntegrationKind = field(default=IntegrationKind.FILE, init=False)

    def __post_init__(self) -> None:
        # точку мб написали мб нет мне ваще без разницы убрал и погнали
        # в каждом callback это повторять не собираюсь
        # сикс севен строк кода сэкономил
        normalized = self.extension.strip().lower().lstrip(".")
        if not normalized or any(char in normalized for char in "/\\"):
            raise ValueError("file extension must be a plain extension like 'pdf'")
        if self.only_places and self.except_places:
            raise ValueError("only_places and except_places cannot be used together")
        _check_max_errors(self.max_errors)
        object.__setattr__(self, "extension", normalized)


IntegrationInfo = MenuInfo | IntentInfo | FileInfo


@dataclass(slots=True)
class MenuClick(Event, Mapping[str, Any]):
    """Menu callback context with both attributes and mapping access."""

    context: Mapping[str, Any] = field(default_factory=dict)

    def __getitem__(self, key: str) -> Any:
        return self.context[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self.context)

    def __len__(self) -> int:
        return len(self.context)

    def get(self, key: str, default: Any = None) -> Any:
        return self.context.get(key, default)


@dataclass(slots=True)
class IntentEvent(Event, Mapping[str, Any]):
    """Values extracted by ExteraGram from an Android intent."""

    data: Mapping[str, Any] = field(default_factory=dict)

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self.data)

    def __len__(self) -> int:
        return len(self.data)

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def stop(self) -> bool:
        """Stop later before-handlers and the original Java intent handler."""

        # именно true не truthy не решение не магия
        # true
        # вот такая кнопка стоп у дедов
        return True


@dataclass(slots=True)
class FileOpen(Event):
    """A file selected in one of ExteraGram's supported screens."""

    place: Any = None
    file: Any = None
    file_name: str = ""
    message: Any = None
    activity: Any = None
    parent_fragment: Any | None = None
    raw: Any = None


def _check_max_errors(value: int) -> None:
    if value < 1:
        raise ValueError("max_errors must be at least 1")


def _add_info(function: F, info: IntegrationInfo) -> F:
    current = tuple(getattr(function, INTEGRATIONS_ATTR, ()))
    setattr(function, INTEGRATIONS_ATTR, (*current, info))
    return function


def get_integration_info(function: Callable[..., Any]) -> tuple[IntegrationInfo, ...]:
    """Return immutable integration metadata attached to a function."""

    return cast(tuple[IntegrationInfo, ...], getattr(function, INTEGRATIONS_ATTR, ()))


class _Menu:
    def item(
        self,
        place: MenuPlace,
        text: str,
        *,
        item_id: str | None = None,
        icon: str | None = None,
        subtext: str | None = None,
        condition: str | None = None,
        priority: int = 0,
        max_errors: int = 3,
    ) -> Callable[[F], F]:
        info = MenuInfo(
            place,
            text,
            item_id,
            icon,
            subtext,
            condition,
            priority,
            max_errors,
        )
        return lambda function: _add_info(function, info)


class _Intent:
    def before(self, **filters: Any) -> Callable[[F], F]:
        return self._decorate(True, filters)

    def after(self, **filters: Any) -> Callable[[F], F]:
        return self._decorate(False, filters)

    @staticmethod
    def _decorate(before: bool, filters: dict[str, Any]) -> Callable[[F], F]:
        # неизвестный фильтр молча не пропускаю
        # потом ищи почему твой mesage_type никто не читает
        # окак одной буквы нет
        # и три часа тоже нет
        known = {
            "scheme",
            "host",
            "path",
            "required_query",
            "priority",
            "action",
            "allow_flags",
            "deny_flags",
            "mime_type",
            "categories",
            "max_errors",
        }
        unknown = sorted(filters.keys() - known)
        if unknown:
            raise TypeError(f"unknown intent filter(s): {', '.join(unknown)}")
        sequence_names = (
            "required_query",
            "allow_flags",
            "deny_flags",
            "categories",
        )
        for name in sequence_names:
            if name in filters:
                filters[name] = tuple(filters[name])
        info = IntentInfo(before=before, **filters)
        return lambda function: _add_info(function, info)


class _Files:
    def open(
        self,
        extension: str,
        *,
        only_places: tuple[FilePlace, ...] = (),
        except_places: tuple[FilePlace, ...] = (),
        icon: Callable[[], Any] | None = None,
        max_errors: int = 3,
    ) -> Callable[[F], F]:
        info = FileInfo(extension, tuple(only_places), tuple(except_places), icon, max_errors)
        return lambda function: _add_info(function, info)


menu = _Menu()
intent = _Intent()
files = _Files()
