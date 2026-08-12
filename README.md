# NoverLib

NoverLib is a typed, batteries-included framework for exteraGram Python plugins. It wraps the
host lifecycle, Telegram event hooks, Xposed hooks, Java reflection, settings, menus, intents,
file handlers, UI, storage, background tasks, testing and the development-server workflow.

The project targets Python 3.11 and exteraGram Plugin SDK `1.4.4.3` through `1.4.5.1`. Newer
capabilities are explicit: a plugin that declares an unavailable feature is rejected during load
instead of continuing in a half-working state.

Status: `0.1.0 preview`. The public surface is typed and tested, but release compatibility is not
promised until `1.0.0`.

## Why it exists

Raw exteraGram plugins are powerful, but a normal feature often repeats the same work:

- register a hook in the correct lifecycle callback;
- translate `HookResult` and `HookStrategy` correctly;
- resolve a Java overload and make it accessible;
- retain per-handler error state;
- clean up tasks and registrations during unload;
- keep Android imports from breaking desktop tests;
- push the plugin through ADB and the development server.

NoverLib moves those mechanics into one contract. Plugin code describes what it handles.

## Quick start

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e C:\path\to\NoverLib
.\.venv\Scripts\nover.exe new my-plugin --id my_plugin --name "My Plugin"
cd my-plugin
nover check
nover bundle
```

The generated plugin is intentionally small:

```python
from noverlib import Event, Header, NoverPlugin, Settings, Switch, on


class PluginSettings(Settings):
    title = Header("My Plugin")
    enabled = Switch("Enable plugin", default=True)


class MyPlugin(NoverPlugin):
    settings_type = PluginSettings

    @on.load
    def load(self, event: Event) -> None:
        self.log("loaded")
```

There is no manual `add_hook()` call. Decorators are discovered once, registrations happen during
load, and the host removes Xposed registrations during unload.

## Main API

```python
from noverlib import (
    NoverPlugin,
    chat,
    files,
    hook_group,
    intent,
    java,
    menu,
    on,
    profile,
    run_if,
    time_limit,
    ui,
    xposed,
)
```

- `on`: lifecycle, app, request, response, update, update-container and outgoing-send hooks.
- `hook_group`, `run_if`, `time_limit`: shared grouping, conditions and performance budgets.
- `java`: lazy class, method, constructor and field references with version fallbacks.
- `xposed`: `before`, `after` and safe `replace` decorators.
- `menu`, `intent`, `files`: declarative host integrations.
- `Settings`: typed descriptors rendered into native ExteraGram settings rows.
- `Client`: account-bound Telegram helpers on SDK `1.4.5+`.
- `StateStore`: JSON state with validation, broken-file backup and grouped writes.
- `TaskGroup`: named `start`, `after` and `every` tasks stopped during plugin unload.
- `ui`: UI-thread, bulletin, clipboard and dialog helpers.
- `PluginHarness`: desktop execution of high-level hooks, menus, intents, files and Xposed callbacks.
- `chat`, `plugin.chat`: per-account chat wallpapers, badges, aliases, header overrides and local
  fake events without direct `ChatActivity` reflection in plugin code.
- `profile`, `plugin.profile`: typed profile actions and persistent local user decorations.

Every runtime handler is isolated from unrelated handlers. It is disabled after three consecutive
errors by default, and a successful call resets its counter. Broken `@on.load` handlers and missing
declared SDK features reject plugin load because continuing would leave partial initialization.

Runtime groups can be paused and resumed without rebuilding registrations. `plugin.status()`
returns one immutable snapshot with handler errors, skips, timing and per-group aggregates for a
settings page, debug report or desktop test.

## Build and phone workflow

`nover bundle` embeds NoverLib into one deterministic `.py` file. The result works with the regular
ExteraGram `write_plugin` development-server command and does not require NoverLib to be installed
on the phone.

```powershell
nover doctor --adb C:\platform-tools\adb.exe
nover dev ping --adb C:\platform-tools\adb.exe
nover dev write --adb C:\platform-tools\adb.exe --reload
```

`nover pack` additionally produces a zip containing the raw plugin and `_vendor/noverlib` tree for
manual or custom multi-file deployment.

## Documentation

- [Русский быстрый старт](docs/ru/quick-start.md)
- [Высокоуровневые хуки](docs/ru/hooks.md)
- [Группы, условия, лимиты и диагностика](docs/ru/control.md)
- [Xposed и reflection](docs/ru/xposed.md)
- [Меню, intents, файлы, настройки и UI](docs/ru/integrations.md)
- [Состояние, задачи и тесты](docs/ru/state-tasks-testing.md)
- [Чаты, профили и локальные события](docs/ru/chat-profile.md)
- [CLI и телефон](docs/ru/cli-device.md)
- [Compatibility](docs/compatibility.md)
- [English API reference](docs/en/api.md)
- [Examples](examples/README.md)

The upstream SDK documentation remains the source of truth for host behavior:
[plugins.exteragram.app/docs](https://plugins.exteragram.app/docs).

## Development

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check src tests examples
.\.venv\Scripts\python.exe -m mypy src/noverlib tests
.\.venv\Scripts\python.exe -m build
```

Licensed under the MIT License.
