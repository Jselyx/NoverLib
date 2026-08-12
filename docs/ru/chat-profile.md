# Чаты, профили и локальные события

`plugin.chat` и `plugin.profile` дают плагину стабильный API поверх изменчивых экранов Telegram.
Настройки чата разделены по паре `account + dialog_id`, а настройки человека по паре
`account + user_id`.

## Получение привязанного объекта

```python
chat_handle = self.chat.at(account=0, dialog_id=123456)
group_handle = self.chat.at(account=0, dialog_id=-1001234567890)
person = self.profile.at(account=0, user_id=123456)
```

Положительный `dialog_id` обозначает личный диалог. Отрицательный идентификатор обозначает группу
или канал. Не используйте выбранный сейчас аккаунт как неявное значение: одинаковый Telegram ID на
двух аккаунтах имеет два независимых профиля.

## Оформление чата

```python
handle = self.chat.at(0, -1001234567890)

handle.set_wallpaper(
    "/storage/emulated/0/Pictures/chat.jpg",
    dim=0.25,
    blur=8,
    overlay_color="#30206080",
    scale="crop",
)
handle.set_badge(
    user_id=777000,
    text="важный",
    text_color="#FFFFFF",
    background_color="#6C5CE7",
    border_color="#A29BFE",
)
handle.set_alias(777000, "Локальное имя")
handle.set_self_name_color("#55EFC4")
handle.set_header(title="Локальный заголовок", subtitle="виден только здесь")
```

Цвет можно передать как Android ARGB `int`, `#RRGGBB` или `#AARRGGBB`. Режим обоев принимает
`crop`, `fit` или `stretch`. Для удаления существуют симметричные методы `clear_wallpaper`,
`remove_badge`, `remove_alias`, `clear_self_name_color` и `clear_header`.

Клеймо сообщения не заменяет системную роль Telegram. Библиотека сначала резервирует ширину роли,
затем сокращает свое клеймо и скрывает его, если места все равно не хватает.

## Локальные события

```python
message = handle.fake_message(
    "Это сообщение существует только в открытом интерфейсе",
    from_user_id=777000,
    ttl=30,
)
service = handle.fake_service("Локальное сервисное событие")
call = handle.fake_call(
    from_user_id=777000,
    state="missed",
    video=False,
    duration=0,
)

handle.fake_typing(777000, action="typing", ttl=5)
handle.fake_presence(777000, online=True, text="локально в сети", ttl=10)
handle.fake_read_state(message_id=42, read=True, delivered=True, ttl=10)

handle.remove_fake(message.id)
handle.clear_fakes()
```

Допустимые состояния звонка: `ringing`, `missed`, `declined`, `ended`. Локальным сообщениям
выделяются отрицательные ID. Они не передаются в `SendMessagesHelper`, не записываются в
`MessagesStorage`, не отправляются в сеть и не переживают выгрузку плагина или закрытие чата.
`ttl` задается в секундах. Без `ttl` событие живет до явного удаления, закрытия чата или выгрузки.

Если добавление успело изменить несколько внутренних контейнеров Telegram и затем упало,
библиотека выполняет полный откат в обратном порядке.

## Декораторы чата

```python
from noverlib import ChatAction, ChatCellEvent, ChatFakeEvent, ChatOpen, chat


@chat.action("Действие чата", item_id="my_chat_action")
def chat_action(self, event: ChatAction) -> None:
    assert event.handle is not None
    event.handle.set_header(subtitle="готово")


@chat.message_action("Действие сообщения", item_id="my_message_action")
def message_action(self, event: ChatAction) -> None:
    print(event.message, event.user_id, event.dialog_id)


@chat.on_open
def opened(self, event: ChatOpen) -> None:
    print(event.context, event.handle)


@chat.on_close
def closed(self, event: ChatOpen) -> None:
    pass


@chat.on_cell
def cell_bound(self, event: ChatCellEvent) -> None:
    print(event.cell, event.author_id, event.outgoing)


@chat.on_fake
def fake_changed(self, event: ChatFakeEvent) -> None:
    print(event.action, event.fake)
```

`ChatAction` уже содержит `account`, `dialog_id`, `user_id`, `user`, `group`, `fragment`,
`message` и привязанный `handle`. Исходный словарь хоста остается доступен через интерфейс
`Mapping`.

## Оформление профиля

```python
person = self.profile.at(0, 777000)
person.set_badge("локальная метка", background_color="#E17055")
person.set_name_color("#FDCB6E")
person.set_note("Заметка для логики плагина")
person.set_local_status("свой статус")
person.set_header_color("#2D3436")
```

Заметка не рисуется автоматически и предназначена для логики плагина. Клеймо, имя, статус и цвет
шапки временно применяются в `ProfileActivity`, а исходные значения восстанавливаются при закрытии
или ошибке. Для меню профиля используйте `@profile.action`; для жизненного цикла доступны
`@profile.on_open` и `@profile.on_close`.

## Возможности и изоляция ошибок

```python
from noverlib import ChatFeature

handle.require(ChatFeature.BADGES, ChatFeature.HEADER)

for status in self.chat.capabilities():
    self.log(
        f"{status.feature}: available={status.available} "
        f"enabled={status.enabled} reason={status.reason}"
    )
```

`require` нужен только когда без возможности плагин не имеет смысла. В остальных случаях проверяйте
`capabilities()` и оставляйте функцию необязательной. Не найденный класс или метод выключает только
связанную возможность. Три последовательные ошибки во время работы также изолируют только это
направление. Успешный вызов сбрасывает последовательный счетчик ошибок.

На обычном Python без Android все экранные возможности отмечены недоступными, но профили,
сериализация, события и модели фейков остаются тестируемыми через `PluginHarness`.

## Desktop-тест

```python
harness = PluginHarness(MyPlugin).load()
handle = harness.chat(0, 123)
handle.set_badge(777000, "тест")

harness.click_chat_action(
    account=0,
    dialog_id=123,
    item_id="my_chat_action",
    user=object(),
    fragment=object(),
)
```

Также доступны `harness.profile(...)` и `harness.click_profile_action(...)`.

## Записка с места преступления

ну крч если ты реально дочитал до сюда то сори братан. `chat.py` я собирал где-то после
38 часов без сна, в какой-то момент private поля уже сами начали со мной разговаривать и я
им отвечал. код рабочий, тесты зеленые, но если увидиш там хуеверт из четырех откатов подряд
просто знай я тоже его увидел и почему-то решил что ДА НОРМАЛЬНО ПОЕХАЛИ ДАЛЬШЕ
