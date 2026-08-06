from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from noverlib import (
    FileOpen,
    FilePlace,
    IntentEvent,
    MenuClick,
    MenuPlace,
    NoverPlugin,
    files,
    intent,
    menu,
)


def test_integrations_register_and_receive_stable_events() -> None:
    seen: list[tuple[str, Any]] = []

    class Plugin(NoverPlugin):
        @menu.item(MenuPlace.MAIN, "Open Nover", item_id="open_nover", priority=4)
        def open_menu(self, event: MenuClick) -> None:
            seen.append(("menu", event["activity"]))

        @intent.before(scheme="nover", required_query=("id",), priority=8)
        def open_link(self, event: IntentEvent) -> bool:
            seen.append(("intent", event["id"]))
            return event.stop()

        @files.open(".json", only_places=(FilePlace.CHAT,))
        def open_file(self, event: FileOpen) -> None:
            seen.append(("file", event.file_name))

    plugin = Plugin()
    plugin.on_plugin_load()

    menu_data = plugin._desktop_menus[0]
    assert menu_data.place == "main"
    assert menu_data.item_id == "open_nover"
    menu_data.on_click({"activity": "main-activity"})

    intent_data, hook_type = plugin._desktop_intents[0]
    assert hook_type == "before"
    assert intent_data.scheme == "nover"
    assert intent_data.required_path_args_names == ["id"]
    assert intent_data.callback(scheme="nover", id="42") is True

    file_data = plugin._desktop_files[0]
    assert file_data.ext == "json"
    assert file_data.whitelist_places == ["ChatActivity"]
    file_data.on_click(
        SimpleNamespace(
            place="ChatActivity",
            file="file-object",
            file_name="settings.json",
            message="message-object",
            activity="chat-activity",
        )
    )

    assert seen == [
        ("menu", "main-activity"),
        ("intent", "42"),
        ("file", "settings.json"),
    ]
    assert {item.kind for item in plugin.handler_status()} == {
        "menu",
        "intent_before",
        "file",
    }


def test_integration_is_disabled_after_three_consecutive_errors() -> None:
    class Plugin(NoverPlugin):
        @menu.item(MenuPlace.DRAWER, "Boom")
        def boom(self, event: MenuClick) -> None:
            del event
            raise RuntimeError("kaboom")

    plugin = Plugin()
    plugin.on_plugin_load()
    callback = plugin._desktop_menus[0].on_click

    for _ in range(4):
        callback({})

    status = plugin.handler_status()[0]
    assert status.calls == 3
    assert status.errors == 3
    assert status.disabled is True
    assert plugin.enable_handler("boom") is True
    assert plugin.handler_status()[0].disabled is False


def test_integration_filter_validation_happens_at_definition_time() -> None:
    with pytest.raises(ValueError, match="cannot be used together"):
        intent.before(allow_flags=(1,), deny_flags=(2,))

    with pytest.raises(ValueError, match="cannot be used together"):
        files.open(
            "zip",
            only_places=(FilePlace.CHAT,),
            except_places=(FilePlace.DOWNLOADS,),
        )

    with pytest.raises(TypeError, match="unknown intent filter"):
        intent.after(magic_ritual=True)
