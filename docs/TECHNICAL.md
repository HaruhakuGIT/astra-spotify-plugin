# Техническая документация

Внутреннее устройство плагина Music Control для Астры. Пользовательская инструкция —
в [`../README.md`](../README.md).

---

## 1. Обзор

Плагин — это Python-процесс под управлением `astra-plugin-sdk`. Он не хранит музыку
и не работает со звуком: все команды уходят в официальный
[Spotify Web API](https://developer.spotify.com/documentation/web-api), а звук
воспроизводит уже запущенный клиент Spotify.

- **Платформа:** Windows (токены шифруются Windows DPAPI).
- **Python:** 3.12.
- **SDK:** `astra-plugin-sdk>=0.6,<0.7`.
- **Зависимости:** `requests`.
- **Capabilities:** `tools`.
- **Permissions:** нет.

---

## 2. Структура

```
src/
  main.py                     сборка Plugin из миксинов
  spotify_control/
    settings.py               типизированный доступ к [config]
    auth.py                   PKCE, loopback, обмен кода, refresh
    storage.py                DPAPI, ACL, атомарная запись
    tokens.py                 общий кэш токенов и lock на refresh
    errors.py                 HTTP-статусы -> PluginError
    client.py                 HTTP-клиент и эндпоинты Spotify
    launcher.py               поиск и запуск локального Spotify
    models.py                 нормализация ответов
    tools/
      base.py                 общий клиент, to_thread, валидация аргументов
      service.py              вход, статус, выход
      playback.py             управление плеером
      devices.py              устройства и очередь
      search.py               поиск
      playlists.py            плейлисты
      library.py              лайки и библиотека
tests/                        unittest, 98 проверок
pyproject.toml                конфиг ruff
```

`Plugin.__init__` из SDK собирает инструменты по `@tool` при создании объекта,
поэтому `main.py` только перечисляет миксины.

---

## 3. Авторизация

Схема: **OAuth 2.0 Authorization Code + PKCE**, public client. Client secret
не используется и нигде не хранится.

### Поток входа

1. `spotify_login` генерирует `code_verifier` (64 случайных байта) и
   `code_challenge` (S256), а также `state`.
2. Запускается loopback-сервер на хосте и порте из `redirect_uri`
   (по умолчанию `127.0.0.1:8888`, путь `/callback`).
3. **После** успешного bind открывается браузер с URL авторизации.
4. Сервер принимает redirect, проверяется `state`.
5. `code` обменивается на токены.
6. Если порт занят или браузер не вернул ответ, плагин возвращает URL и просит
   передать полный redirect-адрес в `spotify_login_finish`.

### Scopes

```
user-read-playback-state
user-modify-playback-state
playlist-read-private
playlist-read-collaborative
playlist-modify-private
playlist-modify-public
user-library-read
user-library-modify
user-read-private
```

---

## 4. Используемые эндпоинты

| Действие | Метод и путь |
|---|---|
| Профиль | `GET /me` |
| Состояние плеера | `GET /me/player` |
| Устройства | `GET /me/player/devices` |
| Перевести устройство | `PUT /me/player` |
| Играть / продолжить | `PUT /me/player/play` |
| Пауза | `PUT /me/player/pause` |
| Следующий / предыдущий | `POST /me/player/next`, `POST /me/player/previous` |
| Перемотка | `PUT /me/player/seek` |
| Громкость | `PUT /me/player/volume` |
| Шаффл | `PUT /me/player/shuffle` |
| Повтор | `PUT /me/player/repeat` |
| Очередь | `GET /me/player/queue`, `POST /me/player/queue` |
| Поиск | `GET /search` |
| Мои плейлисты | `GET /me/playlists` |
| Создать плейлист | `POST /me/playlists` |
| Изменить плейлист | `PUT /playlists/{id}` |
| Треки плейлиста | `GET /playlists/{id}/items` |
| Добавить треки | `POST /playlists/{id}/items` |
| Убрать треки | `DELETE /playlists/{id}/items` |
| Порядок треков | `PUT /playlists/{id}/items` |
| Лайк / снять лайк | `PUT /me/library`, `DELETE /me/library` |
| Проверить лайк | `GET /me/library/contains` |
| Сохранённые треки | `GET /me/tracks` |
| Сохранённые альбомы | `GET /me/albums` |

Важно: в ответах `/playlists/{id}/items` объект лежит в поле **`item`**;
устаревшее поле `track` читается только как fallback. Библиотека принимает
**полные URI** (`spotify:track:...`), а не голые id.

---

## 5. Хранилище токенов

### Расположение

```
%LOCALAPPDATA%\astra-spotify-control\tokens.bin
```

Файл намеренно лежит вне папки плагина и вне `Roaming`: так он не попадает
в экспорт `.astraplugin`, в git, в доменный профиль и в OneDrive.

### Формат

Внутри зашифрованного блоба — версионированный JSON:

```json
{
  "v": 1,
  "access_token": "...",
  "refresh_token": "...",
  "expires_at": 1760000000.0,
  "scopes": ["user-read-private"]
}
```

### Защита

1. **Windows DPAPI** (`CryptProtectData` / `CryptUnprotectData` через `ctypes`)
   с флагом `CRYPTPROTECT_UI_FORBIDDEN`.
2. **Entropy плагина** `astra-spotify-control/v1`: без неё чужое приложение
   под тем же пользователем не расшифрует файл простым вызовом DPAPI.
3. **ACL:** после записи `icacls` снимает наследование и оставляет только
   текущего пользователя Windows.
4. **Атомарная запись:** данные пишутся во временный файл, затем `os.replace`.
5. **Обнуление при выходе:** файл перезаписывается нулями и удаляется.

### Модель угроз

| Угроза | Закрыта |
|---|---|
| Файл скопирован на другой ПК или открыт под другим пользователем | да |
| Файл попал в бэкап или облачную синхронизацию | да |
| Файл случайно ушёл в архив или переписку | да |
| Другое приложение под тем же пользователем вызывает DPAPI | да, нужен salt плагина |
| Вредоносный процесс под той же учётной записью | **нет** |

Последний пункт — честное ограничение любого локального хранилища: процесс
с правами пользователя может прочитать токен и другими способами, включая
браузер. Защита рассчитана на кражу файла, а не на живой зловред.

### Ротация refresh-токена

Spotify может вернуть новый `refresh_token` при обновлении. Он сохраняется
сразу же. Все запросы процесса используют один `TokenManager`, а lock
удерживается на время load → refresh → save, чтобы два параллельных вызова
не инвалидировали токен друг друга.

---

## 6. Обработка ошибок

`client.request()` переводит HTTP-ответы в исключения SDK:

| Код / причина | Исключение | Сообщение |
|---|---|---|
| 401 | `Unauthorized` | «Нужно войти в Spotify заново» |
| 403 `PREMIUM_REQUIRED` | `BadArguments` | «Это действие требует Premium» |
| 403 `NO_ACTIVE_DEVICE` / `No active device` | `BadArguments` | «Spotify не запущен — открой приложение» |
| 403 другое | `BadArguments` | «Spotify отказал в этом действии» |
| 404 `NO_ACTIVE_DEVICE` / `No active device` | `BadArguments` | «Spotify не запущен — открой приложение» |
| 404 другое | `NotFound` | «Не нашла такой плейлист, трек или устройство» |
| 429 | `RateLimited` | «Слишком много запросов к Spotify» + `retry_after` |
| 5xx | `Unavailable` | «Spotify не отвечает» |
| Нет `client_id` | `NotConfigured` | «Впиши Client ID в настройках плагина» |

### Повторы

- **401:** один принудительный refresh и один повтор запроса.
- **429:** пауза по `Retry-After` (0.5–5 с) и один повтор.
- **5xx:** пауза 1 с и один повтор.
- **`403`/`404 NO_ACTIVE_DEVICE`:** для `play` и `playlist_play` — автозапуск
  устройства и один повтор команды.
- **Таймаут:** 10 с на запрос.

### Батчи

- плейлисты: по 100 URI за запрос, `position` сдвигается на размер батча;
- библиотека: API принимает до 40 URI, но плагин вызывает её по одному URI.

### Выбор устройства

`configured_device()` сначала использует `device_id`, затем точное или частичное
совпадение с `device_name`. Если ничего не задано или имя не найдено,
включается автоопределение:

1. устройство, имя которого совпадает с `socket.gethostname()`;
2. имя содержит имя Windows;
3. единственный или первый `Computer` (активный приоритетнее);
4. активное устройство;
5. единственное доступное устройство — только если автозапуск выключен.

Пятый пункт не срабатывает при включённом `auto_launch_spotify`: одинокий
телефон или колонка не должны молча заменять локальный компьютер, иначе
автозапуск не сработает, а музыка уйдёт на чужое устройство. Явно заданные
`device_name` или `device_id` по-прежнему имеют приоритет.

Устройства с `restricted` пропускаются: перевести на них звук нельзя.

### Автозапуск Spotify

`launcher.py` нужен потому, что Web API не умеет открывать закрытый клиент.
Запуск включается только для команд, начинающих воспроизведение (`play`,
`playlist_play`), и только если `auto_launch_spotify` включён.

Порядок поиска установки:

1. `spotify_path` из настроек (файл или папка);
2. протокол `spotify:` в `HKCU`/`HKLM\Software\Classes`;
3. известные пути: `%APPDATA%\Spotify`, `%LOCALAPPDATA%\...\WindowsApps`,
   `%LOCALAPPDATA%\Programs\Spotify`, `%PROGRAMFILES%\Spotify`;
4. пакет Microsoft Store (`SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify`).

Запуск идёт отдельным процессом с `DETACHED_PROCESS` (для exe — с
`--minimized`). После этого плагин опрашивает `/me/player/devices` раз в 1.5 с
до `launch_timeout_secs`; появившееся устройство выбирается тем же
`configured_device()` и получает `PUT /me/player` с `play=false`.

Для Microsoft Store-версии нижняя граница ожидания — 60 с: её холодный старт
занимает около 40 с, и меньшее значение обрывало бы загрузку.

`204` от перевода не считается успехом: Spotify отвечает им и для устройства,
которое уже исчезло. Поэтому `_transfer_to()` ждёт до 6 с, пока выбранный
device не станет активным в `GET /me/player`, и только тогда возвращает `true`.
Если перевод не «прилип», `ensure_device()` всё равно запускает клиент.
Плеерные команды дополнительно повторяются при `403`/`404`
`NO_ACTIVE_DEVICE`, так что первый же запрос после закрытия Spotify не
требует второго «включи музыку».

Защита от циклов: глобальный `RLock`, кэш проверки процесса на 3 с и кулдаун
запуска 60 с. Если Spotify уже запущен, повторного запуска нет — плагин только
ждёт устройство. Активное стороннее устройство (телефон, колонка) не
перехватывается: `ensure_device()` выходит раньше.

### Определение Premium

В 2026 Spotify перестал возвращать `product` в `GET /me`, поэтому прежняя
проверка `me["product"] == "premium"` всегда давала `false`. Теперь
`SpotifyClient.premium()`:

1. использует `product`, если он всё-таки пришёл;
2. иначе делает беззвучную проверку: читает текущую громкость активного
   устройства и выставляет её же через `PUT /me/player/volume`;
3. `204` — Premium есть, `403 PREMIUM_REQUIRED` — Premium нет;
4. если активного устройства нет, возвращает `None` («не удалось определить»),
   а не ложный `false`.

Результат кешируется на 2 минуты с привязкой к id аккаунта.

---

## 7. Настройки (`[config]`)

| Ключ | Тип | По умолчанию | Смысл |
|---|---|---|---|
| `client_id` | string | — (обязателен) | Client ID приложения Spotify |
| `redirect_uri` | string | `http://127.0.0.1:8888/callback` | адрес возврата при входе |
| `device_name` | string | — (авто) | имя для поиска; пусто — автоопределение |
| `device_id` | string | — (авто) | точный id; пусто — автоопределение |
| `default_playlist_id` | string | — | плейлист для «добавить текущий трек» |
| `default_volume` | integer | — | громкость 0–100 при старте |
| `default_shuffle` | boolean | `false` | включать шаффл при старте |
| `default_repeat` | enum | — | `off`, `track`, `context` |
| `auto_transfer` | boolean | `true` | переводить звук на устройство, если ничего не активно |
| `auto_launch_spotify` | boolean | `true` | запускать Spotify, если он выключен |
| `spotify_path` | string | — (авто) | путь к `Spotify.exe` или его папке |
| `launch_timeout_secs` | integer | `60` | сколько ждать появления устройства, 5–90 |
| `market` | string | — | код страны для поиска |
| `search_limit` | integer | `10` | лимит результатов поиска, 1–50 |
| `playlist_public_default` | boolean | `false` | видимость новых плейлистов |
| `login_timeout_secs` | integer | `90` | таймаут ожидания redirect, 30–300 |

`Settings` не доверяет типам из UI: числа и флаги приводятся безопасно,
а пустые значения трактуются как «не задано».

---

## 8. Разработка

### Запуск тестов

```powershell
$env:PYTHONPATH="src"; python -m unittest discover -s tests -v
```

Тесты не ходят в Spotify: HTTP и refresh подменяются, DPAPI-тесты работают
с временным файлом.

### Линтер

```powershell
ruff check src tests
```

Конфиг — в `pyproject.toml`. `UP045` отключён намеренно: SDK строит JSON-схему
из `typing.Optional`, а PEP 604 (`X | None`) он не распознаёт.

### Как добавить инструмент

1. Добавь метод с `@tool("описание по-русски")` в подходящий миксин
   `spotify_control/tools/`.
2. Типы аргументов — простые (`str`, `int`, `bool`, `list[str]`) или
   `Optional[...]`.
3. Приведи вход через `to_int` / `as_text` / `as_uris` из `tools/base.py`.
4. Вызови клиент через `await self._run(lambda api: api.method(...))`.
5. Добавь тест в `tests/`.

### Ограничения реализации

- приложение Spotify в development mode ограничено небольшим числом
  пользователей — для личного плагина этого достаточно;
- `GET /me/tracks` пока используется для списка сохранённых треков;
  операции сохранения/удаления уже переведены на `/me/library`;
- локальные файлы и эпизоды нормализуются, но специализированных инструментов
  для подкастов нет.
