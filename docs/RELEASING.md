# Сборка для Windows

Откройте PowerShell в папке с исходным кодом. Для сборки нужен Python 3.12.

В Git хранятся исходники, настройки и контрольные суммы. Восемь файлов ONNX лежат в разделе [Releases](https://github.com/babab0ey/cadence/releases/tag/v4.1.0). Команда `scripts/get_models.py` скачивает их с GitHub и проверяет архив и каждый файл по SHA-256 из `registry.json`. Если архив уже скачан, передайте путь к нему первым аргументом. В готовых сборках этот шаг не нужен.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe scripts/get_models.py
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe -m PyInstaller --clean --noconfirm cadence.spec
```


Готовый файл появится в `dist/Cadence.exe`. Чтобы собрать версию в папке, перед запуском PyInstaller выполните `$env:CADENCE_PORTABLE_DIR = '1'`. Запускайте `dist/Cadence/Cadence.exe` и оставьте каталог `_internal` рядом с ним.

Cadence 4.1 использует настройки версии 4.0. При переходе с 3.2 часть настроек переносится при первом запуске.

## Проверка перед публикацией

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe scripts/check_release_privacy.py
.\.venv\Scripts\python.exe -m cadence_ai.selftest
.\.venv\Scripts\python.exe -m cadence_ai.mammo.selftest
```


При отсутствии моделей часть тестов пропускается. Для выпуска выполните весь набор тестов с весами. Проверьте запуск без установленного Python, открытие DICOM, JPEG-LS и JPEG 2000, шрифт и значки. Просмотрите снимки экрана и содержимое архивов. Исключите журналы, временные файлы и исследования пациентов. Приложите программу, архивы, реестр моделей и контрольные суммы SHA-256 к выпуску на GitHub.

## Авторы и лицензии

© 2026 babab0ey и участники Cadence. Программа распространяется по [GNU GPL v3](../LICENSE). Лицензии [Inter](../resources/fonts/INTER_LICENSE.txt) и [Lucide](../resources/lucide/LICENSE).

При оформлении программы использовался [unslop Дамира Соколовского](https://heydamir.design/unslop), CC BY 4.0. Иллюстрация и значок созданы в ImageGen. Образцом для значка послужили иллюстрации [Anthropic Newsroom](https://www.anthropic.com/news).
