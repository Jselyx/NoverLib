from typing import Any, cast

import pytest

from noverlib import Divider, Header, Input, NoverPlugin, Selector, Settings, Switch, Text
from noverlib.errors import ConfigError
from noverlib.settings import DesktopRow


class PluginSettings(Settings):
    general = Header("General")
    enabled = Switch("Enabled", True)
    mode = Selector("Mode", ["A", "B"], default=1)
    name = Input("Name", "Nover")
    about = Text("About", click="open_about")
    end = Divider()

    def __init__(self, plugin: Any) -> None:
        super().__init__(plugin)
        self.changed: list[bool] = []
        self.clicked = False

    def on_enabled_change(self, value: bool) -> None:
        self.changed.append(value)

    def open_about(self, view: Any) -> None:
        del view
        self.clicked = True


class SettingsPlugin(NoverPlugin):
    settings_type = PluginSettings


def test_descriptors_read_and_validate_persisted_values() -> None:
    plugin = SettingsPlugin()
    settings = cast(PluginSettings, plugin.settings)

    assert settings.enabled is True
    settings.enabled = False
    assert plugin.get_setting("enabled") is False

    plugin.set_setting("mode", 99)
    assert settings.mode == 1
    assert "invalid setting" in plugin._desktop_logs[-1]


def test_invalid_assignment_is_rejected_at_boundary() -> None:
    plugin = SettingsPlugin()

    with pytest.raises(ConfigError, match="enabled"):
        plugin.settings.set("enabled", "yes")


def test_rows_keep_declaration_order_and_callbacks() -> None:
    plugin = SettingsPlugin()
    rows = plugin.create_settings()

    assert all(isinstance(row, DesktopRow) for row in rows)
    assert [row.kind for row in rows] == [
        "Header",
        "Switch",
        "Selector",
        "Input",
        "Text",
        "Divider",
    ]
    rows[1].values["on_change"](False)
    settings = cast(PluginSettings, plugin.settings)
    assert settings.changed == [False]
    assert plugin.get_setting("enabled") is False


def test_selector_requires_items_and_valid_default() -> None:
    with pytest.raises(ConfigError, match="one item"):
        Selector("Empty", [])

    with pytest.raises(ConfigError, match="outside"):
        Selector("Wrong", ["one"], default=2)
