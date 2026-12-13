"""Полная резервная копия всех данных одним zip-файлом (v0.89.18).

Запрос пользователя (вкладка «Конфигурация», плашка «Этот компьютер»):
«Настройка пути сохранения резервного файла и загрузки — там будут все
данные, которые внесены в программу с нуля: путь разноса сумм,
покупатели, поставщики, отчёты ККМ, отчёт значений всех таблиц, все
настройки программы и т.д. — абсолютно всё, что вносилось в программу».

Что лежит в копии
-----------------
Всё, что программа пишет на диск:

* **общие файлы** (папка базы на Диске): ``data.json`` и
  ``data-korelichi.json`` (обе базы), ``state.json``,
  ``routing-rules.json``, ``users.json``, ``column-widths.json`` —
  разнос, контрагенты, отчёты ККМ, настройки таблиц;
* **файлы этого компьютера** (``%APPDATA%``): выбор пользователя,
  ``local-settings.json`` — галочки и пути этого компьютера.

Почему zip, а не одна копия ``data.json``: раньше «Создать резервную
копию» копировала только активную базу — вторая база, правила разноса,
пользователи и ширины колонок в копию не попадали, и после
восстановления их приходилось настраивать заново.

Файл без Qt: только zipfile и pathlib. Окно настроек — в
``views/data_view.py``; автосохранение — в ``app.py``.
"""

from __future__ import annotations

import zipfile
from datetime import datetime
from pathlib import Path

from . import storage

# Разделы zip: куда класть файл при восстановлении.
PREFIX_SHARED = "shared/"   # общая папка на Диске
PREFIX_LOCAL = "local/"     # настройки этого компьютера
# Имя копии «до восстановления» — кладём в те же «Копии», что и
# автокопии базы: не мешает им (имя не подходит под шаблон базы) и
# не теряется.
SAFETY_STAMP = "%Y-%m-%d_%H-%M-%S"


def _shared_files() -> list[Path]:
    """Все json-файлы общей папки базы (обе базы, правила, люди)."""

    try:
        return sorted(
            path
            for path in storage.data_dir().glob("*.json")
            if path.is_file()
        )
    except OSError:
        return []


def _local_files() -> list[Path]:
    """Файлы настроек этого компьютера, если уже создавались."""

    from . import access, local_settings

    files = [
        access.current_user_path(),
        local_settings.settings_path(),
    ]
    return [path for path in files if path.is_file()]


def make_backup(dest_dir: Path) -> Path:
    """Собрать все файлы в ``dest_dir/oplata-backup-<время>.zip``.

    Каталог создаётся при необходимости. Исключение ``OSError``/
    ``zipfile`` отдаётся наверх — у окна свой обработчик со статусом.
    """

    stamp = datetime.now().strftime(SAFETY_STAMP)
    target = Path(dest_dir) / f"oplata-backup-{stamp}.zip"
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as bundle:
        for path in _shared_files():
            bundle.write(path, PREFIX_SHARED + path.name)
        for path in _local_files():
            bundle.write(path, PREFIX_LOCAL + path.name)
    return target


def list_contents(source: Path) -> list[str]:
    """Имена файлов внутри копии (для подтверждения загрузки)."""

    with zipfile.ZipFile(source) as bundle:
        return sorted(
            info.filename
            for info in bundle.infolist()
            if not info.is_dir()
        )


def safety_backup() -> Path:
    """Копия нынешнего состояния перед восстановлением — в «Копии»."""

    return make_backup(storage.backup_dir())


def restore_backup(source: Path) -> list[Path]:
    """Вернуть файлы из zip на место; список записанных путей.

    Перед записью снимается страховочная копия (``safety_backup``).
    Чужие разделы и пути с «/» внутри пропускаются — zip чужой,
    в нём может быть что угодно.
    """

    safety_backup()
    restored: list[Path] = []
    with zipfile.ZipFile(source) as bundle:
        for info in bundle.infolist():
            name = info.filename
            if info.is_dir() or name.count("/") != 1:
                continue
            prefix, base = name.split("/", 1)
            if not base or base.startswith("/") or ".." in base:
                continue
            if prefix == PREFIX_SHARED.rstrip("/"):
                dest = storage.data_dir() / base
            elif prefix == PREFIX_LOCAL.rstrip("/"):
                from . import access

                dest = access.local_dir() / base
            else:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(bundle.read(info))
            restored.append(dest)
    return restored


def latest_backup(dest_dir: Path) -> Path | None:
    """Самый свежий zip в каталоге (для кнопки «Загрузить»)."""

    try:
        candidates = sorted(
            Path(dest_dir).glob("oplata-backup-*.zip"),
            key=lambda path: path.stat().st_mtime,
        )
    except OSError:
        return None
    return candidates[-1] if candidates else None
