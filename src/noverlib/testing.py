"""Desktop harness for exercising plugins without Android or Java."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Generic, TypeVar

from noverlib._host import ANDROID_HOST, HostHookResult
from noverlib.errors import StateError
from noverlib.plugin import NoverPlugin

P = TypeVar("P", bound=NoverPlugin)


@dataclass(slots=True)
class FakeXposedParam:
    """Small MethodHookParam replacement used by the desktop harness."""

    args: list[Any]
    thisObject: Any = None
    method: Any = None
    _result: Any = None
    result_was_set: bool = False

    def getResult(self) -> Any:
        return self._result

    def setResult(self, value: Any) -> None:
        self._result = value
        self.result_was_set = True


@dataclass(frozen=True, slots=True)
class XposedRun:
    result: Any
    args: tuple[Any, ...]
    original_called: bool
    result_was_set: bool


class PluginHarness(Generic[P]):
    """Drive the desktop HostBasePlugin fake through stable test helpers."""

    def __init__(self, plugin: type[P] | P) -> None:
        if ANDROID_HOST:
            # fake внутри телефона не запускаем там уже настоящий хост есть емае
            raise StateError("PluginHarness is available only outside the Android host")
        self.plugin = plugin() if isinstance(plugin, type) else plugin

    def load(self) -> P:
        self.plugin.on_plugin_load()
        return self.plugin

    def unload(self) -> None:
        self.plugin.on_plugin_unload()

    def request(self, name: str, request: Any, *, account: int = 0) -> HostHookResult:
        return self.plugin.pre_request_hook(name, account, request)

    def response(
        self,
        name: str,
        response: Any,
        *,
        account: int = 0,
        error: Any = None,
    ) -> HostHookResult:
        return self.plugin.post_request_hook(name, account, response, error)

    def update(self, name: str, update: Any, *, account: int = 0) -> HostHookResult:
        return self.plugin.on_update_hook(name, account, update)

    def updates(self, name: str, updates: Any, *, account: int = 0) -> HostHookResult:
        return self.plugin.on_updates_hook(name, account, updates)

    def send(self, params: Any, *, account: int = 0) -> HostHookResult:
        return self.plugin.on_send_message_hook(account, params)

    def click_menu(
        self,
        *,
        item_id: str | None = None,
        text: str | None = None,
        context: Mapping[str, Any] | None = None,
    ) -> None:
        if item_id is None and text is None:
            raise ValueError("item_id or text is required")
        for item in self.plugin._desktop_menus:
            if item_id is not None and getattr(item, "item_id", None) != item_id:
                continue
            if text is not None and getattr(item, "text", None) != text:
                continue
            item.on_click(dict(context or {}))
            return
        raise StateError(f"menu item not found: item_id={item_id!r}, text={text!r}")

    def chat(self, account: int, dialog_id: int) -> Any:
        return self.plugin.chat.at(account, dialog_id)

    def profile(self, account: int, user_id: int) -> Any:
        return self.plugin.profile.at(account, user_id)

    def click_chat_action(
        self,
        *,
        account: int,
        dialog_id: int,
        item_id: str | None = None,
        text: str | None = None,
        user: Any = None,
        group: Any = None,
        fragment: Any = None,
        message: Any = None,
    ) -> None:
        # хост обычно приносит этот пакет сам
        # на пк телеги нет так что вот нормальная кнопка а не квест собери json с закрытыми глазами
        self.click_menu(
            item_id=item_id,
            text=text,
            context={
                "account": account,
                "dialog_id": dialog_id,
                "user": user,
                "chat": group,
                "fragment": fragment,
                "message": message,
            },
        )

    def click_profile_action(
        self,
        *,
        account: int,
        user_id: int,
        item_id: str | None = None,
        text: str | None = None,
        user: Any = None,
        user_full: Any = None,
        fragment: Any = None,
    ) -> None:
        self.click_menu(
            item_id=item_id,
            text=text,
            context={
                "account": account,
                "userId": user_id,
                "user": user,
                "userFull": user_full,
                "fragment": fragment,
            },
        )

    def open_intent(self, index: int = 0, **values: Any) -> bool:
        try:
            info, hook_type = self.plugin._desktop_intents[index]
        except IndexError as error:
            raise StateError(f"intent handler index does not exist: {index}") from error
        result = info.callback(**values)
        return hook_type == "before" and result is True

    def open_file(
        self,
        extension: str,
        *,
        file: Any = None,
        file_name: str | None = None,
        place: Any = None,
        message: Any = None,
        activity: Any = None,
        parent_fragment: Any = None,
    ) -> None:
        normalized = extension.lstrip(".").lower()
        for info in self.plugin._desktop_files:
            if info.ext != normalized:
                continue
            info.on_click(
                SimpleNamespace(
                    place=place,
                    file=file,
                    file_name=file_name or f"file.{normalized}",
                    message=message,
                    activity=activity,
                    parent_fragment=parent_fragment,
                )
            )
            return
        raise StateError(f"file handler not found for extension: {normalized}")

    def xposed(
        self,
        index: int = 0,
        *,
        args: Sequence[Any] = (),
        this: Any = None,
        result: Any = None,
        original: Callable[[FakeXposedParam], Any] | None = None,
    ) -> XposedRun:
        try:
            hook = self.plugin._desktop_xposed[index]
        except IndexError as error:
            raise StateError(f"Xposed hook index does not exist: {index}") from error
        # reflection тут нет
        # фильтров тоже
        # проверяем нашу цепь а не пишем андроид 2
        param = FakeXposedParam(list(args), this, hook.get("member"), result)
        before = hook.get("before")
        after = hook.get("after")
        if before is not None:
            before(param)
        original_called = False
        # setResult был значит original гуляет
        # args поменяли значит оригинал получит новые
        # вот и вся физика не нужен дед в подвале
        if not param.result_was_set and original is not None:
            param._result = original(param)
            original_called = True
        if after is not None:
            after(param)
        return XposedRun(
            param.getResult(),
            tuple(param.args),
            original_called,
            param.result_was_set,
        )
