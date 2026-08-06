"""Host SDK detection and explicit feature gates."""

from __future__ import annotations

import os
from dataclasses import dataclass
from enum import StrEnum
from functools import total_ordering
from importlib import import_module
from typing import Any

from noverlib.errors import SdkError


@total_ordering
@dataclass(frozen=True, slots=True)
class SdkVersion:
    """Comparable four-part exteraGram Plugin SDK version."""

    parts: tuple[int, int, int, int]

    @classmethod
    def parse(cls, value: str | SdkVersion) -> SdkVersion:
        if isinstance(value, SdkVersion):
            return value
        raw = value.strip().split("-", 1)[0]
        chunks = raw.split(".")
        if not 2 <= len(chunks) <= 4 or any(not chunk.isdigit() for chunk in chunks):
            raise ValueError(f"invalid SDK version: {value}")
        # 1 4 10 строкой меньше 1 4 9 АХАХА числами сравним
        numbers = [int(chunk) for chunk in chunks]
        numbers.extend([0] * (4 - len(numbers)))
        return cls(tuple(numbers))  # type: ignore[arg-type]

    def __str__(self) -> str:
        return ".".join(str(part) for part in self.parts)

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, SdkVersion):
            return NotImplemented
        return self.parts < other.parts


class Feature(StrEnum):
    CORE_HOOKS = "core_hooks"
    ACCOUNT_CLIENT = "account_client"
    ELYX = "elyx"


FEATURE_SINCE = {
    Feature.CORE_HOOKS: SdkVersion.parse("1.4.4.3"),
    Feature.ACCOUNT_CLIENT: SdkVersion.parse("1.4.5.0"),
    Feature.ELYX: SdkVersion.parse("1.4.5.0"),
}


@dataclass(frozen=True, slots=True)
class HostInfo:
    """Detected runtime information without leaking private host modules."""

    is_android: bool
    sdk: SdkVersion
    is_beta: bool = False

    def has(self, feature: Feature) -> bool:
        return self.sdk >= FEATURE_SINCE[feature]

    def need(self, *features: Feature) -> None:
        missing = [feature for feature in features if not self.has(feature)]
        if not missing:
            return
        # наружу самая новая версия а все причины рядом чтоб потом не гадать
        # ну крч чек не прошел
        # вот кто виноват
        required = max(FEATURE_SINCE[feature] for feature in missing)
        names = ", ".join(feature.value for feature in missing)
        raise SdkError(
            f"NoverLib feature(s) {names} need SDK >= {required}; found {self.sdk}",
            details={"features": [feature.value for feature in missing], "required": str(required)},
        )


def detect_host() -> HostInfo:
    """Detect Android host or a desktop test version."""

    try:
        module: Any = import_module("_sdk_version")
    except ImportError:
        desktop_version = os.environ.get("NOVERLIB_SDK_VERSION", "1.4.5.1")
        return HostInfo(False, SdkVersion.parse(desktop_version))
    return HostInfo(
        True,
        SdkVersion.parse(str(module.__version__)),
        bool(getattr(module, "__beta__", False)),
    )


HOST = detect_host()
