"""Account-bound Telegram client with explicit SDK requirements."""

from __future__ import annotations

from importlib import import_module
from typing import Any

from noverlib.compat import HOST, Feature, HostInfo
from noverlib.errors import SdkError


class Client:
    """Stable facade over SDK 1.4.5+ AccountClient."""

    def __init__(self, account: int, backend: Any) -> None:
        if account < 0:
            raise ValueError("account must be zero or greater")
        self.account = account
        self._backend = backend

    @classmethod
    def from_host(cls, account: int | None = None, *, host: HostInfo = HOST) -> Client:
        """Create a client from the active Android hook/account scope."""

        # аккаунт дали значит его и юзаем случайный брать это уже казино
        host.need(Feature.ACCOUNT_CLIENT)
        try:
            utils = import_module("client_utils")
        except ImportError as error:
            raise SdkError("client_utils is unavailable outside exteraGram") from error
        backend = utils.get_client(account)
        resolved_account = int(backend.account)
        return cls(resolved_account, backend)

    def request(self, request: Any, callback: Any) -> int:
        return int(self._backend.send_request(request, callback))

    def send(self, params: dict[str, Any], parse_mode: str | None = None) -> Any:
        return self._backend.send_message(params, parse_mode)

    def send_text(
        self,
        peer: int,
        text: str,
        *,
        parse_mode: str | None = None,
        **kwargs: Any,
    ) -> Any:
        return self._backend.send_text(peer, text, parse_mode=parse_mode, **kwargs)

    def send_photo(
        self,
        peer: int,
        file_path: str,
        caption: str = "",
        *,
        high_quality: bool = False,
        parse_mode: str | None = None,
        **kwargs: Any,
    ) -> Any:
        return self._backend.send_photo(
            peer,
            file_path,
            caption,
            high_quality,
            parse_mode=parse_mode,
            **kwargs,
        )

    def send_document(
        self,
        peer: int,
        file_path: str,
        caption: str = "",
        *,
        parse_mode: str | None = None,
        **kwargs: Any,
    ) -> Any:
        return self._backend.send_document(
            peer,
            file_path,
            caption,
            parse_mode=parse_mode,
            **kwargs,
        )

    def send_video(
        self,
        peer: int,
        file_path: str,
        caption: str = "",
        *,
        parse_mode: str | None = None,
        **kwargs: Any,
    ) -> Any:
        return self._backend.send_video(
            peer,
            file_path,
            caption,
            parse_mode=parse_mode,
            **kwargs,
        )

    def send_audio(
        self,
        peer: int,
        file_path: str,
        caption: str = "",
        *,
        parse_mode: str | None = None,
        **kwargs: Any,
    ) -> Any:
        return self._backend.send_audio(
            peer,
            file_path,
            caption,
            parse_mode=parse_mode,
            **kwargs,
        )

    def edit(
        self,
        message: Any,
        *,
        text: str | None = None,
        file_path: str | None = None,
        spoiler: bool = False,
        parse_mode: str | None = None,
        **kwargs: Any,
    ) -> Any:
        return self._backend.edit_message(
            message,
            text,
            file_path,
            spoiler,
            parse_mode=parse_mode,
            **kwargs,
        )

    def controller(self, name: str) -> Any:
        """Get a known account-bound Telegram controller by a short name."""

        # это весь перевод с языка getVeryImportantControllerManager на человеческий
        # raw оставлю мало ли им завтра еще че приснится
        methods = {
            "account": "get_account_instance",
            "messages": "get_messages_controller",
            "contacts": "get_contacts_controller",
            "media_data": "get_media_data_controller",
            "connections": "get_connections_manager",
            "location": "get_location_controller",
            "notifications": "get_notifications_controller",
            "storage": "get_messages_storage",
            "send": "get_send_messages_helper",
            "files": "get_file_loader",
            "secret_chats": "get_secret_chat_helper",
            "downloads": "get_download_controller",
            "notification_settings": "get_notifications_settings",
            "notification_center": "get_notification_center",
            "user": "get_user_config",
        }
        try:
            method_name = methods[name]
        except KeyError as error:
            available = ", ".join(sorted(methods))
            raise ValueError(f"unknown controller {name!r}; available: {available}") from error
        return getattr(self._backend, method_name)()
