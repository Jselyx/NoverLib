"""Lazy Java references and safe Xposed decorator metadata."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from importlib import import_module
from typing import Any, TypeVar, cast

from noverlib.errors import FindError

F = TypeVar("F", bound=Callable[..., Any])
XPOSED_ATTR = "__nover_xposed__"


def find_class(name: str) -> Any:
    """Find a host Java class without importing hook_utils on desktop."""

    # андроид тут на пк не существует ну потом возьмем крч
    try:
        hook_utils = import_module("hook_utils")
    except ImportError as error:
        raise FindError(f"Java class {name} is unavailable outside Android host") from error
    found = hook_utils.find_class(name)
    if found is None:
        # none отсюда дальше не поедет хватит с нас загадок
        raise FindError(f"Java class not found: {name}", details={"class": name})
    return found


def resolve_type(value: str | Any) -> Any:
    """Resolve Java primitive or class type used in a reflected signature."""

    if not isinstance(value, str):
        return value
    # ща будет прикол
    # int и integer у джавы тип разные
    # кто придумал я хз мб меллстрой
    primitives = {
        "boolean": "jboolean",
        "byte": "jbyte",
        "char": "jchar",
        "short": "jshort",
        "int": "jint",
        "long": "jlong",
        "float": "jfloat",
        "double": "jdouble",
    }
    if value in primitives:
        try:
            return getattr(import_module("java"), primitives[value])
        except (ImportError, AttributeError) as error:
            raise FindError(f"Java primitive is unavailable: {value}") from error
    return find_class(value)


@dataclass(frozen=True, slots=True)
class ClassRef:
    """Lazy fully-qualified Java class reference."""

    name: str

    def resolve(self) -> Any:
        # класс пока не трогаю а то пк щас обосрется от слова android
        return find_class(self.name)

    def method(self, name: str, *args: str | Any) -> MethodRef:
        return MethodRef(self, name, args)

    def all_methods(self, name: str) -> MethodRef:
        return MethodRef(self, name, all_overloads=True)

    def constructor(self, *args: str | Any) -> ConstructorRef:
        return ConstructorRef(self, args)

    def all_constructors(self) -> ConstructorRef:
        return ConstructorRef(self, all_overloads=True)

    def field(self, name: str, *, static: bool = False) -> FieldRef:
        return FieldRef(self, name, static)


@dataclass(frozen=True, slots=True)
class ClassCandidates:
    """Lazy Java class reference resolved from the first available name."""

    names: tuple[str, ...]

    def __post_init__(self) -> None:
        normalized = tuple(dict.fromkeys(name.strip() for name in self.names))
        if not normalized or any(not name for name in normalized):
            raise ValueError("class_any needs at least one non-empty Java class name")
        object.__setattr__(self, "names", normalized)

    @property
    def name(self) -> str:
        return " | ".join(self.names)

    def resolve(self) -> Any:
        errors: list[str] = []
        for name in self.names:
            try:
                return find_class(name)
            except FindError as error:
                errors.append(str(error))
        # первый класс исчез из города
        # второй таймлайн хотя бы не просит меня снова вычислять учителя
        raise FindError(
            f"none of the Java classes were found: {self.name}",
            details={"classes": self.names, "errors": errors},
        )

    def method(self, name: str, *args: str | Any) -> MethodRef:
        return MethodRef(self, name, args)

    def all_methods(self, name: str) -> MethodRef:
        return MethodRef(self, name, all_overloads=True)

    def constructor(self, *args: str | Any) -> ConstructorRef:
        return ConstructorRef(self, args)

    def all_constructors(self) -> ConstructorRef:
        return ConstructorRef(self, all_overloads=True)

    def field(self, name: str, *, static: bool = False) -> FieldRef:
        return FieldRef(self, name, static)


@dataclass(frozen=True, slots=True)
class MethodRef:
    """One reflected method or every overload with the same name."""

    owner: ClassRef | ClassCandidates
    name: str
    args: tuple[str | Any, ...] = ()
    all_overloads: bool = False

    def resolve(self) -> Any:
        if self.all_overloads:
            return self.owner.resolve()
        owner = self.owner.resolve()
        try:
            # тут типы прям те же суй
            # чист ты видиш jint и потом тип делаешь сальто бем бем бем
            # обычный int уже другая хуйня канеш
            member = owner.getDeclaredMethod(self.name, *map(resolve_type, self.args))
            # private ну так setAccessible же есть алло
            member.setAccessible(True)
            return member
        except Exception as error:
            signature = ", ".join(map(str, self.args))
            raise FindError(
                f"Java method not found: {self.owner.name}.{self.name}({signature})",
                details={"class": self.owner.name, "method": self.name, "args": signature},
            ) from error


@dataclass(frozen=True, slots=True)
class MethodCandidates:
    """Exact Java methods tried in order until one signature resolves."""

    candidates: tuple[MethodRef, ...]

    def __post_init__(self) -> None:
        if not self.candidates:
            raise ValueError("first_method needs at least one method")
        if any(candidate.all_overloads for candidate in self.candidates):
            raise ValueError("first_method accepts exact methods only")

    @property
    def name(self) -> str:
        return " | ".join(
            f"{candidate.owner.name}.{candidate.name}" for candidate in self.candidates
        )

    def resolve(self) -> Any:
        errors: list[str] = []
        for candidate in self.candidates:
            try:
                return candidate.resolve()
            except FindError as error:
                errors.append(str(error))
        # каждый кандидат орет что именно он каноничная сигнатура
        # как концовки франкса ток тут запасную мне все таки дали
        raise FindError(
            f"none of the Java methods were found: {self.name}",
            details={"methods": self.name, "errors": errors},
        )


@dataclass(frozen=True, slots=True)
class ConstructorRef:
    """One reflected constructor or every constructor on a class."""

    owner: ClassRef | ClassCandidates
    args: tuple[str | Any, ...] = ()
    all_overloads: bool = False

    def resolve(self) -> Any:
        if self.all_overloads:
            return self.owner.resolve()
        owner = self.owner.resolve()
        try:
            # у конструктора опять свои типы фа ватафа
            member = owner.getDeclaredConstructor(*map(resolve_type, self.args))
            member.setAccessible(True)
            return member
        except Exception as error:
            signature = ", ".join(map(str, self.args))
            raise FindError(
                f"Java constructor not found: {self.owner.name}({signature})",
                details={"class": self.owner.name, "args": signature},
            ) from error


@dataclass(frozen=True, slots=True)
class FieldRef:
    """Private instance or static Java field."""

    owner: ClassRef | ClassCandidates
    name: str
    static: bool = False

    def get(self, instance: Any = None) -> Any:
        if self.static:
            # static не static две кнопки на одну хуйню
            # окей андроид сам решу
            # наружу хоть одно название оставлю
            # а то щас еще factory сделают для выбора кнопки
            utils = self._utils()
            return utils.get_static_private_field(self.owner.resolve(), self.name)
        if instance is None:
            raise ValueError(f"instance is required for field {self.name}")
        utils = self._utils()
        return utils.get_private_field(instance, self.name)

    def set(self, value: Any, instance: Any = None) -> bool:
        if self.static:
            utils = self._utils()
            return bool(utils.set_static_private_field(self.owner.resolve(), self.name, value))
        if instance is None:
            raise ValueError(f"instance is required for field {self.name}")
        utils = self._utils()
        return bool(utils.set_private_field(instance, self.name, value))

    @staticmethod
    def _utils() -> Any:
        try:
            return import_module("hook_utils")
        except ImportError as error:
            raise FindError("Java fields are unavailable outside Android host") from error


class XposedPhase(StrEnum):
    BEFORE = "xposed_before"
    AFTER = "xposed_after"
    REPLACE = "xposed_replace"


@dataclass(frozen=True, slots=True)
class XposedInfo:
    target: MethodRef | MethodCandidates | ConstructorRef
    phase: XposedPhase
    priority: int = 0
    filters: tuple[Any, ...] = field(default_factory=tuple)
    max_errors: int = 3
    optional: bool = False

    def __post_init__(self) -> None:
        if self.max_errors < 1:
            raise ValueError("max_errors must be at least 1")
        if not isinstance(self.optional, bool):
            raise TypeError("optional must be a bool")
        if self.phase is XposedPhase.REPLACE and isinstance(self.target, ConstructorRef):
            # replace конструктора не будет он еще не родился куда результат пихать
            raise ValueError("constructors cannot be replaced; use before or after")


@dataclass(slots=True)
class Call:
    """Friendly wrapper around XC_MethodHook.MethodHookParam."""

    plugin: Any
    target: MethodRef | MethodCandidates | ConstructorRef
    phase: XposedPhase
    param: Any

    @property
    def args(self) -> Any:
        return self.param.args

    @property
    def this(self) -> Any:
        return self.param.thisObject

    @property
    def method(self) -> Any:
        return self.param.method

    @property
    def result(self) -> Any:
        return self.param.getResult()

    def set_result(self, value: Any) -> None:
        self.param.setResult(value)

    def skip(self, result: Any = None) -> None:
        """Skip the original Java method and return result."""

        # setResult тут еще и оригинал стопает
        # две хуйни одной кнопкой
        # сикс севен апи
        self.set_result(result)


def get_xposed_info(function: Callable[..., Any]) -> tuple[XposedInfo, ...]:
    # пока ток записал а цеплять будем когда плагин уже живой
    return cast(tuple[XposedInfo, ...], getattr(function, XPOSED_ATTR, ()))


def _add_info(function: F, info: XposedInfo) -> F:
    # их тут мб несколько
    # setattr поверх старого это айпад кид решение
    # поэтому дописываю а не затираю
    current = tuple(getattr(function, XPOSED_ATTR, ()))
    setattr(function, XPOSED_ATTR, (*current, info))
    return function


class _Xposed:
    def before(
        self,
        target: MethodRef | MethodCandidates | ConstructorRef,
        *,
        priority: int = 0,
        filters: tuple[Any, ...] = (),
        max_errors: int = 3,
        optional: bool = False,
    ) -> Callable[[F], F]:
        return self._decorate(target, XposedPhase.BEFORE, priority, filters, max_errors, optional)

    def after(
        self,
        target: MethodRef | MethodCandidates | ConstructorRef,
        *,
        priority: int = 0,
        filters: tuple[Any, ...] = (),
        max_errors: int = 3,
        optional: bool = False,
    ) -> Callable[[F], F]:
        return self._decorate(target, XposedPhase.AFTER, priority, filters, max_errors, optional)

    def replace(
        self,
        target: MethodRef | MethodCandidates | ConstructorRef,
        *,
        priority: int = 0,
        filters: tuple[Any, ...] = (),
        max_errors: int = 3,
        optional: bool = False,
    ) -> Callable[[F], F]:
        return self._decorate(target, XposedPhase.REPLACE, priority, filters, max_errors, optional)

    @staticmethod
    def _decorate(
        target: MethodRef | MethodCandidates | ConstructorRef,
        phase: XposedPhase,
        priority: int,
        filters: tuple[Any, ...],
        max_errors: int,
        optional: bool,
    ) -> Callable[[F], F]:
        # фильтры хост сам пусть жует мне еще свой mvel писать не хватало
        info = XposedInfo(target, phase, priority, filters, max_errors, optional)
        return lambda function: _add_info(function, info)


class _Java:
    def class_(self, name: str) -> ClassRef:
        return ClassRef(name)

    def class_any(self, *names: str) -> ClassCandidates:
        return ClassCandidates(tuple(names))

    def first_method(self, *methods: MethodRef) -> MethodCandidates:
        return MethodCandidates(tuple(methods))


xposed = _Xposed()
java = _Java()
