# Подготовка к публикации в Мастерскую

Внутренний чек-лист. Пользовательская инструкция — [`../README.md`](../README.md),
техническое устройство — [`TECHNICAL.md`](TECHNICAL.md).

## Что уже готово

- `plugin.toml`: манифест, описание, автор `HaruhakuGIT`, лицензия MIT,
  иконка `icon.svg`, `[config]` на 13 полей.
- `LICENSE`: MIT, владелец `HaruhakuGIT`.
- `README.md`: пошаговая настройка, получение Client ID, вход, что умеет плагин,
  примеры фраз, проверка, ограничения, безопасность и типовые ошибки.
- `docs/TECHNICAL.md`: архитектура, используемые эндпоинты, хранилище токенов.
- `CHANGELOG.md`, `.gitignore`, `pyproject.toml`.
- `CONTRIBUTING.md`, `SECURITY.md`, GitHub Actions CI и шаблон issue.
- Тесты на `unittest` — 98 проверок, без обращений к живому Spotify.
- Ни одной секретной строки в коде: Client ID вводится в настройках, токены
  лежат вне папки плагина.

## Что нужно решить перед публикацией

1. **Лицензия** — сейчас MIT. Если нужна другая (Apache-2.0, GPL-3.0) —
   поменяй в `plugin.toml` и `LICENSE`.
2. **Репозиторий** — нужна публичная ссылка (GitHub/GitLab) для карточки
   Мастерской.
3. **Скриншоты** — 1–3 картинки: настройки плагина, ответ «что играет»,
   список команд.

## Текст карточки

**Название:** Music Control

**Короткое описание (до 160 знаков):**

> Музыкальный пульт для Астры: воспроизведение, устройства, очередь, поиск,
> плейлисты и библиотека.

**Полное описание:**

> Music Control для Астры управляет музыкой в Spotify: что играет, пауза,
> перемотка, громкость, шаффл и повтор, устройства и очередь, поиск, создание
> и правка плейлистов, лайки и библиотека — 33 инструмента. Если Spotify закрыт,
> плагин запустит его сам.
>
> Работает только через официальный Spotify Web API, без патчей клиента.
> Вход по OAuth 2.0 с PKCE, client secret не нужен. Токены лежат в
> `%LOCALAPPDATA%` в файле, зашифрованном Windows DPAPI с дополнительным ключом
> плагина, с правами только для твоего пользователя.
>
> **Требуется:** Windows, Spotify Premium, запущенное приложение Spotify в том же
> аккаунте и своё приложение в Spotify for Developers (Client ID).

**Автор:** HaruhakuGIT
**Категория:** Музыка
**Права (permissions):** нет
**Возможности:** `tools`

## Публикация на GitHub

Репозиторий инициализирован локально, файлы закоммичены, создан тег `v0.3.0`,
а `origin` указывает на `git@github.com:HaruhakuGIT/astra-spotify-plugin.git`.
Если удалённый репозиторий пустой, осталось выполнить из корня проекта:

```powershell
git push -u origin main
git push --tags
```

Если `origin` ещё не настроен:

```powershell
git remote add origin https://github.com/HaruhakuGIT/astra-spotify-plugin.git
git push -u origin main
git push --tags
```

После первого push запустится CI (`.github/workflows/ci.yml`): Windows,
Python 3.12, `ruff` и 98 тестов.

## Перед сборкой

1. Прогнать тесты и линтер:

   ```powershell
   $env:PYTHONPATH="src"; python -m unittest discover -s tests -v
   ruff check src tests
   ```

2. Проверить манифест и собрать бандл на машине с `astra-plugin` CLI:

   ```powershell
   astra-plugin check
   astra-plugin pack
   ```

3. Убедиться, что в бандл не попали лишние файлы:
   - нет `.venv/`, `__pycache__/`, `*.pyc`, `.pytest_cache/`, `.ruff_cache/`;
   - нет `tokens.bin` (он и так лежит вне папки);
   - в `plugin.toml` нет твоих значений `device_id` и `default_playlist_id`.

4. Прикрепить к GitHub Release файл
   `music-control-<version>-noarch.astraplugin`.
   Python-плагин собирается одним бандлом с target `noarch`. Нативные плагины
   (Rust) дают по файлу на платформу: `linux-x64`, `windows-x64`, `macos-arm64`.
   В обычном релизе это делает workflow `.github/workflows/release.yml`
   автоматически; ручная загрузка нужна только при отладке.

5. Убедиться, что `astra-plugin check --strict` проходит. В манифесте
   `plugin.description` должен быть на английском; русский текст карточки
   хранится в README и в этом файле.

## Чек-лист перед отправкой

- [x] автор и лицензия проставлены
- [ ] публичный репозиторий создан, ссылка есть
- [ ] скриншоты готовы
- [ ] `astra-plugin check` без ошибок
- [ ] тесты проходят: `python -m unittest discover -s tests`
- [ ] `ruff check src tests` без замечаний
- [ ] плагин запускается на чистой машине: вход, пауза, плейлист, лайк
- [ ] в README и `plugin.toml` нет личных id и путей
