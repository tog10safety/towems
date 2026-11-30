"""Offscreen UI regression for the complete local armory lifecycle.

This test deliberately runs without the TOWEMS API. It uses a temporary data
directory, drives the local setup dialogs plus the operator issue, return and
report screens, and checks the persisted audit trail, receipts and exports.
"""

from __future__ import annotations

import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from pathlib import Path

import pytest
from openpyxl import load_workbook
from PySide6.QtCore import QCoreApplication, QDate, QEvent
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QDialog, QFrame, QLabel

from toms_armory import config, db, services
from toms_armory.models import (
    Ammunition,
    Firearm,
    LocalUser,
    Mission,
    MissionPersonnel,
    Personnel,
    SyncHistory,
    Transaction,
)
from toms_armory.ui import (
    forms,
    pages_admin,
    pages_core,
    pages_ops,
    receipts,
    transactions,
)


@pytest.fixture(scope="session")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication(["towems-armory-ui-test"])
    yield app
    # Destroy stray top-level dialogs (and their video widgets) while Qt is
    # still alive; otherwise the offscreen teardown can crash after the tests
    # report their result.
    for widget in app.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()


@pytest.fixture()
def lifecycle_data(qt_app, tmp_path, monkeypatch):
    monkeypatch.setenv("TOWEMS_ARMORY_DATA_DIR", str(tmp_path))
    db.dispose_engine()
    db.init_db(tmp_path / "armory.db")
    with db.session_scope() as session:
        admin = services.create_initial_admin(
            session,
            username="ui.admin",
            display_name="UI Test Administrator",
            password="StrongPass123",
            rank="Maj",
            unit_name="UI Test Wing",
            unit_acronym="UITW",
        )
        unit = services.units(session)[0]
        admin_id = admin.id
        unit_id = unit.id
    yield {"admin_id": admin_id, "unit_id": unit_id, "tmp_path": tmp_path}
    db.dispose_engine()


class _QuietMessages:
    Yes = 1
    No = 0
    messages: list[tuple[str, str]] = []

    @classmethod
    def question(cls, *_args, **_kwargs):
        return cls.No

    @classmethod
    def warning(cls, *_args, **_kwargs):
        cls.messages.append(("warning", str(_args[-1]) if _args else ""))

    @classmethod
    def critical(cls, *_args, **_kwargs):
        cls.messages.append(("critical", str(_args[-1]) if _args else ""))

    @classmethod
    def information(cls, *_args, **_kwargs):
        cls.messages.append(("information", str(_args[-1]) if _args else ""))


@pytest.fixture()
def quiet_ui(monkeypatch):
    _QuietMessages.messages = []
    for module in (forms, transactions, receipts):
        monkeypatch.setattr(module, "QMessageBox", _QuietMessages)
    monkeypatch.setattr(receipts, "open_path", lambda _path: None)
    yield _QuietMessages
    assert not [
        message for message in _QuietMessages.messages if message[0] in {"warning", "critical"}
    ], f"unexpected UI error dialogs: {_QuietMessages.messages!r}"


class _SaveFileDialog:
    path = ""

    @classmethod
    def getSaveFileName(cls, *_args, **_kwargs):
        return str(cls.path), ""


def _accepted(dialog) -> None:
    assert dialog.result() == QDialog.Accepted, dialog.result()


def test_mission_withdrawal_dialog_links_the_order(qt_app, base_data, quiet_ui):
    with db.session_scope() as session:
        admin = session.get(LocalUser, base_data["admin_id"])
        person = session.get(Personnel, base_data["person_id"])
        person.armory_card_number = "ARM-MISSION-0001"
        services.assign_designated_firearms(
            session,
            actor=admin,
            personnel_id=person.id,
            rifle_firearm_id=base_data["rifle_id"],
            pistol_firearm_id=base_data["pistol_id"],
        )
        mission = Mission(
            mission_number="MO-UI-001",
            title="UI mission withdrawal",
            unit_id=base_data["unit_id"],
            order_ready=True,
        )
        session.add(mission)
        session.flush()
        session.add(
            MissionPersonnel(
                mission_id=mission.id,
                personnel_id=person.id,
                role="Rifleman",
            )
        )
        mission_id = mission.id
        session.flush()

    dialog = transactions.IssueDialog(actor=admin)
    assert dialog.issued_by_value.text() == admin.display_name
    assert dialog.mode.currentData() is None
    dialog.mode.setCurrentIndex(dialog.mode.findData("mission"))
    dialog.mission.setCurrentIndex(dialog.mission.findData(mission_id))
    dialog.scan.setText("TOWEMS-ARMORY:ARM-MISSION-0001")
    dialog._scan_armory_card()
    assert dialog.release.isEnabled() is True
    dialog._save()
    _accepted(dialog)

    with db.session_scope() as session:
        issuance = session.get(Transaction, dialog.transaction_id)
        assert issuance is not None
        assert issuance.mission_id == mission_id
        assert issuance.mission_order_reference == "MO-UI-001"
        assert issuance.purpose == ""


def test_main_window_uses_toolbar_and_dashboard_camera(qt_app, base_data):
    from toms_armory.ui.main_window import MainWindow

    with db.session_scope() as session:
        admin = session.get(LocalUser, base_data["admin_id"])
    window = MainWindow(admin)
    try:
        assert window.findChild(QFrame, "Toolbar") is not None
        assert window.findChild(QFrame, "Sidebar") is None
        assert window.findChild(QFrame, "AppBar") is not None
        assert window.nav_buttons["dashboard"].objectName() == "ToolItem"
        assert not window.nav_buttons["dashboard"].icon().isNull()
        dashboard = window.pages["dashboard"]
        assert set(dashboard.cards) == {
            "firearms",
            "stored",
            "issued",
            "open",
            "ammo",
            "due",
            "unserviceable",
        }
        assert not hasattr(dashboard, "sync_badge")
        assert dashboard.camera is not None
        assert dashboard.camera.video is not None
        assert window.page_name.text() == "Dashboard"
        assert dashboard.findChild(QLabel, "PageTitle") is None
        window._show_page("firearms")
        assert window.page_name.text() == "Firearm inventory"
    finally:
        window._close_confirmed = True
        window.close()


def test_user_management_is_read_only_for_non_administrators(qt_app, base_data):
    from toms_armory.ui.main_window import MainWindow

    with db.session_scope() as session:
        admin = session.get(LocalUser, base_data["admin_id"])
        armorer = services.create_user(
            session,
            actor=admin,
            username="armorer.one",
            display_name="Armorer One",
            password="StrongPass123",
            role="armorer",
        )
        armorer_id = armorer.id

    with db.session_scope() as session:
        armorer = session.get(LocalUser, armorer_id)
        with pytest.raises(PermissionError):
            services.create_user(
                session,
                actor=armorer,
                username="armorer.two",
                display_name="Armorer Two",
                password="StrongPass123",
                role="viewer",
            )

    page = pages_admin.UsersPage(armorer)
    assert page.add_button.isEnabled() is False
    assert page.edit_button.isEnabled() is False
    assert page.password_button.isEnabled() is False
    assert "Read-only" in page.summary.text()

    admin_page = pages_admin.UsersPage(admin)
    assert admin_page.add_button.isEnabled() is True
    assert admin_page.edit_button.isEnabled() is True

    window = MainWindow(armorer)
    try:
        assert "users" in window.nav_buttons
    finally:
        window._close_confirmed = True
        window.close()


def test_main_window_asks_before_closing(qt_app, base_data, monkeypatch):
    from toms_armory.ui import main_window
    from toms_armory.ui.main_window import MainWindow

    with db.session_scope() as session:
        admin = session.get(LocalUser, base_data["admin_id"])

    class _ClosePrompt:
        Yes = 1
        No = 0
        answers = [0, 1]
        messages: list[str] = []

        @classmethod
        def question(cls, *_args, **_kwargs):
            cls.messages.append(str(_args[2]) if len(_args) > 2 else "")
            return cls.answers.pop(0)

    window = MainWindow(admin)
    monkeypatch.setattr(main_window, "QMessageBox", _ClosePrompt)
    try:
        declined = QCloseEvent()
        window.closeEvent(declined)
        assert declined.isAccepted() is False
        assert _ClosePrompt.messages
        assert "terminate" in _ClosePrompt.messages[0].lower()

        accepted = QCloseEvent()
        window.closeEvent(accepted)
        assert accepted.isAccepted() is True
    finally:
        window._close_confirmed = True
        window.close()


def test_dashboard_starts_the_camera_when_shown(qt_app, base_data, monkeypatch):
    from PySide6.QtGui import QShowEvent

    with db.session_scope() as session:
        admin = session.get(LocalUser, base_data["admin_id"])
    page = pages_core.DashboardPage(admin)
    starts = []
    monkeypatch.setattr(page.camera, "start", lambda: starts.append(True))
    page.showEvent(QShowEvent())
    assert starts == [True]


def test_transaction_dialogs_embed_the_service_window_camera(qt_app, base_data):
    with db.session_scope() as session:
        admin = session.get(LocalUser, base_data["admin_id"])
    for dialog_class in (transactions.IssueDialog, transactions.ReturnDialog):
        dialog = dialog_class(actor=admin)
        try:
            assert dialog.camera is not None
            assert dialog.camera.video is not None
        finally:
            dialog.close()


def test_dashboard_actions_open_the_transaction_dialogs_directly(
    qt_app, base_data, quiet_ui, monkeypatch
):
    with db.session_scope() as session:
        admin = session.get(LocalUser, base_data["admin_id"])
    opened = []
    monkeypatch.setattr(
        transactions.IssueDialog,
        "exec",
        lambda _self: opened.append("issue") or QDialog.Rejected,
    )
    monkeypatch.setattr(
        transactions.ReturnDialog,
        "exec",
        lambda _self: opened.append("return") or QDialog.Rejected,
    )
    page = pages_core.DashboardPage(admin)
    page._issue()
    page._receive()
    assert opened == ["issue", "return"]


def test_unavailable_firearm_can_be_replaced_and_returned_by_scan(
    qt_app, base_data, quiet_ui
):
    with db.session_scope() as session:
        admin = session.get(LocalUser, base_data["admin_id"])
        person = session.get(Personnel, base_data["person_id"])
        person.armory_card_number = "ARM-REPL-0001"
        spare = services.register_firearm(
            session,
            actor=admin,
            serial_number="RIFLE-SPARE-001",
            butt_number="R-9",
            firearm_type="rifle",
            manufacturer="Colt",
            model="M4A1",
            caliber="5.56",
            unit_id=base_data["unit_id"],
        )
        spare.basic_load_rounds = 10
        spare.basic_load_magazines = 1
        spare.basic_load_magazine_label = "Mag"
        session.flush()
        services.assign_designated_firearms(
            session,
            actor=admin,
            personnel_id=person.id,
            rifle_firearm_id=base_data["rifle_id"],
            pistol_firearm_id=base_data["pistol_id"],
        )
        session.get(Firearm, base_data["rifle_id"]).condition_status = "unserviceable"
        session.flush()
        spare_id = spare.id

    dialog = transactions.IssueDialog(actor=admin)
    dialog.mode.setCurrentIndex(dialog.mode.findData("emergency"))
    dialog.scan.setText("TOWEMS-ARMORY:ARM-REPL-0001")
    dialog._scan_armory_card()
    assert dialog.current_person_id == base_data["person_id"]
    rifle_widget = next(
        widget for widget in dialog.firearm_widgets if widget["kind"] == "rifle"
    )
    assert rifle_widget["weapon"] is None
    assert rifle_widget["combo"].count() == 2
    assert dialog.release.isEnabled() is False
    assert "select a replacement for rifle" in dialog.summary.text().lower()

    rifle_widget["combo"].setCurrentIndex(1)
    assert rifle_widget["weapon"].id == spare_id
    assert dialog.release.isEnabled() is True
    dialog._save()
    _accepted(dialog)

    with db.session_scope() as session:
        issuance = session.get(Transaction, dialog.transaction_id)
        assert issuance is not None and issuance.status == "open"
        firearm_ids = {
            line.firearm_id_snapshot for line in issuance.lines if line.firearm_id
        }
        spare_identifier = session.get(Firearm, spare_id).firearm_id
        assert firearm_ids == {
            spare_identifier,
            base_data["pistol_firearm_id"],
        }
        assert session.get(Firearm, spare_id).custody_status == "issued"
        designated = session.get(Firearm, base_data["rifle_id"])
        assert designated.custody_status == "stored"
        assert designated.condition_status == "unserviceable"
        assert any(
            "Replacement for designated" in line.inspection_remarks
            for line in issuance.lines
            if line.firearm_id == spare_id
        )
        issuance_id = issuance.id

    return_dialog = transactions.ReturnDialog(actor=admin)
    return_dialog.scan.setText("ARM-REPL-0001")
    return_dialog._scan_armory_card()
    assert return_dialog.current_issue is not None
    assert return_dialog.current_issue.id == issuance_id
    assert return_dialog.identity.isChecked() is True
    return_dialog.acknowledged.setChecked(True)
    return_dialog._save()
    _accepted(return_dialog)
    with db.session_scope() as session:
        assert session.get(Firearm, spare_id).custody_status == "stored"
        assert session.get(Transaction, issuance_id).status == "closed"


def test_full_armory_lifecycle_offscreen(qt_app, lifecycle_data, quiet_ui, monkeypatch):
    admin_id = lifecycle_data["admin_id"]
    unit_id = lifecycle_data["unit_id"]
    tmp_path: Path = lifecycle_data["tmp_path"]

    with db.session_scope() as session:
        admin = session.get(LocalUser, admin_id)

    # Register a rifle and pistol through the inventory dialogs.
    rifle_dialog = forms.FirearmDialog(actor=admin)
    rifle_dialog.serial.setText("UI-RIFLE-001")
    rifle_dialog.butt.setText("UI-R-1")
    rifle_dialog.manufacturer.setText("Colt")
    rifle_dialog.model.setText("M4")
    rifle_dialog.caliber.setText("5.56")
    rifle_dialog.unit.setCurrentIndex(rifle_dialog.unit.findData(unit_id))
    rifle_dialog._save()
    _accepted(rifle_dialog)

    pistol_dialog = forms.FirearmDialog(actor=admin)
    pistol_dialog.serial.setText("UI-PISTOL-001")
    pistol_dialog.butt.setText("UI-P-1")
    pistol_dialog.weapon_type.setCurrentIndex(
        pistol_dialog.weapon_type.findData("pistol")
    )
    pistol_dialog.manufacturer.setText("Glock")
    pistol_dialog.model.setText("17")
    pistol_dialog.caliber.setText("9mm")
    pistol_dialog.unit.setCurrentIndex(pistol_dialog.unit.findData(unit_id))
    pistol_dialog._save()
    _accepted(pistol_dialog)

    # Register the ammunition lot used for the partial return.
    ammo_dialog = forms.AmmunitionDialog(actor=admin)
    ammo_dialog.nomenclature.setText("5.56 mm Ball")
    ammo_dialog.caliber.setText("5.56")
    ammo_dialog.ammo_type.setText("Ball")
    ammo_dialog.lot.setText("UI-LOT-1")
    ammo_dialog.quantity.setValue(100)
    ammo_dialog.unit.setCurrentIndex(ammo_dialog.unit.findData(unit_id))
    ammo_dialog._save()
    _accepted(ammo_dialog)

    # Add and authorise the receiving person.
    person_dialog = forms.PersonnelDialog(actor=admin)
    person_dialog.username.setText("ui.soldier")
    person_dialog.rank.setText("SSg")
    person_dialog.first.setText("UI")
    person_dialog.last.setText("Soldier")
    person_dialog.serial.setText("UI-900001")
    person_dialog.branch.setText("PAF")
    person_dialog.unit.setCurrentIndex(person_dialog.unit.findData(unit_id))
    person_dialog.authorized.setChecked(True)
    person_dialog._save()
    _accepted(person_dialog)

    with db.session_scope() as session:
        rifle = session.query(Firearm).filter_by(serial_number="UI-RIFLE-001").one()
        pistol = session.query(Firearm).filter_by(serial_number="UI-PISTOL-001").one()
        lot = session.query(Ammunition).filter_by(lot_number="UI-LOT-1").one()
        person = session.query(Personnel).filter_by(username="ui.soldier").one()
        rifle.basic_load_rounds = 180
        rifle.basic_load_magazines = 6
        rifle.basic_load_magazine_label = "Long Mag"
        pistol.basic_load_rounds = 45
        pistol.basic_load_magazines = 3
        pistol.basic_load_magazine_label = "Pistol Mag"
        person.armory_card_number = "ARM-UI-000001"
        session.flush()
        rifle_id, pistol_id = rifle.id, pistol.id
        lot_id, person_id = lot.id, person.id

    # Designate both firearms through the assignment dialog.
    assignment_dialog = forms.AssignmentDialog(actor=admin, personnel_id=person_id)
    assignment_dialog.rifle.setCurrentIndex(
        assignment_dialog.rifle.findData(rifle_id)
    )
    assignment_dialog.pistol.setCurrentIndex(
        assignment_dialog.pistol.findData(pistol_id)
    )
    assignment_dialog._save()
    _accepted(assignment_dialog)

    with db.session_scope() as session:
        active = services.active_assignments(session, person_id)
        assert {row.assignment_type for row in active} == {"rifle", "pistol"}

    # A zero load on an already-designated firearm blocks the issue and must
    # not pre-fill ammunition for the still-configured pistol.
    with db.session_scope() as session:
        session.get(Firearm, rifle_id).basic_load_rounds = 0
        session.flush()
    blocked_dialog = transactions.IssueDialog(actor=admin)
    assert blocked_dialog.mode.currentData() is None
    assert blocked_dialog.scan.isEnabled() is False
    assert blocked_dialog.scan_now.isEnabled() is False
    blocked_dialog.scan.setText("TOWEMS-ARMORY:ARM-UI-000001")
    blocked_dialog._scan_armory_card()
    assert blocked_dialog.current_person_id is None
    assert blocked_dialog.release.isEnabled() is False
    assert quiet_ui.messages[-1][0] == "warning"
    quiet_ui.messages.clear()
    blocked_dialog.mode.setCurrentIndex(
        blocked_dialog.mode.findData("emergency")
    )
    assert blocked_dialog.scan.isEnabled() is True
    assert blocked_dialog.scan_now.isEnabled() is True
    blocked_dialog.scan.setText("TOWEMS-ARMORY:ARM-UI-000001")
    blocked_dialog._scan_armory_card()
    assert blocked_dialog.current_person_id == person_id
    assert blocked_dialog.mode.currentData() == "emergency"
    assert blocked_dialog.release.isEnabled() is False
    assert "ISSUE BLOCKED" in blocked_dialog.summary.text()
    assert blocked_dialog.ammo_default_note.text() == ""
    assert all(widget["quantity"].value() == 0 for widget in blocked_dialog.ammo_widgets)
    blocked_dialog.close()
    with db.session_scope() as session:
        session.get(Firearm, rifle_id).basic_load_rounds = 180
        session.flush()

    # Issue both firearms and ten rounds through the issue dialog.
    issue_dialog = transactions.IssueDialog(actor=admin)
    assert issue_dialog.mode.currentData() is None
    issue_dialog.mode.setCurrentIndex(issue_dialog.mode.findData("emergency"))
    issue_dialog.scan.setText("ARM-UI-000001")
    issue_dialog._scan_armory_card()
    assert issue_dialog.current_person_id == person_id
    assert issue_dialog.release.isEnabled() is True
    assert len(issue_dialog.ammo_widgets) == 1
    issue_dialog.ammo_widgets[0]["quantity"].setValue(10)
    issue_dialog._save()
    _accepted(issue_dialog)
    issuance_id = issue_dialog.transaction_id
    assert issuance_id is not None

    with db.session_scope() as session:
        issuance = session.get(Transaction, issuance_id)
        assert issuance is not None and issuance.status == "open"
        assert issuance.purpose == "DEFCON / EMERGENCY ISSUE"
        assert issuance.releasing_armorer == admin.display_name
        assert issuance.transaction_at is not None
        assert issuance.created_by == admin.username
        assert issuance.armorer_label == "Issued By"
        issued_lot = session.get(Ammunition, lot_id)
        assert issued_lot.stock_balance == 90
        assert issued_lot.quantity_issued == 10
        assert session.get(Firearm, rifle_id).custody_status == "issued"

    # Receive a partial ammunition return.  The UI must record the shortfall
    # automatically rather than merely lowering the stock.
    return_dialog = transactions.ReturnDialog(actor=admin)
    assert return_dialog.armorer_value.text() == admin.display_name
    return_dialog.scan.setText("ARM-UI-000001")
    return_dialog._scan_armory_card()
    assert return_dialog.current_issue is not None
    assert return_dialog.current_issue.id == issuance_id
    assert return_dialog.identity.isChecked() is True
    assert len(return_dialog.ammo_widgets) == 1
    return_dialog.ammo_widgets[0]["quantity"].setValue(8)
    return_dialog.ammo_widgets[0]["note"].setText("Two rounds consumed on range.")
    return_dialog.identity.setChecked(True)
    return_dialog.acknowledged.setChecked(True)
    return_dialog.discrepancies.setPlainText("Range consumption reconciliation.")
    return_dialog._save()
    _accepted(return_dialog)
    return_id = return_dialog.transaction_id
    assert return_id is not None

    with db.session_scope() as session:
        returned = session.get(Transaction, return_id)
        issuance = session.get(Transaction, issuance_id)
        returned_lot = session.get(Ammunition, lot_id)
        assert returned is not None and returned.status == "closed"
        assert returned.releasing_armorer == admin.display_name
        assert returned.transaction_at is not None
        assert returned.armorer_label == "Armorer on Duty"
        assert issuance is not None and issuance.status == "closed"
        assert "not returned 2" in returned.discrepancy_notes
        assert "returned 8" in returned.discrepancy_notes
        assert returned_lot.stock_balance == 98
        assert returned_lot.quantity_issued == 0
        assert session.get(Firearm, rifle_id).custody_status == "stored"
        assert session.get(Firearm, pistol_id).custody_status == "stored"
        return_line = next(
            line for line in returned.lines if line.ammunition_id == lot_id
        )
        assert return_line.quantity == 8

    # Both issue and return dialogs must have produced PDF receipts.
    receipt_files = sorted(config.receipts_dir().glob("*.pdf"))
    assert len(receipt_files) == 2
    assert all(path.read_bytes().startswith(b"%PDF") for path in receipt_files)
    assert any("ARM-ISS-" in path.name for path in receipt_files)
    assert any("ARM-RET-" in path.name for path in receipt_files)

    # The return page no longer has an open issue, while history retains both
    # the issuance and the return.
    issue_page = pages_ops.IssuePage(admin)
    return_page = pages_ops.ReturnPage(admin)
    assert not hasattr(issue_page, "table")
    assert not hasattr(return_page, "table")
    assert "WITHDRAW FIREARMS opens" in issue_page.summary.text()
    assert "RECEIVE RETURN opens" in return_page.summary.text()
    history_page = pages_ops.TransactionsPage(admin)
    assert history_page.table.rowCount() == 2
    history_page.type.setCurrentIndex(history_page.type.findData("return"))
    history_page.refresh()
    assert history_page.table.rowCount() == 1

    # The transaction report must expose the discrepancy, and the actual report
    # screen must produce both PDF and Excel files.
    report_page = pages_admin.ReportsPage(admin)
    report_page.report_type.setCurrentIndex(
        report_page.report_type.findData("transactions")
    )
    report_page.from_date.setDate(QDate.currentDate().addMonths(-1))
    report_page.to_date.setDate(QDate.currentDate())
    report_page.refresh()
    spec = report_page._current
    assert spec is not None
    discrepancy_column = spec["headers"].index("Discrepancies")
    assert any(
        "not returned 2" in str(row[discrepancy_column]) for row in spec["rows"]
    )

    pdf_path = tmp_path / "transactions-report.pdf"
    _SaveFileDialog.path = str(pdf_path)
    monkeypatch.setattr(pages_admin, "QFileDialog", _SaveFileDialog)
    monkeypatch.setattr(pages_admin, "confirm", lambda *_args, **_kwargs: False)
    report_page._pdf()
    assert pdf_path.is_file() and pdf_path.read_bytes().startswith(b"%PDF")

    excel_path = tmp_path / "transactions-report.xlsx"
    _SaveFileDialog.path = str(excel_path)
    report_page._excel()
    workbook = load_workbook(excel_path)
    assert workbook.sheetnames
    sheet = workbook[workbook.sheetnames[0]]
    values = [str(cell.value or "") for row in sheet.iter_rows() for cell in row]
    assert any("not returned 2" in value for value in values)

    # Receipts and reports are generated locally; no TOWEMS request or sync
    # history should be created by this lifecycle.
    with db.session_scope() as session:
        assert session.query(SyncHistory).count() == 0
        assert session.query(Transaction).count() == 2
