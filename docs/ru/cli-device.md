# CLI и телефон

CLI устанавливается entry point `nover` вместе с пакетом.

```powershell
nover --version
nover --help
```

## new

```powershell
nover new my-plugin --id my_plugin --name "My Plugin" --author "@username"
```

Если `--id` не передан, он строится из имени директории. `--name` по умолчанию строится из id.
Команда не перезаписывает непустую директорию.

## check

```powershell
nover check
nover check C:\projects\my-plugin
```

Проверяются:

- наличие и типы `[plugin]`/`[build]` в `nover.toml`;
- границы путей: entry, vendor и dist не могут выйти из project root;
- синтаксис plugin-файла;
- статические `__id__`, `__name__` и остальные metadata;
- совпадение id с config;
- строковый список `__requirements__`;
- наличие класса, наследующего `NoverPlugin`;
- app и SDK version declarations.

Плагин не импортируется и не исполняется.

## vendor

```powershell
nover vendor
```

Текущая версия NoverLib копируется в `_vendor/noverlib`. Замена выполняется через staging
directory; при ошибке старая копия возвращается. Bytecode и `__pycache__` не копируются.

Этот режим подходит для custom multi-file deployment и чтения полного runtime рядом с plugin.

## bundle

```powershell
nover bundle
```

Создаётся `dist/<plugin_id>.py`. Source modules NoverLib сериализуются, сжимаются zlib, кодируются
base85 и загружаются через локальный `MetaPathFinder`. Встроенный runtime регистрируется только если
`noverlib` ещё не импортирован.

Metadata исходного плагина остаётся plain AST literals, поэтому обычный ExteraGram loader видит
его как single-file plugin. Bundle по умолчанию используется `nover dev write`.

## pack

```powershell
nover pack
nover pack --no-vendor
```

Создаётся детерминированный `dist/<id>-<version>.zip`. По умолчанию он содержит raw entry и
`_vendor/noverlib`. Zip нужен для ручного извлечения, архива релиза или собственного multi-file
installer; regular development server принимает полный source, а не zip.

## doctor

```powershell
nover doctor --adb C:\platform-tools\adb.exe
```

Doctor показывает Python, NoverLib, состояние текущего проекта, путь ADB и все device states.
ADB ищется в таком порядке:

1. `--adb`;
2. environment variable `NOVER_ADB`;
3. `adb` в `PATH`;
4. `C:\platform-tools\adb.exe`.

`unauthorized` считается ошибкой. Разблокируй телефон и подтверди USB debugging fingerprint.

## Development server

Официальный server слушает loopback телефона `127.0.0.1:42690`. CLI перед каждым dev command по
умолчанию выполняет:

```text
adb forward tcp:42690 tcp:42690
```

Проверка:

```powershell
nover dev ping --adb C:\platform-tools\adb.exe
nover dev list --adb C:\platform-tools\adb.exe
```

Установка или обновление текущего проекта:

```powershell
nover dev write --adb C:\platform-tools\adb.exe --reload
```

По умолчанию `write` сначала вызывает `bundle`, затем отправляет полный source командой
`write_plugin`. `--raw` отправляет исходный entry без embedded runtime.

Остальные команды:

```powershell
nover dev reload . --adb C:\platform-tools\adb.exe
nover dev enable . --adb C:\platform-tools\adb.exe
nover dev disable . --adb C:\platform-tools\adb.exe
nover dev remove . --adb C:\platform-tools\adb.exe
```

Для операции вне project directory передай `--plugin-id`:

```powershell
nover dev reload --plugin-id my_plugin --adb C:\platform-tools\adb.exe
```

При нескольких устройствах передай `--serial`. Если port forwarding уже настроен вручную,
используй `--no-forward`. Host, local port и timeout меняются через `--host`, `--port`, `--timeout`.

## Типовые ошибки

`devices: none`: кабель, режим USB, драйвер или debugging authorization не готовы.

`adb forward failed`: выбрано несколько устройств без `--serial`, device offline либо локальный
port занят.

`could not connect`: development mode/server выключен в exteraGram или forwarding смотрит не на то
устройство.

`development server rejected 'write_plugin'`: CLI показывает полный server error. Сначала запусти
`nover check`, затем проверь app/SDK versions и traceback loader.

`ping` работает, а plugin import нет: проверь, что отправляешь bundle, либо что `_vendor` реально
доступен на телефоне. Для обычного single-file workflow не используй `--raw`.

## Безопасность

Development server умеет переписывать, включать, выключать и удалять plugin code. Держи его
включённым только во время разработки. NoverLib применяет socket timeout, уникальные request ids,
лимит размера ответа и сверяет id ответа с запросом.
