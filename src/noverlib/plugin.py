"""Declarative BasePlugin implementation and handler dispatcher."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from time import perf_counter
from typing import Any, ClassVar

from noverlib._host import (
    HostAppEvent,
    HostBasePlugin,
    HostHookResult,
    HostHookStrategy,
    app_event_name,
    make_file_info,
    make_intent_info,
    make_menu_item,
)
from noverlib.chat import ChatEventKind, ChatRuntime
from noverlib.client import Client
from noverlib.compat import HOST, Feature, HostInfo
from noverlib.contracts import (
    Action,
    AppEvent,
    Decision,
    Event,
    RequestEvent,
    ResponseEvent,
    SendEvent,
    UpdateEvent,
    UpdatesEvent,
    keep,
)
from noverlib.control import HookControl, get_hook_control, normalize_group
from noverlib.decorators import HandlerInfo, HookKind, get_handler_info
from noverlib.errors import ConfigError, HandlerError, RegisterError
from noverlib.integrations import (
    FileInfo,
    FileOpen,
    IntegrationInfo,
    IntentEvent,
    IntentInfo,
    MenuClick,
    MenuInfo,
    get_integration_info,
)
from noverlib.settings import Settings
from noverlib.storage import JsonValue, StateStore
from noverlib.tasks import TaskGroup
from noverlib.ui import ui
from noverlib.xposed import (
    Call,
    ConstructorRef,
    MethodRef,
    XposedInfo,
    XposedPhase,
    get_xposed_info,
)

HOST_CALLBACKS = {
    "on_plugin_load",
    "on_plugin_unload",
    "on_app_event",
    "pre_request_hook",
    "post_request_hook",
    "on_update_hook",
    "on_updates_hook",
    "on_send_message_hook",
    "create_settings",
}

# эти имена займешь и диспетчер тихо помрет
# потом сидиш смотриш почему декоратор чисто для красоты


@dataclass(slots=True)
class HandlerState:
    """Runtime state for one decorated function."""

    name: str
    info: HandlerInfo
    function: Callable[[Event], Decision[Any] | None]
    control: HookControl
    errors: int = 0
    calls: int = 0
    skipped: int = 0
    disabled: bool = False
    last_error: str | None = None
    last_ms: float = 0.0
    max_ms: float = 0.0
    slow_calls: int = 0
    slow_streak: int = 0


@dataclass(frozen=True, slots=True)
class HandlerStatus:
    """Public diagnostics snapshot."""

    name: str
    kind: str
    calls: int
    errors: int
    disabled: bool
    last_error: str | None
    group: str = "default"
    group_enabled: bool = True
    skipped: int = 0
    last_ms: float = 0.0
    max_ms: float = 0.0
    slow_calls: int = 0
    time_limit_ms: float | None = None


@dataclass(frozen=True, slots=True)
class HookGroupStatus:
    """Diagnostics snapshot for one runtime hook group."""

    name: str
    enabled: bool
    handlers: int
    active_handlers: int
    disabled_handlers: int
    calls: int
    errors: int
    skipped: int
    slow_calls: int
    max_ms: float


@dataclass(frozen=True, slots=True)
class PluginStatus:
    """Complete immutable diagnostics for one plugin instance."""

    loaded: bool
    handlers: tuple[HandlerStatus, ...]
    groups: tuple[HookGroupStatus, ...]


@dataclass(slots=True)
class XposedState:
    name: str
    info: XposedInfo
    function: Callable[[Call], Any]
    control: HookControl
    errors: int = 0
    calls: int = 0
    skipped: int = 0
    disabled: bool = False
    last_error: str | None = None
    last_ms: float = 0.0
    max_ms: float = 0.0
    slow_calls: int = 0
    slow_streak: int = 0
    registration_failed: bool = False


@dataclass(slots=True)
class IntegrationState:
    name: str
    info: IntegrationInfo
    function: Callable[[Any], Any]
    control: HookControl
    errors: int = 0
    calls: int = 0
    skipped: int = 0
    disabled: bool = False
    last_error: str | None = None
    last_ms: float = 0.0
    max_ms: float = 0.0
    slow_calls: int = 0
    slow_streak: int = 0


RuntimeState = HandlerState | XposedState | IntegrationState


class NoverPlugin(HostBasePlugin):
    """Base class which turns decorators into exteraGram host callbacks."""

    need_features: ClassVar[tuple[Feature, ...]] = (Feature.CORE_HOOKS,)
    host_info: ClassVar[HostInfo] = HOST
    settings_type: ClassVar[type[Settings]] = Settings

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        # назвал так метод ну все красавец разломал базовый хук
        forbidden = HOST_CALLBACKS.intersection(cls.__dict__)
        if forbidden:
            names = ", ".join(sorted(forbidden))
            raise ConfigError(
                f"{cls.__name__} overrides reserved host callback(s): {names}; use @on decorators",
                details={"callbacks": sorted(forbidden)},
            )

    def __init__(self) -> None:
        super().__init__()
        self._nover_disabled_groups: set[str] = set()
        self.settings = self.settings_type(self)
        self.chat = ChatRuntime(self)
        self.profile = self.chat.profile
        self._nover_handlers = self._find_handlers()
        self._nover_xposed = self._find_xposed()
        self._nover_integrations = self._find_integrations()
        self.tasks = TaskGroup(self.log)
        self.ui = ui
        self._nover_stores: dict[str, StateStore] = {}
        self._nover_loaded = False

    def on_plugin_load(self) -> None:
        # сначала чекаю че хост ваще умеет
        # если нет то нет
        # полуплагин который тип работает оставим гениям из стора
        self.host_info.need(*self.need_features)
        self._register_host_hooks()
        self._register_xposed_hooks()
        self._register_integrations()
        self.chat.load()
        self._run_lifecycle(HookKind.LOAD, strict=True)
        self._nover_loaded = True

    def on_plugin_unload(self) -> None:
        try:
            self._run_lifecycle(HookKind.UNLOAD, strict=False)
        finally:
            self.chat.unload()
            self.tasks.stop_all()
            self._nover_loaded = False

    def on_app_event(self, event_type: HostAppEvent) -> None:
        name = app_event_name(event_type)
        event = AppEvent(plugin=self, name=name, event=name)
        self._run_matching(HookKind.APP, name, event)

    def pre_request_hook(self, request_name: str, account: int, request: Any) -> HostHookResult:
        event = RequestEvent(self, request_name, account, request)
        decision = self._run_matching(HookKind.REQUEST, request_name, event)
        return self._host_result(decision, "request")

    def post_request_hook(
        self,
        request_name: str,
        account: int,
        response: Any,
        error: Any,
    ) -> HostHookResult:
        event = ResponseEvent(self, request_name, account, response, error)
        decision = self._run_matching(HookKind.RESPONSE, request_name, event)
        return self._host_result(decision, "response")

    def on_update_hook(self, update_name: str, account: int, update: Any) -> HostHookResult:
        event = UpdateEvent(self, update_name, account, update)
        decision = self._run_matching(HookKind.UPDATE, update_name, event)
        return self._host_result(decision, "update")

    def on_updates_hook(self, container_name: str, account: int, updates: Any) -> HostHookResult:
        event = UpdatesEvent(self, container_name, account, updates)
        decision = self._run_matching(HookKind.UPDATES, container_name, event)
        return self._host_result(decision, "updates")

    def on_send_message_hook(self, account: int, params: Any) -> HostHookResult:
        event = SendEvent(self, "send_message", account, params)
        decision = self._run_matching(HookKind.SEND, "send_message", event)
        return self._host_result(decision, "params")

    def create_settings(self) -> list[Any]:
        return self.settings.rows()

    def handler_status(self) -> tuple[HandlerStatus, ...]:
        """Return a stable diagnostics snapshot without exposing mutable state."""

        # наружу копии а то щас кто нить выключит хук через объект из диагностики
        return (
            tuple(
                HandlerStatus(
                    state.name,
                    state.info.kind.value,
                    state.calls,
                    state.errors,
                    state.disabled,
                    state.last_error,
                    state.control.group,
                    state.control.group not in self._nover_disabled_groups,
                    state.skipped,
                    state.last_ms,
                    state.max_ms,
                    state.slow_calls,
                    state.control.time_limit_ms,
                )
                for state in self._nover_handlers
            )
            + tuple(
                HandlerStatus(
                    state.name,
                    state.info.phase.value,
                    state.calls,
                    state.errors,
                    state.disabled,
                    state.last_error,
                    state.control.group,
                    state.control.group not in self._nover_disabled_groups,
                    state.skipped,
                    state.last_ms,
                    state.max_ms,
                    state.slow_calls,
                    state.control.time_limit_ms,
                )
                for state in self._nover_xposed
            )
            + tuple(
                HandlerStatus(
                    state.name,
                    state.info.kind.value,
                    state.calls,
                    state.errors,
                    state.disabled,
                    state.last_error,
                    state.control.group,
                    state.control.group not in self._nover_disabled_groups,
                    state.skipped,
                    state.last_ms,
                    state.max_ms,
                    state.slow_calls,
                    state.control.time_limit_ms,
                )
                for state in self._nover_integrations
            )
        )

    def group_status(self, name: str | None = None) -> tuple[HookGroupStatus, ...]:
        """Return diagnostics for every group or one selected group."""

        selected = normalize_group(name) if name is not None else None
        groups: dict[str, list[RuntimeState]] = {}
        for state in self._all_states():
            groups.setdefault(state.control.group, []).append(state)
        if selected is not None and selected not in groups:
            return ()
        names = (selected,) if selected is not None else tuple(sorted(groups))
        result: list[HookGroupStatus] = []
        for group_name in names:
            states = groups[group_name]
            enabled = group_name not in self._nover_disabled_groups
            result.append(
                HookGroupStatus(
                    name=group_name,
                    enabled=enabled,
                    handlers=len(states),
                    active_handlers=sum(not state.disabled for state in states) if enabled else 0,
                    disabled_handlers=sum(state.disabled for state in states),
                    calls=sum(state.calls for state in states),
                    errors=sum(state.errors for state in states),
                    skipped=sum(state.skipped for state in states),
                    slow_calls=sum(state.slow_calls for state in states),
                    max_ms=max((state.max_ms for state in states), default=0.0),
                )
            )
        return tuple(result)

    def status(self) -> PluginStatus:
        """Return one immutable snapshot suitable for a diagnostics screen."""

        # анко режим
        # короткому все нормально она не поверит ей нужны группы ошибки и время
        return PluginStatus(self._nover_loaded, self.handler_status(), self.group_status())

    def disable_group(self, name: str) -> bool:
        """Pause one known hook group without changing individual handler state."""

        group = normalize_group(name)
        if group not in {state.control.group for state in self._all_states()}:
            return False
        if group in self._nover_disabled_groups:
            return False
        # группа ушла на паузу сезона а не умерла
        # личные трагедии обработчиков сценаристы уже записали их не переписываем
        self._nover_disabled_groups.add(group)
        return True

    def enable_group(self, name: str, *, reset_handlers: bool = False) -> bool:
        """Resume a group and optionally reset its individually disabled handlers."""

        group = normalize_group(name)
        states = tuple(state for state in self._all_states() if state.control.group == group)
        if not states:
            return False
        changed = group in self._nover_disabled_groups
        self._nover_disabled_groups.discard(group)
        if reset_handlers:
            for state in states:
                if isinstance(state, XposedState) and state.registration_failed:
                    continue
                if state.disabled or state.errors or state.last_error is not None:
                    state.disabled = False
                    state.errors = 0
                    state.last_error = None
                    changed = True
        return changed

    def account(self, account: int | None = None) -> Client:
        """Return an account-bound client; requires SDK 1.4.5+."""

        return Client.from_host(account, host=self.host_info)

    def state(
        self,
        name: str = "state",
        *,
        defaults: dict[str, JsonValue] | None = None,
    ) -> StateStore:
        """Return one cached JSON store scoped to this plugin."""

        # один файл один store
        # два локера на один json это уже мультиплеер
        # кто последний записал тот меллстрой
        # мне такое не надо
        if name not in self._nover_stores:
            self._nover_stores[name] = StateStore(self, name, defaults=defaults)
        return self._nover_stores[name]

    def enable_handler(self, name: str) -> bool:
        """Re-enable every disabled handler with the given method name."""

        # имя одно а хуков под ним мб пачка включаю всю пачку
        changed = False
        for state in self._nover_handlers:
            if state.name == name and state.disabled:
                state.disabled = False
                state.errors = 0
                state.last_error = None
                changed = True
        for xstate in self._nover_xposed:
            if xstate.name == name and xstate.disabled and not xstate.registration_failed:
                xstate.disabled = False
                xstate.errors = 0
                xstate.last_error = None
                changed = True
        for integration_state in self._nover_integrations:
            if integration_state.name == name and integration_state.disabled:
                integration_state.disabled = False
                integration_state.errors = 0
                integration_state.last_error = None
                changed = True
        return changed

    def iduNahui(self, state: RuntimeState, *, reason: str | None = None) -> None:
        # один уехал остальные стоят
        # весь плагин рубить из за одного гения это айпад кид архитектура
        state.disabled = True
        actual_reason = reason or (
            f"after {state.errors} consecutive errors: {state.last_error}"
        )
        self.log(f"NoverLib disabled {state.name} {actual_reason}")

    def tralaleloTralala(
        self,
        state: RuntimeState,
        error: Exception,
        source: str = "",
    ) -> None:
        state.errors += 1
        state.last_error = f"{type(error).__name__}: {error}"
        if state.errors >= state.info.max_errors:
            # ахуеть опять
            # ошибок уже столько сколько разрешили
            # вы там че ебнулись нахуй или кнопку уронить обработчик зажали
            # все тралалеро тралала этот конкретный пассажир приехал
            self.iduNahui(state)
            return
        label = f"{source} " if source else ""
        self.log(
            f"NoverLib {label}handler {state.name} failed "
            f"({state.errors}/{state.info.max_errors}): {state.last_error}"
        )

    def _find_handlers(self) -> list[HandlerState]:
        states: list[HandlerState] = []
        seen_names: set[str] = set()
        for cls in type(self).__mro__:
            if cls in {NoverPlugin, HostBasePlugin, object}:
                continue
            for name, member in cls.__dict__.items():
                # если наследник метод переписал старый декор не воскресает
                # дедовский хук отдыхает
                # а ничо тот факт что override это override
                if name in seen_names or not callable(member):
                    continue
                seen_names.add(name)
                bound = getattr(self, name)
                for info in get_handler_info(member):
                    states.append(HandlerState(name, info, bound, get_hook_control(member)))
        return sorted(states, key=lambda state: state.info.priority, reverse=True)

    def _register_host_hooks(self) -> None:
        hooks: dict[tuple[str, bool], int] = {}
        send_priority: int | None = None
        # хосту один callback иначе цепь бахнет столько раз сколько в ней хуков лол
        for state in self._nover_handlers:
            info = state.info
            if info.kind in {
                HookKind.REQUEST,
                HookKind.RESPONSE,
                HookKind.UPDATE,
                HookKind.UPDATES,
            }:
                for name in info.names:
                    key = (name, info.match_substring)
                    hooks[key] = max(hooks.get(key, info.priority), info.priority)
            elif info.kind is HookKind.SEND:
                send_priority = (
                    info.priority if send_priority is None else max(send_priority, info.priority)
                )
        for (name, match_substring), priority in hooks.items():
            self.add_hook(name, match_substring=match_substring, priority=priority)
        if send_priority is not None:
            self.add_on_send_message_hook(priority=send_priority)

    def _find_xposed(self) -> list[XposedState]:
        states: list[XposedState] = []
        seen_names: set[str] = set()
        for cls in type(self).__mro__:
            if cls in {NoverPlugin, HostBasePlugin, object}:
                continue
            for name, member in cls.__dict__.items():
                if name in seen_names or not callable(member):
                    continue
                seen_names.add(name)
                bound = getattr(self, name)
                for info in get_xposed_info(member):
                    states.append(XposedState(name, info, bound, get_hook_control(member)))
        return sorted(states, key=lambda state: state.info.priority, reverse=True)

    def _find_integrations(self) -> list[IntegrationState]:
        states: list[IntegrationState] = []
        seen_names: set[str] = set()
        for cls in type(self).__mro__:
            if cls in {NoverPlugin, HostBasePlugin, object}:
                continue
            for name, member in cls.__dict__.items():
                if name in seen_names or not callable(member):
                    continue
                seen_names.add(name)
                bound = getattr(self, name)
                for info in get_integration_info(member):
                    states.append(IntegrationState(name, info, bound, get_hook_control(member)))
        return states

    def _register_integrations(self) -> None:
        for state in self._nover_integrations:
            try:
                if isinstance(state.info, MenuInfo):
                    self._register_menu(state, state.info)
                elif isinstance(state.info, IntentInfo):
                    self._register_intent(state, state.info)
                elif isinstance(state.info, FileInfo):
                    self._register_file(state, state.info)
            except Exception as error:
                # не смог зарегать значит кнопки не будет
                # делать вид что она есть не буду
                # пу пу пу апи закончился
                raise RegisterError(
                    f"could not register {state.info.kind.value} handler {state.name}: {error}",
                    details={"handler": state.name, "kind": state.info.kind.value},
                ) from error

    def _register_menu(self, state: IntegrationState, info: MenuInfo) -> None:
        def callback(context: dict[str, Any]) -> None:
            chat_info = self.chat.action_info(state.function, info)
            if chat_info is None:
                event: Event = MenuClick(plugin=self, name=state.name, context=context)
            else:
                event = self.chat.make_action(
                    state.name,
                    context,
                    profile=chat_info.kind is ChatEventKind.PROFILE_ACTION,
                )
            self._call_integration(state, event)

        data = make_menu_item(
            place=info.place.value,
            text=info.text,
            on_click=callback,
            item_id=info.item_id,
            icon=info.icon,
            subtext=info.subtext,
            condition=info.condition,
            priority=info.priority,
        )
        self.add_menu_item(data)

    def _register_intent(self, state: IntegrationState, info: IntentInfo) -> None:
        def callback(**values: Any) -> bool | None:
            # через kwargs забираю весь суп а дальше уже норм event
            event = IntentEvent(plugin=self, name=state.name, data=values)
            result = self._call_integration(state, event)
            return result is True if info.before else None

        data, hook_type = make_intent_info(
            before=info.before,
            callback=callback,
            scheme=info.scheme,
            host=info.host,
            path=info.path,
            required_path_args_names=list(info.required_query) or None,
            priority=info.priority,
            action=info.action,
            whitelist_flags=list(info.allow_flags) or None,
            blacklist_flags=list(info.deny_flags) or None,
            type=info.mime_type,
            categories=list(info.categories) or None,
        )
        self.add_intent_hook(data, hook_type)

    def _register_file(self, state: IntegrationState, info: FileInfo) -> None:
        def callback(args: Any) -> None:
            # хост опять принес матрешку из полей
            # нужное вытащу
            # raw тоже оставлю вдруг завтра туда засунут еще один controller
            # они могут
            event = FileOpen(
                plugin=self,
                name=state.name,
                place=args.place,
                file=args.file,
                file_name=args.file_name,
                message=args.message,
                activity=args.activity,
                parent_fragment=getattr(args, "parent_fragment", None),
                raw=args,
            )
            self._call_integration(state, event)

        data = make_file_info(
            ext=info.extension,
            on_click=callback,
            whitelist_places=[place.value for place in info.only_places],
            blacklist_places=[place.value for place in info.except_places],
            get_icon=info.icon,
        )
        self.add_file_hook(data)

    def _register_xposed_hooks(self) -> None:
        for state in self._nover_xposed:
            try:
                self._register_xposed_hook(state)
            except Exception as error:
                if not state.info.optional:
                    raise
                self._disable_optional_xposed(state, error)

    def _register_xposed_hook(self, state: XposedState) -> None:
        info = state.info
        target = info.target
        # replace цепляю через before да
        # сначала мой код должен не сдохнуть
        # ток потом setResult
        # иначе оригинал уже убили а питон такой ой
        # гениально было бы
        before = self._xposed_callback(state) if info.phase is not XposedPhase.AFTER else None
        after = self._xposed_callback(state) if info.phase is XposedPhase.AFTER else None
        kwargs = {
            "priority": info.priority,
            "before": before,
            "after": after,
            "before_filters": list(info.filters) if before else None,
            "after_filters": list(info.filters) if after else None,
        }
        if isinstance(target, MethodRef) and target.all_overloads:
            # все overload это класс плюс имя а один это member канеш почему бы и нет
            registration = self.hook_all_methods(target.resolve(), target.name, **kwargs)
        elif isinstance(target, ConstructorRef) and target.all_overloads:
            registration = self.hook_all_constructors(target.resolve(), **kwargs)
        else:
            registration = self.hook_method(target.resolve(), **kwargs)
        if registration is None or registration == []:
            raise RegisterError(
                f"host returned no registration for Xposed handler {state.name}",
                details={
                    "handler": state.name,
                    "target": getattr(target, "name", type(target).__name__),
                },
            )
        state.registration_failed = False

    def _disable_optional_xposed(self, state: XposedState, error: Exception) -> None:
        state.registration_failed = True
        state.errors = 1
        state.last_error = f"{type(error).__name__}: {error}"
        # город в котором метода нет уже закончился
        # три раза искать труп не буду
        # optional один улетит во франкс остальные живут
        state.disabled = True
        self.log(f"NoverLib optional Xposed handler {state.name} unavailable: {state.last_error}")

    def _xposed_callback(self, state: XposedState) -> Callable[[Any], None]:
        def callback(param: Any) -> None:
            call = Call(self, state.info.target, state.info.phase, param)
            if not self._state_ready(state, call):
                return
            state.calls += 1
            started = perf_counter()
            try:
                value = state.function(call)
                if state.info.phase is XposedPhase.REPLACE:
                    # ой ну похуй раз сюда дошли то не упало давай ебнем вот так
                    # выше setResult не тащить блять там питон еще может сделать сальто
                    param.setResult(value)
            except Exception as error:
                self.tralaleloTralala(state, error, "Xposed")
                self._finish_call(state, started)
                return
            # три ошибки именно подряд
            # одна удача и счетчик снова ноль
            # не надо казнить живой хук за то что он неделю назад чихнул
            # у нас не сикс севен суд
            state.errors = 0
            state.last_error = None
            self._finish_call(state, started)

        return callback

    def _call_integration(self, state: IntegrationState, event: Event) -> Any:
        if not self._state_ready(state, event):
            return None
        state.calls += 1
        started = perf_counter()
        try:
            value = state.function(event)
        except Exception as error:
            self.tralaleloTralala(state, error, "integration")
            self._finish_call(state, started)
            return None
        state.errors = 0
        state.last_error = None
        self._finish_call(state, started)
        return value

    def _run_lifecycle(self, kind: HookKind, *, strict: bool) -> None:
        event = Event(self, kind.value)
        for state in self._states(kind):
            try:
                self._call(state, event, raise_errors=strict)
            except Exception as error:
                if strict:
                    # load упал значит весь плагин упал зеленую лампу рисовать не буду
                    raise HandlerError(
                        f"lifecycle handler {state.name} failed: {error}",
                        details={"handler": state.name, "kind": kind.value},
                    ) from error

    def _run_matching(self, kind: HookKind, name: str, event: Event) -> Decision[Any]:
        result: Decision[Any] = keep()
        for state in self._states(kind, name):
            decision = self._call(state, event)
            if decision.action is Action.CANCEL:
                return decision
            if decision.action in {Action.CHANGE, Action.CHANGE_FINAL}:
                result = decision
                # че вернули то дальше и поехало
                # а то цепочка есть но каждый живет в своей вселенной
                # чисто митинг архитекторов
                self._put_changed_value(event, decision.value)
            if decision.action is Action.CHANGE_FINAL:
                return decision
        return result

    def _call(
        self,
        state: HandlerState,
        event: Event,
        *,
        raise_errors: bool = False,
    ) -> Decision[Any]:
        if not self._state_ready(state, event):
            return keep()
        state.calls += 1
        started = perf_counter()
        try:
            value = state.function(event)
            if value is not None and not isinstance(value, Decision):
                raise TypeError(
                    f"handler returned {type(value).__name__}, expected Decision or None"
                )
        except Exception as error:
            self.tralaleloTralala(state, error)
            self._finish_call(state, started)
            if raise_errors:
                raise
            return keep()
        state.errors = 0
        state.last_error = None
        self._finish_call(state, started)
        return value or keep()

    def _all_states(self) -> tuple[RuntimeState, ...]:
        return (*self._nover_handlers, *self._nover_xposed, *self._nover_integrations)

    def _state_ready(self, state: RuntimeState, value: Any) -> bool:
        if state.disabled or state.control.group in self._nover_disabled_groups:
            state.skipped += 1
            return False
        try:
            if not all(check(value) for check in state.control.checks):
                # обработчик в этой серии не появился
                # сюжет просто сегодня не про него драму из false не делаем
                state.skipped += 1
                return False
        except Exception as error:
            # условие должно было решить кто выходит в кадр
            # само упало и теперь город в котором bool нет ищет убийцу
            state.skipped += 1
            self.tralaleloTralala(state, error, "condition")
            return False
        return True

    def _finish_call(self, state: RuntimeState, started: float) -> None:
        elapsed_ms = max(0.0, (perf_counter() - started) * 1000.0)
        state.last_ms = elapsed_ms
        state.max_ms = max(state.max_ms, elapsed_ms)
        limit = state.control.time_limit_ms
        if limit is None:
            return
        if elapsed_ms <= limit:
            state.slow_streak = 0
            return
        state.slow_calls += 1
        state.slow_streak += 1
        if state.disabled or state.slow_streak < state.control.max_slow:
            return
        # первый тормоз еще можно назвать красивой сценой под дождем
        # несколько подряд и это уже пять сантиметров в секунду буквально по profiler
        state.last_error = f"SlowHandler: {elapsed_ms:.2f}ms > {limit:.2f}ms"
        self.iduNahui(
            state,
            reason=(
                f"after {state.slow_streak} consecutive slow calls: {state.last_error}"
            ),
        )

    def _states(self, kind: HookKind, name: str | None = None) -> Iterable[HandlerState]:
        for state in self._nover_handlers:
            info = state.info
            if info.kind is not kind:
                continue
            if kind is HookKind.APP and info.app_event != name:
                continue
            if info.names and name is not None:
                matched = any(
                    item in name if info.match_substring else item == name for item in info.names
                )
                if not matched:
                    continue
            yield state

    @staticmethod
    def _put_changed_value(event: Event, value: Any) -> None:
        # эти бля события каждый раз прячут данные в новом поле
        # ща найдем куда они их на этот раз засунули
        # тралалеро полеро
        for field in ("request", "response", "update", "updates", "params"):
            if hasattr(event, field):
                setattr(event, field, value)
                return

    @staticmethod
    def _host_result(decision: Decision[Any], field: str) -> HostHookResult:
        # enum хоста наружу не пущу потом опять андроид для запуска теста подключать
        strategies = {
            Action.KEEP: HostHookStrategy.DEFAULT,
            Action.CANCEL: HostHookStrategy.CANCEL,
            Action.CHANGE: HostHookStrategy.MODIFY,
            Action.CHANGE_FINAL: HostHookStrategy.MODIFY_FINAL,
        }
        result = HostHookResult(strategy=strategies[decision.action])
        if decision.action in {Action.CHANGE, Action.CHANGE_FINAL}:
            setattr(result, field, decision.value)
        return result
