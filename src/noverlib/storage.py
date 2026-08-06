"""Crash-resistant JSON state with desktop and ExteraGram file backends."""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
from collections.abc import Iterator, Mapping, MutableMapping
from contextlib import contextmanager
from copy import deepcopy
from importlib import import_module
from pathlib import Path
from threading import RLock
from typing import Any, Protocol

from noverlib._host import ANDROID_HOST
from noverlib.errors import StateError

JsonValue = None | bool | int | float | str | list["JsonValue"] | dict[str, "JsonValue"]


class StoreBackend(Protocol):
    """Minimal persistence boundary used by StateStore."""

    def read(self) -> str | None: ...

    def write(self, content: str) -> None: ...

    def backup_broken(self, content: str) -> None: ...


class MemoryBackend:
    """In-memory backend for tests and temporary plugin state."""

    def __init__(self, content: str | None = None) -> None:
        self.content = content
        self.broken: list[str] = []

    def read(self) -> str | None:
        return self.content

    def write(self, content: str) -> None:
        self.content = content

    def backup_broken(self, content: str) -> None:
        self.broken.append(content)


class FileBackend:
    """Desktop JSON file backend using replace-based atomic writes."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def read(self) -> str | None:
        if not self.path.exists():
            return None
        try:
            return self.path.read_text(encoding="utf-8")
        except OSError as error:
            raise StateError(f"could not read state file {self.path}: {error}") from error

    def write(self, content: str) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # сначала рядом потом fsync потом replace
            # если андроид решит хлопнуть процесс старый json хотя бы не станет салатом
            # да это все ради записи словаря
            descriptor, temp_name = tempfile.mkstemp(
                prefix=f".{self.path.name}.",
                suffix=".tmp",
                dir=self.path.parent,
                text=True,
            )
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
                    stream.write(content)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temp_name, self.path)
            finally:
                if os.path.exists(temp_name):
                    os.unlink(temp_name)
        except OSError as error:
            raise StateError(f"could not write state file {self.path}: {error}") from error

    def backup_broken(self, content: str) -> None:
        backup = self.path.with_suffix(f"{self.path.suffix}.broken")
        try:
            backup.parent.mkdir(parents=True, exist_ok=True)
            backup.write_text(content, encoding="utf-8")
        except OSError as error:
            raise StateError(f"could not back up broken state {backup}: {error}") from error


class ExteraFileBackend:
    """Backend implemented through the host's file_utils helpers."""

    def __init__(self, path: str) -> None:
        self.path = path

    def read(self) -> str | None:
        value = import_module("file_utils").read_file(self.path)
        if value is not None and not isinstance(value, str):
            raise StateError(f"host returned non-text state for {self.path}")
        return value

    def write(self, content: str) -> None:
        files = import_module("file_utils")
        files.ensure_dir_exists(os.path.dirname(self.path))
        files.write_file(self.path, content)

    def backup_broken(self, content: str) -> None:
        import_module("file_utils").write_file(f"{self.path}.broken", content)


class StateStore(MutableMapping[str, JsonValue]):
    """Dictionary-like JSON state which persists successful mutations immediately."""

    def __init__(
        self,
        owner: Any,
        name: str = "state",
        *,
        defaults: Mapping[str, JsonValue] | None = None,
        backend: StoreBackend | None = None,
    ) -> None:
        owner_id = str(getattr(owner, "id", owner))
        self.owner_id = _safe_part(owner_id, "owner id")
        self.name = _safe_part(name.removesuffix(".json"), "store name")
        self._defaults = deepcopy(dict(defaults or {}))
        self._backend = backend or _default_backend(self.owner_id, self.name)
        self._logger = getattr(owner, "log", None)
        self._data: dict[str, JsonValue] | None = None
        self._lock = RLock()
        self._batch_depth = 0
        self._dirty = False

    def __getitem__(self, key: str) -> JsonValue:
        with self._lock:
            return self._load()[key]

    def __setitem__(self, key: str, value: JsonValue) -> None:
        if not isinstance(key, str) or not key:
            raise StateError("state keys must be non-empty strings")
        _encode({key: value})
        with self._lock:
            self._load()[key] = deepcopy(value)
            self._changed()

    def __delitem__(self, key: str) -> None:
        with self._lock:
            del self._load()[key]
            self._changed()

    def __iter__(self) -> Iterator[str]:
        with self._lock:
            return iter(tuple(self._load()))

    def __len__(self) -> int:
        with self._lock:
            return len(self._load())

    def get_typed(self, key: str, expected: type[Any], default: Any = None) -> Any:
        """Read a key and reject persisted values of an unexpected type."""

        value = self.get(key, default)
        if not isinstance(value, expected):
            raise StateError(
                f"state key {key!r} contains {type(value).__name__}, expected {expected.__name__}",
                details={"key": key, "expected": expected.__name__},
            )
        return value

    def snapshot(self) -> dict[str, JsonValue]:
        with self._lock:
            return deepcopy(self._load())

    def replace(self, values: Mapping[str, JsonValue]) -> None:
        encoded = _encode(dict(values))
        parsed = json.loads(encoded)
        with self._lock:
            self._data = parsed
            self._changed()

    def reset(self) -> None:
        self.replace(self._defaults)

    def reload(self) -> None:
        with self._lock:
            self._data = None
            self._load()

    def save(self) -> None:
        with self._lock:
            self._backend.write(_encode(self._load()))
            self._dirty = False

    @contextmanager
    def batch(self) -> Iterator[StateStore]:
        """Save several related mutations with a single backend write."""

        # batch ток реже пишет это не база и не транзакция не надо фантазий
        with self._lock:
            self._batch_depth += 1
        try:
            yield self
        finally:
            with self._lock:
                self._batch_depth -= 1
                if self._batch_depth == 0 and self._dirty:
                    self.save()

    def _load(self) -> dict[str, JsonValue]:
        if self._data is not None:
            return self._data
        raw = self._backend.read()
        if raw is None or not raw.strip():
            self._data = deepcopy(self._defaults)
            return self._data
        try:
            parsed = json.loads(raw, parse_constant=_reject_json_constant)
            if not isinstance(parsed, dict) or not all(isinstance(key, str) for key in parsed):
                raise ValueError("state root must be an object with string keys")
        except (ValueError, TypeError) as error:
            # битый файл оставлю рядом
            # система пошла нахуй но улику не забрала
            # ща новый пустой сделаем
            # пу пу пу данные
            self._backend.backup_broken(raw)
            self._log(f"NoverLib ignored broken state {self.name}: {error}")
            self._data = deepcopy(self._defaults)
            return self._data
        self._data = parsed
        return self._data

    def _changed(self) -> None:
        self._dirty = True
        if self._batch_depth == 0:
            self.save()

    def _log(self, message: str) -> None:
        if callable(self._logger):
            self._logger(message)


def _safe_part(value: str, label: str) -> str:
    normalized = value.strip()
    if not normalized or not re.fullmatch(r"[A-Za-z0-9_.-]+", normalized):
        raise StateError(f"{label} may contain only letters, digits, dot, dash and underscore")
    return normalized


def _encode(value: Any) -> str:
    _validate_json(value)
    try:
        return (
            json.dumps(
                value,
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
                allow_nan=False,
            )
            + "\n"
        )
    except (TypeError, ValueError) as error:
        raise StateError(f"state is not JSON serializable: {error}") from error


def _validate_json(value: Any, path: str = "$") -> None:
    if value is None or isinstance(value, (bool, int, str)):
        return
    if isinstance(value, float):
        if math.isfinite(value):
            return
        raise StateError(f"state contains a non-finite number at {path}")
    # json сам меняет типы и делает вид что помог
    # не помог
    # такую хуйню сразу стопаю
    if isinstance(value, list):
        for index, item in enumerate(value):
            _validate_json(item, f"{path}[{index}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise StateError(f"state contains a non-string key at {path}")
            _validate_json(item, f"{path}.{key}")
        return
    raise StateError(
        f"state is not JSON serializable: unsupported {type(value).__name__} at {path}"
    )


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON number: {value}")


def _default_backend(owner_id: str, name: str) -> StoreBackend:
    if ANDROID_HOST:
        base = import_module("file_utils").get_files_dir()
        return ExteraFileBackend(os.path.join(base, "noverlib", owner_id, f"{name}.json"))
    base = Path(tempfile.gettempdir()) / "noverlib-desktop" / owner_id
    return FileBackend(base / f"{name}.json")
