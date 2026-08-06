"""Typed settings schema rendered into exteraGram setting rows."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module
from typing import Any, ClassVar, Generic, TypeVar, cast

from noverlib.errors import ConfigError

T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class DesktopRow:
    """Desktop representation used by tests and documentation examples."""

    kind: str
    values: dict[str, Any]


class Item:
    """Base declaration kept in class definition order."""

    host_type: ClassVar[str]
    text: str

    def __init__(self) -> None:
        self.name = ""

    def __set_name__(self, owner: type[Any], name: str) -> None:
        del owner
        self.name = name


class Value(Item, Generic[T]):
    """Persistent typed setting descriptor."""

    def __init__(
        self,
        text: str,
        default: T,
        *,
        key: str | None = None,
        subtext: str = "",
        icon: str = "",
        link: str = "",
    ) -> None:
        super().__init__()
        self.text = text
        self.default = default
        self.key = key
        self.subtext = subtext
        self.icon = icon
        self.link = link

    @property
    def saved_key(self) -> str:
        return self.key or self.name

    def __get__(self, instance: Settings | None, owner: type[Settings]) -> T | Value[T]:
        del owner
        if instance is None:
            return self
        return cast(T, instance._read(self))

    def __set__(self, instance: Settings, value: T) -> None:
        instance._write(self, value)

    def valid(self, value: Any) -> bool:
        return True

    def row_values(self, settings: Settings) -> dict[str, Any]:
        return {
            "key": self.saved_key,
            "text": self.text,
            "default": self.default,
            "subtext": self.subtext,
            "icon": self.icon,
            "on_change": settings._change_callback(self),
            "link_alias": self.link,
        }


class Switch(Value[bool]):
    host_type = "Switch"

    def valid(self, value: Any) -> bool:
        return type(value) is bool


class Selector(Value[int]):
    host_type = "Selector"

    def __init__(
        self,
        text: str,
        items: list[str] | tuple[str, ...],
        default: int = 0,
        **kwargs: Any,
    ) -> None:
        if not items:
            raise ConfigError("Selector needs at least one item")
        self.items = tuple(items)
        super().__init__(text, default, **kwargs)
        if not self.valid(default):
            raise ConfigError(f"Selector default {default} is outside its items")

    def valid(self, value: Any) -> bool:
        return type(value) is int and 0 <= value < len(self.items)

    def row_values(self, settings: Settings) -> dict[str, Any]:
        values = super().row_values(settings)
        values["items"] = list(self.items)
        values.pop("subtext")
        return values


class Input(Value[str]):
    host_type = "Input"

    def valid(self, value: Any) -> bool:
        return isinstance(value, str)


class EditText(Value[str]):
    host_type = "EditText"

    def __init__(
        self,
        hint: str,
        default: str = "",
        *,
        multiline: bool = False,
        max_length: int = 0,
        mask: str = "",
        key: str | None = None,
    ) -> None:
        super().__init__(hint, default, key=key)
        self.hint = hint
        self.multiline = multiline
        self.max_length = max_length
        self.mask = mask

    def valid(self, value: Any) -> bool:
        return isinstance(value, str) and (not self.max_length or len(value) <= self.max_length)

    def row_values(self, settings: Settings) -> dict[str, Any]:
        return {
            "key": self.saved_key,
            "hint": self.hint,
            "default": self.default,
            "multiline": self.multiline,
            "max_length": self.max_length,
            "mask": self.mask,
            "on_change": settings._change_callback(self),
        }


class Header(Item):
    host_type = "Header"

    def __init__(self, text: str) -> None:
        super().__init__()
        self.text = text


class Divider(Item):
    host_type = "Divider"

    def __init__(self, text: str = "") -> None:
        super().__init__()
        self.text = text


class Text(Item):
    host_type = "Text"

    def __init__(
        self,
        text: str,
        *,
        subtext: str = "",
        icon: str = "",
        accent: bool = False,
        red: bool = False,
        click: str | None = None,
        link: str = "",
    ) -> None:
        super().__init__()
        self.text = text
        self.subtext = subtext
        self.icon = icon
        self.accent = accent
        self.red = red
        self.click = click
        self.link = link


class Settings:
    """Base class for a plugin's typed settings declaration."""

    _items: ClassVar[tuple[Item, ...]] = ()

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        # иду по классам снизу вверх чтоб override реально был override
        # dir все сортирует
        # спасибо не надо у меня настройки не словарь для первоклашки
        items: dict[str, Item] = {}
        for base in reversed(cls.__mro__[1:]):
            items.update({item.name: item for item in getattr(base, "_items", ())})
        items.update(
            {
                name: value
                for name, value in cls.__dict__.items()
                if isinstance(value, Item)
            }
        )
        cls._items = tuple(items.values())

    def __init__(self, plugin: Any) -> None:
        self.plugin = plugin

    def rows(self) -> list[Any]:
        result = [self._row(item) for item in self._items]
        result.extend(self.extra_rows())
        return result

    def extra_rows(self) -> list[Any]:
        """Override to append raw host setting rows."""

        return []

    def get(self, name: str) -> Any:
        item = self._value(name)
        return self._read(item)

    def set(self, name: str, value: Any, *, reload: bool = False) -> None:
        self._write(self._value(name), value, reload=reload)

    def as_dict(self) -> dict[str, Any]:
        return {
            item.name: self._read(item)
            for item in self._items
            if isinstance(item, Value)
        }

    def _value(self, name: str) -> Value[Any]:
        for item in self._items:
            if item.name == name and isinstance(item, Value):
                return item
        raise KeyError(name)

    def _read(self, item: Value[Any]) -> Any:
        value = self.plugin.get_setting(item.saved_key, item.default)
        if item.valid(value):
            return value
        # старый json может принести любую хуйню
        # проверю щас а не когда экран уже лег
        self.plugin.log(
            f"NoverLib ignored invalid setting {item.saved_key!r}: {value!r}; "
            f"using {item.default!r}"
        )
        return item.default

    def _write(self, item: Value[Any], value: Any, *, reload: bool = False) -> None:
        if not item.valid(value):
            raise ConfigError(
                f"invalid value for setting {item.name}: {value!r}",
                details={"setting": item.name, "value": repr(value)},
            )
        self.plugin.set_setting(item.saved_key, value, reload_settings=reload)

    def _change_callback(self, item: Value[Any]) -> Any:
        method = getattr(self, f"on_{item.name}_change", None)

        def changed(value: Any) -> None:
            self._write(item, value)
            if method is not None:
                method(value)

        return changed

    def _row(self, item: Item) -> Any:
        values: dict[str, Any]
        if isinstance(item, Value):
            values = item.row_values(self)
        elif isinstance(item, Text):
            click = getattr(self, item.click) if item.click else None
            values = {
                "text": item.text,
                "subtext": item.subtext,
                "icon": item.icon,
                "accent": item.accent,
                "red": item.red,
                "on_click": click,
                "link_alias": item.link,
            }
        else:
            values = {"text": item.text}
        values = {
            key: value
            for key, value in values.items()
            if value is not None and value != ""
        }
        # на пк обычные строки настроек
        # мокать весь телеграм ради одного тумблера это для айпад кидов
        # мне запускать тест надо а не фильм снимать
        try:
            host_settings = import_module("ui.settings")
        except ImportError:
            return DesktopRow(item.host_type, values)
        return getattr(host_settings, item.host_type)(**values)
