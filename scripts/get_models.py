"""Install the eight pinned models for a source checkout, online or from a ZIP."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def matches(path, size, digest):
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == digest


def install(source=None, root=ROOT):
    registry = json.loads((root / "registry.json").read_bytes())
    files = registry["files"]
    for name in files:
        path = (root / name).resolve()
        if (path.parent not in (root / "cadence_ai/models", root / "cadence_ai/mammo/models")
                or path.suffix != ".onnx"):
            raise ValueError(f"Недопустимый путь модели {name}")
    missing = [n for n, data in files.items() if not matches(root / n, data["bytes"], data["sha256"])]
    if not missing:
        print("Все модели уже установлены. Контрольные суммы совпадают.")
        return
    with tempfile.TemporaryDirectory(dir=root) as temp:
        stage = Path(temp)
        if source is None:
            url = ("https://github.com/babab0ey/cadence/releases/download/v"
                   + registry["version"] + "/" + registry["archive"])
            print("Загружаем модели с GitHub…", flush=True)
            source = stage / "models.zip"
            with urlopen(url, timeout=120) as response, source.open("xb") as out:
                shutil.copyfileobj(response, out, length=1024 * 1024)
        if not matches(source, registry["archive_bytes"], registry["archive_sha256"]):
            raise ValueError("Архив повреждён или относится к другой версии Cadence.")
        with ZipFile(source) as bundle:
            if sorted(bundle.namelist()) != sorted(files):
                raise ValueError("Состав архива отличается от реестра.")
            for name in missing:
                target = stage / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(name) as src, target.open("xb") as out:
                    shutil.copyfileobj(src, out, length=1024 * 1024)
                if not matches(target, files[name]["bytes"], files[name]["sha256"]):
                    raise ValueError(f"Ошибка проверки файла {name}")
        for name in missing:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (stage / name).replace(root / name)
        print("Модели установлены. Контрольные суммы совпадают.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", nargs="?", type=Path)
    args = parser.parse_args()
    try:
        install(args.archive)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Не удалось установить модели. {exc}\n")
