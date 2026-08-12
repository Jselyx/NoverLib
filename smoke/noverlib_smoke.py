from __future__ import annotations

import sys
from pathlib import Path

__id__ = "noverlib_smoke"
__name__ = "NoverLib Smoke"
__description__ = "On-device smoke test for the NoverLib runtime"
__author__ = "NoverLib"
__version__ = "0.1.0"
__icon__ = "exteraPlugins/1"
__app_version__ = ">=12.5.1"
__sdk_version__ = ">=1.4.4.3"
__requirements__: list[str] = []

vendor = Path(__file__).with_name("_vendor")
if vendor.is_dir() and str(vendor) not in sys.path:
    sys.path.insert(0, str(vendor))

from noverlib import (  # noqa: E402
    Call,
    ChatAction,
    ChatOpen,
    Event,
    Header,
    MenuClick,
    MenuPlace,
    NoverPlugin,
    SendEvent,
    Settings,
    Switch,
    chat,
    java,
    menu,
    on,
    xposed,
)

BuildVars = java.class_("org.telegram.messenger.BuildVars")
is_main_app = BuildVars.method("isMainApp")


class SmokeSettings(Settings):
    title = Header("NoverLib smoke")
    enabled = Switch("Enable send probe", default=True)


class NoverLibSmokePlugin(NoverPlugin):
    settings_type = SmokeSettings

    def __init__(self) -> None:
        self._xposed_seen = False
        super().__init__()

    @on.load
    def load(self, event: Event) -> None:
        del event
        state = self.state(defaults={"loads": 0})
        state["loads"] = int(state["loads"]) + 1
        self.log(f"NOVER_SMOKE_READY loads={state['loads']}")
        capabilities = ",".join(
            f"{item.feature.value}:{int(item.available)}" for item in self.chat.capabilities()
        )
        self.log(f"NOVER_SMOKE_CHAT_CAPS {capabilities}")

    @on.unload
    def unload(self, event: Event) -> None:
        del event
        self.log("NOVER_SMOKE_UNLOAD")

    @on.send(priority=-100)
    def send_probe(self, event: SendEvent):
        if self.settings.enabled:
            self.log("NOVER_SMOKE_SEND")
        return event.keep()

    @menu.item(MenuPlace.MAIN, "NoverLib smoke", icon="msg_info")
    def menu_probe(self, event: MenuClick) -> None:
        self.ui.success("NoverLib smoke is alive", fragment=event.get("fragment"))
        self.log("NOVER_SMOKE_MENU")

    @chat.action("NoverLib chat smoke", item_id="noverlib_chat_smoke")
    def chat_probe(self, event: ChatAction) -> None:
        if event.handle is None:
            return
        event.handle.set_header(subtitle="NoverLib chat smoke")
        event.handle.fake_service("NoverLib local service", ttl=5)
        self.log(f"NOVER_SMOKE_CHAT_ACTION dialog={event.dialog_id}")

    @chat.on_open
    def chat_opened(self, event: ChatOpen) -> None:
        if event.handle is not None:
            self.log(f"NOVER_SMOKE_CHAT_OPEN dialog={event.handle.dialog_id}")

    @xposed.after(is_main_app, optional=True)
    def xposed_probe(self, call: Call) -> None:
        if not self._xposed_seen:
            self._xposed_seen = True
            self.log(f"NOVER_SMOKE_XPOSED result={call.result}")
