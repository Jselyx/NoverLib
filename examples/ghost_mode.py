from __future__ import annotations

from noverlib import Header, NoverPlugin, RequestEvent, Settings, Switch, on

__id__ = "nover_ghost"
__name__ = "Nover Ghost"
__description__ = "Blocks typing and online status requests"
__author__ = "NoverLib"
__version__ = "1.0.0"
__icon__ = "exteraPlugins/1"
__app_version__ = ">=12.5.1"
__sdk_version__ = ">=1.4.4.3"
__requirements__: list[str] = []


class GhostSettings(Settings):
    title = Header("Ghost mode")
    block_typing = Switch("Block typing", default=True)
    block_online = Switch("Block online status", default=True)


class NoverGhostPlugin(NoverPlugin):
    settings_type = GhostSettings

    @on.request("TL_messages_setTyping", "TL_messages_setEncryptedTyping", priority=100)
    def typing(self, event: RequestEvent):
        if self.settings.block_typing:
            return event.cancel("typing disabled")
        return event.keep()

    @on.request("TL_account_updateStatus", priority=100)
    def online(self, event: RequestEvent):
        if self.settings.block_online:
            return event.cancel("online status disabled")
        return event.keep()
