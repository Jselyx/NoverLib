"""Chat and profile tools for exteraGram plugins."""

from __future__ import annotations

import math
import os
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from functools import partial
from importlib import import_module
from threading import RLock
from typing import Any, TypeVar, cast

from noverlib._host import ANDROID_HOST
from noverlib.contracts import Event
from noverlib.errors import RegisterError, StateError
from noverlib.integrations import MenuInfo, MenuPlace, menu
from noverlib.storage import JsonValue, StateStore
from noverlib.xposed import find_class

F = TypeVar("F", bound=Callable[..., Any])
CHAT_ATTR = "__nover_chat_handlers__"
CHAT_STATE_VERSION = 1
_FAKE_ID_START = -2_000_000_000


class ChatFeature(StrEnum):
    WALLPAPER = "wallpaper"
    BADGES = "badges"
    NAME_COLOR = "name_color"
    HEADER = "header"
    FAKE_MESSAGES = "fake_messages"
    FAKE_CALLS = "fake_calls"
    FAKE_TYPING = "fake_typing"
    FAKE_PRESENCE = "fake_presence"
    FAKE_READ_STATE = "fake_read_state"
    PROFILE = "profile"


class FakeMessageKind(StrEnum):
    TEXT = "text"
    SERVICE = "service"
    CALL = "call"
    NOTICE = "notice"


class FakeCallState(StrEnum):
    RINGING = "ringing"
    MISSED = "missed"
    DECLINED = "declined"
    ENDED = "ended"


class WallpaperScale(StrEnum):
    CROP = "crop"
    FIT = "fit"
    STRETCH = "stretch"


class ChatEventKind(StrEnum):
    ACTION = "action"
    OPEN = "open"
    CLOSE = "close"
    CELL = "cell"
    FAKE = "fake"
    PROFILE_ACTION = "profile_action"
    PROFILE_OPEN = "profile_open"
    PROFILE_CLOSE = "profile_close"


@dataclass(frozen=True, slots=True)
class ChatKey:
    account: int
    dialog_id: int

    def __post_init__(self) -> None:
        if isinstance(self.account, bool) or not isinstance(self.account, int):
            raise TypeError("account must be an int")
        if self.account < 0:
            raise ValueError("account cannot be negative")
        if isinstance(self.dialog_id, bool) or not isinstance(self.dialog_id, int):
            raise TypeError("dialog_id must be an int")
        if self.dialog_id == 0:
            raise ValueError("dialog_id cannot be zero")

    @property
    def state_key(self) -> str:
        # два акка один диалог
        # щас смешаем и получим звёздное дитя где цель дали в первой серии
        # а потом до финала внезапно бизнес развивали
        return f"{self.account}:{self.dialog_id}"


@dataclass(frozen=True, slots=True)
class ProfileKey:
    account: int
    user_id: int

    def __post_init__(self) -> None:
        if isinstance(self.account, bool) or not isinstance(self.account, int):
            raise TypeError("account must be an int")
        if self.account < 0:
            raise ValueError("account cannot be negative")
        if isinstance(self.user_id, bool) or not isinstance(self.user_id, int):
            raise TypeError("user_id must be an int")
        if self.user_id <= 0:
            raise ValueError("user_id must be positive")

    @property
    def state_key(self) -> str:
        return f"{self.account}:{self.user_id}"


def parse_color(value: int | str) -> int:
    """Normalize an Android ARGB color from an integer or a hex string."""

    # bool это int ага спасибо питон
    # по такой логике синдзи тоже пилот потому что один раз сел в еву
    # нет блять true не станет зеленым цветом
    if isinstance(value, bool):
        raise TypeError("color must be an int or #RRGGBB/#AARRGGBB string")
    if isinstance(value, int):
        if not -(1 << 31) <= value <= 0xFFFFFFFF:
            raise ValueError("integer color must fit into 32 bits")
        # андроид любит отрицательный цвет питон любит нормальное число
        # я люблю чтоб наружу не вытекала их семейная драма
        return value & 0xFFFFFFFF
    if not isinstance(value, str):
        raise TypeError("color must be an int or #RRGGBB/#AARRGGBB string")
    raw = value.strip()
    if not raw.startswith("#") or len(raw) not in {7, 9}:
        raise ValueError("color must look like #RRGGBB or #AARRGGBB")
    try:
        parsed = int(raw[1:], 16)
    except ValueError as error:
        raise ValueError("color contains non-hexadecimal characters") from error
    return parsed | 0xFF000000 if len(raw) == 7 else parsed


@dataclass(frozen=True, slots=True)
class ChatBadge:
    text: str
    text_color: int = 0xFFFFFFFF
    background_color: int = 0xFF4CAF50
    border_color: int | None = None

    def __post_init__(self) -> None:
        clean = " ".join(self.text.split())
        if not clean:
            raise ValueError("badge text cannot be empty")
        if len(clean) > 64:
            raise ValueError("badge text cannot be longer than 64 characters")
        object.__setattr__(self, "text", clean)
        object.__setattr__(self, "text_color", parse_color(self.text_color))
        object.__setattr__(self, "background_color", parse_color(self.background_color))
        if self.border_color is not None:
            object.__setattr__(self, "border_color", parse_color(self.border_color))


@dataclass(frozen=True, slots=True)
class ChatWallpaper:
    path: str
    dim: float = 0.0
    blur: float = 0.0
    overlay_color: int | None = None
    scale: WallpaperScale = WallpaperScale.CROP

    def __post_init__(self) -> None:
        clean = os.path.abspath(os.path.expanduser(self.path.strip()))
        if not self.path.strip():
            raise ValueError("wallpaper path cannot be empty")
        if not math.isfinite(self.dim) or not 0 <= self.dim <= 1:
            raise ValueError("wallpaper dim must be between 0 and 1")
        if not math.isfinite(self.blur) or not 0 <= self.blur <= 100:
            raise ValueError("wallpaper blur must be between 0 and 100")
        object.__setattr__(self, "path", clean)
        object.__setattr__(self, "dim", float(self.dim))
        object.__setattr__(self, "blur", float(self.blur))
        object.__setattr__(self, "scale", WallpaperScale(self.scale))
        if self.overlay_color is not None:
            object.__setattr__(self, "overlay_color", parse_color(self.overlay_color))


@dataclass(frozen=True, slots=True)
class ChatHeader:
    title: str | None = None
    subtitle: str | None = None
    title_color: int | None = None
    subtitle_color: int | None = None

    def __post_init__(self) -> None:
        for name in ("title", "subtitle"):
            value = getattr(self, name)
            if value is not None:
                clean = " ".join(value.split())
                if not clean or len(clean) > 160:
                    raise ValueError(f"header {name} must contain 1-160 characters")
                object.__setattr__(self, name, clean)
        for name in ("title_color", "subtitle_color"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, parse_color(value))


@dataclass(frozen=True, slots=True)
class ChatProfile:
    wallpaper: ChatWallpaper | None = None
    badges: Mapping[int, ChatBadge] = field(default_factory=dict)
    aliases: Mapping[int, str] = field(default_factory=dict)
    self_name_color: int | None = None
    header: ChatHeader | None = None


@dataclass(frozen=True, slots=True)
class PersonProfile:
    badge: ChatBadge | None = None
    name_color: int | None = None
    note: str | None = None
    local_status: str | None = None
    header_color: int | None = None


@dataclass(frozen=True, slots=True)
class ChatContext:
    key: ChatKey
    fragment: Any = None
    user: Any = None
    group: Any = None
    user_id: int | None = None
    message: Any = None
    raw: Mapping[str, Any] = field(default_factory=dict)

    @property
    def account(self) -> int:
        return self.key.account

    @property
    def dialog_id(self) -> int:
        return self.key.dialog_id


@dataclass(frozen=True, slots=True)
class ProfileContext:
    key: ProfileKey
    fragment: Any = None
    user: Any = None
    user_full: Any = None
    raw: Mapping[str, Any] = field(default_factory=dict)

    @property
    def account(self) -> int:
        return self.key.account

    @property
    def user_id(self) -> int:
        return self.key.user_id


@dataclass(slots=True)
class ChatAction(Event, Mapping[str, Any]):
    context: ChatContext | None = None
    handle: ChatHandle | None = None

    def __getitem__(self, key: str) -> Any:
        if self.context is None:
            raise KeyError(key)
        return self.context.raw[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self.context.raw if self.context is not None else {})

    def __len__(self) -> int:
        return len(self.context.raw) if self.context is not None else 0

    @property
    def dialog_id(self) -> int:
        if self.context is None:
            raise StateError("chat action has no context")
        return self.context.dialog_id

    @property
    def user(self) -> Any:
        return None if self.context is None else self.context.user

    @property
    def group(self) -> Any:
        return None if self.context is None else self.context.group

    @property
    def fragment(self) -> Any:
        return None if self.context is None else self.context.fragment

    @property
    def user_id(self) -> int | None:
        return None if self.context is None else self.context.user_id

    @property
    def message(self) -> Any:
        return None if self.context is None else self.context.message


@dataclass(slots=True)
class ProfileAction(Event, Mapping[str, Any]):
    context: ProfileContext | None = None
    handle: ProfileHandle | None = None

    def __getitem__(self, key: str) -> Any:
        if self.context is None:
            raise KeyError(key)
        return self.context.raw[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self.context.raw if self.context is not None else {})

    def __len__(self) -> int:
        return len(self.context.raw) if self.context is not None else 0

    @property
    def user_id(self) -> int:
        if self.context is None:
            raise StateError("profile action has no context")
        return self.context.user_id

    @property
    def user(self) -> Any:
        return None if self.context is None else self.context.user

    @property
    def user_full(self) -> Any:
        return None if self.context is None else self.context.user_full

    @property
    def fragment(self) -> Any:
        return None if self.context is None else self.context.fragment


@dataclass(slots=True)
class ChatOpen(Event):
    context: ChatContext | None = None
    handle: ChatHandle | None = None


@dataclass(slots=True)
class ChatCellEvent(Event):
    context: ChatContext | None = None
    handle: ChatHandle | None = None
    cell: Any = None
    author_id: int | None = None
    outgoing: bool = False


@dataclass(frozen=True, slots=True)
class FakeEvent:
    id: int
    key: ChatKey
    kind: FakeMessageKind
    created_at: float
    expires_at: float | None
    payload: Mapping[str, Any]


@dataclass(slots=True)
class ChatFakeEvent(Event):
    fake: FakeEvent | None = None
    action: str = "created"
    handle: ChatHandle | None = None


@dataclass(frozen=True, slots=True)
class ChatFeatureStatus:
    feature: ChatFeature
    available: bool
    enabled: bool
    calls: int = 0
    errors: int = 0
    last_error: str | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class ChatHandlerStatus:
    name: str
    kind: ChatEventKind
    calls: int
    errors: int
    disabled: bool
    last_error: str | None


@dataclass(frozen=True, slots=True)
class ChatHandlerInfo:
    kind: ChatEventKind
    text: str | None = None
    item_id: str | None = None
    place: MenuPlace | None = None
    priority: int = 0
    max_errors: int = 3

    def __post_init__(self) -> None:
        if self.max_errors < 1:
            raise ValueError("max_errors must be at least 1")


@dataclass(slots=True)
class _ChatHandlerState:
    name: str
    info: ChatHandlerInfo
    function: Callable[[Any], Any]
    errors: int = 0
    calls: int = 0
    disabled: bool = False
    last_error: str | None = None


@dataclass(slots=True)
class _FeatureState:
    feature: ChatFeature
    available: bool = False
    enabled: bool = True
    calls: int = 0
    errors: int = 0
    last_error: str | None = None
    reason: str | None = None


@dataclass(slots=True)
class _LiveFake:
    event: FakeEvent
    java_object: Any = None
    activity: Any = None
    rollback: list[Callable[[], Any]] = field(default_factory=list)


@dataclass(slots=True)
class _ActivityState:
    activity: Any
    context: ChatContext
    background_saved: bool = False
    original_background: Any = None
    original_image: Any = None
    original_scale: Any = None
    original_render_effect: Any = None
    original_foreground: Any = None
    wallpaper_applied: bool = False
    header_saved: bool = False
    header_applied: bool = False
    original_title: Any = None
    original_subtitle: Any = None
    original_title_color: Any = None
    original_subtitle_color: Any = None
    read_bases: dict[int, tuple[Any, bool, bool, int]] = field(default_factory=dict)


@dataclass(slots=True)
class _ProfileViewState:
    activity: Any
    context: ProfileContext
    restores: list[Callable[[], Any]] = field(default_factory=list)


@dataclass(slots=True)
class _CellVisual:
    key: ChatKey
    author_id: int
    badge: ChatBadge | None
    display_badge: str | None = None
    badge_width: float = 0.0
    outgoing: bool = False
    name_color: int | None = None
    name_status_width: float = 0.0
    draw_original_layout: Any = None


def _add_chat_info(function: F, info: ChatHandlerInfo) -> F:
    current = tuple(getattr(function, CHAT_ATTR, ()))
    setattr(function, CHAT_ATTR, (*current, info))
    return function


def get_chat_info(function: Callable[..., Any]) -> tuple[ChatHandlerInfo, ...]:
    base = getattr(function, "__func__", function)
    return cast(tuple[ChatHandlerInfo, ...], getattr(base, CHAT_ATTR, ()))


class _ChatDecorators:
    def action(
        self,
        text: str,
        *,
        item_id: str | None = None,
        icon: str | None = None,
        subtext: str | None = None,
        condition: str | None = None,
        priority: int = 0,
        max_errors: int = 3,
    ) -> Callable[[F], F]:
        return self._action(
            ChatEventKind.ACTION,
            MenuPlace.CHAT,
            text,
            item_id,
            icon,
            subtext,
            condition,
            priority,
            max_errors,
        )

    def on_open(self, function: F | None = None, *, max_errors: int = 3) -> Any:
        return self._event(ChatEventKind.OPEN, function, max_errors)

    def on_close(self, function: F | None = None, *, max_errors: int = 3) -> Any:
        return self._event(ChatEventKind.CLOSE, function, max_errors)

    def on_cell(self, function: F | None = None, *, max_errors: int = 3) -> Any:
        return self._event(ChatEventKind.CELL, function, max_errors)

    def on_fake(self, function: F | None = None, *, max_errors: int = 3) -> Any:
        return self._event(ChatEventKind.FAKE, function, max_errors)

    def message_action(
        self,
        text: str,
        *,
        item_id: str | None = None,
        icon: str | None = None,
        subtext: str | None = None,
        condition: str | None = None,
        priority: int = 0,
        max_errors: int = 3,
    ) -> Callable[[F], F]:
        return self._action(
            ChatEventKind.ACTION,
            MenuPlace.MESSAGE,
            text,
            item_id,
            icon,
            subtext,
            condition,
            priority,
            max_errors,
        )

    @staticmethod
    def _event(kind: ChatEventKind, function: F | None, max_errors: int) -> Any:
        info = ChatHandlerInfo(kind, max_errors=max_errors)

        def decorate(fn: F) -> F:
            return _add_chat_info(fn, info)

        return decorate(function) if function is not None else decorate

    @staticmethod
    def _action(
        kind: ChatEventKind,
        place: MenuPlace,
        text: str,
        item_id: str | None,
        icon: str | None,
        subtext: str | None,
        condition: str | None,
        priority: int,
        max_errors: int,
    ) -> Callable[[F], F]:
        info = ChatHandlerInfo(kind, text.strip(), item_id, place, priority, max_errors)

        def decorate(function: F) -> F:
            _add_chat_info(function, info)
            return menu.item(
                place,
                text,
                item_id=item_id,
                icon=icon,
                subtext=subtext,
                condition=condition,
                priority=priority,
                max_errors=max_errors,
            )(function)

        return decorate


class _ProfileDecorators:
    def action(
        self,
        text: str,
        *,
        item_id: str | None = None,
        icon: str | None = None,
        subtext: str | None = None,
        condition: str | None = None,
        priority: int = 0,
        max_errors: int = 3,
    ) -> Callable[[F], F]:
        return _ChatDecorators._action(
            ChatEventKind.PROFILE_ACTION,
            MenuPlace.PROFILE,
            text,
            item_id,
            icon,
            subtext,
            condition,
            priority,
            max_errors,
        )

    def on_open(self, function: F | None = None, *, max_errors: int = 3) -> Any:
        return _ChatDecorators._event(ChatEventKind.PROFILE_OPEN, function, max_errors)

    def on_close(self, function: F | None = None, *, max_errors: int = 3) -> Any:
        return _ChatDecorators._event(ChatEventKind.PROFILE_CLOSE, function, max_errors)


chat = _ChatDecorators()
profile = _ProfileDecorators()


class ChatHandle:
    """Commands bound to exactly one account and dialog."""

    def __init__(self, runtime: ChatRuntime, key: ChatKey) -> None:
        self._runtime = runtime
        self.key = key

    @property
    def account(self) -> int:
        return self.key.account

    @property
    def dialog_id(self) -> int:
        return self.key.dialog_id

    def get_profile(self) -> ChatProfile:
        return self._runtime._get_chat_profile(self.key)

    def set_wallpaper(
        self,
        path: str | os.PathLike[str],
        *,
        dim: float = 0.0,
        blur: float = 0.0,
        overlay_color: int | str | None = None,
        scale: WallpaperScale | str = WallpaperScale.CROP,
    ) -> ChatWallpaper:
        value = ChatWallpaper(
            os.fspath(path),
            dim,
            blur,
            None if overlay_color is None else parse_color(overlay_color),
            WallpaperScale(scale),
        )
        self._runtime._change_chat(self.key, wallpaper=value)
        return value

    def clear_wallpaper(self) -> bool:
        return self._runtime._clear_chat_value(self.key, "wallpaper")

    def set_badge(
        self,
        user_id: int,
        text: str,
        *,
        text_color: int | str = 0xFFFFFFFF,
        background_color: int | str = 0xFF4CAF50,
        border_color: int | str | None = None,
    ) -> ChatBadge:
        # клеймо отдельно от роли админа
        # а то щас кто нить решит что один текст справа уже занят навсегда
        # ну да и кирито после первого босса должен был выйти из игры канеш
        value = ChatBadge(
            text,
            parse_color(text_color),
            parse_color(background_color),
            None if border_color is None else parse_color(border_color),
        )
        self._runtime._set_badge(self.key, user_id, value)
        return value

    def remove_badge(self, user_id: int) -> bool:
        return self._runtime._remove_badge(self.key, user_id)

    def set_alias(self, user_id: int, name: str) -> str:
        value = " ".join(name.split())
        if not value or len(value) > 128:
            raise ValueError("alias must contain 1-128 characters")
        self._runtime._set_alias(self.key, user_id, value)
        return value

    def remove_alias(self, user_id: int) -> bool:
        return self._runtime._remove_alias(self.key, user_id)

    def set_self_name_color(self, color: int | str) -> int:
        value = parse_color(color)
        self._runtime._change_chat(self.key, self_name_color=value)
        return value

    def clear_self_name_color(self) -> bool:
        return self._runtime._clear_chat_value(self.key, "self_name_color")

    def set_header(
        self,
        *,
        title: str | None = None,
        subtitle: str | None = None,
        title_color: int | str | None = None,
        subtitle_color: int | str | None = None,
    ) -> ChatHeader:
        value = ChatHeader(
            title,
            subtitle,
            None if title_color is None else parse_color(title_color),
            None if subtitle_color is None else parse_color(subtitle_color),
        )
        self._runtime._change_chat(self.key, header=value)
        return value

    def clear_header(self) -> bool:
        return self._runtime._clear_chat_value(self.key, "header")

    def fake_message(
        self,
        text: str,
        *,
        from_user_id: int,
        outgoing: bool = False,
        timestamp: int | None = None,
        reply_to: int | None = None,
        ttl: float | None = None,
    ) -> FakeEvent:
        # сюда дошли значит сообщение ток нарисуют
        # SendMessagesHelper мы даже не знаем он нам не друг и в пати не звался
        return self._runtime._make_fake(
            self.key,
            FakeMessageKind.TEXT,
            {
                "text": text,
                "from_user_id": _user_id(from_user_id),
                "outgoing": bool(outgoing),
                "timestamp": _timestamp(timestamp),
                "reply_to": reply_to,
            },
            ttl,
        )

    def fake_service(
        self,
        text: str,
        *,
        from_user_id: int | None = None,
        timestamp: int | None = None,
        ttl: float | None = None,
    ) -> FakeEvent:
        clean = " ".join(text.split())
        if not clean:
            raise ValueError("service text cannot be empty")
        return self._runtime._make_fake(
            self.key,
            FakeMessageKind.SERVICE,
            {
                "text": clean,
                "from_user_id": None if from_user_id is None else _user_id(from_user_id),
                "timestamp": _timestamp(timestamp),
            },
            ttl,
        )

    def fake_call(
        self,
        *,
        from_user_id: int,
        state: FakeCallState | str = FakeCallState.MISSED,
        video: bool = False,
        duration: int = 0,
        outgoing: bool = False,
        timestamp: int | None = None,
        ttl: float | None = None,
    ) -> FakeEvent:
        if duration < 0:
            raise ValueError("call duration cannot be negative")
        return self._runtime._make_fake(
            self.key,
            FakeMessageKind.CALL,
            {
                "from_user_id": _user_id(from_user_id),
                "state": FakeCallState(state).value,
                "video": bool(video),
                "duration": int(duration),
                "outgoing": bool(outgoing),
                "timestamp": _timestamp(timestamp),
            },
            ttl,
        )

    def fake_typing(
        self,
        user_id: int,
        *,
        action: str = "typing",
        ttl: float = 5.0,
    ) -> FakeEvent:
        return self._runtime._make_notice(
            self.key,
            ChatFeature.FAKE_TYPING,
            {"user_id": _user_id(user_id), "action": _plain_text(action, "typing action")},
            ttl,
        )

    def fake_presence(
        self,
        user_id: int,
        *,
        online: bool = True,
        text: str | None = None,
        ttl: float = 30.0,
    ) -> FakeEvent:
        return self._runtime._make_notice(
            self.key,
            ChatFeature.FAKE_PRESENCE,
            {
                "user_id": _user_id(user_id),
                "online": bool(online),
                "text": None if text is None else _plain_text(text, "presence text"),
            },
            ttl,
        )

    def fake_read_state(
        self,
        message_id: int,
        *,
        read: bool = True,
        delivered: bool = True,
        ttl: float = 30.0,
    ) -> FakeEvent:
        if isinstance(message_id, bool) or not isinstance(message_id, int):
            raise TypeError("message_id must be an int")
        return self._runtime._make_notice(
            self.key,
            ChatFeature.FAKE_READ_STATE,
            {"message_id": message_id, "read": bool(read), "delivered": bool(delivered)},
            ttl,
        )

    def remove_fake(self, fake_id: int) -> bool:
        return self._runtime.remove_fake(fake_id)

    def clear_fakes(self) -> int:
        return self._runtime.clear_fakes(self.key)

    def fakes(self) -> tuple[FakeEvent, ...]:
        return self._runtime.fakes(self.key)

    def refresh(self) -> None:
        self._runtime.refresh(self.key)

    def require(self, *features: ChatFeature | str) -> None:
        self._runtime.require(*(ChatFeature(item) for item in features))


class ProfileHandle:
    """Persistent local decorations for one Telegram user profile."""

    def __init__(self, runtime: ChatRuntime, key: ProfileKey) -> None:
        self._runtime = runtime
        self.key = key

    def get_profile(self) -> PersonProfile:
        return self._runtime._get_person_profile(self.key)

    def set_badge(self, text: str, **colors: Any) -> ChatBadge:
        border_color = colors.pop("border_color", None)
        badge = ChatBadge(
            text,
            parse_color(colors.pop("text_color", 0xFFFFFFFF)),
            parse_color(colors.pop("background_color", 0xFF4CAF50)),
            None if border_color is None else parse_color(border_color),
        )
        if colors:
            raise TypeError(f"unknown badge option(s): {', '.join(sorted(colors))}")
        self._runtime._change_person(self.key, badge=badge)
        return badge

    def clear_badge(self) -> bool:
        return self._runtime._clear_person_value(self.key, "badge")

    def set_name_color(self, color: int | str) -> int:
        value = parse_color(color)
        self._runtime._change_person(self.key, name_color=value)
        return value

    def clear_name_color(self) -> bool:
        return self._runtime._clear_person_value(self.key, "name_color")

    def set_note(self, text: str) -> str:
        value = _plain_text(text, "profile note", limit=1000)
        self._runtime._change_person(self.key, note=value)
        return value

    def clear_note(self) -> bool:
        return self._runtime._clear_person_value(self.key, "note")

    def set_local_status(self, text: str) -> str:
        value = _plain_text(text, "profile status", limit=160)
        self._runtime._change_person(self.key, local_status=value)
        return value

    def clear_local_status(self) -> bool:
        return self._runtime._clear_person_value(self.key, "local_status")

    def set_header_color(self, color: int | str) -> int:
        value = parse_color(color)
        self._runtime._change_person(self.key, header_color=value)
        return value

    def clear_header_color(self) -> bool:
        return self._runtime._clear_person_value(self.key, "header_color")

    def refresh(self) -> None:
        self._runtime.refresh_profile(self.key)

    def require(self) -> None:
        self._runtime.require(ChatFeature.PROFILE)


class ProfileRuntime:
    def __init__(self, runtime: ChatRuntime) -> None:
        self._runtime = runtime

    def at(self, account: int, user_id: int) -> ProfileHandle:
        return ProfileHandle(self._runtime, ProfileKey(account, user_id))

    def capabilities(self) -> tuple[ChatFeatureStatus, ...]:
        return tuple(
            item
            for item in self._runtime.capabilities()
            if item.feature is ChatFeature.PROFILE
        )

    def require(self) -> None:
        self._runtime.require(ChatFeature.PROFILE)


class ChatRuntime:
    """Owns chat state, commands, events and their Android bridge."""

    def __init__(self, plugin: Any) -> None:
        self.plugin = plugin
        self.profile = ProfileRuntime(self)
        self._store: StateStore | None = None
        self._lock = RLock()
        self._handlers = self._find_handlers()
        self._features = {feature: _FeatureState(feature) for feature in ChatFeature}
        self._activities: dict[int, _ActivityState] = {}
        self._profile_views: dict[int, _ProfileViewState] = {}
        self._cells: dict[int, _CellVisual] = {}
        self._fakes: dict[int, _LiveFake] = {}
        self._fake_id = _FAKE_ID_START
        self._loaded = False

    def at(self, account: int, dialog_id: int) -> ChatHandle:
        return ChatHandle(self, ChatKey(account, dialog_id))

    def capabilities(self) -> tuple[ChatFeatureStatus, ...]:
        return tuple(
            ChatFeatureStatus(
                state.feature,
                state.available,
                state.enabled,
                state.calls,
                state.errors,
                state.last_error,
                state.reason,
            )
            for state in self._features.values()
        )

    def handler_status(self) -> tuple[ChatHandlerStatus, ...]:
        return tuple(
            ChatHandlerStatus(
                state.name,
                state.info.kind,
                state.calls,
                state.errors,
                state.disabled,
                state.last_error,
            )
            for state in self._handlers
        )

    def require(self, *features: ChatFeature) -> None:
        missing = [
            feature.value
            for feature in features
            if not self._features[feature].available or not self._features[feature].enabled
        ]
        if missing:
            raise RegisterError(
                f"required chat feature(s) unavailable: {', '.join(missing)}",
                details={"features": missing},
            )

    def load(self) -> None:
        self._read_root()
        self._loaded = True
        if ANDROID_HOST:
            self._register_android_hooks()
        else:
            for state in self._features.values():
                state.reason = (
                    "Android host is not running; configuration and fake models still work"
                )

    def unload(self) -> None:
        # Фрирен сто лет может ждать второй сезон а Java view столько не проживет
        # сначала возвращаю чужой интерфейс потом уже красиво ухожу в титры
        self.clear_fakes()
        for activity_state in tuple(self._activities.values()):
            self._restore_activity(activity_state)
        for profile_state in tuple(self._profile_views.values()):
            self._restore_profile_view(profile_state)
        self._activities.clear()
        self._profile_views.clear()
        self._cells.clear()
        self._loaded = False

    def make_action(self, name: str, values: Mapping[str, Any], *, profile: bool) -> Any:
        if profile:
            profile_context = self._profile_context(values)
            return ProfileAction(
                plugin=self.plugin,
                name=name,
                account=profile_context.account,
                context=profile_context,
                handle=self.profile.at(profile_context.account, profile_context.user_id),
            )
        chat_context = self._chat_context(values)
        return ChatAction(
            plugin=self.plugin,
            name=name,
            account=chat_context.account,
            context=chat_context,
            handle=self.at(chat_context.account, chat_context.dialog_id),
        )

    def action_info(
        self,
        function: Callable[..., Any],
        menu_info: MenuInfo,
    ) -> ChatHandlerInfo | None:
        for info in get_chat_info(function):
            if (
                info.kind in {ChatEventKind.ACTION, ChatEventKind.PROFILE_ACTION}
                and info.place is menu_info.place
                and info.text == menu_info.text
                and info.item_id == menu_info.item_id
            ):
                return info
        return None

    def remove_fake(self, fake_id: int) -> bool:
        with self._lock:
            live = self._fakes.pop(fake_id, None)
        if live is None:
            return False
        self.plugin.tasks.stop(f"chat.fake.{abs(fake_id)}")
        self.plugin.ui.run(lambda: self._rollback_fake(live))
        self._emit_fake(live.event, "removed")
        return True

    def fakes(self, key: ChatKey | None = None) -> tuple[FakeEvent, ...]:
        with self._lock:
            values = tuple(
                live.event
                for live in self._fakes.values()
                if key is None or live.event.key == key
            )
        return tuple(sorted(values, key=lambda event: event.created_at))

    def clear_fakes(
        self,
        key: ChatKey | None = None,
        *,
        feature: ChatFeature | None = None,
    ) -> int:
        with self._lock:
            ids = tuple(
                fake_id
                for fake_id, live in self._fakes.items()
                if key is None or live.event.key == key
                if feature is None or self._fake_feature(live.event) is feature
            )
        return sum(self.remove_fake(fake_id) for fake_id in ids)

    def refresh(self, key: ChatKey) -> None:
        self.plugin.ui.run(lambda: self._refresh_chat_now(key))

    def refresh_profile(self, key: ProfileKey) -> None:
        self.plugin.ui.run(lambda: self._refresh_profile_now(key))

    def _state(self) -> StateStore:
        if self._store is None:
            self._store = self.plugin.state(
                "nover_chat",
                defaults={"version": CHAT_STATE_VERSION, "chats": {}, "people": {}},
            )
        return self._store

    def _read_root(self) -> dict[str, JsonValue]:
        store = self._state()
        root = store.snapshot()
        if root.get("version") != CHAT_STATE_VERSION:
            # сатору вернулся назад и сразу понял кто убийца
            # я назад не вернусь поэтому неизвестную версию руками не угадываю
            self.plugin.log("NoverLib chat state version is unknown, using empty profiles")
            return {"version": CHAT_STATE_VERSION, "chats": {}, "people": {}}
        if not isinstance(root.get("chats"), dict) or not isinstance(root.get("people"), dict):
            self.plugin.log("NoverLib chat state root is broken, using empty profiles")
            return {"version": CHAT_STATE_VERSION, "chats": {}, "people": {}}
        return root

    def _write_section(self, section: str, key: str, value: JsonValue | None) -> None:
        root = self._read_root()
        values = cast(dict[str, JsonValue], root[section])
        if value is None:
            values.pop(key, None)
        else:
            values[key] = value
        self._state().replace(root)

    def _get_chat_profile(self, key: ChatKey) -> ChatProfile:
        raw = cast(dict[str, JsonValue], self._read_root()["chats"]).get(key.state_key)
        if not isinstance(raw, dict):
            return ChatProfile()
        try:
            return _chat_profile_from_json(raw)
        except (TypeError, ValueError, KeyError) as error:
            # один профиль уехал в город где json нет
            # остальные за ним не поедут учителя сами ищите
            self.plugin.log(f"NoverLib ignored broken chat profile {key.state_key}: {error}")
            return ChatProfile()

    def _save_chat_profile(self, key: ChatKey, value: ChatProfile) -> None:
        raw = _chat_profile_to_json(value)
        self._write_section("chats", key.state_key, raw if _profile_has_values(value) else None)

    def _change_chat(self, key: ChatKey, **changes: Any) -> None:
        with self._lock:
            self._save_chat_profile(key, replace(self._get_chat_profile(key), **changes))
        self.refresh(key)

    def _clear_chat_value(self, key: ChatKey, name: str) -> bool:
        with self._lock:
            current = self._get_chat_profile(key)
            if getattr(current, name) is None:
                return False
            if name == "wallpaper":
                value = replace(current, wallpaper=None)
            elif name == "self_name_color":
                value = replace(current, self_name_color=None)
            elif name == "header":
                value = replace(current, header=None)
            else:
                raise ValueError(f"unknown nullable chat profile field: {name}")
            self._save_chat_profile(key, value)
        self.refresh(key)
        return True

    def _set_badge(self, key: ChatKey, user_id: int, value: ChatBadge) -> None:
        user_id = _user_id(user_id)
        with self._lock:
            current = self._get_chat_profile(key)
            badges = dict(current.badges)
            badges[user_id] = value
            self._save_chat_profile(key, replace(current, badges=badges))
        self.refresh(key)

    def _remove_badge(self, key: ChatKey, user_id: int) -> bool:
        with self._lock:
            current = self._get_chat_profile(key)
            badges = dict(current.badges)
            if badges.pop(_user_id(user_id), None) is None:
                return False
            self._save_chat_profile(key, replace(current, badges=badges))
        self.refresh(key)
        return True

    def _set_alias(self, key: ChatKey, user_id: int, value: str) -> None:
        with self._lock:
            current = self._get_chat_profile(key)
            aliases = dict(current.aliases)
            aliases[_user_id(user_id)] = value
            self._save_chat_profile(key, replace(current, aliases=aliases))
        self.refresh(key)

    def _remove_alias(self, key: ChatKey, user_id: int) -> bool:
        with self._lock:
            current = self._get_chat_profile(key)
            aliases = dict(current.aliases)
            if aliases.pop(_user_id(user_id), None) is None:
                return False
            self._save_chat_profile(key, replace(current, aliases=aliases))
        self.refresh(key)
        return True

    def _get_person_profile(self, key: ProfileKey) -> PersonProfile:
        raw = cast(dict[str, JsonValue], self._read_root()["people"]).get(key.state_key)
        if not isinstance(raw, dict):
            return PersonProfile()
        try:
            return _person_profile_from_json(raw)
        except (TypeError, ValueError, KeyError) as error:
            self.plugin.log(f"NoverLib ignored broken person profile {key.state_key}: {error}")
            return PersonProfile()

    def _change_person(self, key: ProfileKey, **changes: Any) -> None:
        with self._lock:
            value = replace(self._get_person_profile(key), **changes)
            raw = _person_profile_to_json(value)
            self._write_section("people", key.state_key, raw if _person_has_values(value) else None)
        self.refresh_profile(key)

    def _clear_person_value(self, key: ProfileKey, name: str) -> bool:
        with self._lock:
            current = self._get_person_profile(key)
            if getattr(current, name) is None:
                return False
            value = replace(current, **{name: None})
            raw = _person_profile_to_json(value)
            self._write_section(
                "people",
                key.state_key,
                raw if _person_has_values(value) else None,
            )
        self.refresh_profile(key)
        return True

    def _make_notice(
        self,
        key: ChatKey,
        feature: ChatFeature,
        payload: Mapping[str, Any],
        ttl: float,
    ) -> FakeEvent:
        values = dict(payload)
        values["feature"] = feature.value
        return self._make_fake(key, FakeMessageKind.NOTICE, values, ttl)

    def _make_fake(
        self,
        key: ChatKey,
        kind: FakeMessageKind,
        payload: Mapping[str, Any],
        ttl: float | None,
    ) -> FakeEvent:
        if ttl is not None and (not math.isfinite(ttl) or ttl <= 0):
            raise ValueError("fake ttl must be a finite positive number")
        if kind is FakeMessageKind.TEXT:
            clean = str(payload.get("text", "")).strip()
            if not clean:
                raise ValueError("fake message text cannot be empty")
            if len(clean) > 4096:
                raise ValueError("fake message text cannot be longer than 4096 characters")
            payload = {**payload, "text": clean}
        created = time.time()
        # эх кирито бы ща пригодился этот лок
        # я помню как они там в ранобэ 16.5 ебались а вот гонку за fake id не закрыли
        with self._lock:
            fake_id = self._fake_id
            self._fake_id += 1
            if self._fake_id >= -1_900_000_000:
                self._fake_id = _FAKE_ID_START
            event = FakeEvent(
                fake_id,
                key,
                kind,
                created,
                None if ttl is None else created + ttl,
                dict(payload),
            )
            live = _LiveFake(event)
            self._fakes[fake_id] = live
        try:
            self.plugin.ui.run(lambda: self._show_fake(live, strict=True))
        except Exception:
            # фарфоровая кукла костюм не дошила и не вышла в нем на сцену
            # вот и этот огрызок в словаре лежать не будет
            with self._lock:
                self._fakes.pop(fake_id, None)
            self._rollback_fake(live)
            raise
        if ttl is not None:
            self.plugin.tasks.after(
                f"chat.fake.{abs(fake_id)}",
                ttl,
                lambda: self.remove_fake(fake_id),
            )
        self._emit_fake(event, "created")
        return event

    def _emit_fake(self, fake: FakeEvent, action: str) -> None:
        self._emit(
            ChatEventKind.FAKE,
            ChatFakeEvent(
                self.plugin,
                ChatEventKind.FAKE.value,
                fake.key.account,
                fake,
                action,
                self.at(fake.key.account, fake.key.dialog_id),
            ),
        )

    def _find_handlers(self) -> list[_ChatHandlerState]:
        states: list[_ChatHandlerState] = []
        seen: set[str] = set()
        for cls in type(self.plugin).__mro__:
            if cls is object:
                continue
            for name, member in cls.__dict__.items():
                if name in seen or not callable(member):
                    continue
                seen.add(name)
                for info in get_chat_info(member):
                    if info.kind not in {ChatEventKind.ACTION, ChatEventKind.PROFILE_ACTION}:
                        states.append(_ChatHandlerState(name, info, getattr(self.plugin, name)))
        return sorted(states, key=lambda state: state.info.priority, reverse=True)

    def _emit(self, kind: ChatEventKind, event: Any) -> None:
        for state in self._handlers:
            if state.info.kind is not kind or state.disabled:
                continue
            state.calls += 1
            try:
                state.function(event)
            except Exception as error:
                state.errors += 1
                state.last_error = f"{type(error).__name__}: {error}"
                if state.errors >= state.info.max_errors:
                    # ахуеть опять три серии подряд один обработчик падает
                    # это уже не поворот как с учителем это диагноз иди нахуй из сезона
                    state.disabled = True
                    self.plugin.log(
                        f"NoverLib disabled chat handler {state.name} after "
                        f"{state.errors} consecutive errors: {state.last_error}"
                    )
                continue
            state.errors = 0
            state.last_error = None

    def iduNahui(self, feature: ChatFeature, error: Exception) -> None:
        state = self._features[feature]
        state.enabled = False
        state.last_error = f"{type(error).__name__}: {error}"
        state.reason = f"disabled after {state.errors} consecutive errors"
        # 86 могли бы еще пять серий тащить сломанный легион в строю
        # я не майор и телефон не поле боя так что этот участок закончил сезон
        self.plugin.log(
            f"NoverLib disabled chat feature {feature.value} after "
            f"{state.errors} consecutive errors: {state.last_error}"
        )
        if feature in {
            ChatFeature.FAKE_MESSAGES,
            ChatFeature.FAKE_CALLS,
            ChatFeature.FAKE_TYPING,
            ChatFeature.FAKE_PRESENCE,
            ChatFeature.FAKE_READ_STATE,
        }:
            # один актер три раза забыл реплику
            # выгонять из павильона весь состав это уже продюсер оши но ко какой то
            self.clear_fakes(feature=feature)

    def _guard(
        self,
        feature: ChatFeature,
        function: Callable[[], Any],
        *,
        reraise: bool = False,
    ) -> Any:
        state = self._features[feature]
        if not state.available or not state.enabled:
            if reraise:
                raise RegisterError(
                    f"chat feature {feature.value} is unavailable",
                    details={"feature": feature.value, "reason": state.reason},
                )
            return None
        state.calls += 1
        try:
            value = function()
        except Exception as error:
            state.errors += 1
            state.last_error = f"{type(error).__name__}: {error}"
            if state.errors >= 3:
                self.iduNahui(feature, error)
            else:
                self.plugin.log(
                    f"NoverLib chat feature {feature.value} failed "
                    f"({state.errors}/3): {state.last_error}"
                )
            if reraise:
                raise
            return None
        state.errors = 0
        state.last_error = None
        return value

    def _mark_available(self, *features: ChatFeature) -> None:
        for feature in features:
            state = self._features[feature]
            state.available = True
            state.enabled = True
            state.reason = None

    def _mark_unavailable(self, features: tuple[ChatFeature, ...], error: Exception) -> None:
        reason = f"{type(error).__name__}: {error}"
        for feature in features:
            state = self._features[feature]
            state.available = False
            state.enabled = False
            state.reason = reason
            state.last_error = reason
        self.plugin.log(
            "NoverLib chat capability unavailable "
            f"({', '.join(feature.value for feature in features)}): {reason}"
        )

    def _chat_context(self, values: Mapping[str, Any]) -> ChatContext:
        account = _as_int(values.get("account", 0), "account")
        user = values.get("user")
        group = values.get("chat")
        user_id = _optional_id(values.get("userId"), user)
        dialog = values.get("dialog_id")
        if dialog is None:
            # хост дал три имени одной цифре
            # алья бы хоть по русски проболталась че имелось в виду
            chat_id = _optional_id(values.get("chatId"), group)
            dialog = -chat_id if chat_id is not None else user_id
        if dialog is None:
            raise StateError("chat context has no dialog_id, userId or chatId")
        key = ChatKey(account, _as_int(dialog, "dialog_id"))
        return ChatContext(
            key,
            values.get("fragment"),
            user,
            group,
            user_id,
            values.get("message"),
            dict(values),
        )

    def _profile_context(self, values: Mapping[str, Any]) -> ProfileContext:
        account = _as_int(values.get("account", 0), "account")
        user = values.get("user")
        user_id = _optional_id(values.get("userId"), user)
        if user_id is None:
            raise StateError("profile context has no userId or user.id")
        return ProfileContext(
            ProfileKey(account, user_id),
            values.get("fragment"),
            user,
            values.get("userFull"),
            dict(values),
        )

    # дальше телега распахивает private двери и такая ну заходи че встал
    # чист ты когда видиш эту длину у ся в команте потом делаешь сальто бем бем бем
    # в городе в котором меня нет учителя хотя бы на третьей серии спалили а эти держатся
    def _register_android_hooks(self) -> None:
        lifecycle = (
            ChatFeature.WALLPAPER,
            ChatFeature.HEADER,
            ChatFeature.FAKE_MESSAGES,
            ChatFeature.FAKE_CALLS,
            ChatFeature.FAKE_TYPING,
            ChatFeature.FAKE_PRESENCE,
            ChatFeature.FAKE_READ_STATE,
        )
        # чат сначала строит view потом когда ему наскучило зовет destroy
        # ну крч между этими двумя сериями мы и живем
        # пропустиш вторую и обои прошлого чата останутся как травма хироши
        try:
            owner = find_class("org.telegram.ui.ChatActivity")
            created = self.plugin.hook_all_methods(
                owner,
                "createView",
                priority=90,
                after=self._after_chat_created,
            )
            destroyed = self.plugin.hook_all_methods(
                owner,
                "onFragmentDestroy",
                priority=90,
                before=self._before_chat_destroyed,
            )
            if not created or not destroyed:
                raise RegisterError("ChatActivity lifecycle hooks returned no registrations")
        except Exception as error:
            self._mark_unavailable(lifecycle, error)
        else:
            self._mark_available(*lifecycle)

        # одна cell ездит по списку и каждый раз притворяется другим сообщением
        # прям ай в оши но ко только эта хотя бы честно зовет setMessageObject
        # тут хватаем автора а на drawNamesLayout уже лезем с краской
        try:
            cell_owner = find_class("org.telegram.ui.Cells.ChatMessageCell")
            bound = self.plugin.hook_all_methods(
                cell_owner,
                "setMessageObject",
                priority=85,
                after=self._after_cell_bound,
            )
            drawn = self.plugin.hook_all_methods(
                cell_owner,
                "drawNamesLayout",
                priority=85,
                before=self._before_names_drawn,
                after=self._after_names_drawn,
            )
            if not bound or not drawn:
                raise RegisterError("ChatMessageCell hooks returned no registrations")
        except Exception as error:
            self._mark_unavailable((ChatFeature.BADGES, ChatFeature.NAME_COLOR), error)
        else:
            self._mark_available(ChatFeature.BADGES, ChatFeature.NAME_COLOR)

        # профиль живет отдельно потому что телега решила два экрана это две религии
        # марин один костюм быстрее собирала чем я тут две версии одного имени
        try:
            profile_owner = find_class("org.telegram.ui.ProfileActivity")
            profile_created = self.plugin.hook_all_methods(
                profile_owner,
                "createView",
                priority=80,
                after=self._after_profile_created,
            )
            profile_destroyed = self.plugin.hook_all_methods(
                profile_owner,
                "onFragmentDestroy",
                priority=80,
                before=self._before_profile_destroyed,
            )
            if not profile_created or not profile_destroyed:
                raise RegisterError("ProfileActivity lifecycle hooks returned no registrations")
        except Exception as error:
            self._mark_unavailable((ChatFeature.PROFILE,), error)
        else:
            self._mark_available(ChatFeature.PROFILE)

    def _after_chat_created(self, param: Any) -> None:
        # createView вернул view значит декорации уже можно трогать
        # раньше полезеш и получиш дитя погоды без дождя чисто два часа титров
        activity = param.thisObject
        try:
            context = self._context_from_chat_activity(activity)
        except Exception as error:
            # dialog id не достали значит тут не только обои ослепли
            # весь чатовый состав без ключа ходит как 86 без карты сектора
            for feature in (
                ChatFeature.WALLPAPER,
                ChatFeature.HEADER,
                ChatFeature.FAKE_MESSAGES,
                ChatFeature.FAKE_CALLS,
                ChatFeature.FAKE_TYPING,
                ChatFeature.FAKE_PRESENCE,
                ChatFeature.FAKE_READ_STATE,
            ):
                self._record_feature_error(feature, error)
            return
        old = self._activities.pop(id(activity), None)
        if old is not None:
            self._restore_activity(old)
        state = _ActivityState(activity, context)
        self._activities[id(activity)] = state
        self._guard(ChatFeature.WALLPAPER, lambda: self._apply_wallpaper(state))
        self._guard(ChatFeature.HEADER, lambda: self._apply_header(state))
        self._emit(
            ChatEventKind.OPEN,
            ChatOpen(
                self.plugin,
                ChatEventKind.OPEN.value,
                context.account,
                context,
                self.at(context.account, context.dialog_id),
            ),
        )
        # фейк могли создать когда чат был закрыт
        # ну крч раз дверь открылась заводим актеров которых оставили в коридоре
        for live in tuple(self._fakes.values()):
            if live.event.key == context.key and live.activity is None:
                try:
                    self._show_fake(live, strict=True)
                except Exception as error:
                    # актер до сцены не дошел значит в следующей серии его внезапно тоже нет
                    # звездное дитя уже показывало как забытая цель выглядит мне хватило
                    self._fakes.pop(live.event.id, None)
                    self._rollback_fake(live)
                    self.plugin.log(f"NoverLib dropped queued fake {live.event.id}: {error}")

    def _before_chat_destroyed(self, param: Any) -> None:
        activity = param.thisObject
        state = self._activities.pop(id(activity), None)
        if state is None:
            return
        # ну все серия кончилась массовку выгнать фон вернуть
        # не надо делать как синкай и таскать дождь в следующий фильм нахуй
        self.clear_fakes(state.context.key)
        self._restore_activity(state)
        self._emit(
            ChatEventKind.CLOSE,
            ChatOpen(
                self.plugin,
                ChatEventKind.CLOSE.value,
                state.context.account,
                state.context,
                self.at(state.context.account, state.context.dialog_id),
            ),
        )

    def _after_profile_created(self, param: Any) -> None:
        activity = param.thisObject

        def apply() -> None:
            dialog_id = int(activity.getDialogId())
            if dialog_id <= 0:
                return
            # отрицательный dialog тут группа а мы пришли к конкретному человеку
            # ща еще канал накрасим и будем как синдзи который опять сел не в то
            account = self._account_of(activity)
            module = import_module("org.telegram.messenger")
            user = module.MessagesController.getInstance(account).getUser(dialog_id)
            context = ProfileContext(
                ProfileKey(account, dialog_id),
                activity,
                user,
                self._maybe_field(activity, "userInfo"),
                {"account": account, "userId": dialog_id, "user": user, "fragment": activity},
            )
            old = self._profile_views.pop(id(activity), None)
            if old is not None:
                self._restore_profile_view(old)
            state = _ProfileViewState(activity, context)
            self._profile_views[id(activity)] = state
            self._apply_profile_safely(state)
            self._emit(
                ChatEventKind.PROFILE_OPEN,
                ProfileAction(
                    self.plugin,
                    ChatEventKind.PROFILE_OPEN.value,
                    account,
                    context,
                    self.profile.at(account, dialog_id),
                ),
            )

        self._guard(ChatFeature.PROFILE, apply)

    def _before_profile_destroyed(self, param: Any) -> None:
        state = self._profile_views.pop(id(param.thisObject), None)
        if state is None:
            return
        # кнопка назад не означает что имя теперь наше навсегда алло
        # макия отпустила и мы отпустим тут выбора нет
        self._restore_profile_view(state)
        self._emit(
            ChatEventKind.PROFILE_CLOSE,
            ProfileAction(
                self.plugin,
                ChatEventKind.PROFILE_CLOSE.value,
                state.context.account,
                state.context,
                self.profile.at(state.context.account, state.context.user_id),
            ),
        )

    def _after_cell_bound(self, param: Any) -> None:
        cell = param.thisObject
        try:
            self._bind_cell_visual(cell)
        except Exception as error:
            # сама ячейка не дала даже автора достать
            # тут уже обе декорации без глаз поэтому ошибки получают обе а чат все равно живет
            self._record_feature_error(ChatFeature.BADGES, error)
            self._record_feature_error(ChatFeature.NAME_COLOR, error)

    def _bind_cell_visual(self, cell: Any) -> None:
        message = cell.getMessageObject()
        if message is None:
            self._cells.pop(id(cell), None)
            return
        account = _as_int(getattr(message, "currentAccount", 0), "account")
        dialog_id = _as_int(message.getDialogId(), "dialog_id")
        author_id = abs(_as_int(message.getFromChatId(), "author_id"))
        if author_id == 0:
            self._cells.pop(id(cell), None)
            return
        key = ChatKey(account, dialog_id)
        chat_profile = self._get_chat_profile(key)
        person = self._get_person_profile(ProfileKey(account, author_id))
        badge = chat_profile.badges.get(author_id) or person.badge
        alias = chat_profile.aliases.get(author_id)
        name_color = person.name_color
        if self._is_self(account, author_id) and chat_profile.self_name_color is not None:
            name_color = chat_profile.self_name_color
        visual = _CellVisual(
            key,
            author_id,
            badge,
            outgoing=bool(message.isOutOwner()),
            name_color=name_color,
        )
        self._cells[id(cell)] = visual
        if badge is not None or alias is not None:
            self._guard(
                ChatFeature.BADGES,
                lambda: self._rebuild_name_layout(cell, visual, alias),
            )
        active = next(
            (
                state
                for state in self._activities.values()
                if state.context.key == key
            ),
            None,
        )
        fragment = None if active is None else active.activity
        group = None if active is None else active.context.group
        user = None
        try:
            module = import_module("org.telegram.messenger")
            user = module.MessagesController.getInstance(account).getUser(author_id)
        except Exception:
            # ячейка уже есть а контроллер юзера не дал
            # ну крч не будем отменять всю серию просто user останется none
            pass
        context = ChatContext(
            key,
            fragment=fragment,
            user=user,
            group=group,
            message=message,
            user_id=author_id,
            raw={
                "account": account,
                "dialog_id": dialog_id,
                "fragment": fragment,
                "user": user,
                "chat": group,
                "userId": author_id,
                "cell": cell,
                "message": message,
            },
        )
        self._emit(
            ChatEventKind.CELL,
            ChatCellEvent(
                self.plugin,
                ChatEventKind.CELL.value,
                account,
                context,
                self.at(account, dialog_id),
                cell,
                author_id,
                bool(message.isOutOwner()),
            ),
        )

    def _rebuild_name_layout(
        self,
        cell: Any,
        visual: _CellVisual,
        alias: str | None,
    ) -> None:
        old_layout = self._field(cell, "nameLayout")
        if old_layout is None or int(old_layout.getLineCount()) == 0:
            return
        text_module = import_module("android.text")
        theme = import_module("org.telegram.ui.ActionBar").Theme
        density = float(cell.getResources().getDisplayMetrics().density)
        paint = theme.chat_namePaint
        source = alias or str(self._field(cell, "currentNameString") or old_layout.getText())
        source = source.replace("\n", " ").replace("\u200f", " ")
        span = text_module.SpannableString(source)
        badge_width = 0.0
        display_badge = None
        if visual.badge is not None:
            badge_width, display_badge = self._fit_badge(
                visual.badge.text,
                paint,
                max(0.0, float(old_layout.getWidth()) - _px(34, density)),
                density,
            )
        old_limit = float(old_layout.getWidth())
        reserved = badge_width + (_px(6, density) if display_badge is not None else 0.0)
        new_limit = max(_px(24, density), old_limit - reserved)
        ellipsized = text_module.TextUtils.ellipsize(
            span,
            paint,
            new_limit,
            text_module.TextUtils.TruncateAt.END,
        )
        # имя уже один раз посчитали и даже успели обрезать
        # теперь я такой сатору вернулся на две строки назад и говорю там еще клеймо было
        # учителя угадывать не надо он в private поле лежит
        new_layout = text_module.StaticLayout(
            ellipsized,
            paint,
            int(new_limit + _px(2, density)),
            text_module.Layout.Alignment.ALIGN_NORMAL,
            1.0,
            0.0,
            False,
        )
        old_line_width = int(self._field(cell, "nameLayoutWidth") or 0)
        old_name_width = int(self._field(cell, "nameWidth") or old_line_width)
        new_line_width = math.ceil(float(new_layout.getLineWidth(0)))
        try:
            self._set_field(cell, "nameLayout", new_layout)
            self._set_field(cell, "nameLayoutWidth", new_line_width)
            self._set_field(
                cell,
                "nameWidth",
                max(0, old_name_width - old_line_width + new_line_width + int(reserved)),
            )
        except Exception:
            # имя уже могло стать новым а ширина еще старой
            # чист ты это увидел и потом bubble делает сальто бем бем бем
            # нет спасибо город верни таймлайн как был
            self._set_field(cell, "nameLayout", old_layout)
            self._set_field(cell, "nameLayoutWidth", old_line_width)
            self._set_field(cell, "nameWidth", old_name_width)
            raise
        visual.display_badge = display_badge
        visual.badge_width = badge_width
        visual.name_status_width = (
            _px(20, density) if self._field(cell, "currentNameStatus") is not None else 0.0
        )

    def _fit_badge(
        self,
        text: str,
        name_paint: Any,
        max_width: float,
        density: float,
    ) -> tuple[float, str | None]:
        paint_type = import_module("android.graphics").Paint
        paint = paint_type(1)
        paint.setTextSize(max(_px(9, density), float(name_paint.getTextSize()) * 0.72))
        horizontal = _px(7, density)
        room = min(_px(150, density), max_width)
        if room < _px(28, density):
            return 0.0, None
        text_module = import_module("android.text")
        shortened = str(
            text_module.TextUtils.ellipsize(
                text,
                paint,
                max(1.0, room - horizontal * 2),
                text_module.TextUtils.TruncateAt.END,
            )
        )
        if not shortened:
            return 0.0, None
        return float(paint.measureText(shortened)) + horizontal * 2, shortened

    def _before_names_drawn(self, param: Any) -> None:
        cell = param.thisObject
        visual = self._cells.get(id(cell))
        if visual is None or visual.name_color is None:
            return
        self._guard(
            ChatFeature.NAME_COLOR,
            lambda: self._swap_colored_name_for_draw(cell, visual),
        )

    def _swap_colored_name_for_draw(self, cell: Any, visual: _CellVisual) -> None:
        old_layout = self._field(cell, "nameLayout")
        if old_layout is None or int(old_layout.getLineCount()) == 0:
            return
        text_module = import_module("android.text")
        styles = import_module("android.text.style")
        value = text_module.SpannableString(old_layout.getText())
        value.setSpan(
            styles.ForegroundColorSpan(_java_color(cast(int, visual.name_color))),
            0,
            int(value.length()),
            int(text_module.Spanned.SPAN_EXCLUSIVE_EXCLUSIVE),
        )
        replacement = text_module.StaticLayout(
            value,
            old_layout.getPaint(),
            int(old_layout.getWidth()),
            text_module.Layout.Alignment.ALIGN_NORMAL,
            1.0,
            0.0,
            False,
        )
        visual.draw_original_layout = old_layout
        try:
            self._set_field(cell, "nameLayout", replacement)
        except Exception:
            visual.draw_original_layout = None
            raise

    def _after_names_drawn(self, param: Any) -> None:
        cell = param.thisObject
        visual = self._cells.get(id(cell))
        if visual is None:
            return
        # above setResult не тащить блять
        # after это единственное место где чужой layout точно пора вернуть домой
        # сначала возврат потом хоть клеймо рисуй хоть весь токийский гуль вспоминай
        self._restore_draw_name(cell, visual)
        if visual.badge is None or visual.display_badge is None:
            return
        self._guard(ChatFeature.BADGES, lambda: self._draw_badge(cell, param.args[0], visual))

    def _restore_draw_name(self, cell: Any, visual: _CellVisual) -> None:
        original = visual.draw_original_layout
        if original is None:
            return
        visual.draw_original_layout = None
        try:
            self._set_field(cell, "nameLayout", original)
        except Exception as error:
            self._record_feature_error(ChatFeature.NAME_COLOR, error)

    def _draw_badge(self, cell: Any, canvas: Any, visual: _CellVisual) -> None:
        badge = visual.badge
        text = visual.display_badge
        if badge is None or text is None:
            return
        graphics = import_module("android.graphics")
        density = float(cell.getResources().getDisplayMetrics().density)
        name_x, name_y = self._drawn_name_point(cell, density)
        name_offset = float(self._field(cell, "nameOffsetX") or 0.0)
        name_width = float(self._field(cell, "nameLayoutWidth") or 0.0)
        left = name_x + name_offset + name_width + visual.name_status_width + _px(4, density)
        top = name_y - _px(1, density)
        bottom = top + _px(17, density)
        right = left + visual.badge_width
        limit = self._badge_right_limit(cell, density)
        if right > limit:
            # роль админа справа уже сидит
            # выкидывать ее ради своего надзирателя это прям синдзи решение
            # клеймо лучше не выйдет в кадр чем разъебет канон группы
            return
        paint = graphics.Paint(1)
        paint.setColor(_java_color(badge.background_color))
        radius = _px(8.5, density)
        canvas.drawRoundRect(left, top, right, bottom, radius, radius, paint)
        if badge.border_color is not None:
            paint.setStyle(graphics.Paint.Style.STROKE)
            paint.setStrokeWidth(max(1.0, density))
            paint.setColor(_java_color(badge.border_color))
            canvas.drawRoundRect(left, top, right, bottom, radius, radius, paint)
            paint.setStyle(graphics.Paint.Style.FILL)
        paint.setColor(_java_color(badge.text_color))
        paint.setTextSize(_px(10, density))
        paint.setTypeface(import_module("android.graphics").Typeface.DEFAULT_BOLD)
        text_width = float(paint.measureText(text))
        baseline = top + (bottom - top - (paint.descent() + paint.ascent())) / 2
        canvas.drawText(text, left + (visual.badge_width - text_width) / 2, baseline, paint)

    def _drawn_name_point(self, cell: Any, density: float) -> tuple[float, float]:
        name_x = float(self._field(cell, "nameX") or 0.0)
        name_y = float(self._field(cell, "nameY") or 0.0)
        transition = self._maybe_field(cell, "transitionParams")
        progress = float(self._maybe_field(transition, "animateChangeProgress") or 0.0)
        if bool(self._maybe_field(transition, "animateSign")):
            old_x = float(self._maybe_field(transition, "animateNameX") or 0.0)
            name_x = old_x + (name_x - old_x) * progress

        draw_avatar = bool(self._maybe_field(cell, "drawNameAvatar"))
        avatar_alpha = 1.0 if draw_avatar else 0.0
        if bool(self._maybe_field(transition, "animateDrawAvatar")):
            start = 0.0 if draw_avatar else 1.0
            avatar_alpha = start + (avatar_alpha - start) * progress

        # телега в анимации рисует имя вообще не там где оставила nameX
        # ахуеть мы уже в ранобэ 16.5 только вместо кирито тут два float ебутся
        # посчитаем тот же nx а то клеймо уедет в другой таймлайн
        name_x += _px(32.33, density) * avatar_alpha
        if self._maybe_field(cell, "adminLayout") is None:
            name_y += _px(5, density) * avatar_alpha
        else:
            name_y -= _px(2.33, density) * avatar_alpha
        return name_x, name_y

    def _badge_right_limit(self, cell: Any, density: float) -> float:
        left = float(self._field(cell, "backgroundDrawableLeft") or 0.0)
        width = float(self._field(cell, "backgroundDrawableRight") or cell.getWidth())
        admin = self._field(cell, "adminLayout")
        if admin is None or int(admin.getLineCount()) == 0:
            return self._badge_text_limit(left, width, 0.0, False, density)
        admin_width = float(admin.getLineWidth(0))
        return self._badge_text_limit(
            left,
            width,
            admin_width,
            bool(self._field(cell, "adminLayoutIsAdmin")),
            density,
        )

    @staticmethod
    def _badge_text_limit(
        bubble_left: float,
        bubble_width: float,
        role_width: float,
        role_is_admin: bool,
        density: float,
    ) -> float:
        end = bubble_left + bubble_width - _px(11, density)
        if role_width <= 0:
            return end
        # admin получает еще свой отступ и только потом я считаю остатки
        # клеймо тут гость а не оши но ко который забыл главную цель и занял весь сезон
        extra = _px(6, density) if role_is_admin else 0.0
        return end - role_width - extra - _px(5, density)

    @staticmethod
    def _field(instance: Any, name: str) -> Any:
        return import_module("hook_utils").get_private_field(instance, name)

    @staticmethod
    def _set_field(instance: Any, name: str, value: Any) -> None:
        result = import_module("hook_utils").set_private_field(instance, name, value)
        if result is False:
            raise StateError(f"could not set Java field {name}")

    @staticmethod
    def _is_self(account: int, user_id: int) -> bool:
        module = import_module("org.telegram.messenger")
        return int(module.UserConfig.getInstance(account).getClientUserId()) == user_id

    def _context_from_chat_activity(self, activity: Any) -> ChatContext:
        account = self._account_of(activity)
        dialog_id = _as_int(activity.getDialogId(), "dialog_id")
        user = self._maybe_field(activity, "currentUser")
        group = self._maybe_field(activity, "currentChat")
        user_id = _optional_id(None, user)
        raw = {
            "account": account,
            "dialog_id": dialog_id,
            "fragment": activity,
            "user": user,
            "chat": group,
            "userId": user_id,
            "chatId": _optional_id(None, group),
        }
        return ChatContext(ChatKey(account, dialog_id), activity, user, group, user_id, raw=raw)

    def _record_feature_error(self, feature: ChatFeature, error: Exception) -> None:
        def fail() -> None:
            raise error

        self._guard(feature, fail)

    @staticmethod
    def _account_of(fragment: Any) -> int:
        getter = getattr(fragment, "getCurrentAccount", None)
        if callable(getter):
            return _as_int(getter(), "account")
        for name in ("currentAccount", "selectedAccount"):
            value = getattr(fragment, name, None)
            if value is not None:
                return _as_int(value, "account")
        return 0

    def _restore_activity(self, state: _ActivityState) -> None:
        # макия сто лет растила девочку чтоб потом все равно ее отпустить
        # а мы тут view на один чат одолжили и некоторые уже решили что он наш навсегда
        for restore in (self._restore_read_state, self._restore_header, self._restore_wallpaper):
            try:
                restore(state)
            except Exception as error:
                self.plugin.log(f"NoverLib chat restore failed: {error}")

    def _restore_profile_view(self, state: _ProfileViewState) -> None:
        # откаты лежат в порядке как я успел натворить хуйню
        # назад идем наоборот иначе сначала вернем имя а потом воскресим его цветной труп
        for restore in reversed(state.restores):
            try:
                restore()
            except Exception as error:
                self.plugin.log(f"NoverLib profile restore failed: {error}")
        state.restores.clear()

    def _rollback_fake(self, live: _LiveFake) -> None:
        # тралалеро архиверо щас по одной полке вынесет весь фейк обратно
        # если одна полка пукает остальные все равно чистим тут не совет SEELE
        for rollback in reversed(live.rollback):
            try:
                rollback()
            except Exception as error:
                self.plugin.log(f"NoverLib fake rollback failed: {error}")
        live.rollback.clear()
        if live.activity is not None:
            self._notify_adapter(live.activity)

    def _show_fake(self, live: _LiveFake, *, strict: bool = False) -> None:
        if live.activity is not None:
            return
        # закрытый чат не обязан материализовать сообщение силой мысли
        # оно посидит в коридоре как хина с туннелем и дождется своего времени
        state = next(
            (
                item
                for item in self._activities.values()
                if item.context.key == live.event.key
            ),
            None,
        )
        if state is None:
            return
        if live.event.kind is FakeMessageKind.NOTICE:
            feature = ChatFeature(str(live.event.payload["feature"]))
            live.activity = state.activity
            live.rollback.append(lambda: self._refresh_fake_notices(state))
            self._guard(
                feature,
                lambda: self._refresh_fake_notices(state),
                reraise=strict,
            )
            return
        feature = (
            ChatFeature.FAKE_CALLS
            if live.event.kind is FakeMessageKind.CALL
            else ChatFeature.FAKE_MESSAGES
        )
        self._guard(
            feature,
            lambda: self._insert_fake_message(state, live),
            reraise=strict,
        )

    @staticmethod
    def _fake_feature(event: FakeEvent) -> ChatFeature:
        if event.kind is FakeMessageKind.CALL:
            return ChatFeature.FAKE_CALLS
        if event.kind is FakeMessageKind.NOTICE:
            return ChatFeature(str(event.payload["feature"]))
        return ChatFeature.FAKE_MESSAGES

    def _insert_fake_message(self, state: _ActivityState, live: _LiveFake) -> None:
        activity = state.activity
        if self._maybe_field(activity, "currentEncryptedChat") is not None:
            raise StateError("local fake messages are unavailable in secret chats")
        try:
            message = self._build_fake_message(state, live.event)
            messages = getattr(activity, "messages", None)
            if messages is None:
                messages = self._field(activity, "messages")
            dictionaries = self._field(activity, "messagesDict")
            by_id = self._java_array_item(dictionaries, 0)
            by_days = self._field(activity, "messagesByDays")
            by_days_sorted = self._field(activity, "messagesByDaysSorted")
            if any(item is None for item in (messages, by_id, by_days, by_days_sorted)):
                raise StateError("ChatActivity message containers are unavailable")

            # телега хранит одну бумажку в трех шкафах
            # город в котором меня нет хотя бы один таймлайн ломал а эти сразу все хотят
            # после каждого шкафа оставляю путь назад иначе убийца опять учитель а виноваты мы
            by_id.put(live.event.id, message)
            live.rollback.append(lambda: by_id.remove(live.event.id))

            day_key = message.dateKey
            day_key_int = int(message.dateKeyInt)
            day = by_days.get(day_key)
            made_day = day is None
            if made_day:
                day = import_module("java.util").ArrayList()
                by_days.put(day_key, day)
                live.rollback.append(
                    lambda: self._remove_day_if_empty(by_days, day_key, day)
                )
                by_days_sorted.put(day_key_int, day)
                live.rollback.append(
                    lambda: self._remove_day_if_same(by_days_sorted, day_key_int, day)
                )
            day.add(0, message)
            live.rollback.append(lambda: day.remove(message))

            messages.add(0, message)
            live.rollback.append(lambda: messages.remove(message))
            live.java_object = message
            live.activity = activity
            self._notify_adapter(activity)
        except Exception:
            # ахуеть четыре контейнера подряд вы че ебнулись там нахуй
            # ой ладно раз один не принял значит всех актеров обратно в автобус
            self._rollback_fake(live)
            live.java_object = None
            live.activity = None
            raise

    def _build_fake_message(self, state: _ActivityState, fake: FakeEvent) -> Any:
        if fake.kind is FakeMessageKind.TEXT:
            owner = find_class("org.telegram.tgnet.TLRPC$TL_message")()
            owner.message = str(fake.payload["text"])
            media_type = find_class("org.telegram.tgnet.TLRPC$TL_messageMediaEmpty")
            owner.media = media_type()
        else:
            owner = find_class("org.telegram.tgnet.TLRPC$TL_messageService")()
            owner.action = self._fake_action(fake)
        owner.id = fake.id
        owner.date = int(fake.payload.get("timestamp", fake.created_at))
        owner.dialog_id = fake.key.dialog_id
        owner.out = bool(fake.payload.get("outgoing", False))
        owner.unread = not owner.out
        owner.media_unread = False
        owner.send_state = 0
        owner.peer_id = self._dialog_peer(state)
        from_user_id = fake.payload.get("from_user_id")
        if from_user_id is None and owner.out:
            # исходящее без автора это телега отправила сама себе видимо
            # кирито бы назвался сам а не ждал пока система догадается
            from_user_id = self._self_user_id(fake.key.account)
        if from_user_id is not None:
            owner.from_id = self._user_peer(int(from_user_id))
            owner.flags = int(owner.flags) | 256
        reply_to = fake.payload.get("reply_to")
        if reply_to is not None:
            # reply header отдельный TL зверь потому что просто id было слишком удобно
            # евангелион тоже мог закончиться один раз но дедам понадобилось еще
            header = find_class("org.telegram.tgnet.TLRPC$TL_messageReplyHeader")()
            header.reply_to_msg_id = int(reply_to)
            owner.reply_to = header
            owner.flags = int(owner.flags) | 8
        message_type = find_class("org.telegram.messenger.MessageObject")
        message = message_type(fake.key.account, owner, True, False)
        # lastStableId трогать не буду там общий счетчик на все живое
        # у нас отрицательный id уже паспорт так что просто перевернул и пошел
        message.stableId = abs(fake.id)
        return message

    def _fake_action(self, fake: FakeEvent) -> Any:
        if fake.kind is FakeMessageKind.SERVICE:
            action = find_class("org.telegram.tgnet.TLRPC$TL_messageActionCustomAction")()
            action.message = str(fake.payload["text"])
            return action
        state = FakeCallState(str(fake.payload["state"]))
        if state is FakeCallState.RINGING:
            # звонок который еще звонит историческим звонком быть не может
            # телега такого зверя не рисует ну и хуй с ней дадим сервисную сцену
            action = find_class("org.telegram.tgnet.TLRPC$TL_messageActionCustomAction")()
            action.message = "Входящий видеозвонок" if fake.payload["video"] else "Входящий звонок"
            return action
        action = find_class("org.telegram.tgnet.TLRPC$TL_messageActionPhoneCall")()
        action.call_id = abs(fake.id)
        action.video = bool(fake.payload["video"])
        duration = int(fake.payload["duration"])
        if duration:
            action.duration = duration
            action.flags = int(action.flags) | 2
        reasons = {
            FakeCallState.MISSED: "TL_phoneCallDiscardReasonMissed",
            FakeCallState.DECLINED: "TL_phoneCallDiscardReasonBusy",
            FakeCallState.ENDED: "TL_phoneCallDiscardReasonHangup",
        }
        action.reason = find_class(f"org.telegram.tgnet.TLRPC${reasons[state]}")()
        action.flags = int(action.flags) | 1
        return action

    def _dialog_peer(self, state: _ActivityState) -> Any:
        dialog_id = state.context.dialog_id
        if dialog_id > 0:
            return self._user_peer(dialog_id)
        chat_id = abs(dialog_id)
        current_chat = self._maybe_field(state.activity, "currentChat")
        class_name = ""
        if current_chat is not None:
            class_name = str(current_chat.getClass().getSimpleName()).lower()
        if "channel" in class_name:
            # группа и канал оба отрицательные вот такой ахуенный паспорт
            # смотрим класс чата иначе сервисное сообщение уйдет жить к соседям
            peer = find_class("org.telegram.tgnet.TLRPC$TL_peerChannel")()
            peer.channel_id = chat_id
            return peer
        peer = find_class("org.telegram.tgnet.TLRPC$TL_peerChat")()
        peer.chat_id = chat_id
        return peer

    @staticmethod
    def _user_peer(user_id: int) -> Any:
        peer = find_class("org.telegram.tgnet.TLRPC$TL_peerUser")()
        peer.user_id = user_id
        return peer

    @staticmethod
    def _self_user_id(account: int) -> int:
        module = import_module("org.telegram.messenger")
        return int(module.UserConfig.getInstance(account).getClientUserId())

    @staticmethod
    def _java_array_item(values: Any, index: int) -> Any:
        try:
            return values[index]
        except (TypeError, KeyError, IndexError):
            return values.get(index)

    @staticmethod
    def _remove_day_if_empty(owner: Any, key: Any, day: Any) -> None:
        if day.isEmpty() and owner.get(key) == day:
            owner.remove(key)

    @staticmethod
    def _remove_day_if_same(owner: Any, key: Any, day: Any) -> None:
        if owner.get(key) == day:
            owner.remove(key)

    def _refresh_chat_now(self, key: ChatKey) -> None:
        # refresh не пересоздает fragment он просто еще раз красит живой
        # чист ты это дернул и потом телега такая ладно бем бем бем invalidate
        for state in self._activities.values():
            if state.context.key == key:
                self._guard(ChatFeature.WALLPAPER, partial(self._apply_wallpaper, state))
                self._guard(ChatFeature.HEADER, partial(self._apply_header, state))
                self._guard(
                    ChatFeature.FAKE_READ_STATE,
                    partial(self._apply_read_notices, state),
                )
                try:
                    self._notify_adapter(state.activity)
                except Exception as error:
                    self.plugin.log(f"NoverLib chat refresh failed: {error}")

    def _refresh_profile_now(self, key: ProfileKey) -> None:
        for state in self._profile_views.values():
            if state.context.key == key:
                self._guard(ChatFeature.PROFILE, partial(self._apply_profile_safely, state))

    def _apply_wallpaper(self, state: _ActivityState) -> None:
        if state.wallpaper_applied:
            self._restore_wallpaper(state)
        wallpaper = self._get_chat_profile(state.context.key).wallpaper
        if wallpaper is None:
            return
        if not os.path.isfile(wallpaper.path):
            raise FileNotFoundError(f"chat wallpaper does not exist: {wallpaper.path}")
        content = getattr(state.activity, "contentView", None)
        if content is None:
            content = self._maybe_field(state.activity, "contentView")
        if content is None:
            raise StateError("ChatActivity contentView is unavailable")
        if not state.background_saved:
            getter = getattr(content, "getBackgroundImage", None)
            state.original_background = getter() if callable(getter) else None
            background_view = self._maybe_field(content, "backgroundView")
            effect_getter = getattr(background_view, "getRenderEffect", None)
            if callable(effect_getter):
                state.original_render_effect = effect_getter()
            state.background_saved = True

        state.wallpaper_applied = True
        try:
            # синкай опять затопил весь токио красивой водой
            # я щас хотя бы картинку заранее ужму а не отдам декодеру весь телефон на жертву
            bitmap = self._wallpaper_bitmap(content, wallpaper)
            drawables = import_module("android.graphics.drawable")
            image = drawables.BitmapDrawable(state.activity.getResources(), bitmap)
            image.setFilterBitmap(True)
            image.setGravity(import_module("android.view").Gravity.FILL)
            layers: list[Any] = [image]
            if wallpaper.overlay_color is not None:
                layers.append(drawables.ColorDrawable(_java_color(wallpaper.overlay_color)))
            if wallpaper.dim > 0:
                layers.append(
                    drawables.ColorDrawable(_java_color(round(wallpaper.dim * 255) << 24))
                )
            drawable = image if len(layers) == 1 else drawables.LayerDrawable(layers)
            content.setBackgroundImage(drawable, False)
            self._apply_wallpaper_blur(content, wallpaper.blur, state)
            invalidator = getattr(content, "invalidate", None)
            if callable(invalidator):
                invalidator()
        except Exception:
            # ой ну похуй раз сюда дошли значит половину фона уже могли ебнуть
            # возвращаем все сейчас иначе следующий чат будет жить в чужом дитя погоды
            self._restore_wallpaper(state)
            raise

    def _apply_header(self, state: _ActivityState) -> None:
        if state.header_applied:
            self._restore_header(state)
        header = self._get_chat_profile(state.context.key).header
        notice = self._latest_header_notice(state.context.key)
        if header is None and notice is None:
            return
        container = getattr(state.activity, "avatarContainer", None)
        if container is None:
            container = self._maybe_field(state.activity, "avatarContainer")
        if container is None:
            raise StateError("ChatActivity avatarContainer is unavailable")
        title = self._header_view(container, "getTitleTextView", "titleTextView")
        subtitle = self._header_view(container, "getSubtitleTextView", "subtitleTextView")
        if title is None or subtitle is None:
            raise StateError("chat header text views are unavailable")
        if not state.header_saved:
            state.original_title = self._read_view_text(title)
            state.original_subtitle = self._read_view_text(subtitle)
            state.original_title_color = self._read_text_color(title)
            state.original_subtitle_color = self._read_text_color(subtitle)
            state.header_saved = True

        state.header_applied = True
        try:
            if header is not None and header.title is not None:
                title.setText(header.title)
            if header is not None and header.subtitle is not None:
                subtitle.setText(header.subtitle)
            if header is not None and header.title_color is not None:
                title.setTextColor(_java_color(header.title_color))
            if header is not None and header.subtitle_color is not None:
                subtitle.setTextColor(_java_color(header.subtitle_color))
            if notice is not None:
                subtitle.setText(self._notice_text(notice.event))
            container.invalidate()
        except Exception:
            # алья по русски спалилась и сразу откатилась назад
            # тут так же только без трех томов недосказанности
            self._restore_header(state)
            raise

    def _apply_profile_view(self, state: _ProfileViewState) -> None:
        self._restore_profile_view(state)
        person = self._get_person_profile(state.context.key)
        if not _person_has_values(person):
            return
        activity = state.activity
        names = self._maybe_field(activity, "nameTextView")
        statuses = self._maybe_field(activity, "onlineTextView")
        name_views = tuple(item for item in self._java_items(names) if item is not None)
        status_views = tuple(item for item in self._java_items(statuses) if item is not None)
        if not name_views:
            raise StateError("ProfileActivity nameTextView is unavailable")

        # профиль обновляет две копии имени потому что одна схлопнутая а другая большая
        # я сначала подумал дубль но нет это как фрирен и мимик обе выглядят безобидно
        # пропустиш вторую и при скролле клеймо телепортируется в иной мир
        for view in name_views:
            old_text = self._read_view_text(view)
            old_color = self._read_text_color(view)
            state.restores.append(
                partial(self._restore_profile_text, view, old_text, old_color)
            )
            text = str(old_text or "")
            if person.badge is not None:
                text = self._profile_badge_text(text, person.badge)
            if person.name_color is not None:
                view.setTextColor(_java_color(person.name_color))
            view.setText(text)

        if person.local_status is not None:
            if not status_views:
                raise StateError("ProfileActivity onlineTextView is unavailable")
            for view in status_views:
                old_text = self._read_view_text(view)
                old_color = self._read_text_color(view)
                state.restores.append(
                    partial(self._restore_profile_text, view, old_text, old_color)
                )
                view.setText(person.local_status)

        if person.header_color is not None:
            top = self._maybe_field(activity, "topView")
            if top is None:
                raise StateError("ProfileActivity topView is unavailable")
            old_color = self._maybe_field(top, "currentColor")
            if old_color is None:
                old_color = self._maybe_field(activity, "actionBarBackgroundColor")
            if old_color is None:
                raise StateError("ProfileActivity header color is unavailable")
            state.restores.append(partial(top.setBackgroundColor, old_color))
            top.setBackgroundColor(_java_color(person.header_color))

        # фарфоровая кукла костюм показала сразу
        # а этот профиль без invalidate будет ждать пока юзер пальцем сюжет протолкнет
        fragment = getattr(activity, "fragmentView", None)
        invalidator = getattr(fragment, "invalidate", None)
        if callable(invalidator):
            invalidator()

    def _apply_profile_safely(self, state: _ProfileViewState) -> None:
        try:
            self._apply_profile_view(state)
        except Exception:
            # одна копия имени могла уже стать цветной а вторая щас обосралась
            # ну и че оставлять полпрофиля как полконцовки франкса конечно нет
            self._restore_profile_view(state)
            raise

    @staticmethod
    def _restore_profile_text(view: Any, text: Any, color: Any) -> None:
        view.setText(text)
        if color is not None:
            view.setTextColor(color)

    @staticmethod
    def _profile_badge_text(name: str, badge: ChatBadge) -> Any:
        text_module = import_module("android.text")
        styles = import_module("android.text.style")
        value = text_module.SpannableStringBuilder(name)
        value.append("  ")
        start = int(value.length())
        value.append(badge.text)
        end = int(value.length())
        flags = int(text_module.Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
        value.setSpan(styles.ForegroundColorSpan(_java_color(badge.text_color)), start, end, flags)
        value.setSpan(
            styles.BackgroundColorSpan(_java_color(badge.background_color)),
            start,
            end,
            flags,
        )
        value.setSpan(styles.RelativeSizeSpan(0.78), start, end, flags)
        return value

    def _notify_adapter(self, activity: Any) -> None:
        adapter = getattr(activity, "chatAdapter", None)
        if adapter is None:
            adapter = self._maybe_field(activity, "chatAdapter")
        notifier = getattr(adapter, "notifyDataSetChanged", None)
        if callable(notifier):
            notifier()
        content = getattr(activity, "contentView", None)
        invalidator = getattr(content, "invalidate", None)
        if callable(invalidator):
            invalidator()

    def _restore_wallpaper(self, state: _ActivityState) -> None:
        if not state.wallpaper_applied:
            return
        # исходный drawable лежал тут все время тихо как мима у фрирен
        # ща достаем пока новый чат не решил что это его семейная реликвия
        content = getattr(state.activity, "contentView", None)
        if content is None:
            content = self._maybe_field(state.activity, "contentView")
        if content is not None:
            setter = getattr(content, "setBackgroundImage", None)
            if callable(setter):
                setter(state.original_background, False)
            background_view = self._maybe_field(content, "backgroundView")
            effect_setter = getattr(background_view, "setRenderEffect", None)
            if callable(effect_setter):
                effect_setter(state.original_render_effect)
            invalidator = getattr(content, "invalidate", None)
            if callable(invalidator):
                invalidator()
        state.wallpaper_applied = False

    def _restore_header(self, state: _ActivityState) -> None:
        if not state.header_applied:
            return
        # subtitle мог быть настоящим онлайн статусом а не нашей фанфик репликой
        # поэтому обе строки и оба цвета домой без вот этого ну почти вернул
        container = getattr(state.activity, "avatarContainer", None)
        if container is None:
            container = self._maybe_field(state.activity, "avatarContainer")
        if container is not None:
            title = self._header_view(container, "getTitleTextView", "titleTextView")
            subtitle = self._header_view(container, "getSubtitleTextView", "subtitleTextView")
            if title is not None:
                title.setText(state.original_title)
                if state.original_title_color is not None:
                    title.setTextColor(state.original_title_color)
            if subtitle is not None:
                subtitle.setText(state.original_subtitle)
                if state.original_subtitle_color is not None:
                    subtitle.setTextColor(state.original_subtitle_color)
            invalidator = getattr(container, "invalidate", None)
            if callable(invalidator):
                invalidator()
        state.header_applied = False

    @staticmethod
    def _restore_read_state(state: _ActivityState) -> None:
        for owner, unread, media_unread, send_state in state.read_bases.values():
            owner.unread = unread
            owner.media_unread = media_unread
            owner.send_state = send_state
        state.read_bases.clear()

    def _refresh_fake_notices(self, state: _ActivityState) -> None:
        self._apply_header(state)
        self._apply_read_notices(state)
        self._notify_adapter(state.activity)

    def _latest_header_notice(self, key: ChatKey) -> _LiveFake | None:
        matches = (
            live
            for live in self._fakes.values()
            if live.event.key == key
            and live.event.kind is FakeMessageKind.NOTICE
            and live.event.payload.get("feature")
            in {ChatFeature.FAKE_TYPING.value, ChatFeature.FAKE_PRESENCE.value}
        )
        return max(matches, key=lambda live: live.event.created_at, default=None)

    @staticmethod
    def _notice_text(event: FakeEvent) -> str:
        feature = ChatFeature(str(event.payload["feature"]))
        if feature is ChatFeature.FAKE_TYPING:
            actions = {
                "typing": "печатает...",
                "recording": "записывает голосовое...",
                "uploading": "отправляет файл...",
                "choosing_sticker": "выбирает стикер...",
                "playing": "играет...",
            }
            action = str(event.payload.get("action", "typing"))
            return actions.get(action, action)
        custom = event.payload.get("text")
        if custom is not None:
            return str(custom)
        return "в сети" if bool(event.payload.get("online", True)) else "не в сети"

    def _apply_read_notices(self, state: _ActivityState) -> None:
        # сначала возвращаю канон потом поверх ставлю оставшиеся фейки
        # иначе два read state сцепятся как две концовки евангелиона и хуй поймеш где база
        for message_id, (owner, unread, media_unread, send_state) in tuple(
            state.read_bases.items()
        ):
            del message_id
            owner.unread = unread
            owner.media_unread = media_unread
            owner.send_state = send_state
        state.read_bases.clear()
        notices: dict[int, FakeEvent] = {}
        for live in self._fakes.values():
            event = live.event
            if (
                event.key != state.context.key
                or event.kind is not FakeMessageKind.NOTICE
                or event.payload.get("feature") != ChatFeature.FAKE_READ_STATE.value
            ):
                continue
            message_id = int(event.payload["message_id"])
            current = notices.get(message_id)
            if current is None or current.created_at <= event.created_at:
                # два фейка спорят прочитано сообщение или нет
                # побеждает последний а не самый громкий как на разборе концовки франкса
                notices[message_id] = event
        if not notices:
            return
        messages = getattr(state.activity, "messages", None)
        if messages is None:
            messages = self._maybe_field(state.activity, "messages")
        for message in self._java_items(messages):
            getter = getattr(message, "getId", None)
            if not callable(getter):
                continue
            message_id = int(getter())
            notice_event = notices.get(message_id)
            if notice_event is None:
                continue
            owner = message.messageOwner
            # прежде чем соврать сохраняю все три флага
            # один забудеш и галочка останется после титров как убийца в оши но ко
            state.read_bases[message_id] = (
                owner,
                bool(owner.unread),
                bool(owner.media_unread),
                int(owner.send_state),
            )
            owner.unread = not bool(notice_event.payload["read"])
            owner.media_unread = not bool(notice_event.payload["read"])
            owner.send_state = 0 if bool(notice_event.payload["delivered"]) else 1

    @staticmethod
    def _java_items(values: Any) -> Iterator[Any]:
        if values is None:
            return
        try:
            # иногда chaquopy делает java list нормальным iterable
            # иногда вспоминает что он особенный и просит size get ну канеш
            yield from values
            return
        except TypeError:
            pass
        size = int(values.size())
        for index in range(size):
            yield values.get(index)

    def _wallpaper_bitmap(self, content: Any, wallpaper: ChatWallpaper) -> Any:
        graphics = import_module("android.graphics")
        metrics = content.getResources().getDisplayMetrics()
        width = int(content.getWidth()) or int(metrics.widthPixels)
        height = int(content.getHeight()) or int(metrics.heightPixels)
        width = max(1, width)
        height = max(1, height)
        bounds = graphics.BitmapFactory.Options()
        bounds.inJustDecodeBounds = True
        graphics.BitmapFactory.decodeFile(wallpaper.path, bounds)
        if int(bounds.outWidth) <= 0 or int(bounds.outHeight) <= 0:
            raise ValueError(f"could not decode chat wallpaper: {wallpaper.path}")
        sample = 1
        # в тоннеле лето стояло сколько хотело
        # эта картинка так не будет потому что 12000 на 9000 это уже не романтика а oom
        while int(bounds.outWidth) // (sample * 2) >= width and int(bounds.outHeight) // (
            sample * 2
        ) >= height:
            sample *= 2
        options = graphics.BitmapFactory.Options()
        options.inSampleSize = sample
        source = graphics.BitmapFactory.decodeFile(wallpaper.path, options)
        if source is None:
            raise ValueError(f"could not decode chat wallpaper: {wallpaper.path}")
        source_width = int(source.getWidth())
        source_height = int(source.getHeight())
        if wallpaper.scale is WallpaperScale.STRETCH:
            return graphics.Bitmap.createScaledBitmap(source, width, height, True)
        ratio = min(width / source_width, height / source_height)
        if wallpaper.scale is WallpaperScale.CROP:
            ratio = max(width / source_width, height / source_height)
        scaled_width = max(1, round(source_width * ratio))
        scaled_height = max(1, round(source_height * ratio))
        scaled = graphics.Bitmap.createScaledBitmap(source, scaled_width, scaled_height, True)
        if wallpaper.scale is WallpaperScale.CROP:
            left = max(0, (scaled_width - width) // 2)
            top = max(0, (scaled_height - height) // 2)
            return graphics.Bitmap.createBitmap(scaled, left, top, width, height)
        result = graphics.Bitmap.createBitmap(
            width,
            height,
            graphics.Bitmap.Config.ARGB_8888,
        )
        canvas = graphics.Canvas(result)
        canvas.drawBitmap(scaled, (width - scaled_width) / 2, (height - scaled_height) / 2, None)
        return result

    def _apply_wallpaper_blur(
        self,
        content: Any,
        radius: float,
        state: _ActivityState,
    ) -> None:
        background_view = self._maybe_field(content, "backgroundView")
        setter = getattr(background_view, "setRenderEffect", None)
        if not callable(setter):
            return
        if radius <= 0:
            setter(state.original_render_effect)
            return
        graphics = import_module("android.graphics")
        tile = graphics.Shader.TileMode.CLAMP
        setter(graphics.RenderEffect.createBlurEffect(radius, radius, tile))

    def _header_view(self, owner: Any, getter_name: str, field_name: str) -> Any:
        getter = getattr(owner, getter_name, None)
        if callable(getter):
            value = getter()
            if value is not None:
                return value
        return self._maybe_field(owner, field_name)

    @staticmethod
    def _read_view_text(view: Any) -> Any:
        getter = getattr(view, "getText", None)
        return getter() if callable(getter) else None

    @staticmethod
    def _read_text_color(view: Any) -> Any:
        getter = getattr(view, "getTextColor", None)
        return getter() if callable(getter) else None

    @staticmethod
    def _maybe_field(instance: Any, name: str) -> Any:
        if instance is None:
            return None
        try:
            return import_module("hook_utils").get_private_field(instance, name)
        except Exception:
            return None


def _chat_profile_to_json(value: ChatProfile) -> dict[str, JsonValue]:
    result: dict[str, JsonValue] = {
        "badges": {str(key): _badge_to_json(item) for key, item in value.badges.items()},
        "aliases": {str(key): item for key, item in value.aliases.items()},
    }
    if value.wallpaper is not None:
        result["wallpaper"] = {
            "path": value.wallpaper.path,
            "dim": value.wallpaper.dim,
            "blur": value.wallpaper.blur,
            "overlay_color": value.wallpaper.overlay_color,
            "scale": value.wallpaper.scale.value,
        }
    if value.self_name_color is not None:
        result["self_name_color"] = value.self_name_color
    if value.header is not None:
        result["header"] = {
            "title": value.header.title,
            "subtitle": value.header.subtitle,
            "title_color": value.header.title_color,
            "subtitle_color": value.header.subtitle_color,
        }
    return result


def _chat_profile_from_json(raw: Mapping[str, JsonValue]) -> ChatProfile:
    wallpaper_raw = raw.get("wallpaper")
    wallpaper = None
    if isinstance(wallpaper_raw, dict):
        wallpaper = ChatWallpaper(
            _need_str(wallpaper_raw, "path"),
            _need_float(wallpaper_raw.get("dim", 0.0), "dim"),
            _need_float(wallpaper_raw.get("blur", 0.0), "blur"),
            _optional_color(wallpaper_raw.get("overlay_color")),
            WallpaperScale(str(wallpaper_raw.get("scale", WallpaperScale.CROP.value))),
        )
    badges_raw = raw.get("badges", {})
    aliases_raw = raw.get("aliases", {})
    if not isinstance(badges_raw, dict) or not isinstance(aliases_raw, dict):
        raise TypeError("badges and aliases must be objects")
    badges = {
        int(key): _badge_from_json(cast(Mapping[str, JsonValue], item))
        for key, item in badges_raw.items()
        if isinstance(item, dict)
    }
    aliases = {int(key): str(item) for key, item in aliases_raw.items() if isinstance(item, str)}
    header_raw = raw.get("header")
    header = None
    if isinstance(header_raw, dict):
        header = ChatHeader(
            _optional_str(header_raw.get("title")),
            _optional_str(header_raw.get("subtitle")),
            _optional_color(header_raw.get("title_color")),
            _optional_color(header_raw.get("subtitle_color")),
        )
    return ChatProfile(
        wallpaper,
        badges,
        aliases,
        _optional_color(raw.get("self_name_color")),
        header,
    )


def _badge_to_json(value: ChatBadge) -> dict[str, JsonValue]:
    return {
        "text": value.text,
        "text_color": value.text_color,
        "background_color": value.background_color,
        "border_color": value.border_color,
    }


def _badge_from_json(raw: Mapping[str, JsonValue]) -> ChatBadge:
    return ChatBadge(
        _need_str(raw, "text"),
        _need_int(raw, "text_color"),
        _need_int(raw, "background_color"),
        _optional_color(raw.get("border_color")),
    )


def _person_profile_to_json(value: PersonProfile) -> dict[str, JsonValue]:
    result: dict[str, JsonValue] = {}
    if value.badge is not None:
        result["badge"] = _badge_to_json(value.badge)
    for name in ("name_color", "note", "local_status", "header_color"):
        item = getattr(value, name)
        if item is not None:
            result[name] = item
    return result


def _person_profile_from_json(raw: Mapping[str, JsonValue]) -> PersonProfile:
    badge_raw = raw.get("badge")
    return PersonProfile(
        _badge_from_json(badge_raw) if isinstance(badge_raw, dict) else None,
        _optional_color(raw.get("name_color")),
        _optional_str(raw.get("note")),
        _optional_str(raw.get("local_status")),
        _optional_color(raw.get("header_color")),
    )


def _profile_has_values(value: ChatProfile) -> bool:
    return bool(
        value.wallpaper
        or value.badges
        or value.aliases
        or value.self_name_color is not None
        or value.header
    )


def _person_has_values(value: PersonProfile) -> bool:
    return any(getattr(value, name) is not None for name in value.__dataclass_fields__)


def _user_id(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError("user_id must be an int")
    if value <= 0:
        raise ValueError("user_id must be positive")
    return value


def _timestamp(value: int | None) -> int:
    if value is None:
        return int(time.time())
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError("timestamp must be an int")
    if value < 0:
        raise ValueError("timestamp cannot be negative")
    return value


def _plain_text(value: str, label: str, *, limit: int = 160) -> str:
    clean = " ".join(value.split())
    if not clean or len(clean) > limit:
        raise ValueError(f"{label} must contain 1-{limit} characters")
    return clean


def _as_int(value: Any, label: str) -> int:
    if isinstance(value, bool):
        raise StateError(f"{label} is not an integer")
    try:
        return int(value)
    except (TypeError, ValueError) as error:
        raise StateError(f"{label} is not an integer") from error


def _optional_id(direct: Any, owner: Any) -> int | None:
    value = direct
    if value is None and owner is not None:
        value = getattr(owner, "id", None)
    return None if value is None else _as_int(value, "id")


def _need_str(raw: Mapping[str, JsonValue], name: str) -> str:
    value = raw.get(name)
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    return value


def _need_int(raw: Mapping[str, JsonValue], name: str) -> int:
    value = raw.get(name)
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    return value


def _optional_color(value: JsonValue) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise TypeError("color must be an integer or string")
    return parse_color(value)


def _optional_str(value: JsonValue) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError("value must be a string")
    return value


def _need_float(value: JsonValue, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number")
    return float(value)


def _px(dp: float, density: float) -> float:
    return dp * density


def _java_color(value: int) -> int:
    normalized = value & 0xFFFFFFFF
    return normalized if normalized < 0x80000000 else normalized - 0x100000000
