"""Runtime lifecycle for declarative NotificationCenter subscriptions."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic
from typing import Any

from noverlib.errors import RegisterError
from noverlib.notification.backend import (
    AndroidNotificationBackend,
    NotificationBackend,
    NotificationRegistration,
)
from noverlib.notification.contracts import NotificationEvent
from noverlib.notification.decorators import NotificationInfo, get_notification_info


@dataclass(slots=True)
class NotificationHandlerState:
    """Mutable state owned by one decorated subscription."""

    name: str
    info: NotificationInfo
    function: Callable[[NotificationEvent], Any]
    registration: NotificationRegistration | None = None
    calls: int = 0
    errors: int = 0
    skipped: int = 0
    invalid_args: int = 0
    throttled: int = 0
    disabled: bool = False
    last_error: str | None = None
    last_call_at: float | None = None


@dataclass(frozen=True, slots=True)
class NotificationHandlerStatus:
    """Immutable diagnostics for one subscription."""

    name: str
    event: str | int
    account: int | None
    calls: int
    errors: int
    skipped: int
    invalid_args: int
    throttled: int
    disabled: bool
    last_error: str | None


class NotificationRuntime:
    """Register, dispatch and remove every notification subscription."""

    def __init__(
        self,
        plugin: Any,
        *,
        backend: NotificationBackend | None = None,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        self.plugin = plugin
        self.backend = backend or AndroidNotificationBackend()
        self._clock = clock
        self._states = self._find_handlers()
        self._loaded = False

    @property
    def loaded(self) -> bool:
        return self._loaded

    def load(self) -> None:
        """Register every subscription or roll the completed part back."""

        if self._loaded:
            return
        registered: list[NotificationHandlerState] = []
        try:
            for state in self._states:
                registration = self.backend.prepare(
                    state.info.event,
                    state.info.account,
                    self._callback(state),
                )
                self.backend.add(registration)
                state.registration = registration
                registered.append(state)
        except Exception as error:
            rollback_errors = self._rollback(registered)
            details: dict[str, Any] = {
                "handler": state.name,
                "event": state.info.event,
            }
            if rollback_errors:
                details["rollback_errors"] = rollback_errors
            raise RegisterError(
                f"could not register notification handler {state.name}: {error}",
                details=details,
            ) from error
        self._loaded = True

    def unload(self) -> None:
        """Attempt every removal even if one center is already broken."""

        self._loaded = False
        for state in reversed(self._states):
            registration = state.registration
            if registration is None:
                continue
            try:
                self.backend.remove(registration)
            except Exception as error:
                # один center уже развалился остальные от этого сиротами не становятся
                self._log(
                    f"NoverLib could not remove notification handler {state.name}: "
                    f"{type(error).__name__}: {error}"
                )
            finally:
                state.registration = None

    def status(self) -> tuple[NotificationHandlerStatus, ...]:
        """Return stable diagnostics without exposing runtime state."""

        return tuple(
            NotificationHandlerStatus(
                name=state.name,
                event=state.info.event,
                account=state.info.account,
                calls=state.calls,
                errors=state.errors,
                skipped=state.skipped,
                invalid_args=state.invalid_args,
                throttled=state.throttled,
                disabled=state.disabled,
                last_error=state.last_error,
            )
            for state in self._states
        )

    def enable(self, name: str) -> bool:
        """Re-enable every disabled subscription declared on a method."""

        changed = False
        for state in self._states:
            if state.name != name or not state.disabled:
                continue
            state.disabled = False
            state.errors = 0
            state.last_error = None
            changed = True
        return changed

    def _find_handlers(self) -> list[NotificationHandlerState]:
        states: list[NotificationHandlerState] = []
        seen_names: set[str] = set()
        for cls in type(self.plugin).__mro__:
            if cls is object:
                continue
            for name, member in cls.__dict__.items():
                # наследник переписал метод значит старая подписка осталась в прошлой арке
                if name in seen_names or not callable(member):
                    continue
                seen_names.add(name)
                bound = getattr(self.plugin, name)
                for info in get_notification_info(member):
                    states.append(NotificationHandlerState(name, info, bound))
        return states

    def _callback(
        self,
        state: NotificationHandlerState,
    ) -> Callable[[int, int | None, tuple[Any, ...]], None]:
        def callback(raw_id: int, account: int | None, args: tuple[Any, ...]) -> None:
            if not self._loaded or state.disabled:
                state.skipped += 1
                return
            if not self._args_match(state, len(args)):
                state.skipped += 1
                state.invalid_args += 1
                self._log(
                    f"NoverLib notification handler {state.name} skipped event "
                    f"{raw_id}: expected {self._args_label(state.info)}, got {len(args)}"
                )
                return
            now = self._clock()
            if self._throttled(state, now):
                state.skipped += 1
                state.throttled += 1
                return
            event = NotificationEvent(
                plugin=self.plugin,
                name=state.info.event if isinstance(state.info.event, str) else None,
                raw_id=raw_id,
                account=account,
                args=args,
            )
            state.calls += 1
            state.last_call_at = now
            try:
                state.function(event)
            except Exception as error:
                self._failed(state, error)
                return
            state.errors = 0
            state.last_error = None

        return callback

    @staticmethod
    def _throttled(state: NotificationHandlerState, now: float) -> bool:
        interval = state.info.throttle
        previous = state.last_call_at
        return interval is not None and previous is not None and now - previous < interval

    @staticmethod
    def _args_match(state: NotificationHandlerState, count: int) -> bool:
        minimum = state.info.min_args
        maximum = state.info.max_args
        if minimum is not None and count < minimum:
            return False
        return maximum is None or count <= maximum

    @staticmethod
    def _args_label(info: NotificationInfo) -> str:
        minimum = info.min_args
        maximum = info.max_args
        if minimum is None and maximum is None:
            return "any argument count"
        if minimum == maximum:
            return f"exactly {minimum} argument(s)"
        return f"{minimum}..{maximum} argument(s)"

    def _failed(self, state: NotificationHandlerState, error: Exception) -> None:
        state.errors += 1
        state.last_error = f"{type(error).__name__}: {error}"
        if state.errors >= state.info.max_errors:
            state.disabled = True
            self._log(
                f"NoverLib disabled notification handler {state.name} after "
                f"{state.errors} consecutive errors: {state.last_error}"
            )
            return
        self._log(
            f"NoverLib notification handler {state.name} failed "
            f"({state.errors}/{state.info.max_errors}): {state.last_error}"
        )

    def _rollback(self, states: list[NotificationHandlerState]) -> list[str]:
        failures: list[str] = []
        for state in reversed(states):
            registration = state.registration
            if registration is None:
                continue
            try:
                self.backend.remove(registration)
            except Exception as error:
                # откат тоже может упасть да
                # тоннель назад продал отдельно спасибо за покупку
                failures.append(f"{state.name}: {type(error).__name__}: {error}")
            finally:
                state.registration = None
        return failures

    def _log(self, message: str) -> None:
        logger = getattr(self.plugin, "log", None)
        if callable(logger):
            logger(message)
