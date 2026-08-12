from __future__ import annotations

import inspect
import json
import time
from pathlib import Path
from threading import Barrier, Thread
from types import SimpleNamespace
from typing import Any

import pytest

from noverlib import (
    ChatAction,
    ChatContext,
    ChatFeature,
    ChatKey,
    ChatOpen,
    FakeCallState,
    FakeMessageKind,
    MemoryBackend,
    NoverPlugin,
    PluginHarness,
    ProfileAction,
    ProfileContext,
    ProfileKey,
    StateStore,
    WallpaperScale,
    chat,
    parse_color,
    profile,
)
from noverlib.chat import (
    CHAT_STATE_VERSION,
    ChatRuntime,
    _ActivityState,
    _CellVisual,
    _LiveFake,
    _ProfileViewState,
)
from noverlib.errors import RegisterError


def make_plugin(content: str | None = None) -> tuple[NoverPlugin, MemoryBackend]:
    plugin = NoverPlugin()
    backend = MemoryBackend(content)
    plugin.chat._store = StateStore(
        plugin,
        defaults={"version": CHAT_STATE_VERSION, "chats": {}, "people": {}},
        backend=backend,
    )
    return plugin, backend


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("#123456", 0xFF123456),
        ("#80123456", 0x80123456),
        (-1, 0xFFFFFFFF),
        (0x10203040, 0x10203040),
    ],
)
def test_parse_color_accepts_every_public_shape(raw: int | str, expected: int) -> None:
    assert parse_color(raw) == expected


@pytest.mark.parametrize("raw", [True, "123456", "#xyzxyz", "#1234", 1 << 40])
def test_parse_color_rejects_colors_android_would_later_choke_on(raw: Any) -> None:
    with pytest.raises((TypeError, ValueError)):
        parse_color(raw)


def test_chat_key_separates_accounts_and_dialogs() -> None:
    assert ChatKey(0, 42).state_key == "0:42"
    assert ChatKey(1, 42).state_key == "1:42"
    assert ChatKey(0, -42).state_key == "0:-42"
    assert len({ChatKey(0, 42), ChatKey(1, 42), ChatKey(0, -42)}) == 3


def test_profiles_round_trip_without_mixing_accounts_or_chats(tmp_path: Path) -> None:
    plugin, backend = make_plugin()
    first = plugin.chat.at(0, 100)
    second = plugin.chat.at(1, 100)
    group = plugin.chat.at(0, -100)

    first.set_badge(7, "герой", background_color="#102030")
    first.set_alias(7, "Кирито дома")
    first.set_self_name_color("#abcdef")
    first.set_header(title="свой чат", subtitle="не канон")
    wall = first.set_wallpaper(tmp_path / "wall.jpg", dim=0.4, blur=3, scale="fit")
    second.set_badge(7, "другой аккаунт")
    group.set_alias(7, "другая группа")

    clone, _ = make_plugin(backend.content)
    restored = clone.chat.at(0, 100).get_profile()
    assert restored.badges[7].text == "герой"
    assert restored.aliases[7] == "Кирито дома"
    assert restored.self_name_color == 0xFFABCDEF
    assert restored.header is not None and restored.header.title == "свой чат"
    assert restored.wallpaper == wall
    assert restored.wallpaper.scale is WallpaperScale.FIT
    assert clone.chat.at(1, 100).get_profile().badges[7].text == "другой аккаунт"
    assert clone.chat.at(0, -100).get_profile().aliases[7] == "другая группа"


def test_parallel_profile_changes_do_not_overwrite_each_other() -> None:
    plugin, _ = make_plugin()
    handle = plugin.chat.at(0, 500)
    workers = 12
    barrier = Barrier(workers)

    def write_badge(user_id: int) -> None:
        barrier.wait()
        handle.set_badge(user_id, f"роль {user_id}")

    threads = [Thread(target=write_badge, args=(user_id,)) for user_id in range(1, workers + 1)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(2)

    assert all(not thread.is_alive() for thread in threads)
    assert set(handle.get_profile().badges) == set(range(1, workers + 1))


def test_profile_tools_round_trip_and_clear_independently() -> None:
    plugin, backend = make_plugin()
    person = plugin.profile.at(2, 777)
    person.set_badge("подозрительный")
    person.set_name_color("#ffee11")
    person.set_note("учитель слишком второстепенный чтобы быть невиновным")
    person.set_local_status("смотрит 86")
    person.set_header_color("#102030")

    clone, _ = make_plugin(backend.content)
    restored = clone.profile.at(2, 777).get_profile()
    assert restored.badge is not None and restored.badge.text == "подозрительный"
    assert restored.note is not None and "учитель" in restored.note
    assert restored.local_status == "смотрит 86"
    assert restored.header_color == 0xFF102030
    assert clone.profile.at(2, 778).get_profile().badge is None
    assert clone.profile.at(3, 777).get_profile().badge is None
    assert clone.profile.at(2, 777).clear_note() is True
    assert clone.profile.at(2, 777).clear_note() is False


def test_profile_badge_accepts_an_explicit_empty_border() -> None:
    plugin, _ = make_plugin()

    badge = plugin.profile.at(0, 7).set_badge("без рамки", border_color=None)

    assert badge.border_color is None


def test_one_broken_chat_record_does_not_poison_the_next_one() -> None:
    content = json.dumps(
        {
            "version": CHAT_STATE_VERSION,
            "chats": {
                "0:1": {"wallpaper": {"path": "", "dim": 9000}},
                "0:2": {"aliases": {"9": "живой"}, "badges": {}},
            },
            "people": {},
        }
    )
    plugin, _ = make_plugin(content)

    assert plugin.chat.at(0, 1).get_profile().wallpaper is None
    assert plugin.chat.at(0, 2).get_profile().aliases == {9: "живой"}
    assert any("ignored broken chat profile 0:1" in item for item in plugin._desktop_logs)


def test_fake_ids_are_negative_unique_session_only_and_removable() -> None:
    plugin, backend = make_plugin()
    handle = plugin.chat.at(0, 55)
    first = handle.fake_message("привет", from_user_id=7)
    second = handle.fake_service("сюжет начался")
    third = handle.fake_call(from_user_id=7, state=FakeCallState.MISSED)

    assert {item.kind for item in handle.fakes()} == {
        FakeMessageKind.TEXT,
        FakeMessageKind.SERVICE,
        FakeMessageKind.CALL,
    }
    assert len({first.id, second.id, third.id}) == 3
    assert all(item.id < 0 for item in handle.fakes())
    assert "привет" not in (backend.content or "")
    assert handle.remove_fake(second.id) is True
    assert handle.remove_fake(second.id) is False
    assert handle.clear_fakes() == 2
    assert handle.fakes() == ()


def test_fake_ttl_removes_only_its_own_actor() -> None:
    plugin, _ = make_plugin()
    handle = plugin.chat.at(0, 88)
    expiring = handle.fake_typing(4, ttl=0.01)
    permanent = handle.fake_message("остался", from_user_id=4)
    deadline = time.monotonic() + 1
    while expiring.id in {item.id for item in handle.fakes()} and time.monotonic() < deadline:
        time.sleep(0.005)

    assert [item.id for item in handle.fakes()] == [permanent.id]
    plugin.tasks.stop_all(wait=True)


def test_chat_and_profile_decorators_deliver_typed_ready_handles() -> None:
    seen: list[Any] = []

    class Plugin(NoverPlugin):
        @chat.action("Чат", item_id="chat-action")
        def chat_action(self, event: ChatAction) -> None:
            seen.append(event)

        @chat.message_action("Сообщение", item_id="message-action")
        def message_action(self, event: ChatAction) -> None:
            seen.append(event)

        @profile.action("Профиль", item_id="profile-action")
        def profile_action(self, event: ProfileAction) -> None:
            seen.append(event)

    plugin = Plugin()
    plugin.chat._store = StateStore(
        plugin,
        defaults={"version": CHAT_STATE_VERSION, "chats": {}, "people": {}},
        backend=MemoryBackend(),
    )
    harness = PluginHarness(plugin)
    harness.load()
    marker = object()
    harness.click_chat_action(
        account=2,
        dialog_id=-90,
        item_id="chat-action",
        group="group",
        fragment="fragment",
    )
    harness.click_chat_action(
        account=2,
        dialog_id=-90,
        item_id="message-action",
        message=marker,
    )
    harness.click_profile_action(account=2, user_id=91, item_id="profile-action")

    assert isinstance(seen[0], ChatAction)
    assert seen[0].dialog_id == -90 and seen[0].group == "group"
    assert seen[0].handle is not None and seen[0].handle.key == ChatKey(2, -90)
    assert seen[1].message is marker
    assert isinstance(seen[2], ProfileAction)
    assert seen[2].user_id == 91
    assert seen[2].handle is not None and seen[2].handle.key == ProfileKey(2, 91)
    harness.unload()


def test_three_errors_disable_only_one_chat_handler() -> None:
    calls: list[str] = []

    class Plugin(NoverPlugin):
        @chat.on_open
        def broken(self, event: ChatOpen) -> None:
            del event
            raise RuntimeError("плохая серия")

        @chat.on_open
        def alive(self, event: ChatOpen) -> None:
            del event
            calls.append("жив")

    plugin = Plugin()
    event = ChatOpen(plugin, "open", 0)
    for _ in range(4):
        plugin.chat._emit(event_kind_open(), event)

    statuses = {item.name: item for item in plugin.chat.handler_status()}
    assert statuses["broken"].calls == 3
    assert statuses["broken"].disabled is True
    assert statuses["alive"].calls == 4
    assert statuses["alive"].disabled is False
    assert calls == ["жив"] * 4


def event_kind_open() -> Any:
    from noverlib.chat import ChatEventKind

    return ChatEventKind.OPEN


def test_three_feature_errors_isolate_only_that_direction() -> None:
    plugin, _ = make_plugin()
    runtime = plugin.chat
    runtime._mark_available(ChatFeature.WALLPAPER, ChatFeature.HEADER)

    def fail() -> None:
        raise RuntimeError("сломалось")

    for _ in range(3):
        runtime._guard(ChatFeature.WALLPAPER, fail)
    runtime._guard(ChatFeature.HEADER, lambda: None)
    statuses = {item.feature: item for item in runtime.capabilities()}
    assert statuses[ChatFeature.WALLPAPER].enabled is False
    assert statuses[ChatFeature.WALLPAPER].errors == 3
    assert statuses[ChatFeature.HEADER].enabled is True
    assert statuses[ChatFeature.HEADER].calls == 1


def test_broken_fake_direction_does_not_clear_healthy_fakes() -> None:
    plugin, _ = make_plugin()
    runtime = plugin.chat
    handle = runtime.at(0, 1)
    message = handle.fake_message("остаюсь", from_user_id=2)
    typing = handle.fake_typing(2, ttl=30)
    runtime._mark_available(ChatFeature.FAKE_TYPING, ChatFeature.FAKE_MESSAGES)

    def fail() -> None:
        raise RuntimeError("typing умер")

    for _ in range(3):
        runtime._guard(ChatFeature.FAKE_TYPING, fail)

    assert [event.id for event in handle.fakes()] == [message.id]
    assert handle.remove_fake(typing.id) is False
    plugin.tasks.stop_all(wait=True)


def test_require_reports_unavailable_capability_on_desktop() -> None:
    plugin, _ = make_plugin()
    plugin.chat.load()
    with pytest.raises(RegisterError, match="wallpaper"):
        plugin.chat.at(0, 1).require(ChatFeature.WALLPAPER)


def test_role_limit_always_reserves_real_admin_label() -> None:
    no_role = ChatRuntime._badge_text_limit(10, 200, 0, False, 2)
    role = ChatRuntime._badge_text_limit(10, 200, 40, False, 2)
    admin = ChatRuntime._badge_text_limit(10, 200, 40, True, 2)

    assert no_role > role > admin
    assert no_role - role == pytest.approx(50)
    assert role - admin == pytest.approx(12)


def test_badge_follows_the_name_while_avatar_appears(monkeypatch: Any) -> None:
    plugin, _ = make_plugin()
    transition = SimpleNamespace(
        animateSign=True,
        animateNameX=2.0,
        animateChangeProgress=0.5,
        animateDrawAvatar=True,
    )
    cell = SimpleNamespace(
        nameX=10.0,
        nameY=20.0,
        drawNameAvatar=True,
        adminLayout=None,
        transitionParams=transition,
    )
    monkeypatch.setattr(plugin.chat, "_field", lambda owner, name: getattr(owner, name))
    monkeypatch.setattr(plugin.chat, "_maybe_field", lambda owner, name: getattr(owner, name, None))

    x, y = plugin.chat._drawn_name_point(cell, density=2.0)

    assert x == pytest.approx(38.33)
    assert y == pytest.approx(25.0)


def test_partial_fake_insertion_rolls_every_container_back(monkeypatch: Any) -> None:
    class Bag(list[Any]):
        def add(self, *args: Any) -> None:
            if len(args) == 1:
                self.append(args[0])
            else:
                self.insert(int(args[0]), args[1])

        def isEmpty(self) -> bool:
            return not self

    class BrokenBag(Bag):
        def add(self, *args: Any) -> None:
            del args
            raise RuntimeError("последний шкаф не открылся")

    class Table(dict[Any, Any]):
        def put(self, key: Any, value: Any) -> None:
            self[key] = value

        def remove(self, key: Any) -> Any:
            return self.pop(key, None)

    plugin, _ = make_plugin()
    runtime = plugin.chat
    message = SimpleNamespace(dateKey="day", dateKeyInt=1)
    by_id = Table()
    day = Bag()
    fields = {
        "currentEncryptedChat": None,
        "messagesDict": [by_id],
        "messagesByDays": Table(day=day),
        "messagesByDaysSorted": Table({1: day}),
    }
    activity = SimpleNamespace(messages=BrokenBag())
    state = _ActivityState(activity, ChatContext(ChatKey(0, 1)))
    fake = plugin.chat.at(0, 1).fake_message("не войдет", from_user_id=2)
    live = _LiveFake(fake)
    monkeypatch.setattr(runtime, "_field", lambda _owner, name: fields[name])
    monkeypatch.setattr(runtime, "_maybe_field", lambda _owner, name: fields.get(name))
    monkeypatch.setattr(runtime, "_build_fake_message", lambda _state, _fake: message)

    with pytest.raises(RuntimeError, match="последний шкаф"):
        runtime._insert_fake_message(state, live)

    assert by_id == {}
    assert day == []
    assert live.rollback == []
    assert live.activity is None and live.java_object is None


def test_fake_android_path_contains_no_send_or_storage_calls() -> None:
    source = "\n".join(
        inspect.getsource(member)
        for member in (
            ChatRuntime._insert_fake_message,
            ChatRuntime._build_fake_message,
            ChatRuntime._fake_action,
        )
    )
    assert "SendMessagesHelper" not in source
    assert "MessagesStorage" not in source
    assert "ConnectionsManager" not in source


def test_strict_fake_show_does_not_return_invisible_success(monkeypatch: Any) -> None:
    plugin, _ = make_plugin()
    runtime = plugin.chat
    key = ChatKey(0, 9)
    activity = object()
    runtime._activities[id(activity)] = _ActivityState(activity, ChatContext(key))
    runtime._mark_available(ChatFeature.FAKE_MESSAGES)
    monkeypatch.setattr(runtime, "_insert_fake_message", lambda _state, _live: boom())

    with pytest.raises(RuntimeError, match="декорация"):
        plugin.chat.at(0, 9).fake_message("сцена", from_user_id=2)
    assert runtime.fakes(key) == ()


def boom() -> None:
    raise RuntimeError("декорация упала")


def test_profile_partial_apply_restores_every_recorded_change(monkeypatch: Any) -> None:
    plugin, _ = make_plugin()
    runtime = plugin.chat
    restored: list[str] = []
    state = _ProfileViewState(object(), ProfileContext(ProfileKey(0, 1)))

    def half_apply(current: _ProfileViewState) -> None:
        current.restores.append(lambda: restored.append("имя"))
        current.restores.append(lambda: restored.append("цвет"))
        raise RuntimeError("вторая копия умерла")

    monkeypatch.setattr(runtime, "_apply_profile_view", half_apply)
    with pytest.raises(RuntimeError, match="вторая копия"):
        runtime._apply_profile_safely(state)

    assert restored == ["цвет", "имя"]
    assert state.restores == []


def test_draw_name_layout_is_restored_before_badge_work(monkeypatch: Any) -> None:
    plugin, _ = make_plugin()
    runtime = plugin.chat
    original = object()
    current = object()
    cell = object()
    visual = _CellVisual(ChatKey(0, 1), 2, None, draw_original_layout=original)
    values = {"nameLayout": current}

    def write(_owner: Any, name: str, value: Any) -> None:
        values[name] = value

    monkeypatch.setattr(runtime, "_set_field", write)
    runtime._restore_draw_name(cell, visual)

    assert values["nameLayout"] is original
    assert visual.draw_original_layout is None


def test_chat_restore_returns_wallpaper_header_and_colors(monkeypatch: Any) -> None:
    class TextView:
        def __init__(self, text: str, color: int) -> None:
            self.text = text
            self.color = color

        def setText(self, value: Any) -> None:
            self.text = str(value)

        def setTextColor(self, value: int) -> None:
            self.color = value

    class Header:
        def __init__(self) -> None:
            self.title = TextView("чужое имя", 30)
            self.subtitle = TextView("чужой статус", 40)
            self.invalidated = False

        def getTitleTextView(self) -> TextView:
            return self.title

        def getSubtitleTextView(self) -> TextView:
            return self.subtitle

        def invalidate(self) -> None:
            self.invalidated = True

    class Background:
        def __init__(self) -> None:
            self.effect: Any = "blurred"

        def setRenderEffect(self, value: Any) -> None:
            self.effect = value

    class Content:
        def __init__(self) -> None:
            self.image: Any = "custom"
            self.invalidated = False

        def setBackgroundImage(self, value: Any, motion: bool) -> None:
            assert motion is False
            self.image = value

        def invalidate(self) -> None:
            self.invalidated = True

    plugin, _ = make_plugin()
    runtime = plugin.chat
    content = Content()
    header = Header()
    background = Background()
    activity = SimpleNamespace(contentView=content, avatarContainer=header)
    state = _ActivityState(
        activity,
        ChatContext(ChatKey(0, 1)),
        background_saved=True,
        original_background="telegram-wallpaper",
        original_render_effect="telegram-blur",
        wallpaper_applied=True,
        header_saved=True,
        header_applied=True,
        original_title="telegram-name",
        original_subtitle="telegram-status",
        original_title_color=10,
        original_subtitle_color=20,
    )
    monkeypatch.setattr(
        runtime,
        "_maybe_field",
        lambda owner, name: background if owner is content and name == "backgroundView" else None,
    )

    runtime._restore_activity(state)

    assert content.image == "telegram-wallpaper"
    assert content.invalidated is True
    assert background.effect == "telegram-blur"
    assert header.title.text == "telegram-name"
    assert header.subtitle.text == "telegram-status"
    assert header.title.color == 10
    assert header.subtitle.color == 20
    assert header.invalidated is True
    assert state.wallpaper_applied is False
    assert state.header_applied is False
