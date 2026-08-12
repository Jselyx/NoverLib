from __future__ import annotations

from noverlib import (
    ChatAction,
    ChatFakeEvent,
    ChatFeature,
    ChatOpen,
    NoverPlugin,
    ProfileAction,
    chat,
    profile,
)

__id__ = "chat_lab"
__name__ = "Chat Lab"
__description__ = "Local per-chat and per-profile decorations"
__author__ = "NoverLib"
__version__ = "1.0.0"
__icon__ = "exteraPlugins/1"
__app_version__ = ">=12.5.1"
__sdk_version__ = ">=1.4.4.3"
__requirements__: list[str] = []


class ChatLab(NoverPlugin):
    @chat.action("Подготовить этот чат", item_id="chat_lab_prepare")
    def prepare_chat(self, event: ChatAction) -> None:
        if event.handle is None:
            return
        event.handle.require(ChatFeature.BADGES, ChatFeature.HEADER)
        if event.user_id is not None:
            event.handle.set_badge(
                event.user_id,
                "проверен локально",
                background_color="#6C5CE7",
            )
        event.handle.set_header(subtitle="оформлено только на этом устройстве")
        event.handle.fake_service("Локальная сцена началась", ttl=15)
        event.handle.refresh()

    @chat.message_action("Сделать локальную копию", item_id="chat_lab_clone")
    def clone_message(self, event: ChatAction) -> None:
        if event.handle is None or event.message is None or event.user_id is None:
            return
        text = str(getattr(event.message, "messageText", "локальная копия"))
        event.handle.fake_message(text, from_user_id=event.user_id, ttl=30)

    @profile.action("Пометить профиль", item_id="chat_lab_mark")
    def mark_profile(self, event: ProfileAction) -> None:
        if event.handle is None:
            return
        event.handle.set_badge("локальная метка", background_color="#E17055")
        event.handle.set_name_color("#FDCB6E")
        event.handle.set_note("Эта заметка доступна только плагину на этом устройстве")
        event.handle.set_local_status("свой локальный статус")

    @chat.on_open
    def opened(self, event: ChatOpen) -> None:
        if event.handle is not None:
            self.log(f"opened chat {event.handle.account}:{event.handle.dialog_id}")

    @chat.on_fake
    def fake_changed(self, event: ChatFakeEvent) -> None:
        if event.fake is not None:
            self.log(f"fake {event.fake.id} {event.action}")
