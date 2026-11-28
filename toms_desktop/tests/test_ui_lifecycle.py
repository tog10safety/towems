"""Offscreen UI regression for the complete local armory lifecycle.

This test deliberately runs without the TOWEMS API.  It uses a temporary data
directory, drives the same PySide6 dialogs and report screen that operators use,
and checks the persisted audit trail, receipts and exports.
"""

from __future__ import annotations

import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from pathlib import Path

import pytest
from openpyxl import load_workbook
from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import QApplication, QDialog

from toms_armory import config, db, services
from toms_armory.models import (
    Ammunition,
    Firearm,
    LocalUser,
    Personnel,
    SyncHistory,
    Transaction,
)
from toms_armory.ui import forms, pages_admin, pages_ops, receipts, transactions


@pytest.fixture(scope="session")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication(["towems-armory-ui-test"])
    yield app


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

    # Issue both firearms and ten rounds through the issue dialog.
    issue_dialog = transactions.IssueDialog(actor=admin, personnel_id=person_id)
    assert issue_dialog.person.currentData() == person_id
    issue_dialog.purpose.setText("UI lifecycle range test")
    assert len(issue_dialog.ammo_widgets) == 1
    issue_dialog.ammo_widgets[0]["check"].setCheckState(Qt.Checked)
    issue_dialog.ammo_widgets[0]["quantity"].setValue(10)
    issue_dialog.identity.setChecked(True)
    issue_dialog.acknowledged.setChecked(True)
    issue_dialog._save()
    _accepted(issue_dialog)
    issuance_id = issue_dialog.transaction_id
    assert issuance_id is not None

    with db.session_scope() as session:
        issuance = session.get(Transaction, issuance_id)
        assert issuance is not None and issuance.status == "open"
        issued_lot = session.get(Ammunition, lot_id)
        assert issued_lot.stock_balance == 90
        assert issued_lot.quantity_issued == 10
        assert session.get(Firearm, rifle_id).custody_status == "issued"

    # Receive a partial ammunition return.  The UI must record the shortfall
    # automatically rather than merely lowering the stock.
    return_dialog = transactions.ReturnDialog(actor=admin, issuance_id=issuance_id)
    assert return_dialog.issue.currentData() == issuance_id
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
    return_page = pages_ops.ReturnPage(admin)
    assert return_page.table.rowCount() == 0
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
