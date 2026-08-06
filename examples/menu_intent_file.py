from __future__ import annotations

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

__id__ = "nover_openers"
__name__ = "Nover Openers"
__description__ = "Demonstrates declarative menus, intents and file handlers"
__author__ = "NoverLib"
__version__ = "1.0.0"
__icon__ = "exteraPlugins/1"
__app_version__ = ">=12.6.4"
__sdk_version__ = ">=1.4.4.3"
__requirements__: list[str] = []


class NoverOpenersPlugin(NoverPlugin):
    @menu.item(MenuPlace.DRAWER, "Nover diagnostics", icon="msg_info")
    def diagnostics(self, event: MenuClick) -> None:
        activity = event.get("activity")
        self.ui.info("NoverLib is alive", fragment=event.get("fragment"))
        self.log(f"drawer activity={activity}")

    @intent.before(
        scheme="tg",
        host="nover",
        path="/open/{section}",
        required_query=("id",),
    )
    def deeplink(self, event: IntentEvent) -> bool:
        self.log(f"open section={event['section']} id={event['id']}")
        return event.stop()

    @files.open("json", only_places=(FilePlace.CHAT, FilePlace.DOWNLOADS))
    def json_file(self, event: FileOpen) -> None:
        self.log(f"selected {event.file_name}")
        self.ui.success("JSON file selected", fragment=event.parent_fragment)
