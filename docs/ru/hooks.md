# Высокоуровневые хуки

Высокоуровневые хуки работают с событиями SDK и не требуют Java reflection. Это основной выбор
для Telegram requests, responses, updates и отправки сообщений.

## Lifecycle и события приложения

```python
from noverlib import AppEvent, Event, NoverPlugin, on


class Plugin(NoverPlugin):
    @on.load
    def load(self, event: Event) -> None:
        self.log("loaded")

    @on.unload
    def unload(self, event: Event) -> None:
        self.log("unloaded")

    @on.start
    def start(self, event: AppEvent) -> None:
        self.log("app started")

    @on.resume
    def resume(self, event: AppEvent) -> None:
        self.log("app returned to foreground")
```

Есть декораторы `on.start`, `on.stop`, `on.pause`, `on.resume` и общий
`@on.app("resume", max_errors=3)`.

Ошибка в `@on.load` отклоняет загрузку плагина. Это намеренно: продолжать после незавершённой
инициализации опаснее, чем показать точную ошибку. Ошибка unload логируется, после чего cleanup
задач всё равно выполняется.

## Request

```python
from noverlib import NoverPlugin, RequestEvent, on


class GhostPlugin(NoverPlugin):
    @on.request("TL_account_updateStatus", priority=100)
    def block_online(self, event: RequestEvent):
        return event.cancel("ghost mode")
```

Несколько точных имён можно передать одному декоратору:

```python
@on.request("TL_messages_setTyping", "TL_messages_setEncryptedTyping")
def block_typing(self, event: RequestEvent):
    return event.cancel()
```

Для семейства имён есть `match_substring=True`:

```python
@on.request("setTyping", match_substring=True)
def block_any_typing(self, event: RequestEvent):
    return event.cancel()
```

Точное совпадение предпочтительнее: оно меньше зависит от случайных похожих классов.

## Response, update, updates и send

```python
from noverlib import (
    NoverPlugin,
    ResponseEvent,
    SendEvent,
    UpdateEvent,
    UpdatesEvent,
    on,
)


class EventsPlugin(NoverPlugin):
    @on.response("TL_messages_getHistory")
    def history(self, event: ResponseEvent):
        if event.error is not None:
            self.log(str(event.error))

    @on.update("TL_updateNewMessage")
    def new_message(self, event: UpdateEvent):
        self.log(str(event.update))

    @on.updates("TL_updates")
    def update_container(self, event: UpdatesEvent):
        self.log(str(event.updates))

    @on.send(priority=50)
    def outgoing(self, event: SendEvent):
        return event.keep()
```

Поля событий:

| Event | Основные поля |
|---|---|
| `RequestEvent` | `name`, `account`, `request` |
| `ResponseEvent` | `name`, `account`, `response`, `error` |
| `UpdateEvent` | `name`, `account`, `update` |
| `UpdatesEvent` | `name`, `account`, `updates` |
| `SendEvent` | `account`, `params` |

## Решения

Обработчик возвращает одно из четырёх решений или `None`:

```python
return event.keep()
return event.cancel("optional diagnostics reason")
return event.change(new_payload)
return event.change_final(new_payload)
```

Те же функции доступны напрямую: `keep()`, `cancel()`, `change(value)` и
`change_final(value)`.

`change` передаёт изменённый payload следующему NoverLib handler. `change_final` меняет payload и
заканчивает цепочку. `cancel` заканчивает цепочку отменой. `None` равен `keep()`.

Возврат случайного `dict`, `bool` или Java-объекта без `change(...)` считается ошибкой контракта.

## Priority и порядок

NoverLib выполняет свои обработчики от большего `priority` к меньшему. Для host-регистрации одного
имени выбирается максимальный priority среди его NoverLib handlers. Изменённое значение передаётся
дальше по внутренней цепочке.

Не полагайся на порядок функций с одинаковым priority. Если порядок важен, задай разные значения.

## Изоляция ошибок

У каждого handler есть отдельный счётчик последовательных ошибок:

```python
@on.update("TL_updateSomething", max_errors=3)
def fragile(self, event: UpdateEvent):
    ...
```

- исключение не ломает соседние runtime handlers;
- после трёх ошибок подряд handler отключается;
- успешный вызов сбрасывает счётчик в ноль;
- отключённый handler можно включить через `plugin.enable_handler("fragile")`.

Диагностика возвращается неизменяемыми снимками:

```python
for status in plugin.handler_status():
    plugin.log(
        f"{status.name}: calls={status.calls}, errors={status.errors}, "
        f"disabled={status.disabled}, last={status.last_error}"
    )
```

Эта модель также применяется к Xposed callbacks, меню, intents, file handlers и повторяющимся
задачам.

Группы обработчиков, условия запуска, лимиты времени и общая диагностика описаны в
[руководстве по управлению хуками](control.md).

## Требования к SDK

Если плагин использует возможность нового SDK, объяви её на классе:

```python
from noverlib import Feature, NoverPlugin


class AccountPlugin(NoverPlugin):
    need_features = (Feature.ACCOUNT_CLIENT,)
```

На SDK `1.4.4.3` этот плагин будет отклонён во время load с `SdkError`, а не загрузится без
рабочего client API.
