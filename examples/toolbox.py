from __future__ import annotations

from noverlib import (
    EditText,
    Event,
    Header,
    Input,
    NoverPlugin,
    Selector,
    SendEvent,
    Settings,
    Switch,
    Text,
    on,
)

__id__ = "nover_toolbox"
__name__ = "Nover Toolbox"
__description__ = "Settings, state, tasks and send hooks in one plugin"
__author__ = "NoverLib"
__version__ = "1.0.0"
__icon__ = "exteraPlugins/1"
__app_version__ = ">=12.5.1"
__sdk_version__ = ">=1.4.4.3"
__requirements__: list[str] = []


class ToolboxSettings(Settings):
    title = Header("Toolbox")
    enabled = Switch("Enable command", default=True)
    command = Input("Command", default=".nover")
    style = Selector("Style", ("Plain", "Loud"), default=0)
    template = EditText("Template", default="Nover run #{count}", max_length=200)
    reset = Text("Reset counter", red=True, click="reset_counter")

    def reset_counter(self, view) -> None:
        del view
        self.plugin.state()["count"] = 0
        self.plugin.ui.success("Counter reset")


class NoverToolboxPlugin(NoverPlugin):
    settings_type = ToolboxSettings

    @on.load
    def load(self, event: Event) -> None:
        del event
        self.state(defaults={"count": 0})
        self.tasks.every("heartbeat", 300, self.heartbeat)

    def heartbeat(self) -> None:
        self.log("toolbox heartbeat")

    @on.send(priority=20)
    def command(self, event: SendEvent):
        if not self.settings.enabled:
            return event.keep()
        text = getattr(event.params, "message", "")
        if text != self.settings.command:
            return event.keep()
        state = self.state()
        count = int(state["count"]) + 1
        state["count"] = count
        replacement = self.settings.template.format(count=count)
        if self.settings.style == 1:
            replacement = replacement.upper()
        event.params.message = replacement
        return event.change(event.params)
