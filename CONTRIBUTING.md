# Как помочь проекту

Спасибо, что хочешь улучшить Music Control для Астры.

## Что нужно

- Windows (токены лежат в Диспетчере учётных данных);
- Python 3.12;
- Git.

## Локальная разработка

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt ruff

$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
ruff check .
```

Плагин запускается Астрой командой `python -u src/main.py`, поэтому из корня
проекта должен работать импорт `spotify_control`.

## Структура

- `src/main.py` — собирает `Plugin` из миксинов;
- `src/spotify_control/client.py` — эндпоинты Spotify, `transport.py` — HTTP и повторы;
- `src/spotify_control/devices.py`, `launcher.py` — выбор устройства и запуск Spotify;
- `src/spotify_control/music.py` — плеер Астры (`music_provider`);
- `src/spotify_control/tools/` — инструменты, которые видит Астра;
- `src/spotify_control/storage.py` — токены в Диспетчере учётных данных;
- `tests/` — `unittest`, без обращений к живому Spotify;
- `docs/TECHNICAL.md` — архитектура, API и безопасность.

## Правила

1. Запускай тесты и `ruff check .` перед коммитом.
2. Не коммить `.venv/`, `__pycache__/`, `.astra-venv.json`, `dist/` и токены.
3. Тексты инструментов и сообщения об ошибках — по-русски и коротко.
4. Новый инструмент — это тест в `tests/` и, если он меняет
   возможности для пользователя, строка в `README.md`. Настройки и сообщения
   об ошибках описаны в `docs/GUIDE.md` и `docs/GUIDE.ru.md`.
5. Эндпоинты Spotify должны быть актуальными; устаревшие пути не добавляем.
6. Токены никогда не возвращаются в ответах и не пишутся в логи.
7. `plugin.description` в манифесте — по-английски: этого требует
   `astra-plugin check --strict`. Русский текст карточки и настроек — в
   `locales/ru.json`; после правки выполни `astra-plugin locale sync`.

## Сборка бандла

`astra-plugin test` запускает `python` из PATH, поэтому сначала активируй `.venv`:

```powershell
astra-plugin check --strict
astra-plugin test
astra-plugin build
```

Файл `.astraplugin` собирается из корня проекта. В архив не должны попадать
`.venv/`, кеши, `dist/` и `tokens.bin`.

Для Python-плагина имя бандла —
`music-control-<version>-noarch.astraplugin`. Нативные плагины (Rust)
собираются по платформам: `linux-x64`, `windows-x64`, `macos-arm64`.
В обычном релизе бандл собирает и прикрепляет workflow
`.github/workflows/release.yml`; локальная сборка нужна для проверки.

## Pull request

- Опиши, что меняется и зачем.
- Приложи шаги проверки на живом Spotify, если менял API-вызовы.
- Не смешивай рефакторинг и новую функциональность в одном PR, если это возможно.
