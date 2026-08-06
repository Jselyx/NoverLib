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
class MethodRef:
    """One reflected method or every overload with the same name."""

    owner: ClassRef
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
class ConstructorRef:
    """One reflected constructor or every constructor on a class."""

    owner: ClassRef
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

    owner: ClassRef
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
    target: MethodRef | ConstructorRef
    phase: XposedPhase
    priority: int = 0
    filters: tuple[Any, ...] = field(default_factory=tuple)
    max_errors: int = 3

    def __post_init__(self) -> None:
        if self.max_errors < 1:
            raise ValueError("max_errors must be at least 1")
        if self.phase is XposedPhase.REPLACE and isinstance(self.target, ConstructorRef):
            # replace конструктора не будет он еще не родился куда результат пихать
            raise ValueError("constructors cannot be replaced; use before or after")


@dataclass(slots=True)
class Call:
    """Friendly wrapper around XC_MethodHook.MethodHookParam."""

    plugin: Any
    target: MethodRef | ConstructorRef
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
        target: MethodRef | ConstructorRef,
        *,
        priority: int = 0,
        filters: tuple[Any, ...] = (),
        max_errors: int = 3,
    ) -> Callable[[F], F]:
        return self._decorate(target, XposedPhase.BEFORE, priority, filters, max_errors)

    def after(
        self,
        target: MethodRef | ConstructorRef,
        *,
        priority: int = 0,
        filters: tuple[Any, ...] = (),
        max_errors: int = 3,
    ) -> Callable[[F], F]:
        return self._decorate(target, XposedPhase.AFTER, priority, filters, max_errors)

    def replace(
        self,
        target: MethodRef | ConstructorRef,
        *,
        priority: int = 0,
        filters: tuple[Any, ...] = (),
        max_errors: int = 3,
    ) -> Callable[[F], F]:
        return self._decorate(target, XposedPhase.REPLACE, priority, filters, max_errors)

    @staticmethod
    def _decorate(
        target: MethodRef | ConstructorRef,
        phase: XposedPhase,
        priority: int,
        filters: tuple[Any, ...],
        max_errors: int,
    ) -> Callable[[F], F]:
        # фильтры хост сам пусть жует мне еще свой mvel писать не хватало
        info = XposedInfo(target, phase, priority, filters, max_errors)
        return lambda function: _add_info(function, info)


class _Java:
    def class_(self, name: str) -> ClassRef:
        return ClassRef(name)


xposed = _Xposed()
java = _Java()
