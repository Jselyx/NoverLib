# Состояние, задачи и тестирование

## StateStore

`BasePlugin.get_setting()` подходит для значений UI. Для связанных структурированных данных есть
JSON store:

```python
class Plugin(NoverPlugin):
    @on.load
    def load(self, event: Event) -> None:
        state = self.state(defaults={"launches": 0, "seen": []})
        state["launches"] = int(state["launches"]) + 1
```

`self.state(name)` кеширует отдельный `StateStore` для plugin id и имени. На Android данные лежат
под `get_files_dir()/noverlib/<plugin_id>/<name>.json`. Desktop backend использует temp directory.

Несколько изменений можно сохранить одним write:

```python
state = self.state("cache")
with state.batch():
    state["user"] = {"id": 42, "name": "Alice"}
    state["updated_at"] = 123456
```

Основные методы:

- mapping operations: `store[key]`, assignment, `del`, `get`, `update`;
- `snapshot()` — глубокая копия;
- `replace(mapping)` — полная замена;
- `reset()` — defaults;
- `reload()` — повторное чтение backend;
- `save()` — принудительная запись;
- `get_typed(key, type, default)` — проверка типа.

На desktop `FileBackend` пишет во временный файл, вызывает `fsync` и атомарно заменяет target.
Невалидный JSON не затирается молча: raw content сохраняется в `.broken`, store возвращает defaults
и пишет сообщение в plugin log.

Поддерживаются только JSON values. Попытка записать Java object или произвольный Python class
вызывает `StateError` до изменения сохранённых данных.

## Background tasks

У каждого `NoverPlugin` есть `self.tasks`:

```python
self.tasks.start("index", build_index)
self.tasks.after("welcome", 2.0, show_welcome)
self.tasks.every("sync", 60.0, sync, run_now=True, max_errors=3)
```

- `start` запускает один background call;
- `after` запускает один call после cancellable delay;
- `every` повторяет call с fixed delay после завершения предыдущего;
- `stop(name, wait=False)` запрашивает остановку;
- `stop_all()` вызывается автоматически во время plugin unload;
- `restart(name)` перезапускает завершённую или отключённую задачу;
- `remove(name)` удаляет завершённую задачу и её diagnostics;
- `status(name=None)` возвращает `TaskStatus`.

Повторяющаяся task отключается после `max_errors` последовательных исключений. Успешный tick
сбрасывает counter. NoverLib не пытается насильно убить живой Python thread: это создаёт гонки и
повреждение state. Если one-shot function зависла и не завершилась, replace будет отклонён.

Callbacks должны сами уважать lifecycle внешних ресурсов. `stop_event` намеренно не передаётся
скрытым аргументом; для сложной cancellable операции создай свой `threading.Event` и замкни его в
function.

## PluginHarness

```python
from noverlib import PluginHarness

harness = PluginHarness(MyPlugin)
plugin = harness.load()

request_result = harness.request("TL_test", request_object, account=0)
send_result = harness.send(params)
harness.click_menu(item_id="debug", context={"activity": activity})
harness.open_intent(scheme="tg", host="nover", id="42")
harness.open_file("json", file_name="config.json")

harness.unload()
```

Harness использует desktop host fake и не импортирует Android modules. Он умеет:

- request, response, update, updates и send;
- menu callbacks по `item_id` или text;
- intent callback по index;
- file callback по extension;
- Xposed before/after/replace callback с optional original function.

Пример Xposed:

```python
run = harness.xposed(
    index=0,
    args=(5,),
    original=lambda param: param.args[0] * 2,
)

assert run.result == 10
assert run.original_called
```

Harness проверяет Python contract, chaining и error isolation. Он не является Android emulator:
Java class resolution, native Xposed filters, Telegram controllers и UI нужно smoke-test на
поддерживаемой сборке exteraGram.

## Error assertions

```python
for _ in range(3):
    harness.update("TL_broken", object())

status = plugin.handler_status()[0]
assert status.disabled
assert status.errors == 3

assert plugin.enable_handler(status.name)
```

Снимок `HandlerStatus` не содержит callable или mutable internal state, поэтому тест не может
случайно изменить dispatcher.
