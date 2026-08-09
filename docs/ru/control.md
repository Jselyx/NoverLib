# Управление группами и состоянием хуков

Декораторы управления одинаково работают с высокоуровневыми хуками, Xposed callbacks, меню,
intents и обработчиками файлов. Они не меняют контракт события и не требуют ручной регистрации.

```python
from noverlib import hook_group, on, run_if, time_limit


def is_enabled(event) -> bool:
    return event.plugin.settings.enabled


@hook_group("messages")
@run_if(is_enabled)
@time_limit(25, max_slow=3)
@on.update("TL_updateNewMessage")
def new_message(self, event) -> None:
    ...
```

Порядок этих декораторов относительно `@on`, `@xposed`, `@menu`, `@intent` и `@files` не влияет
на результат. Для читаемости рекомендуется сначала указывать группу, затем условие и лимит.

## Группы

`@hook_group(name)` помещает все регистрации функции в одну runtime-группу. Один вызов может
временно остановить связанный набор обработчиков:

```python
plugin.disable_group("messages")
plugin.enable_group("messages")
```

Обе функции возвращают `True`, только если состояние изменилось. Неизвестная группа возвращает
`False`. Пауза группы не стирает индивидуальные ошибки и не включает обработчик, ранее отключённый
за ошибки или превышение времени.

Чтобы явно восстановить и группу, и отключённые обработчики внутри неё:

```python
plugin.enable_group("messages", reset_handlers=True)
```

Имя группы содержит от 1 до 64 букв, цифр, подчёркиваний, точек или дефисов. Точка не может быть
первым или последним символом, две точки подряд запрещены. Обработчики без `@hook_group` входят в
группу `default`.

## Условия запуска

`@run_if(check)` вызывает `check` с тем же объектом, который получил бы обработчик:

- высокоуровневый хук получает `RequestEvent`, `UpdateEvent` или другой тип события;
- Xposed хук получает `Call`;
- интеграция получает `MenuClick`, `IntentEvent` или `FileOpen`.

Если условие возвращает ложное значение, обработчик пропускается. Это увеличивает `skipped`, но
не считается ошибкой и не увеличивает `calls`. Несколько `@run_if` объединяются по правилу AND и
останавливаются на первом ложном результате.

Исключение внутри условия изолируется так же, как исключение самого обработчика. Оно попадает в
диагностику и после `max_errors` последовательных ошибок отключает только этот обработчик.

## Лимит времени

`@time_limit(milliseconds, max_slow=3)` задаёт бюджет одного вызова:

```python
@time_limit(12.5, max_slow=2)
@xposed.after(Target.method("render"))
def render(self, call) -> None:
    ...
```

Лимит не прерывает выполняющийся Python-код. Время измеряется после возврата, поэтому механизм
безопасно обнаруживает регулярно медленный обработчик, но не является таймаутом потока.

После `max_slow` последовательных превышений обработчик отключается. Быстрый вызов сбрасывает
только серию медленных вызовов. Общее число превышений остаётся в `slow_calls`.

## Диагностика

Полный неизменяемый снимок возвращает `plugin.status()`:

```python
snapshot = plugin.status()

for handler in snapshot.handlers:
    plugin.log(
        f"{handler.group}/{handler.name}: calls={handler.calls}, "
        f"errors={handler.errors}, skipped={handler.skipped}, "
        f"last={handler.last_ms:.2f}ms, max={handler.max_ms:.2f}ms"
    )

for group in snapshot.groups:
    plugin.log(
        f"{group.name}: active={group.active_handlers}/{group.handlers}, "
        f"slow={group.slow_calls}, max={group.max_ms:.2f}ms"
    )
```

`PluginStatus.loaded` показывает завершена ли загрузка. `handlers` содержит снимки всех
обработчиков, `groups` содержит агрегаты по группам.

Отдельные части доступны через `handler_status()` и `group_status(name=None)`. Неизвестное имя в
`group_status(name)` возвращает пустой tuple.

`HandlerStatus` содержит имя, вид хука, группу, доступность группы, число вызовов, ошибок и
пропусков, флаг индивидуального отключения, последнюю ошибку, последнее и максимальное время,
число медленных вызовов и заданный лимит.

`HookGroupStatus` содержит доступность группы, общее, активное и отключённое число обработчиков,
суммы вызовов, ошибок, пропусков и превышений, а также максимальное время среди обработчиков.

Полный пример находится в [`examples/control_center.py`](../../examples/control_center.py).
