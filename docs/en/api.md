# API reference

This reference lists the stable public surface of NoverLib `0.1.0`. Public docstrings are English;
the guided documentation is Russian.

## Plugin base

### `NoverPlugin`

Subclasses ExteraGram `BasePlugin` and owns decorator discovery, registration, dispatch, handler
isolation, typed settings, tasks, UI and cached stores.

Class attributes:

- `need_features: tuple[Feature, ...]`
- `host_info: HostInfo`
- `settings_type: type[Settings]`

Instance methods:

- `account(account: int | None = None) -> Client`
- `state(name="state", defaults=None) -> StateStore`
- `handler_status() -> tuple[HandlerStatus, ...]`
- `enable_handler(name: str) -> bool`

Reserved host callbacks cannot be overridden. Use decorators instead.

## High-level hooks

`on` methods:

- `@on.load`, `@on.unload`
- `@on.start`, `@on.stop`, `@on.pause`, `@on.resume`
- `@on.app(event, max_errors=3)`
- `@on.request(*names, priority=0, match_substring=False, max_errors=3)`
- `@on.response(...)`
- `@on.update(...)`
- `@on.updates(...)`
- `@on.send(priority=0, max_errors=3)`

Events: `Event`, `AppEvent`, `RequestEvent`, `ResponseEvent`, `UpdateEvent`, `UpdatesEvent`,
`SendEvent`.

Decisions: `keep()`, `cancel(reason=None)`, `change(value)`, `change_final(value)`. The same methods
are available on every event.

## Xposed and reflection

`java.class_(qualified_name) -> ClassRef`.

`ClassRef` methods:

- `resolve()`
- `method(name, *argument_types) -> MethodRef`
- `all_methods(name) -> MethodRef`
- `constructor(*argument_types) -> ConstructorRef`
- `all_constructors() -> ConstructorRef`
- `field(name, static=False) -> FieldRef`

Decorators:

- `@xposed.before(target, priority=0, filters=(), max_errors=3)`
- `@xposed.after(...)`
- `@xposed.replace(...)`

`Call` exposes `args`, `this`, `method`, `result`, `set_result(value)` and `skip(result=None)`.
Constructor replacement is rejected. Replacement is fail-open when its Python handler raises.

## Integrations

`@menu.item(place, text, item_id=None, icon=None, subtext=None, condition=None, priority=0,
max_errors=3)` receives `MenuClick`.

`MenuPlace`: `MESSAGE`, `DRAWER`, `MAIN`, `CHAT`, `PROFILE`.

`@intent.before(**filters)` and `@intent.after(**filters)` receive `IntentEvent`. Filters are
`scheme`, `host`, `path`, `required_query`, `priority`, `action`, `allow_flags`, `deny_flags`,
`mime_type`, `categories`, `max_errors`. `IntentEvent.stop()` returns the exact `True` required to
stop before handling.

`@files.open(extension, only_places=(), except_places=(), icon=None, max_errors=3)` receives
`FileOpen`.

`FilePlace`: `UNKNOWN`, `CHAT`, `SEARCH`, `SHARED_MEDIA`, `DOWNLOADS`, `ADMIN_LOG`.

## Settings

Subclass `Settings` and declare descriptors in display order:

- `Header(text)`
- `Divider(text="")`
- `Switch(text, default, key=None, subtext="", icon="", link="")`
- `Selector(text, items, default=0, ...)`
- `Input(text, default="", ...)`
- `EditText(hint, default="", multiline=False, max_length=0, mask="", key=None)`
- `Text(text, subtext="", icon="", accent=False, red=False, click=None, link="")`

Change callback convention: `on_<field>_change(value)`. `Text.click` names a method on the settings
instance. Override `extra_rows()` to append raw host rows.

Methods: `rows()`, `get(name)`, `set(name, value, reload=False)`, `as_dict()`.

## Client

`Client.from_host(account=None)` and `plugin.account(account=None)` require
`Feature.ACCOUNT_CLIENT`.

Methods: `request`, `send`, `send_text`, `send_photo`, `send_document`, `send_video`, `send_audio`,
`edit`, `controller`.

Known controller names: `account`, `messages`, `contacts`, `media_data`, `connections`, `location`,
`notifications`, `storage`, `send`, `files`, `secret_chats`, `downloads`,
`notification_settings`, `notification_center`, `user`.

## UI

Global `ui` and `plugin.ui` expose:

- `run(function, delay_ms=0)`
- `info`, `error`, `success`, `copied`
- `copy(text, show_message=True, fragment=None)`
- `dialog(context, progress_style=0, resources_provider=None) -> Dialog`
- `confirm(...)`
- desktop diagnostics through `desktop_actions()` and `clear_desktop_actions()`.

`Dialog` is chainable: `title`, `message`, `positive`, `negative`, `neutral`, `items`, `view`,
`cancelable`, `blur`, `on_dismiss`, `on_cancel`, `show`, `as_dict`.

## State

`StateStore(owner, name="state", defaults=None, backend=None)` implements
`MutableMapping[str, JsonValue]`.

Methods: `get_typed`, `snapshot`, `replace`, `reset`, `reload`, `save`, `batch`.

Backends: `MemoryBackend`, `FileBackend`, `ExteraFileBackend` and the `StoreBackend` protocol.

## Tasks

`TaskGroup` methods:

- `start(name, function, replace=False, daemon=True)`
- `after(name, delay, function, replace=False, daemon=True)`
- `every(name, seconds, function, run_now=False, max_errors=3, replace=False, daemon=True)`
- `stop`, `stop_all`, `restart`, `remove`, `status`.

`TaskStatus` reports name, kind, running, calls, consecutive errors, disabled and last error.

## Testing

`PluginHarness(plugin_type_or_instance)` methods: `load`, `unload`, `request`, `response`, `update`,
`updates`, `send`, `click_menu`, `open_intent`, `open_file`, `xposed`.

`FakeXposedParam` and `XposedRun` are public for advanced desktop simulations.

## Project tooling

Public functions in `noverlib.project`: `load_project`, `check_project`, `create_project`,
`vendor_project`, `bundle_project`, `pack_project`.

`DevServerClient` methods: `request`, `ping`, `plugins`, `write`, `reload`, `enable`, `disable`,
`remove`. The client supports context-manager cleanup and enforces connection/read timeouts.

## Exceptions

All library exceptions inherit `NoverError` and provide stable `code` plus `details`:

- `ConfigError`
- `SdkError`
- `RegisterError`
- `FindError`
- `HandlerError`
- `StateError`
- `DevServerError`
