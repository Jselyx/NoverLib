"""Timeout-safe client for ExteraGram's JSON development server protocol."""

from __future__ import annotations

import json
import socket
import subprocess
from pathlib import Path
from types import TracebackType
from typing import Any, Self
from uuid import uuid4

from noverlib.errors import DevServerError


class DevServerClient:
    """One-request-at-a-time client for the regular plugin development server."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 42690,
        *,
        timeout: float = 5.0,
        max_response_bytes: int = 8 * 1024 * 1024,
    ) -> None:
        if not 1 <= port <= 65535:
            raise ValueError("port must be between 1 and 65535")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        if max_response_bytes < 1024:
            raise ValueError("max_response_bytes must be at least 1024")
        self.host = host
        self.port = port
        self.timeout = timeout
        self.max_response_bytes = max_response_bytes
        self._socket: socket.socket | None = None
        self._buffer = ""

    def connect(self) -> Self:
        if self._socket is not None:
            return self
        try:
            self._socket = socket.create_connection((self.host, self.port), self.timeout)
            self._socket.settimeout(self.timeout)
        except OSError as error:
            raise DevServerError(
                f"could not connect to {self.host}:{self.port}: {error}",
                details={"host": self.host, "port": self.port},
            ) from error
        return self

    def close(self) -> None:
        if self._socket is not None:
            self._socket.close()
            self._socket = None
        self._buffer = ""

    def __enter__(self) -> Self:
        return self.connect()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        del exc_type, exc_value, traceback
        self.close()

    def request(self, command: str, **values: Any) -> dict[str, Any]:
        """Send one command and wait for the response with the matching request id."""

        if not command:
            raise ValueError("command cannot be empty")
        request_id = uuid4().hex
        payload = {"@": command, "#": request_id, **values}
        connection = self.connect()._socket
        if connection is None:
            raise DevServerError("development server socket is not connected")
        try:
            connection.sendall(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
            while True:
                response = self._read_object(connection)
                if response.get("#") != request_id:
                    # ответ мб не наш ждем id который просили
                    # первый попавшийся брать это доставка вб уже
                    continue
                self._raise_server_error(command, response)
                return response
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            self.close()
            raise DevServerError(
                f"development server request {command!r} failed: {error}"
            ) from error

    def ping(self) -> dict[str, Any]:
        return self.request("ping")

    def plugins(self) -> dict[str, Any]:
        return self.request("get_plugins")

    def write(self, plugin_id: str, content: str) -> dict[str, Any]:
        return self.request("write_plugin", plugin_id=plugin_id, content=content)

    def reload(self, plugin_id: str) -> dict[str, Any]:
        return self.request("reload_plugin", plugin_id=plugin_id)

    def enable(self, plugin_id: str) -> dict[str, Any]:
        return self.request("enable_plugin", plugin_id=plugin_id)

    def disable(self, plugin_id: str) -> dict[str, Any]:
        return self.request("disable_plugin", plugin_id=plugin_id)

    def remove(self, plugin_id: str) -> dict[str, Any]:
        return self.request("remove_plugin", plugin_id=plugin_id)

    def _read_object(self, connection: socket.socket) -> dict[str, Any]:
        decoder = json.JSONDecoder()
        while True:
            # сервер шлет json подряд
            # без размера
            # без переноса
            # raw_decode выгрызает один остальное держу ну а хули удобно
            stripped = self._buffer.lstrip()
            if stripped:
                try:
                    value, end = decoder.raw_decode(stripped)
                except json.JSONDecodeError:
                    pass
                else:
                    self._buffer = stripped[end:]
                    if not isinstance(value, dict):
                        raise DevServerError("development server returned a non-object JSON value")
                    return value
            chunk = connection.recv(65536)
            if not chunk:
                raise DevServerError("development server closed the connection before responding")
            self._buffer += chunk.decode("utf-8")
            # буфер не резиновый
            # сервер пукает мусор я не обязан хранить его до пенсии
            # хватит значит хватит
            if len(self._buffer.encode("utf-8")) > self.max_response_bytes:
                raise DevServerError(
                    "development server response exceeded the configured size limit"
                )

    @staticmethod
    def _raise_server_error(command: str, response: dict[str, Any]) -> None:
        error = response.get("error")
        if error is None and response.get("ok", True) is not False:
            return
        message = str(error or response.get("message") or "unknown server error")
        raise DevServerError(
            f"development server rejected {command!r}: {message}",
            details={"command": command, "response": response},
        )


def forward_adb_port(
    adb: str | Path,
    *,
    local_port: int = 42690,
    remote_port: int = 42690,
    serial: str | None = None,
) -> None:
    """Create the ADB forward required by the phone-loopback development server."""

    # shell true тут увидел и сразу забыл
    # serial снаружи приходит
    # мне еще команду из него собирать для полного бинго
    # subprocess сам разберет
    command = [str(adb)]
    if serial:
        command.extend(("-s", serial))
    command.extend(("forward", f"tcp:{local_port}", f"tcp:{remote_port}"))
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise DevServerError(f"could not run adb forward: {error}") from error
    if result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip() or "adb returned no details"
        raise DevServerError(f"adb forward failed: {message}")
