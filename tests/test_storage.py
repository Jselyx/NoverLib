from __future__ import annotations

import json
from pathlib import Path

import pytest

from noverlib.errors import StateError
from noverlib.storage import FileBackend, MemoryBackend, StateStore


class Owner:
    id = "sample_plugin"

    def __init__(self) -> None:
        self.logs: list[str] = []

    def log(self, message: str) -> None:
        self.logs.append(message)


class CountingBackend(MemoryBackend):
    def __init__(self, content: str | None = None) -> None:
        super().__init__(content)
        self.writes = 0

    def write(self, content: str) -> None:
        self.writes += 1
        super().write(content)


def test_store_persists_mutations_and_returns_detached_snapshot() -> None:
    backend = MemoryBackend()
    store = StateStore(Owner(), defaults={"enabled": True}, backend=backend)

    store["count"] = 3
    snapshot = store.snapshot()
    snapshot["count"] = 9000

    assert store["enabled"] is True
    assert store["count"] == 3
    assert json.loads(backend.content or "{}") == {"count": 3, "enabled": True}


def test_batch_writes_once_and_supports_nesting() -> None:
    backend = CountingBackend()
    store = StateStore("sample", backend=backend)

    with store.batch():
        store["one"] = 1
        with store.batch():
            store["two"] = 2
        store["three"] = 3

    assert backend.writes == 1
    assert store.snapshot() == {"one": 1, "two": 2, "three": 3}


def test_broken_json_is_backed_up_instead_of_silently_destroyed() -> None:
    owner = Owner()
    backend = MemoryBackend("{ definitely not json")
    store = StateStore(owner, defaults={"safe": True}, backend=backend)

    assert store.snapshot() == {"safe": True}
    assert backend.broken == ["{ definitely not json"]
    assert "ignored broken state" in owner.logs[0]


def test_non_standard_nan_in_saved_json_is_treated_as_broken() -> None:
    backend = MemoryBackend('{"value": NaN}')
    store = StateStore(Owner(), defaults={"value": 0}, backend=backend)

    assert store["value"] == 0
    assert backend.broken == ['{"value": NaN}']


def test_file_backend_round_trip_uses_requested_path(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "state.json"
    first = StateStore("sample", backend=FileBackend(path))
    first["value"] = "hello"

    second = StateStore("sample", backend=FileBackend(path))
    assert second["value"] == "hello"
    assert not list(path.parent.glob("*.tmp"))


def test_store_rejects_unsafe_names_and_non_json_values() -> None:
    with pytest.raises(StateError, match="may contain"):
        StateStore("../not-funny", backend=MemoryBackend())

    store = StateStore("sample", backend=MemoryBackend())
    with pytest.raises(StateError, match="not JSON serializable"):
        store["bad"] = object()  # type: ignore[assignment]


def test_typed_read_reports_schema_mismatch() -> None:
    store = StateStore("sample", backend=MemoryBackend('{"port": "8080"}'))

    with pytest.raises(StateError, match="expected int"):
        store.get_typed("port", int)


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ((1, 2), "unsupported tuple"),
        ({1: "value"}, "non-string key"),
        (float("nan"), "non-finite number"),
    ],
)
def test_store_rejects_values_json_would_silently_coerce(value: object, message: str) -> None:
    store = StateStore("sample", backend=MemoryBackend())

    with pytest.raises(StateError, match=message):
        store["value"] = value  # type: ignore[assignment]
