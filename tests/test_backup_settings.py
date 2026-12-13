"""Резервные копии, автосохранение и переносы в «Этот компьютер» (v0.89.18).

Запрос пользователя: настройка пути сохранения и загрузки резервного
файла («там будут все данные, которые внесены в программу с нуля»),
настройка почты для выгрузки, автосохранение раз в сутки; «Сменить
пароль» и «Почта для восстановления» — во вкладку «Этот компьютер»;
из «Отчёта» — только наименование и примечание; «Сводка оплат» —
без наезда таблиц.
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QPushButton

from oplata.models import AppData
from oplata.storage import DataStore


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def store(tmp_path):
    store = DataStore(tmp_path / "data.json")
    store.data = AppData()
    store.save()
    return store


# ------------------------------------------------------------------ backup
def test_backup_zip_contains_shared_and_local_files(store, tmp_path):
    """Копия собирает всё: обе базы, людей, правила и настройки ПК."""

    from oplata import backup

    shared = tmp_path  # conftest: data_dir() -> tmp_path
    (shared / "users.json").write_text("{}", encoding="utf-8")
    (shared / "routing-rules.json").write_text("{}", encoding="utf-8")
    local = tmp_path / "local"
    local.mkdir(exist_ok=True)
    (local / "current-user.json").write_text("{}", encoding="utf-8")
    from oplata import local_settings

    local_settings.save_backup_settings(dir="/tmp/x", auto=True)

    target = backup.make_backup(tmp_path / "copies")
    assert target.is_file()
    assert target.name.startswith("oplata-backup-")
    with zipfile_open(target) as bundle:
        names = set(bundle.namelist())
    assert "shared/data.json" in names
    assert "shared/users.json" in names
    assert "shared/routing-rules.json" in names
    assert "local/current-user.json" in names
    assert "local/local-settings.json" in names


def zipfile_open(path: Path):
    import zipfile

    return zipfile.ZipFile(path)


def test_restore_backup_round_trip(store, tmp_path):
    """После правок и потери файлов копия возвращает данные обратно."""

    from oplata import backup, storage

    original = (tmp_path / "data.json").read_bytes()
    (tmp_path / "users.json").write_text('{"u": []}', encoding="utf-8")
    target = backup.make_backup(tmp_path / "copies")
    # Ломаем то, что копировали.
    (tmp_path / "data.json").write_bytes(b"{}")
    (tmp_path / "users.json").unlink()
    restored = backup.restore_backup(target)
    assert (tmp_path / "data.json").read_bytes() == original
    assert (tmp_path / "users.json").is_file()
    assert restored
    # Перед восстановлением снята страховочная копия нынешнего.
    assert list(storage.backup_dir().glob("oplata-backup-*.zip"))


def test_backup_settings_round_trip():
    """Настройки копий этого компьютера сохраняются и читаются."""

    from oplata import local_settings

    local_settings.save_backup_settings(
        dir="G:/Оплата копии",
        mail="boss@example.com",
        time="03:30",
        auto=True,
        last="2026-12-08",
    )
    settings = local_settings.backup_settings()
    assert settings["dir"] == "G:/Оплата копии"
    assert settings["mail"] == "boss@example.com"
    assert settings["time"] == "03:30"
    assert settings["auto"] is True
    assert settings["last"] == "2026-12-08"
    # Пустые значения снимают настройку.
    local_settings.save_backup_settings(dir="", mail="", auto=False)
    settings = local_settings.backup_settings()
    assert settings["dir"] == ""
    assert settings["mail"] == ""
    assert settings["auto"] is False
    # «last» пустая строка не трогается (None — не передавали).
    assert settings["last"] == "2026-12-08"


# ------------------------------------------------------------------- UI
def _is_inside(widget, ancestor) -> bool:
    parent = widget.parentWidget()
    while parent is not None:
        if parent is ancestor:
            return True
        parent = parent.parentWidget()
    return False


def test_auth_buttons_moved_into_this_computer_panel(qt_app, store):
    """Скрин 1: «Сменить пароль» и «Почта для восстановления» — в
    плашку «Этот компьютер», в «Пользователях» их больше нет."""

    from oplata.app import MainWindow

    window = MainWindow(store)
    window.show()
    qt_app.processEvents()
    view = window.data_view

    assert _is_inside(view.users_password_btn, view.admin_panel)
    assert _is_inside(view.users_mail_btn, view.admin_panel)
    assert _is_inside(view.users_mail_label, view.admin_panel)
    # Кнопки сохранения пользователей остались в своей секции.
    assert not _is_inside(view.users_save_btn, view.admin_panel)

    # Блок резервных копий на месте.
    for widget in (
        view.backup_path_edit,
        view.backup_mail_edit,
        view.backup_auto_check,
        view.backup_time_edit,
        view.backup_button,
        view.backup_load_btn,
    ):
        assert _is_inside(widget, view.admin_panel)
    window.close()


def test_backup_settings_widgets_persist_to_local_settings(qt_app, store):
    """Правка полей в «Этом компьютере» сразу пишет local-settings."""

    from oplata import local_settings
    from oplata.app import MainWindow

    window = MainWindow(store)
    window.show()
    qt_app.processEvents()
    view = window.data_view

    view.backup_path_edit.setText(str(store.path.parent / "копии"))
    view._persist_backup_settings()
    view.backup_mail_edit.setText("boss@example.com")
    view._persist_backup_settings()
    view.backup_auto_check.setChecked(True)
    from PySide6.QtCore import QTime

    view.backup_time_edit.setTime(QTime.fromString("04:45", "HH:mm"))
    qt_app.processEvents()

    settings = local_settings.backup_settings()
    assert settings["dir"].endswith("копии")
    assert settings["mail"] == "boss@example.com"
    assert settings["auto"] is True
    assert settings["time"] == "04:45"
    window.close()


def test_backup_controls_hidden_in_read_only_mode(qt_app, store):
    """«Под правами администратора»: в режиме просмотра блок скрыт."""

    from oplata.app import MainWindow

    window = MainWindow(store)
    window.show()
    qt_app.processEvents()
    view = window.data_view

    view.set_read_only(True)
    assert view.backup_button.isHidden()
    assert view.backup_path_edit.isHidden()
    view.set_read_only(False)
    assert not view.backup_button.isHidden()
    window.close()


def test_auto_backup_runs_once_at_configured_time(qt_app, store, tmp_path):
    """Автосохранение раз в сутки: в своё время — один раз, повторов нет."""

    from oplata import local_settings
    from oplata.app import MainWindow

    window = MainWindow(store)
    window.show()
    qt_app.processEvents()

    target = tmp_path / "auto-copies"
    now = datetime.now()
    local_settings.save_backup_settings(
        dir=str(target), time=now.strftime("%H:%M"), auto=True
    )
    window._maybe_auto_backup()
    made = list(target.glob("oplata-backup-*.zip"))
    assert len(made) == 1, "за время не создалась копия"
    assert local_settings.backup_settings()["last"] == now.strftime("%Y-%m-%d")
    # Второй вызов в тот же день — без новой копии.
    window._maybe_auto_backup()
    assert len(list(target.glob("oplata-backup-*.zip"))) == 1
    window.close()


def test_auto_backup_silent_when_disabled_or_unconfigured(qt_app, store, tmp_path):
    """Без галочки, пути или времени — автосохранение не работает."""

    from oplata import local_settings
    from oplata.app import MainWindow

    window = MainWindow(store)
    window.show()
    qt_app.processEvents()

    target = tmp_path / "never"
    now = datetime.now()
    # Выключено.
    local_settings.save_backup_settings(
        dir=str(target), time=now.strftime("%H:%M"), auto=False
    )
    window._maybe_auto_backup()
    # Включено, но нет времени.
    local_settings.save_backup_settings(dir=str(target), auto=True, time="")
    window._maybe_auto_backup()
    assert not target.exists()
    window.close()


def test_org_report_keeps_restore_button(qt_app, store):
    """«Восстановить затраты оставляем» — уточнение пользователя (v0.89.18)."""

    from oplata.views.org_report_view import OrganizationReportDialog

    dialog = OrganizationReportDialog(store, date(2026, 1, 1))
    dialog.show()
    qt_app.processEvents()
    assert hasattr(dialog, "restore_expense_button")
    texts = [
        button.text()
        for button in dialog.findChildren(QPushButton)
    ]
    assert "Восстановить затраты" in texts
    dialog.close()


def test_mailer_backup_message_carries_the_zip(monkeypatch, tmp_path):
    """Письмо выгрузки: адресат из настройки, копия — вложением."""

    from oplata import mailer

    captured = {}

    def fake_deliver(settings, message):
        captured["message"] = message

    monkeypatch.setattr(mailer, "_deliver", fake_deliver)
    monkeypatch.setattr(mailer, "describe_problems", lambda settings: "")

    payload = tmp_path / "oplata-backup-test.zip"
    payload.write_bytes(b"PK\x03\x04 payload")
    mailer.send_backup_file(
        {"host": "smtp.example.com", "port": 465, "ssl": True,
         "user": "u", "password": "p", "sender": "bot@example.com"},
        payload,
        "boss@example.com",
    )
    message = captured["message"]
    assert message["To"] == "boss@example.com"
    assert payload.name in message["Subject"]
    filenames = [
        part.get_filename() for part in message.iter_attachments()
    ]
    assert filenames == [payload.name]
