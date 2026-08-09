# Xposed и reflection

Xposed hooks нужны, когда высокоуровневого события SDK нет: изменить аргумент Java-метода,
прочитать private field, заменить результат или перехватить constructor.

Это сильный, но более хрупкий слой. Имена и сигнатуры Telegram-классов могут меняться между
версиями приложения. Сначала ищи высокоуровневый hook, затем используй Xposed.

## Ленивые ссылки на классы

```python
from noverlib import java

ActionBar = java.class_("org.telegram.ui.ActionBar.ActionBar")
CharSequence = "java.lang.CharSequence"

set_title = ActionBar.method("setTitle", CharSequence)
all_set_title = ActionBar.all_methods("setTitle")
constructor = ActionBar.constructor("android.content.Context")
all_constructors = ActionBar.all_constructors()
title_field = ActionBar.field("title")
static_field = ActionBar.field("someStaticValue", static=True)
```

Создание `ClassRef`, `MethodRef`, `ConstructorRef` и `FieldRef` ничего не ищет в Java. Разрешение
происходит во время plugin load. Благодаря этому модуль импортируется на ПК и даёт точную ошибку
при регистрации на телефоне.

Поддерживаются primitive names: `boolean`, `byte`, `char`, `short`, `int`, `long`, `float` и
`double`.

## Запасные цели для разных версий

Если класс только переезжал между пакетами, перечисли его известные имена:

```python
ActionBar = java.class_any(
    "org.telegram.ui.ActionBar.ActionBar",
    "org.telegram.ui.Components.ActionBar",
)
```

`class_any` лениво проверяет имена по порядку и возвращает первый существующий класс. Дубликаты
удаляются с сохранением порядка.

Для переименованного метода или изменённой сигнатуры используй `first_method`:

```python
set_title = java.first_method(
    ActionBar.method("setTitle", "java.lang.CharSequence"),
    ActionBar.method("setTitle", "java.lang.String"),
    ActionBar.method("setActionBarTitle", "java.lang.CharSequence"),
)
```

Каждый кандидат должен быть точным `MethodRef`. `all_methods(...)` здесь запрещён, потому что он
не задаёт одну проверяемую сигнатуру.

Если между версиями менялся и класс, и метод, перечисли полные пары:

```python
NewTarget = java.class_("example.new.Target")
OldTarget = java.class_("example.old.Target")

run = java.first_method(
    NewTarget.method("run", "int"),
    OldTarget.method("start", "int"),
)
```

Это отличается от `class_any`: существование первого класса ещё не гарантирует существование
нужного метода в нём. `first_method` проверяет всю пару класс, имя и сигнатура.

Если ни один вариант не найден, `FindError.details` содержит все проверенные цели и ошибки. Хук
не регистрируется вместо случайного подключения к похожему overload.

## Before hook

```python
from noverlib import Call, NoverPlugin, java, xposed

Target = java.class_("example.Target")
set_value = Target.method("setValue", "int")


class Plugin(NoverPlugin):
    @xposed.before(set_value, priority=20)
    def clamp_value(self, call: Call) -> None:
        call.args[0] = max(0, min(100, call.args[0]))
```

`call.args` — изменяемый массив аргументов. `call.this` содержит объект вызова или `None` для
static method. `call.method` содержит reflected member.

Чтобы пропустить original method:

```python
@xposed.before(Target.method("isAllowed"))
def allow(self, call: Call) -> None:
    call.skip(True)
```

`skip(value)` вызывает `param.setResult(value)`.

## After hook

```python
@xposed.after(Target.method("getTitle"))
def decorate_title(self, call: Call) -> None:
    call.set_result(f"[Nover] {call.result}")
```

В after-фазе `call.result` читает результат original method.

## Safe replace

```python
@xposed.replace(Target.method("calculate", "int"))
def calculate(self, call: Call) -> int:
    return call.args[0] * 2
```

NoverLib реализует replace как before callback. Результат устанавливается только после успешного
возврата Python-функции. Если функция выбросила исключение, `setResult` не вызывается и original
Java method продолжает выполнение. Это fail-open поведение не превращает временную ошибку Python в
поломку базовой функции приложения.

Constructors нельзя заменить; для них доступны before и after.

## Все overloads

```python
@xposed.before(Target.all_methods("setText"))
def any_set_text(self, call: Call) -> None:
    self.log(str(call.args))


@xposed.after(Target.all_constructors())
def created(self, call: Call) -> None:
    self.log(str(call.this))
```

Точный overload предпочтительнее. `all_methods` нужен, если все варианты действительно имеют один
контракт или сигнатуры часто меняются.

## Filters

Параметр `filters` принимает native объекты `base_plugin.HookFilter`:

```python
from base_plugin import HookFilter


@xposed.before(
    Target.all_methods("setValue"),
    filters=(HookFilter.ArgumentNotNull(0),),
)
def non_null(self, call: Call) -> None:
    ...
```

Фильтрация выполняется host до Python callback. NoverLib намеренно не копирует весь язык MVEL и
все native filter constructors; объекты передаются без потери возможностей.

## Private fields

```python
value = title_field.get(instance)
title_field.set("new title", instance)

static_value = static_field.get()
static_field.set(42)
```

Для instance field объект обязателен. Ошибка поиска класса, метода, constructor или field
оборачивается в `FindError` с именем target и сигнатурой.

## Изоляция и диагностика

`@xposed.before`, `after` и `replace` принимают `max_errors`. Счётчик принадлежит конкретному
decorated handler. После трёх последовательных ошибок handler отключается, остальные hooks
остаются активными.

```python
@xposed.after(Target.method("value"), max_errors=5)
def optional_probe(self, call: Call) -> None:
    ...
```

Повторное включение: `plugin.enable_handler("optional_probe")`.

## Desktop test

```python
run = harness.xposed(
    args=(5,),
    original=lambda param: param.args[0] * 2,
)

assert run.result == 10
assert run.original_called is True
```

`PluginHarness` не эмулирует Java reflection и native filters. Он проверяет callback contract,
изменение аргументов, skip/result и error isolation. Настоящую сигнатуру target всё равно нужно
проверить на поддерживаемых сборках приложения.
