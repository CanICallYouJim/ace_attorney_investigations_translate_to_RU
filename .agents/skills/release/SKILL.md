---
name: release
description: Сборка и публикация нового выпуска перевода Ace Attorney Investigations 2 — проверка бандлов, сборка AAI2-RU.exe с новым тегом (чтобы старые лаунчеры тянули обновление), обновление локального ярлыка, публикация dev/main и GitHub Release, загрузка на VirusTotal. Использовать, когда пользователь просит собрать новый exe, выпустить релиз, выкатить обновление или опубликовать правки для игроков.
---

# Выпуск новой версии перевода

Полная справочная документация и история выпусков — [`docs/release.md`](../../../docs/release.md).
Главное требование пользователя: **каждый выпуск собирается в новый EXE и публикуется как GitHub Release с новым тегом**, чтобы старые лаунчеры всегда сами видели и тянули обновление.

## Шаг 1. Подготовить данные и пройти проверки

Если менялась графика — сначала обновить слой:

```powershell
.venv\Scripts\python.exe tools/layer_localized.py
```

Собрать бандлы и прогнать `--build` (должно быть 14 из 14 зелёных; при красном дальше не идти):

```powershell
.venv\Scripts\python.exe tools/build.py
.venv\Scripts\python.exe tools/build_strings.py
.venv\Scripts\python.exe tools/check_all.py --build
```

## Шаг 2. Определить новый тег

Проверить последний опубликованный тег (`gh release view --json tagName` или `docs/release.md`).
Формат тега: `vYYYY-MM-DD` (по Москве); если в этот день уже был выпуск — `vYYYY-MM-DD.1`, `.2` и т.д.
Тег обязан быть **строго новее** предыдущего — иначе автообновление в старых лаунчерах его не предложит.

## Шаг 3. Собрать `AAI2-RU.exe` и проверить его

```powershell
.venv\Scripts\python.exe tools/publish_release.py --exe --tag <tag>
dist\release\AAI2-RU.exe --check --no-pause
```

Зафиксировать точный размер в байтах и SHA-256 файла `dist/release/AAI2-RU.exe`.

## Шаг 4. Обновить постоянную копию под ярлык

Скопировать проверенный `dist/release/AAI2-RU.exe` в `dist/launcher-current/AAI2-RU.exe`
(на этот путь указывает ярлык «AAI2-RU» на рабочем столе; имя и цель ярлыка не менять).

## Шаг 5. Обновить документацию и отправить `dev`

Дописать выпуск (тег, коммиты, суть правок, размер и SHA-256 EXE) в:
- [`docs/STATE.md`](../../../docs/STATE.md)
- [`docs/release.md`](../../../docs/release.md)

Закоммитить изменения в `dev` и отправить (`git push origin dev`).

## Шаг 6. Опубликовать `main` и GitHub Release

Ветка `main` генерируется целиком — руками её не править:

```powershell
.venv\Scripts\python.exe tools/publish_branch.py --push -m "Выпуск <tag>: <кратко что вошло>"
gh release create <tag> "dist/release/AAI2-RU.exe" --target main --title "<tag>" --notes "<кратко что вошло>"
```

## Шаг 7. Обязательная проверка на VirusTotal

После создания GitHub Release прогнать загрузку на VirusTotal и добавить блок «Проверка файла» (SHA-256 + ссылка на отчёт) в описание релиза:

```powershell
.venv\Scripts\python.exe tools/virustotal.py --update-release <tag>
```

*(Загрузка 63 МБ обычно занимает 2–4 минуты; команда идемпотентна — повторно файл не загружает, если хеш уже в кеше VT. Ключ `VT_API_KEY` берётся из окружения или `HKCU\Environment`.)*

## Итог пользователю

Отчитаться коротко со ссылками:
- ссылка на GitHub Release и тег;
- коммиты `dev` и `main`;
- размер и SHA-256 `AAI2-RU.exe` + подтверждение обновления `dist/launcher-current/AAI2-RU.exe`;
- ссылка на отчёт VirusTotal.
