# Меню, intents, файлы, настройки и UI

## Menu items

```python
from noverlib import MenuClick, MenuPlace, NoverPlugin, menu


class Plugin(NoverPlugin):
    @menu.item(
        MenuPlace.MESSAGE,
        "Copy debug id",
        icon="msg_copy",
        priority=10,
    )
    def copy_id(self, event: MenuClick) -> None:
        message = event.get("message")
        self.ui.copy(str(message.getId()))
```

Places:

- `MenuPlace.MESSAGE` — context menu сообщения;
- `MenuPlace.DRAWER` — боковое меню;
- `MenuPlace.MAIN` — главное меню;
- `MenuPlace.CHAT` — actions чата;
- `MenuPlace.PROFILE` — actions профиля.

`MenuClick` реализует `Mapping[str, Any]`: можно использовать `event["activity"]`,
`event.get("message")` и обычный перебор ключей. Точный набор значений задаёт host для выбранного
места.

## Intent hooks

Intent manager доступен в exteraGram `12.6.4+`.

```python
from noverlib import IntentEvent, NoverPlugin, intent


class Plugin(NoverPlugin):
    @intent.before(
        scheme="tg",
        host="nover",
        path="/open/{section}",
        required_query=("id",),
        priority=0,
    )
    def open_link(self, event: IntentEvent) -> bool:
        self.log(f"section={event['section']}, id={event['id']}")
        return event.stop()

    @intent.after(scheme="https", host="t.me")
    def observed_link(self, event: IntentEvent) -> None:
        self.log(str(event.get("path")))
```

Filters:

- `scheme`, `host`, `path`;
- `required_query` — имена обязательных query arguments;
- `action`;
- `allow_flags` или `deny_flags`;
- `mime_type`;
- `categories`;
- `priority`.

Host API исторически называет обязательные query arguments `required_path_args_names`; NoverLib
использует `required_query`, потому что это описывает реальное поведение.

`IntentEvent` содержит весь named context: `intent`, `scheme`, `host`, `path`, `query_args`,
`action`, `flags`, `type`, `categories`, query parameters и path variables. Before handler останавливает
последующие handlers и original Java flow, только если возвращает точно `True`. Для этого есть
`event.stop()`. After handler остановить flow не может.

Нельзя одновременно задавать `allow_flags` и `deny_flags`.

## File handlers

```python
from noverlib import FileOpen, FilePlace, NoverPlugin, files


class Plugin(NoverPlugin):
    @files.open("json", only_places=(FilePlace.CHAT, FilePlace.DOWNLOADS))
    def open_json(self, event: FileOpen) -> None:
        self.log(f"{event.file_name} from {event.place}")
```

`FileOpen` предоставляет `place`, `file`, `file_name`, `message`, `activity`, `parent_fragment` и
`raw`. Вместо `only_places` можно использовать `except_places`, но не оба сразу.

Places: `UNKNOWN`, `CHAT`, `SEARCH`, `SHARED_MEDIA`, `DOWNLOADS`, `ADMIN_LOG`.

Параметр `icon` принимает callback без аргументов, который возвращает Android `Drawable`.

## Typed settings

```python
from noverlib import Divider, EditText, Header, Input, Selector, Settings, Switch, Text


class PluginSettings(Settings):
    general = Header("General")
    enabled = Switch("Enable", default=True, icon="msg_settings")
    mode = Selector("Mode", ("Safe", "Fast"), default=0)
    prefix = Input("Prefix", default="[Nover]")
    template = EditText("Message template", default="{text}", multiline=True, max_length=500)
    reset = Text("Reset", red=True, click="reset_all")
    end = Divider()

    def on_mode_change(self, value: int) -> None:
        self.plugin.log(f"mode={value}")

    def reset_all(self, view) -> None:
        del view
        self.enabled = True
        self.mode = 0
```

Подключение:

```python
class Plugin(NoverPlugin):
    settings_type = PluginSettings

    def some_method(self):
        if self.settings.enabled:
            print(self.settings.prefix)
```

Descriptors читают и записывают native plugin settings. Persisted значения валидируются на
границе: неверный type или index логируется и заменяется default. Неверное новое значение вызывает
`ConfigError`.

Метод `settings.rows()` создаёт native `ui.settings` rows на телефоне и `DesktopRow` на ПК.
`extra_rows()` можно переопределить для native `Custom` или редкого host control.

## Bulletins, clipboard и UI thread

```python
self.ui.info("Working")
self.ui.success("Done")
self.ui.error("Failed", fragment=fragment)
self.ui.copy("text")
self.ui.run(lambda: update_view(), delay_ms=100)
```

Глобальный `ui` и `self.ui` у плагина указывают на один facade. На ПК calls записываются в
`ui.desktop_actions()`, поэтому их можно проверять в тестах.

## Dialogs

```python
self.ui.dialog(context).title("Delete?").message(
    "This cannot be undone"
).positive(
    "Delete", on_delete, red=True
).negative(
    "Cancel"
).cancelable(
    True, outside=False
).show()
```

Есть методы `positive`, `negative`, `neutral`, `items`, `view`, `cancelable`, `blur`,
`on_dismiss` и `on_cancel`. Для обычного подтверждения короче:

```python
self.ui.confirm(context, "Delete?", "Really delete it?", on_delete, dangerous=True)
```

Методы возвращают builder, а `show()` — native result. Не храни Android `Activity` дольше
жизненного цикла экрана.
