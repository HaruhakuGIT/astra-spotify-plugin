# Как помочь проекту

Спасибо, что хочешь улучшить Music Control для Астры.

## Что нужно

- Windows (плагин использует Windows DPAPI);
- Python 3.12;
- Git.

## Локальная разработка

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt ruff

$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
ruff check src tests
```

Плагин запускается Астрой командой `python -u src/main.py`, поэтому из корня
проекта должен работать импорт `spotify_control`.

## Структура

- `src/main.py` — собирает `Plugin` из миксинов;
- `src/spotify_control/client.py` — HTTP-клиент и эндпоинты Spotify;
- `src/spotify_control/tools/` — инструменты, которые видит Астра;
- `src/spotify_control/storage.py` — DPAPI и файл токенов;
- `tests/` — `unittest`, без обращений к живому Spotify;
- `docs/TECHNICAL.md` — архитектура, API и безопасность.

## Правила

1. Запускай тесты и `ruff check src tests` перед коммитом.
2. Не коммить `.venv/`, `__pycache__/`, `.astra-venv.json`, `dist/` и токены.
3. Тексты инструментов и сообщения об ошибках — по-русски и коротко.
4. Новый инструмент — это тест в `tests/` и описание в `README.md`.
5. Эндпоинты Spotify должны быть актуальными; устаревшие пути не добавляем.
6. Токены никогда не возвращаются в ответах и не пишутся в логи.
7. `plugin.description` в манифесте — по-английски: этого требует
   `astra-plugin check --strict`. Русский текст карточки живёт в README.

## Сборка бандла

Если установлен `astra-plugin` CLI:

```powershell
astra-plugin check
astra-plugin pack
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
