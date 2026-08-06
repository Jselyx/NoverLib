"""Small compatibility facade over the exteraGram host modules."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from importlib import import_module
from typing import TYPE_CHECKING, Any

__all__ = [
    "ANDROID_HOST",
    "HostAppEvent",
    "HostBasePlugin",
    "HostHookResult",
    "HostHookStrategy",
    "app_event_name",
    "make_file_info",
    "make_intent_info",
    "make_menu_item",
]

if TYPE_CHECKING:
    # майпа хочет тип а андроид модуль на пк не хочет жить
    # нарисую второй такой же класс че делать
    # спасибо за работу
    ANDROID_HOST: bool

    class HostHookStrategy(Enum):
        CANCEL = "cancel"
        MODIFY = "modify"
        DEFAULT = "default"
        MODIFY_FINAL = "modify_final"

    class HostAppEvent(Enum):
        START = "start"
        STOP = "stop"
        PAUSE = "pause"
        RESUME = "resume"

    @dataclass
    class HostHookResult:
        strategy: HostHookStrategy = HostHookStrategy.DEFAULT
        request: Any = None
        response: Any = None
        update: Any = None
        updates: Any = None
        error: Any = None
        params: Any = None

    class HostBasePlugin:
        id: str
        name: str
        _desktop_hooks: list[tuple[str, bool, int]]
        _desktop_send_priorities: list[int]
        _desktop_logs: list[str]
        _desktop_settings: dict[str, Any]
        _desktop_xposed: list[dict[str, Any]]
        _desktop_menus: list[Any]
        _desktop_intents: list[tuple[Any, str]]
        _desktop_files: list[Any]

        def __init__(self) -> None: ...
        def add_hook(self, name: str, match_substring: bool = False, priority: int = 0) -> None: ...
        def add_on_send_message_hook(self, priority: int = 0) -> None: ...
        def get_setting(self, key: str, default: Any = None) -> Any: ...
        def set_setting(self, key: str, value: Any, reload_settings: bool = False) -> None: ...
        def log(self, message: str) -> None: ...
        def hook_method(self, member: Any, **kwargs: Any) -> Any: ...
        def hook_all_methods(self, owner: Any, name: str, **kwargs: Any) -> list[Any]: ...
        def hook_all_constructors(self, owner: Any, **kwargs: Any) -> list[Any]: ...
        def add_menu_item(self, data: Any) -> str | None: ...
        def add_intent_hook(self, info: Any, type: Any) -> Any: ...
        def add_file_hook(self, info: Any) -> Any: ...

else:
    try:
        import base_plugin as _base_plugin

        HostAppEvent = _base_plugin.AppEvent
        HostBasePlugin = _base_plugin.BasePlugin
        HostHookResult = _base_plugin.HookResult
        HostHookStrategy = _base_plugin.HookStrategy
        ANDROID_HOST = True
    except ImportError:
        # ток если модуля нет если он сам взорвался пусть орет как есть
        ANDROID_HOST = False

        class HostHookStrategy(Enum):
            CANCEL = "cancel"
            MODIFY = "modify"
            DEFAULT = "default"
            MODIFY_FINAL = "modify_final"

        class HostAppEvent(Enum):
            START = "start"
            STOP = "stop"
            PAUSE = "pause"
            RESUME = "resume"

        @dataclass
        class HostHookResult:
            strategy: HostHookStrategy = HostHookStrategy.DEFAULT
            request: Any = None
            response: Any = None
            update: Any = None
            updates: Any = None
            error: Any = None
            params: Any = None

        class HostBasePlugin:
            """Desktop fake which records host calls for tests and IDE examples."""

            id = "desktop_plugin"
            name = "Desktop plugin"

            def __init__(self) -> None:
                self._desktop_hooks: list[tuple[str, bool, int]] = []
                self._desktop_send_priorities: list[int] = []
                self._desktop_logs: list[str] = []
                self._desktop_settings: dict[str, Any] = {}
                self._desktop_xposed: list[dict[str, Any]] = []
                self._desktop_menus: list[Any] = []
                self._desktop_intents: list[tuple[Any, str]] = []
                self._desktop_files: list[Any] = []

            def add_hook(
                self,
                name: str,
                match_substring: bool = False,
                priority: int = 0,
            ) -> None:
                self._desktop_hooks.append((name, match_substring, priority))

            def add_on_send_message_hook(self, priority: int = 0) -> None:
                self._desktop_send_priorities.append(priority)

            def get_setting(self, key: str, default: Any = None) -> Any:
                return self._desktop_settings.get(key, default)

            def set_setting(self, key: str, value: Any, reload_settings: bool = False) -> None:
                del reload_settings
                self._desktop_settings[key] = value

            def log(self, message: str) -> None:
                self._desktop_logs.append(message)

            def hook_method(self, member: Any, **kwargs: Any) -> Any:
                # тут не икспозед тут коробка для callback
                # положили
                # потом тест достал
                # домашний ART за 300 рублей строить не буду
                record = {"member": member, **kwargs}
                self._desktop_xposed.append(record)
                return record

            def hook_all_methods(self, owner: Any, name: str, **kwargs: Any) -> list[Any]:
                record = {"owner": owner, "name": name, "all_methods": True, **kwargs}
                self._desktop_xposed.append(record)
                return [record]

            def hook_all_constructors(self, owner: Any, **kwargs: Any) -> list[Any]:
                record = {"owner": owner, "all_constructors": True, **kwargs}
                self._desktop_xposed.append(record)
                return [record]

            def add_menu_item(self, data: Any) -> str | None:
                self._desktop_menus.append(data)
                return getattr(data, "item_id", None) or f"menu-{len(self._desktop_menus)}"

            def add_intent_hook(self, info: Any, type: Any) -> Any:
                hook_type = str(getattr(type, "name", type)).lower()
                self._desktop_intents.append((info, hook_type))
                return f"intent-{len(self._desktop_intents)}"

            def add_file_hook(self, info: Any) -> Any:
                self._desktop_files.append(info)
                return f"file-{len(self._desktop_files)}"


def app_event_name(event: Any) -> str:
    """Normalize Java/Python enum values without trusting their exact representation."""

    # то enum то java штука ну крч достаем имя как получится
    name = getattr(event, "name", None)
    if isinstance(name, str):
        return name.lower()
    value = getattr(event, "value", event)
    return str(value).lower()


@dataclass(frozen=True, slots=True)
class _DesktopData:
    values: dict[str, Any]

    def __getattr__(self, name: str) -> Any:
        try:
            return self.values[name]
        except KeyError as error:
            raise AttributeError(name) from error


def make_menu_item(**values: Any) -> Any:
    """Build the current host MenuItemData without importing Android modules on desktop."""

    if not ANDROID_HOST:
        return _DesktopData(values)
    # импорт тут да
    # выше его нет на пк
    # айпад кид щас вынесет наверх и тесты бем бем бем
    base = import_module("base_plugin")
    places = {
        "message": base.MenuItemType.MESSAGE_CONTEXT_MENU,
        "drawer": base.MenuItemType.DRAWER_MENU,
        "main": base.MenuItemType.MAIN_MENU,
        "chat": base.MenuItemType.CHAT_ACTION_MENU,
        "profile": base.MenuItemType.PROFILE_ACTION_MENU,
    }
    values["menu_type"] = places[values.pop("place")]
    return base.MenuItemData(**values)


def make_intent_info(*, before: bool, **values: Any) -> tuple[Any, Any]:
    """Build an intent handler and its host enum value."""

    if not ANDROID_HOST:
        return _DesktopData(values), "before" if before else "after"
    # инфа в одном модуле phase в другом чисто квест собери хук сам
    base = import_module("base_plugin")
    manager = import_module("intents").IntentsManager
    hook_type = base.IntentHookType.BEFORE if before else base.IntentHookType.AFTER
    return manager.HandlerInfo(**values), hook_type


def make_file_info(**values: Any) -> Any:
    """Build FilesController.FileInfo and translate stable place names."""

    if not ANDROID_HOST:
        return _DesktopData(values)
    controller = import_module("file_utils").FilesController
    # снаружи строка
    # внутри их enum
    # склеиваю в последний момент и никто никому не пукает
    for key in ("whitelist_places", "blacklist_places"):
        values[key] = [getattr(controller.Place, item) for item in values[key]]
    return controller.FileInfo(**values)
