"""Stable Python names for Telegram NotificationCenter events."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final


class NotificationName(StrEnum):
    """Known events whose Java field names are stable enough to expose."""

    NEW_MESSAGES = "new_messages"
    MESSAGES_DELETED = "messages_deleted"
    MESSAGES_READ = "messages_read"
    MESSAGES_LOADED = "messages_loaded"
    DIALOGS_RELOAD = "dialogs_reload"
    INTERFACES_UPDATED = "interfaces_updated"
    CONNECTION_STATE = "connection_state"
    CONTACTS_LOADED = "contacts_loaded"
    USER_INFO_LOADED = "user_info_loaded"
    CHAT_INFO_LOADED = "chat_info_loaded"
    FILE_LOADED = "file_loaded"
    FILE_LOAD_FAILED = "file_load_failed"
    FILE_LOAD_PROGRESS = "file_load_progress"
    MESSAGE_ACK = "message_ack"
    MESSAGE_SENT = "message_sent"
    MESSAGE_SEND_ERROR = "message_send_error"
    NOTIFICATION_SETTINGS_UPDATED = "notification_settings_updated"
    DIALOG_DELETED = "dialog_deleted"
    APP_LOGOUT = "app_logout"


@dataclass(frozen=True, slots=True)
class NotificationDefinition:
    """A public name and the matching static NotificationCenter field."""

    name: NotificationName
    java_field: str


_DEFINITIONS = (
    NotificationDefinition(NotificationName.NEW_MESSAGES, "didReceiveNewMessages"),
    NotificationDefinition(NotificationName.MESSAGES_DELETED, "messagesDeleted"),
    NotificationDefinition(NotificationName.MESSAGES_READ, "messagesRead"),
    NotificationDefinition(NotificationName.MESSAGES_LOADED, "messagesDidLoad"),
    NotificationDefinition(NotificationName.DIALOGS_RELOAD, "dialogsNeedReload"),
    NotificationDefinition(NotificationName.INTERFACES_UPDATED, "updateInterfaces"),
    NotificationDefinition(NotificationName.CONNECTION_STATE, "didUpdateConnectionState"),
    NotificationDefinition(NotificationName.CONTACTS_LOADED, "contactsDidLoad"),
    NotificationDefinition(NotificationName.USER_INFO_LOADED, "userInfoDidLoad"),
    NotificationDefinition(NotificationName.CHAT_INFO_LOADED, "chatInfoDidLoad"),
    NotificationDefinition(NotificationName.FILE_LOADED, "fileLoaded"),
    NotificationDefinition(NotificationName.FILE_LOAD_FAILED, "fileLoadFailed"),
    NotificationDefinition(NotificationName.FILE_LOAD_PROGRESS, "fileLoadProgressChanged"),
    NotificationDefinition(NotificationName.MESSAGE_ACK, "messageReceivedByAck"),
    NotificationDefinition(NotificationName.MESSAGE_SENT, "messageReceivedByServer"),
    NotificationDefinition(NotificationName.MESSAGE_SEND_ERROR, "messageSendError"),
    NotificationDefinition(
        NotificationName.NOTIFICATION_SETTINGS_UPDATED,
        "notificationsSettingsUpdated",
    ),
    NotificationDefinition(NotificationName.DIALOG_DELETED, "dialogDeleted"),
    NotificationDefinition(NotificationName.APP_LOGOUT, "appDidLogout"),
)

KNOWN_NOTIFICATIONS: Final = MappingProxyType(
    {definition.name.value: definition for definition in _DEFINITIONS}
)


def get_notification_definition(name: str) -> NotificationDefinition:
    """Resolve a user-facing event name or reject a typo immediately."""

    normalized = name.strip().lower().replace("-", "_")
    try:
        return KNOWN_NOTIFICATIONS[normalized]
    except KeyError as error:
        raise ValueError(
            f"unknown notification event {name!r}; pass a raw integer id for custom events"
        ) from error
