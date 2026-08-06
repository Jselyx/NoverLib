"""Named background tasks with lifecycle cleanup and consecutive-error isolation."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from threading import Event as ThreadEvent
from threading import RLock, Thread
from typing import Any

from noverlib.errors import StateError


class TaskKind(StrEnum):
    ONCE = "once"
    AFTER = "after"
    EVERY = "every"


@dataclass(frozen=True, slots=True)
class TaskStatus:
    name: str
    kind: TaskKind
    running: bool
    calls: int
    errors: int
    disabled: bool
    last_error: str | None


@dataclass(slots=True)
class _Task:
    name: str
    kind: TaskKind
    function: Callable[[], Any]
    interval: float
    run_now: bool
    max_errors: int
    daemon: bool
    stop_event: ThreadEvent = field(default_factory=ThreadEvent)
    thread: Thread | None = None
    calls: int = 0
    errors: int = 0
    disabled: bool = False
    last_error: str | None = None


class TaskGroup:
    """Owns named plugin threads and stops repeating work during unload."""

    def __init__(self, logger: Callable[[str], Any] | None = None) -> None:
        self._logger = logger
        self._tasks: dict[str, _Task] = {}
        self._lock = RLock()

    def start(
        self,
        name: str,
        function: Callable[[], Any],
        *,
        replace: bool = False,
        daemon: bool = True,
    ) -> TaskStatus:
        """Run a function once in a named background thread."""

        return self._start(
            _Task(_check_name(name), TaskKind.ONCE, function, 0, True, 1, daemon),
            replace=replace,
        )

    def after(
        self,
        name: str,
        delay: float,
        function: Callable[[], Any],
        *,
        replace: bool = False,
        daemon: bool = True,
    ) -> TaskStatus:
        """Run a function once after a stoppable delay."""

        _check_time(delay, "delay")
        return self._start(
            _Task(_check_name(name), TaskKind.AFTER, function, delay, False, 1, daemon),
            replace=replace,
        )

    def every(
        self,
        name: str,
        seconds: float,
        function: Callable[[], Any],
        *,
        run_now: bool = False,
        max_errors: int = 3,
        replace: bool = False,
        daemon: bool = True,
    ) -> TaskStatus:
        """Run a function repeatedly until stopped or max_errors is reached."""

        _check_time(seconds, "seconds", allow_zero=False)
        if max_errors < 1:
            raise ValueError("max_errors must be at least 1")
        return self._start(
            _Task(
                _check_name(name),
                TaskKind.EVERY,
                function,
                seconds,
                run_now,
                max_errors,
                daemon,
            ),
            replace=replace,
        )

    def stop(self, name: str, *, wait: bool = False, timeout: float = 1.0) -> bool:
        """Request task cancellation and optionally wait for its thread."""

        if timeout < 0:
            raise ValueError("timeout cannot be negative")
        with self._lock:
            task = self._tasks.get(name)
        if task is None:
            return False
        # thread насильно не убивается кто предложит тот потом сам чинит общую память
        # ставим флаг и ждем
        # не дождались ну значит не дождались
        task.stop_event.set()
        thread = task.thread
        if wait and thread is not None and thread.is_alive():
            thread.join(timeout)
        return True

    def stop_all(self, *, wait: bool = False, timeout: float = 1.0) -> None:
        """Request cancellation for every owned task."""

        with self._lock:
            names = tuple(self._tasks)
        for name in names:
            self.stop(name, wait=wait, timeout=timeout)

    def restart(self, name: str) -> TaskStatus:
        """Restart a finished or disabled task with its original configuration."""

        with self._lock:
            old = self._tasks.get(name)
            if old is None:
                raise StateError(f"task {name!r} does not exist")
            if old.thread is not None and old.thread.is_alive():
                raise StateError(f"task {name!r} is still running")
            task = _Task(
                old.name,
                old.kind,
                old.function,
                old.interval,
                old.run_now,
                old.max_errors,
                old.daemon,
            )
        return self._start(task, replace=True)

    def remove(self, name: str, *, wait: bool = False, timeout: float = 1.0) -> bool:
        """Stop a task and remove its diagnostics entry."""

        if not self.stop(name, wait=wait, timeout=timeout):
            return False
        with self._lock:
            task = self._tasks.get(name)
            if task is not None and task.thread is not None and task.thread.is_alive():
                raise StateError(f"task {name!r} is still running")
            self._tasks.pop(name, None)
        return True

    def status(self, name: str | None = None) -> tuple[TaskStatus, ...]:
        with self._lock:
            tasks = tuple(self._tasks.values())
        result = tuple(self._status(task) for task in tasks if name is None or task.name == name)
        if name is not None and not result:
            raise StateError(f"task {name!r} does not exist")
        return result

    def _start(self, task: _Task, *, replace: bool) -> TaskStatus:
        with self._lock:
            old = self._tasks.get(task.name)
            if old is not None:
                if not replace:
                    raise StateError(f"task {task.name!r} already exists")
                old.stop_event.set()
                if old.thread is not None and old.thread.is_alive():
                    old.thread.join(0.1)
                if old.thread is not None and old.thread.is_alive():
                    # живой поток новым объектом не заменился бы алло
                    # система пошла нахуй со своим force stop
                    raise StateError(f"task {task.name!r} did not stop and cannot be replaced")
            thread = Thread(
                target=self._run,
                args=(task,),
                name=f"nover:{task.name}",
                daemon=task.daemon,
            )
            task.thread = thread
            self._tasks[task.name] = task
            thread.start()
        return self._status(task)

    def _run(self, task: _Task) -> None:
        if task.kind is TaskKind.ONCE:
            self._call(task)
            return
        if not task.run_now and task.stop_event.wait(task.interval):
            return
        if task.kind is TaskKind.AFTER:
            self._call(task)
            return
        # задержка после работы
        # иначе медленный callback наплодит себя
        # потом six seven потоков и телефон взлетел
        # бем бем бем
        while not task.stop_event.is_set() and not task.disabled:
            self._call(task)
            if not task.disabled:
                task.stop_event.wait(task.interval)

    def _call(self, task: _Task) -> None:
        if task.stop_event.is_set() or task.disabled:
            return
        task.calls += 1
        try:
            task.function()
        except Exception as error:
            task.errors += 1
            task.last_error = f"{type(error).__name__}: {error}"
            # опять же три подряд
            # успешный тик все простил
            # старые ошибки в суд не вызываем
            if task.errors >= task.max_errors:
                task.disabled = True
                self._log(
                    f"NoverLib disabled task {task.name} after {task.errors} consecutive errors: "
                    f"{task.last_error}"
                )
            else:
                self._log(
                    f"NoverLib task {task.name} failed "
                    f"({task.errors}/{task.max_errors}): {task.last_error}"
                )
            return
        task.errors = 0
        task.last_error = None

    def _log(self, message: str) -> None:
        if self._logger is not None:
            self._logger(message)

    @staticmethod
    def _status(task: _Task) -> TaskStatus:
        return TaskStatus(
            task.name,
            task.kind,
            task.thread is not None and task.thread.is_alive(),
            task.calls,
            task.errors,
            task.disabled,
            task.last_error,
        )


def _check_name(name: str) -> str:
    normalized = name.strip()
    if not normalized or not re.fullmatch(r"[A-Za-z0-9_.-]+", normalized):
        raise ValueError("task name may contain only letters, digits, dot, dash and underscore")
    return normalized


def _check_time(value: float, label: str, *, allow_zero: bool = True) -> None:
    minimum_ok = value >= 0 if allow_zero else value > 0
    if not minimum_ok:
        suffix = "negative" if allow_zero else "zero or negative"
        raise ValueError(f"{label} cannot be {suffix}")
