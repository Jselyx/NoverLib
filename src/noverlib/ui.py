"""Small UI facade over ExteraGram bulletins, dialogs and the Android UI thread."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from importlib import import_module
from typing import Any

from noverlib._host import ANDROID_HOST


@dataclass(frozen=True, slots=True)
class UiAction:
    """A desktop-mode UI call recorded by the test backend."""

    kind: str
    values: dict[str, Any]


@dataclass(frozen=True, slots=True)
class DialogButton:
    text: str
    on_click: Callable[[Any, int], None] | None = None
    red: bool = False


@dataclass(slots=True)
class Dialog:
    """Chainable, backend-neutral AlertDialogBuilder configuration."""

    context: Any
    progress_style: int = 0
    resources_provider: Any | None = None
    _title: str | None = None
    _message: str | None = None
    _positive: DialogButton | None = None
    _negative: DialogButton | None = None
    _neutral: DialogButton | None = None
    _items: tuple[str, ...] = ()
    _item_icons: tuple[int, ...] = ()
    _on_item: Callable[[Any, int], None] | None = None
    _view: Any | None = None
    _view_height: int = -2
    _cancelable: bool = True
    _outside_cancel: bool = True
    _blur: tuple[bool, bool] | None = None
    _on_dismiss: Callable[[Any], None] | None = None
    _on_cancel: Callable[[Any], None] | None = None

    def title(self, text: str) -> Dialog:
        self._title = text
        return self

    def message(self, text: str) -> Dialog:
        self._message = text
        return self

    def positive(
        self,
        text: str,
        on_click: Callable[[Any, int], None] | None = None,
        *,
        red: bool = False,
    ) -> Dialog:
        self._positive = DialogButton(text, on_click, red)
        return self

    def negative(
        self,
        text: str,
        on_click: Callable[[Any, int], None] | None = None,
        *,
        red: bool = False,
    ) -> Dialog:
        self._negative = DialogButton(text, on_click, red)
        return self

    def neutral(
        self,
        text: str,
        on_click: Callable[[Any, int], None] | None = None,
        *,
        red: bool = False,
    ) -> Dialog:
        self._neutral = DialogButton(text, on_click, red)
        return self

    def items(
        self,
        values: Sequence[str],
        on_click: Callable[[Any, int], None],
        *,
        icons: Sequence[int] = (),
    ) -> Dialog:
        if icons and len(icons) != len(values):
            raise ValueError("icons must have the same length as items")
        self._items = tuple(values)
        self._item_icons = tuple(icons)
        self._on_item = on_click
        return self

    def view(self, value: Any, *, height: int = -2) -> Dialog:
        self._view = value
        self._view_height = height
        return self

    def cancelable(self, value: bool, *, outside: bool | None = None) -> Dialog:
        self._cancelable = value
        self._outside_cancel = value if outside is None else outside
        return self

    def blur(self, value: bool = True, *, behind: bool = True) -> Dialog:
        self._blur = (value, behind)
        return self

    def on_dismiss(self, callback: Callable[[Any], None]) -> Dialog:
        self._on_dismiss = callback
        return self

    def on_cancel(self, callback: Callable[[Any], None]) -> Dialog:
        self._on_cancel = callback
        return self

    def show(self) -> Any:
        """Create and display the configured dialog."""

        if not ANDROID_HOST:
            action = UiAction("dialog", self.as_dict())
            ui._record(action)
            return action

        # ui классы берем ток на телефоне на пк их нет отъебитесь
        builder_type = import_module("ui.alert").AlertDialogBuilder
        builder = builder_type(self.context, self.progress_style, self.resources_provider)
        if self._title is not None:
            builder.set_title(self._title)
        if self._message is not None:
            builder.set_message(self._message)
        buttons = (
            (self._positive, builder.set_positive_button, builder.BUTTON_POSITIVE),
            (self._negative, builder.set_negative_button, builder.BUTTON_NEGATIVE),
            (self._neutral, builder.set_neutral_button, builder.BUTTON_NEUTRAL),
        )
        # цвет можно дать ток уже созданной кнопке
        # сначала кнопка
        # потом магическое число
        # чисто интерфейс мечты меллстроя
        red_buttons: list[int] = []
        for button, setter, button_type in buttons:
            if button is None:
                continue
            setter(button.text, button.on_click)
            if button.red:
                red_buttons.append(button_type)
        if self._items:
            builder.set_items(
                list(self._items),
                self._on_item,
                list(self._item_icons) if self._item_icons else None,
            )
        if self._view is not None:
            builder.set_view(self._view, self._view_height)
        if self._blur is not None:
            builder.set_blurred_background(*self._blur)
        if self._on_dismiss is not None:
            builder.set_on_dismiss_listener(self._on_dismiss)
        if self._on_cancel is not None:
            builder.set_on_cancel_listener(self._on_cancel)
        builder.set_cancelable(self._cancelable)
        builder.set_canceled_on_touch_outside(self._outside_cancel)
        for button_type in red_buttons:
            builder.make_button_red(button_type)
        return builder.show()

    def as_dict(self) -> dict[str, Any]:
        """Return a diagnostics-friendly snapshot of this dialog."""

        return {
            "context": self.context,
            "progress_style": self.progress_style,
            "resources_provider": self.resources_provider,
            "title": self._title,
            "message": self._message,
            "positive": self._positive,
            "negative": self._negative,
            "neutral": self._neutral,
            "items": self._items,
            "item_icons": self._item_icons,
            "view": self._view,
            "cancelable": self._cancelable,
            "outside_cancel": self._outside_cancel,
        }


@dataclass(slots=True)
class Ui:
    """Facade that stays importable on a normal desktop Python interpreter."""

    _desktop_actions: list[UiAction] = field(default_factory=list)

    def run(self, function: Callable[[], Any], *, delay_ms: int = 0) -> Any:
        if delay_ms < 0:
            raise ValueError("delay_ms cannot be negative")
        if ANDROID_HOST:
            return import_module("android_utils").run_on_ui_thread(function, delay_ms)
        # в тесте ждать delay я не буду время настоящее если кто забыл
        # записали сколько хотели и вызвали
        self._record(UiAction("run", {"delay_ms": delay_ms}))
        return function()

    def info(self, message: str, *, fragment: Any | None = None) -> Any:
        return self._bulletin("info", message, fragment)

    def error(self, message: str, *, fragment: Any | None = None) -> Any:
        return self._bulletin("error", message, fragment)

    def success(self, message: str, *, fragment: Any | None = None) -> Any:
        return self._bulletin("success", message, fragment)

    def copied(self, message: str | None = None, *, fragment: Any | None = None) -> Any:
        if ANDROID_HOST:
            helper = import_module("ui.bulletin").BulletinHelper
            return helper.show_copied_to_clipboard(message, fragment)
        action = UiAction("copied", {"message": message, "fragment": fragment})
        self._record(action)
        return action

    def copy(
        self,
        text: str,
        *,
        show_message: bool = True,
        fragment: Any | None = None,
    ) -> None:
        if ANDROID_HOST:
            import_module("android_utils").copy_to_clipboard(text)
        else:
            self._record(UiAction("copy", {"text": text}))
        if show_message:
            self.copied(fragment=fragment)

    def dialog(
        self,
        context: Any,
        *,
        progress_style: int = 0,
        resources_provider: Any | None = None,
    ) -> Dialog:
        return Dialog(context, progress_style, resources_provider)

    def confirm(
        self,
        context: Any,
        title: str,
        message: str,
        on_yes: Callable[[Any, int], None],
        *,
        yes: str = "OK",
        no: str = "Cancel",
        dangerous: bool = False,
    ) -> Any:
        return (
            self.dialog(context)
            .title(title)
            .message(message)
            .positive(yes, on_yes, red=dangerous)
            .negative(no)
            .show()
        )

    def desktop_actions(self) -> tuple[UiAction, ...]:
        return tuple(self._desktop_actions)

    def clear_desktop_actions(self) -> None:
        self._desktop_actions.clear()

    def _bulletin(self, kind: str, message: str, fragment: Any | None) -> Any:
        if ANDROID_HOST:
            helper = import_module("ui.bulletin").BulletinHelper
            return getattr(helper, f"show_{kind}")(message, fragment)
        action = UiAction(kind, {"message": message, "fragment": fragment})
        self._record(action)
        return action

    def _record(self, action: UiAction) -> None:
        self._desktop_actions.append(action)


ui = Ui()
