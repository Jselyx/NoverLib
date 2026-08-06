from __future__ import annotations

import json
import socket
from threading import Thread
from typing import Any

import pytest

from noverlib.dev_server import DevServerClient
from noverlib.errors import DevServerError


def _server(responder: Any) -> tuple[socket.socket, Thread]:
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)

    def run() -> None:
        connection, _address = listener.accept()
        with connection:
            request = json.loads(connection.recv(65536).decode("utf-8"))
            response = responder(request)
            connection.sendall(response)
        listener.close()

    thread = Thread(target=run, daemon=True)
    thread.start()
    return listener, thread


def test_client_matches_response_id_and_keeps_extra_json_buffered() -> None:
    def respond(request: dict[str, Any]) -> bytes:
        wrong = json.dumps({"#": "somebody-else", "ignored": True})
        right = json.dumps({"#": request["#"], "pong": True})
        return f"{wrong}{right}".encode()

    listener, thread = _server(respond)
    port = listener.getsockname()[1]

    with DevServerClient(port=port, timeout=1) as client:
        assert client.ping()["pong"] is True
    thread.join(1)


def test_client_surfaces_full_server_error() -> None:
    listener, thread = _server(
        lambda request: json.dumps({"#": request["#"], "error": "plugin exploded"}).encode()
    )
    port = listener.getsockname()[1]

    with (
        pytest.raises(DevServerError, match="plugin exploded"),
        DevServerClient(port=port, timeout=1) as client,
    ):
        client.reload("broken")
    thread.join(1)


def test_client_rejects_invalid_connection_options() -> None:
    with pytest.raises(ValueError, match="port"):
        DevServerClient(port=0)
    with pytest.raises(ValueError, match="timeout"):
        DevServerClient(timeout=0)
