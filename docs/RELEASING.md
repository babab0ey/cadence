# Сборка для Windows

Откройте PowerShell в папке с исходным кодом. Для сборки нужен Python 3.12.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe -m PyInstaller --clean --noconfirm cadence.spec
```


Готовый файл появится в `dist/Cadence.exe`. Чтобы собрать версию в папке, перед запуском PyInstaller выполните `$env:CADENCE_PORTABLE_DIR = '1'`. Запускайте `dist/Cadence/Cadence.exe` и оставьте каталог `_internal` рядом с ним.

При первом запуске Cadence 4.0 переносит часть настроек из версии 3.2. Дальше каждая версия хранит настройки отдельно.

## Проверка перед публикацией

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe scripts/check_release_privacy.py
```


Проверьте запуск без установленного Python, открытие DICOM, JPEG-LS и JPEG 2000, шрифт и значки. Просмотрите снимки экрана и содержимое архивов. Исключите журналы, временные файлы и исследования пациентов. Приложите программу и контрольные суммы SHA-256 к выпуску на GitHub.

## Авторы и лицензии

© 2026 babab0ey и участники Cadence. Программа распространяется по [GNU GPL v3](../LICENSE). Лицензии [Inter](../resources/fonts/INTER_LICENSE.txt) и [Lucide](../resources/lucide/LICENSE).

При оформлении программы использовался [unslop Дамира Соколовского](https://heydamir.design/unslop), CC BY 4.0. Иллюстрация и значок созданы в ImageGen. Образцом для значка послужили иллюстрации [Anthropic Newsroom](https://www.anthropic.com/news).
