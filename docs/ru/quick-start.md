# Быстрый старт

Этот путь рассчитан на человека, который знает базовый Python, но не обязан уже понимать
Chaquopy, Xposed и устройство Telegram-клиента.

## Что понадобится

- Python 3.11 на ПК;
- свежая сборка exteraGram с включённым движком плагинов;
- ADB для быстрой отправки на телефон;
- NoverLib, установленный в виртуальное окружение проекта.

Официальный SDK использует Python 3.11. Документация SDK `1.4.4.3` считает exteraGram `12.5.1+`
базовой версией. Отдельные возможности могут требовать более новую сборку приложения: например,
intent hooks появились в `12.6.4`.

## 1. Установка для разработки

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e C:\Users\you\Desktop\NoverLib
```

Editable-установка нужна только на ПК. На телефон библиотеку можно отправить внутри одного файла,
поэтому публиковать пакет в PyPI для локальной разработки не требуется.

## 2. Новый проект

```powershell
.\.venv\Scripts\nover.exe new hello-plugin `
  --id hello_plugin `
  --name "Hello Plugin" `
  --author "Your Name"
```

Команда создаст:

```text
hello-plugin/
├── hello_plugin.py
├── nover.toml
├── README.md
├── .gitignore
└── tests/
    └── test_plugin.py
```

`__id__` должен иметь длину 2–32 символа, начинаться с латинской буквы и содержать только
латинские буквы, цифры, `_` или `-`. NoverLib проверяет это до создания файлов.

## 3. Metadata

В начале plugin-файла находятся обычные константы:

```python
__id__ = "hello_plugin"
__name__ = "Hello Plugin"
__description__ = "My first plugin"
__author__ = "Your Name"
__version__ = "1.0.0"
__icon__ = "exteraPlugins/1"
__app_version__ = ">=12.5.1"
__sdk_version__ = ">=1.4.4.3"
__requirements__: list[str] = []
```

Не собирай эти значения функциями, f-строками и чтением конфига. Loader ExteraGram извлекает их
через AST до импорта плагина. `nover check` специально ловит динамические значения.

## 4. Первый hook

```python
from noverlib import NoverPlugin, SendEvent, on


class HelloPlugin(NoverPlugin):
    @on.send(priority=10)
    def hello(self, event: SendEvent):
        message = getattr(event.params, "message", "")
        if message == ".hello":
            event.params.message = "Hello from NoverLib"
            return event.change(event.params)
        return event.keep()
```

`@on.send` сам регистрирует `add_on_send_message_hook()` во время load. Возвращаемое решение
говорит host, оставить данные, отменить действие или заменить payload.

## 5. Проверка на ПК

```powershell
nover check
pytest -q
```

`nover check` ничего не импортирует и не исполняет. Он читает `nover.toml`, разбирает plugin-файл
через AST и проверяет metadata, синтаксис и наличие класса `NoverPlugin`.

Для поведенческих тестов используется `PluginHarness`:

```python
from noverlib import PluginHarness
from hello_plugin import HelloPlugin


def test_hello():
    harness = PluginHarness(HelloPlugin)
    harness.load()
    params = type("Params", (), {"message": ".hello"})()

    result = harness.send(params)

    assert result.params.message == "Hello from NoverLib"
```

## 6. Один файл для телефона

```powershell
nover bundle
```

Результат появится в `dist/hello_plugin.py`. В него встроен сжатый runtime NoverLib и маленький
import loader. Файл детерминирован: одинаковый исходный код и версия библиотеки дают одинаковый
результат.

## 7. Отправка через development server

На телефоне включи plugin engine, developer mode и development server. Подключи устройство,
подтверди USB debugging и проверь:

```powershell
nover doctor --adb C:\platform-tools\adb.exe
nover dev ping --adb C:\platform-tools\adb.exe
nover dev write --adb C:\platform-tools\adb.exe --reload
```

CLI сам создаёт `adb forward tcp:42690 tcp:42690`, собирает single-file версию, вызывает
`write_plugin`, а с `--reload` затем вызывает `reload_plugin`.

Если телефон не виден, сначала исправь ADB. Библиотека не может авторизовать USB debugging вместо
пользователя.

## Куда идти дальше

- [Высокоуровневые хуки](hooks.md)
- [Группы, условия, лимиты и диагностика](control.md)
- [Xposed и reflection](xposed.md)
- [Интеграции и UI](integrations.md)
- [Состояние, задачи и тестирование](state-tasks-testing.md)
- [Полный CLI и работа с телефоном](cli-device.md)
