"""Issuance, deposit/return and transaction detail dialogs."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from sqlalchemy import select
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import db, services
from ..models import Ammunition, Firearm, LocalUser, Mission, Personnel, Transaction
from .camera import CameraPanel
from .receipts import offer_receipt
from .widgets import button, label



def _readonly(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(str(text or ""))
    item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
    item.setToolTip(str(text or ""))
    return item


def _blocked(text: str) -> QTableWidgetItem:
    item = _readonly(text)
    item.setForeground(QBrush(QColor("#b42318")))
    return item


def _table(headers: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setAlternatingRowColors(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    table.horizontalHeader().setStretchLastSection(True)
    table.setSelectionMode(QTableWidget.NoSelection)
    return table


def _set_columns(table: QTableWidget, widths: list[int]) -> None:
    header = table.horizontalHeader()
    for index, width in enumerate(widths):
        header.setSectionResizeMode(index, QHeaderView.Interactive)
        table.setColumnWidth(index, width)
    header.setSectionResizeMode(len(widths), QHeaderView.Stretch)
    table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)


EMERGENCY_ISSUANCE_PURPOSE = "DEFCON / EMERGENCY ISSUE"


def _readonly_field(placeholder: str = "") -> QLineEdit:
    field = QLineEdit()
    field.setReadOnly(True)
    field.setFocusPolicy(Qt.NoFocus)
    field.setPlaceholderText(placeholder)
    return field


def _camera_panel() -> CameraPanel:
    panel = CameraPanel()
    panel.setMinimumWidth(300)
    panel.setMaximumWidth(360)
    panel.setMinimumHeight(280)
    return panel


class IssueDialog(QDialog):
    def __init__(
        self,
        parent=None,
        *,
        actor: LocalUser,
        personnel_id: int | None = None,
        mission_id: int | None = None,
    ):
        super().__init__(parent)
        self.actor_id = actor.id
        self.armorer_name = actor.display_name or actor.username
        self.transaction_id: int | None = None
        self.current_person: Personnel | None = None
        self.current_person_id: int | None = None
        self.current_row: dict | None = None
        self.pending_person_id = personnel_id
        self.firearm_widgets: list[dict] = []
        self.ammo_widgets: list[dict] = []

        self.setWindowTitle("Withdraw firearms and ammunition")
        self.setModal(True)
        self.setMinimumSize(1200, 820)
        self.resize(1200, 820)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(10)
        root.addWidget(label("WITHDRAW FIREARMS", "PageTitle"))
        root.addWidget(
            label(
                "Select the issuance basis first, then scan the Armory Card. "
                "The designated firearms and basic ammunition load are filled "
                "automatically; verify the details and withdraw.",
                "PageSubtitle",
                wrap=True,
            )
        )

        body = QHBoxLayout()
        body.setSpacing(14)
        column = QWidget()
        form = QVBoxLayout(column)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(10)

        basis = QFormLayout()
        basis.setSpacing(8)
        self.mode = QComboBox()
        self.mode.addItem("Select the issuance basis…", None)
        self.mode.addItem("DEFCON / EMERGENCY — no Mission Order", "emergency")
        self.mode.addItem("MISSION ORDER — link an approved order", "mission")
        self.mode.addItem("REGULAR / NON-MISSION — record a purpose", "regular")
        self.mission = QComboBox()
        self.mission.setEnabled(False)
        self.purpose = QLineEdit()
        self.purpose.setPlaceholderText("Reason / authority for regular issuance")
        basis.addRow("Issuance basis *", self.mode)
        basis.addRow("Mission Order", self.mission)
        self.mission_label = basis.labelForField(self.mission)
        basis.addRow("Purpose / authority", self.purpose)
        self.purpose_label = basis.labelForField(self.purpose)

        scan_row = QHBoxLayout()
        self.scan = QLineEdit()
        self.scan.setPlaceholderText(
            "Scan the personnel Armory Card QR here (USB scanner + Enter)"
        )
        self.scan.setToolTip(
            "Scan the QR code on the CR80 armory card. The card holder and their "
            "designated firearms are loaded immediately."
        )
        self.scan_now = button("SCAN CARD")
        self.scan_now.clicked.connect(self._scan_armory_card)
        clear_scan = button("CLEAR", ghost=True)
        clear_scan.clicked.connect(self._clear_scan)
        scan_row.addWidget(self.scan, 1)
        scan_row.addWidget(self.scan_now)
        scan_row.addWidget(clear_scan)
        basis.addRow("Armory Card *", scan_row)
        form.addLayout(basis)

        self.summary = label(
            "Select an issuance basis and scan the Armory Card.",
            "Muted",
            wrap=True,
        )
        form.addWidget(self.summary)

        details = QHBoxLayout()
        left = QFormLayout()
        right = QFormLayout()
        self.name_value = _readonly_field("Scan a card to load the receiver")
        self.serial_value = _readonly_field()
        self.unit_value = _readonly_field()
        self.card_value = _readonly_field()
        self.contact_value = _readonly_field()
        self.issued_by_value = _readonly_field()
        self.issued_by_value.setText(self.armorer_name)
        self.time_value = _readonly_field()
        left.addRow("Name", self.name_value)
        left.addRow("Serial No.", self.serial_value)
        left.addRow("Unit / office", self.unit_value)
        right.addRow("Armory ID", self.card_value)
        right.addRow("Contact No.", self.contact_value)
        right.addRow("Issued by", self.issued_by_value)
        right.addRow("Date / time", self.time_value)
        details.addLayout(left, 1)
        details.addLayout(right, 1)
        form.addLayout(details)

        form.addWidget(label("ASSIGNED FIREARMS TO WITHDRAW", "SectionTitle"))
        self.firearm_table = _table(
            ["Type", "Firearm", "Butt No.", "Serial No.", "Condition", "Basic load"]
        )
        _set_columns(self.firearm_table, [70, 250, 95, 140, 95])
        self.firearm_table.setWordWrap(False)
        self.firearm_table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.firearm_table.setFixedHeight(125)
        form.addWidget(self.firearm_table)
        self.firearm_note = label("", "Muted", wrap=True)
        form.addWidget(self.firearm_note)

        form.addWidget(label("AMMUNITION BASIC LOAD", "SectionTitle"))
        self.ammo_table = _table(
            ["Nomenclature", "Caliber / lot", "Available", "Issue qty"]
        )
        _set_columns(self.ammo_table, [275, 285, 120])
        self.ammo_table.setWordWrap(False)
        self.ammo_table.setFixedHeight(105)
        form.addWidget(self.ammo_table)
        self.magazine_note = label("", "Muted", wrap=True)
        form.addWidget(self.magazine_note)
        self.ammo_default_note = label("", "Muted", wrap=True)
        form.addWidget(self.ammo_default_note)
        form.addWidget(
            label(
                "Card scan verifies the receiver's identity. WITHDRAW records the "
                "receipt acknowledgement and generates the transaction receipt.",
                "Muted",
                wrap=True,
            )
        )

        form.addStretch(1)
        body.addWidget(column, 1)
        self.camera = _camera_panel()
        body.addWidget(self.camera)
        root.addLayout(body, 1)

        actions = QHBoxLayout()
        actions.addStretch(1)
        cancel = button("CANCEL", danger=True)
        cancel.clicked.connect(self.reject)
        self.release = button("WITHDRAW", primary=True)
        self.release.setMinimumWidth(180)
        self.release.setEnabled(False)
        self.release.clicked.connect(self._save)
        actions.addWidget(cancel)
        actions.addWidget(self.release)
        root.addLayout(actions)

        self._load_missions(mission_id)
        if mission_id is not None:
            self.mode.setCurrentIndex(max(0, self.mode.findData("mission")))
        else:
            self.mode.setCurrentIndex(0)
        if mission_id is not None:
            index = self.mission.findData(mission_id)
            if index >= 0:
                self.mission.setCurrentIndex(index)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self.mission.currentIndexChanged.connect(self._mission_changed)
        self.purpose.textChanged.connect(self._update_release_state)
        self.scan.returnPressed.connect(self._scan_armory_card)

        self._mode_changed()
        self._focus_start()

    def done(self, result: int) -> None:
        self.camera.stop()
        super().done(result)

    def _load_missions(self, selected_id: int | None = None):
        self.mission.clear()
        self.mission.addItem("Select an approved Mission Order…", None)
        with db.session_scope() as session:
            missions = services.mission_rows(session, only_ready=True)
            for mission in missions:
                self.mission.addItem(
                    f"{mission.mission_number} · {mission.title}",
                    mission.id,
                )
                if mission.id == selected_id:
                    self.mission.setCurrentIndex(self.mission.count() - 1)

    def _mode_changed(self):
        mode = self.mode.currentData()
        basis_chosen = mode is not None
        mission_mode = mode == "mission"
        regular_mode = mode == "regular"
        mission_ready = not mission_mode or self.mission.currentData() is not None
        self.mission.setEnabled(mission_mode)
        self.mission.setVisible(mission_mode)
        if self.mission_label is not None:
            self.mission_label.setVisible(mission_mode)
        self.purpose.setVisible(regular_mode)
        if self.purpose_label is not None:
            self.purpose_label.setVisible(regular_mode)
        self.scan.setEnabled(basis_chosen)
        self.scan_now.setEnabled(basis_chosen)
        self.scan.setPlaceholderText(
            "Scan the personnel Armory Card QR here (USB scanner + Enter)"
            if basis_chosen
            else "Choose the issuance basis before scanning the Armory Card"
        )
        if basis_chosen and self.current_person_id is not None:
            self._load_person(self.current_person_id)
        elif basis_chosen and mission_ready and self.pending_person_id is not None:
            person_id = self.pending_person_id
            self.pending_person_id = None
            self._load_person(person_id)
        else:
            self._clear_person()
            self._update_release_state()
            if not basis_chosen:
                self.mode.setFocus()
            elif mission_mode and self.mission.currentData() is None:
                self.mission.setFocus()
            else:
                self.scan.setFocus()

    def _mission_changed(self):
        if self.current_person_id is not None:
            self._load_person(self.current_person_id)
        elif (
            self.pending_person_id is not None
            and self.mode.currentData() == "mission"
            and self.mission.currentData() is not None
        ):
            person_id = self.pending_person_id
            self.pending_person_id = None
            self._load_person(person_id)
        else:
            self._clear_person()
            self._update_release_state()
            if self.mode.currentData() == "mission" and self.mission.currentData() is None:
                self.mission.setFocus()
            else:
                self.scan.setFocus()

    def _scan_armory_card(self):
        if self.mode.currentData() is None:
            QMessageBox.warning(
                self,
                "Select the issuance basis",
                "Choose Mission Order, DEFCON/emergency, or Regular before "
                "scanning the Armory Card.",
            )
            self.mode.setFocus()
            return
        if self.mode.currentData() == "mission" and self.mission.currentData() is None:
            QMessageBox.warning(
                self,
                "Select the Mission Order",
                "Choose the approved Mission Order before scanning the Armory Card.",
            )
            self.mission.setFocus()
            return
        payload = self.scan.text().strip()
        if not payload:
            QMessageBox.warning(self, "Scan Armory ID", "Scan or enter an Armory ID card.")
            self.scan.setFocus()
            return
        try:
            with db.session_scope() as session:
                person = services.personnel_by_armory_card(session, payload)
                person_id = person.id if person is not None else None
        except Exception as exc:
            QMessageBox.critical(self, "Armory ID lookup failed", str(exc))
            return
        if person_id is None:
            QMessageBox.warning(
                self,
                "Armory ID not found",
                "This card is not in the current armory unit's synchronized roster. "
                "Run synchronization and try again.",
            )
            self.scan.selectAll()
            self.scan.setFocus()
            return
        self._load_person(person_id)
        self.scan.clear()

    def _load_person(self, person_id: int):
        mode = self.mode.currentData()
        mission_id = self.mission.currentData() if mode == "mission" else None
        if mode is None:
            self._clear_person()
            self.summary.setText(
                "Choose Mission Order, DEFCON/emergency, or Regular before scanning."
            )
            self.release.setEnabled(False)
            return
        if mode == "mission" and mission_id is None:
            self._clear_person()
            self.summary.setText("Select an approved Mission Order before scanning.")
            self.summary.setStyleSheet("")
            self.release.setEnabled(False)
            return
        try:
            with db.session_scope() as session:
                person = session.get(Personnel, person_id)
                if person is None:
                    self._clear_person()
                    self.summary.setText("The selected personnel record was not found.")
                    return
                person_unit_label = person.unit.label() if person.unit else ""
                unit = services.local_armory_unit(session)
                row = services.issue_readiness(session, person)
                blockers = list(row["blockers"])
                if unit is None:
                    blockers.append("The local armory unit is not configured.")
                elif person.unit_id != unit.id:
                    blockers.append("Personnel belongs to another armory unit.")
                mission = None
                if mission_id is not None:
                    mission = session.get(Mission, mission_id)
                    if mission is None:
                        blockers.append("The selected Mission Order was not found.")
                    elif unit is not None and mission.unit_id != unit.id:
                        blockers.append("The Mission Order belongs to another armory unit.")
                    else:
                        if not mission.order_ready:
                            blockers.append(
                                mission.order_error
                                or "The Mission Order is not ready for release."
                            )
                        if person.id not in services.mission_personnel_ids(
                            session, mission.id
                        ):
                            blockers.append("Personnel is not on this Mission Order.")
                open_issue = None
                if unit is not None:
                    open_issue = session.scalar(
                        select(Transaction).where(
                            Transaction.personnel_id == person.id,
                            Transaction.transaction_type == "issuance",
                            Transaction.status == "open",
                            Transaction.unit_id == unit.id,
                        )
                    )
                if open_issue is not None:
                    blockers.append(
                        f"Open issue {open_issue.reference_number} is not yet returned."
                    )
                row["blockers"] = blockers
                row["ready"] = not blockers
                row["mission_role"] = ""
        except Exception as exc:
            self._clear_person()
            self.summary.setText(f"Could not load the Armory Card: {exc}")
            return

        self.current_person = person
        self.current_person_id = person.id
        self.current_row = row
        self.name_value.setText(person.full_name)
        self.serial_value.setText(person.serial_number or "")
        self.unit_value.setText(person_unit_label)
        self.card_value.setText(person.armory_card_number or "")
        self.contact_value.setText(person.contact_number or "")
        self.time_value.setText(datetime.now().strftime("%d %b %Y · %H:%M:%S"))

        self.firearm_table.setRowCount(0)
        self.firearm_widgets = []
        for kind in ("rifle", "pistol"):
            designated = row.get(kind)
            if designated is None:
                continue
            options = list(row.get("choices", {}).get(kind) or [])
            row_index = self.firearm_table.rowCount()
            self.firearm_table.insertRow(row_index)
            self.firearm_table.setItem(row_index, 0, _readonly(kind.title()))
            combo = QComboBox()
            option_map: dict[int, Firearm] = {}
            if designated in options:
                combo.addItem(
                    f"{designated.firearm_id} · {designated.butt_number}",
                    designated.id,
                )
                option_map[designated.id] = designated
                selected = designated
            else:
                combo.addItem("Select an available replacement…", None)
                for option in options:
                    combo.addItem(
                        f"{option.firearm_id} · {option.butt_number} · "
                        f"{option.serial_number}",
                        option.id,
                    )
                    option_map[option.id] = option
                selected = None
            combo.setCurrentIndex(0)
            self.firearm_table.setCellWidget(row_index, 1, combo)
            widget = {
                "kind": kind,
                "row": row_index,
                "combo": combo,
                "options": option_map,
                "designated": designated,
                "weapon": selected,
                "reason": services.firearm_issue_blocker(designated),
            }
            combo.currentIndexChanged.connect(
                lambda _index=0, item=widget: self._weapon_changed(item)
            )
            self.firearm_widgets.append(widget)
            self._fill_firearm_row(widget)
        self.firearm_table.resizeRowsToContents()

        if blockers:
            self.summary.setText(
                f"ISSUE BLOCKED — {person.display_name}: " + " ".join(blockers)
            )
            self.summary.setStyleSheet("color: #b42318;")
            self.ammo_table.setRowCount(0)
            self.ammo_widgets = []
            self.magazine_note.setText("")
            self.ammo_default_note.setText("")
            self._update_release_state()
            self.scan.setFocus()
            return

        magazines = []
        for widget in self.firearm_widgets:
            weapon = widget["weapon"]
            if (
                weapon is not None
                and weapon.has_basic_load
                and weapon.basic_load_magazines
            ):
                magazines.append(
                    f"{weapon.basic_load_magazines} "
                    f"{weapon.basic_load_magazine_label or 'Mags'}"
                )
        self.magazine_note.setText(
            "Basic magazine allocation: " + " · ".join(magazines) if magazines else ""
        )
        self._load_ammunition()
        self._update_release_state()
        if self.release.isEnabled():
            self.release.setFocus()
        elif self.mode.currentData() == "regular" and not self.purpose.text().strip():
            self.purpose.setFocus()
        elif any(widget["weapon"] is None for widget in self.firearm_widgets):
            next(
                widget["combo"]
                for widget in self.firearm_widgets
                if widget["weapon"] is None
            ).setFocus()
        else:
            self.scan.setFocus()

    def _load_ammunition(self):
        self.ammo_table.setRowCount(0)
        self.ammo_widgets = []
        if (
            self.current_person_id is None
            or self.current_row is None
            or self.current_row.get("blockers")
        ):
            self.ammo_default_note.setText("")
            return
        weapon_ids = [
            widget["weapon"].id
            for widget in self.firearm_widgets
            if widget["weapon"] is not None
        ]
        with db.session_scope() as session:
            lots = [
                lot
                for lot in services.ammunition_rows(
                    session, serviceability="serviceable"
                )
                if lot.stock_balance > 0
            ]
            firearms = (
                list(
                    session.scalars(
                        select(Firearm).where(Firearm.id.in_(weapon_ids))
                    )
                )
                if weapon_ids
                else []
            )
            quantities, shortfalls = services.basic_load_allocations_for_firearms(
                session, firearms
            )
        lots.sort(key=lambda lot: (lot.id not in quantities, lot.id))
        for lot in lots:
            row_index = self.ammo_table.rowCount()
            self.ammo_table.insertRow(row_index)
            self.ammo_table.setItem(
                row_index, 0, _readonly(f"{lot.nomenclature} ({lot.ammunition_id})")
            )
            self.ammo_table.setItem(
                row_index, 1, _readonly(f"{lot.caliber} / lot {lot.lot_number}")
            )
            self.ammo_table.setItem(
                row_index, 2, _readonly(f"{lot.stock_balance} {lot.unit_of_measure}")
            )
            quantity = QSpinBox()
            quantity.setRange(0, int(lot.stock_balance))
            quantity.setValue(
                min(int(quantities.get(lot.id, 0)), int(lot.stock_balance))
            )
            quantity.setAlignment(Qt.AlignRight)
            self.ammo_table.setCellWidget(row_index, 3, quantity)
            self.ammo_widgets.append({"quantity": quantity, "lot": lot})
        self.ammo_table.resizeRowsToContents()

        selected = []
        for widget in self.ammo_widgets:
            amount = widget["quantity"].value()
            if amount:
                lot = widget["lot"]
                selected.append(
                    f"{amount} {lot.caliber} ({lot.lot_number})"
                )
        notes = []
        if selected:
            notes.append("Basic load pre-filled: " + " · ".join(selected))
        elif lots:
            notes.append(
                "No basic-load quantity is available; set a lot quantity or "
                "withdraw the firearms only."
            )
        else:
            notes.append("No serviceable ammunition is in stock.")
        if shortfalls:
            notes.append("Stock check: " + " ".join(shortfalls))
        if not weapon_ids:
            notes.append(
                "Select an available replacement firearm to pre-fill its basic load."
            )
        self.ammo_default_note.setText(" ".join(notes))

    def _fill_firearm_row(self, widget: dict):
        row = widget["row"]
        weapon = widget["weapon"]
        if weapon is None:
            for column in (2, 3, 4, 5):
                self.firearm_table.setItem(row, column, _readonly("—"))
            return
        self.firearm_table.setItem(row, 2, _readonly(weapon.butt_number))
        self.firearm_table.setItem(row, 3, _readonly(weapon.serial_number))
        self.firearm_table.setItem(
            row,
            4,
            _readonly(
                services.CONDITIONS.get(
                    weapon.condition_status, weapon.condition_status
                )
            ),
        )
        if weapon.has_basic_load:
            self.firearm_table.setItem(
                row, 5, _readonly(services.basic_load_label(weapon))
            )
        else:
            self.firearm_table.setItem(row, 5, _blocked("NOT CONFIGURED — BLOCKED"))

    def _weapon_changed(self, widget: dict):
        widget["weapon"] = widget["options"].get(widget["combo"].currentData())
        self._fill_firearm_row(widget)
        self._load_ammunition()
        self._update_release_state()

    def _refresh_replacement_note(self):
        notes = []
        for widget in self.firearm_widgets:
            if widget["weapon"] is None:
                notes.append(
                    f"Designated {widget['kind']} "
                    f"{widget['designated'].butt_number} {widget['reason']}; "
                    "select an available replacement."
                )
            elif widget["designated"].id != widget["weapon"].id:
                notes.append(
                    f"Replacement {widget['kind']} {widget['weapon'].butt_number} "
                    "will be returned against this withdrawal."
                )
        self.firearm_note.setText(" ".join(notes))

    def _clear_person(self):
        self.current_person = None
        self.current_person_id = None
        self.current_row = None
        for field in (
            self.name_value,
            self.serial_value,
            self.unit_value,
            self.card_value,
            self.contact_value,
            self.time_value,
        ):
            field.clear()
        self.firearm_table.setRowCount(0)
        self.firearm_widgets = []
        self.ammo_table.setRowCount(0)
        self.ammo_widgets = []
        self.magazine_note.setText("")
        self.ammo_default_note.setText("")
        self.firearm_note.setText("")
        self.summary.setStyleSheet("")
        self.summary.setText(self._default_summary())
        self.release.setEnabled(False)

    def _default_summary(self) -> str:
        if self.mode.currentData() is None:
            return (
                "Choose Mission Order, DEFCON/emergency, or Regular first; "
                "the Armory Card scan is enabled once the basis is selected."
            )
        if self.mode.currentData() == "mission" and self.mission.currentData() is None:
            return "Select an approved Mission Order before scanning."
        return "Scan the Armory Card to load the designated firearms and basic load."

    def _clear_scan(self):
        self.scan.clear()
        self._clear_person()
        self.scan.setFocus()

    def _update_release_state(self):
        blockers = self.current_row.get("blockers") if self.current_row else None
        missing = [
            widget for widget in self.firearm_widgets if widget["weapon"] is None
        ]
        ready = bool(
            self.mode.currentData() is not None
            and self.current_person_id is not None
            and self.current_row is not None
            and not blockers
            and not missing
        )
        if self.mode.currentData() == "mission" and self.mission.currentData() is None:
            ready = False
        if self.mode.currentData() == "regular" and not self.purpose.text().strip():
            ready = False
        self.release.setEnabled(ready)
        tooltip = list(blockers or [])
        tooltip += [
            f"Select an available {widget['kind']} replacement."
            for widget in missing
        ]
        self.release.setToolTip("\n".join(tooltip))
        self._refresh_replacement_note()
        if (
            self.current_person is not None
            and self.current_row is not None
            and not blockers
        ):
            unit = self.unit_value.text() or "No unit"
            if missing:
                text = (
                    "select a replacement for "
                    + ", ".join(widget["kind"] for widget in missing)
                    + " to continue."
                )
                color = "#b42318"
            elif (
                self.mode.currentData() == "regular"
                and not self.purpose.text().strip()
            ):
                text = "enter the purpose/authority to continue."
                color = "#b7791f"
            else:
                text = "ready to withdraw."
                color = "#067647"
            self.summary.setText(
                f"CARD VERIFIED — {self.current_person.display_name} · {unit} · {text}"
            )
            self.summary.setStyleSheet(f"color: {color};")

    def _focus_start(self):
        if self.mode.currentData() is None:
            self.mode.setFocus()
        elif self.mode.currentData() == "mission" and self.mission.currentData() is None:
            self.mission.setFocus()
        elif self.release.isEnabled():
            self.release.setFocus()
        else:
            self.scan.setFocus()

    def _save(self):
        mode = self.mode.currentData()
        if mode is None:
            QMessageBox.warning(
                self,
                "Withdrawal",
                "Choose Mission Order, DEFCON/emergency, or Regular first.",
            )
            self.mode.setFocus()
            return
        if mode == "mission" and self.mission.currentData() is None:
            QMessageBox.warning(self, "Withdrawal", "Choose an approved Mission Order.")
            return
        if self.current_person is None or self.current_row is None:
            QMessageBox.warning(self, "Withdrawal", "Scan the receiver's Armory Card.")
            return
        if self.current_row.get("blockers"):
            QMessageBox.warning(
                self,
                "Withdrawal blocked",
                "This person is not ready for withdrawal:\n\n"
                + "\n".join(self.current_row["blockers"]),
            )
            return
        if mode == "regular" and not self.purpose.text().strip():
            QMessageBox.warning(
                self, "Withdrawal", "Give the purpose or authority for a regular issue."
            )
            return

        if any(widget["weapon"] is None for widget in self.firearm_widgets):
            QMessageBox.warning(
                self,
                "Select a replacement",
                "Choose an available replacement for each unavailable designated "
                "firearm before withdrawing.",
            )
            return
        firearm_lines = [
            {
                "firearm_id": widget["weapon"].firearm_id,
                "butt_number": widget["weapon"].butt_number,
                "inspection_status": "serviceable",
                "inspection_remarks": "",
            }
            for widget in self.firearm_widgets
        ]
        ammunition_lines = [
            {"ammunition_id": widget["lot"].id, "quantity": widget["quantity"].value()}
            for widget in self.ammo_widgets
            if widget["quantity"].value() > 0
        ]
        purpose = ""
        if mode == "emergency":
            purpose = EMERGENCY_ISSUANCE_PURPOSE
        elif mode == "regular":
            purpose = self.purpose.text().strip()
        try:
            with db.session_scope() as session:
                actor = session.get(LocalUser, self.actor_id)
                transaction = services.issue_firearms(
                    session,
                    actor=actor,
                    personnel_id=self.current_person.id,
                    mission_id=(
                        self.mission.currentData() if mode == "mission" else None
                    ),
                    purpose=purpose,
                    firearm_lines=firearm_lines,
                    ammunition_lines=ammunition_lines,
                    identity_verified=True,
                    acknowledged=True,
                    acknowledgement_name=self.current_person.full_name,
                    inspection_remarks="",
                    supporting_documents="",
                )
                self.transaction_id = transaction.id
        except Exception as exc:
            QMessageBox.critical(self, "Withdrawal failed", str(exc))
            return
        offer_receipt(
            self,
            self.transaction_id,
            generated_by=self.current_person.full_name,
        )
        self.accept()


class ReturnDialog(QDialog):
    def __init__(
        self,
        parent=None,
        *,
        actor: LocalUser,
        issuance_id: int | None = None,
    ):
        super().__init__(parent)
        self.actor_id = actor.id
        self.armorer_name = actor.display_name or actor.username
        self.transaction_id: int | None = None
        self.current_issue: Transaction | None = None
        self.firearm_widgets: list[dict] = []
        self.ammo_widgets: list[dict] = []
        self.setWindowTitle("Deposit / return firearms and ammunition")
        self.setModal(True)
        self.setMinimumSize(1200, 780)
        self.resize(1200, 820)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(10)
        root.addWidget(label("FIREARM AND AMMUNITION DEPOSIT / RETURN", "PageTitle"))
        root.addWidget(
            label(
                "Return all firearms from the original issue, verify identity and "
                "reconcile every ammunition line. Differences are recorded as discrepancies.",
                "PageSubtitle",
                wrap=True,
            )
        )
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(9)
        top = QFormLayout()
        scan_row = QHBoxLayout()
        self.scan = QLineEdit()
        self.scan.setPlaceholderText(
            "Scan the personnel Armory Card QR here (USB scanner + Enter)"
        )
        self.scan.setToolTip(
            "Scan the QR code on the CR80 armory card. The person's open "
            "issuance, firearms and ammunition are loaded immediately."
        )
        self.scan_now = button("SCAN CARD")
        self.scan_now.clicked.connect(self._scan_armory_card)
        clear_scan = button("CLEAR", ghost=True)
        clear_scan.clicked.connect(self._clear_scan)
        scan_row.addWidget(self.scan, 1)
        scan_row.addWidget(self.scan_now)
        scan_row.addWidget(clear_scan)
        top.addRow("Armory Card *", scan_row)
        self.armorer_value = _readonly_field()
        self.armorer_value.setText(self.armorer_name)
        top.addRow("Armorer on duty", self.armorer_value)
        layout.addLayout(top)
        self.summary = label(
            "Scan the Armory Card to load the person's open issuance.",
            "Muted",
            wrap=True,
        )
        layout.addWidget(self.summary)
        tabs = QTabWidget()
        firearm_page = QWidget()
        firearm_layout = QVBoxLayout(firearm_page)
        firearm_layout.setContentsMargins(8, 8, 8, 8)
        self.firearm_table = _table(
            ["Firearm ID", "Butt No.", "Type", "Serial No.", "Returned condition", "Remarks"]
        )
        self.firearm_table.setMinimumHeight(125)
        firearm_layout.addWidget(self.firearm_table)
        tabs.addTab(firearm_page, "1 · Firearms")
        ammo_page = QWidget()
        ammo_layout = QVBoxLayout(ammo_page)
        ammo_layout.setContentsMargins(8, 8, 8, 8)
        self.ammo_table = _table(
            ["Ammunition", "Lot", "Issued", "Returned", "Serviceability", "Discrepancy note"]
        )
        self.ammo_table.setMinimumHeight(160)
        ammo_layout.addWidget(self.ammo_table)
        ammo_layout.addWidget(
            label(
                "Returned quantity less than issued is recorded as a consumption / "
                "discrepancy in the return voucher.",
                "Muted",
                wrap=True,
            )
        )
        tabs.addTab(ammo_page, "2 · Ammunition reconciliation")
        accountability = QWidget()
        accountability_layout = QFormLayout(accountability)
        accountability_layout.setContentsMargins(10, 10, 10, 10)
        accountability_layout.setSpacing(9)
        self.identity = QCheckBox("I verified the returning person's identity")
        self.acknowledged = QCheckBox("The person acknowledged the deposit")
        self.ack_name = QLineEdit()
        self.ack_name.setPlaceholderText("Full name of the returning person")
        self.inspection = QPlainTextEdit()
        self.inspection.setFixedHeight(55)
        self.discrepancies = QPlainTextEdit()
        self.discrepancies.setFixedHeight(55)
        self.documents = QLineEdit()
        accountability_layout.addRow("", self.identity)
        accountability_layout.addRow("", self.acknowledged)
        accountability_layout.addRow("Acknowledged by *", self.ack_name)
        accountability_layout.addRow("Inspection remarks", self.inspection)
        accountability_layout.addRow("Additional discrepancies", self.discrepancies)
        accountability_layout.addRow("Supporting documents", self.documents)
        tabs.addTab(accountability, "3 · Accountability")
        layout.addWidget(tabs, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        body = QHBoxLayout()
        body.setSpacing(14)
        body.addWidget(scroll, 1)
        self.camera = _camera_panel()
        body.addWidget(self.camera)
        root.addLayout(body, 1)
        actions = QHBoxLayout()
        actions.addStretch(1)
        cancel = button("CANCEL")
        cancel.clicked.connect(self.reject)
        self.deposit = button("DEPOSIT AND GENERATE RECEIPT", primary=True)
        self.deposit.clicked.connect(self._save)
        actions.addWidget(cancel)
        actions.addWidget(self.deposit)
        root.addLayout(actions)
        self.scan.returnPressed.connect(self._scan_armory_card)
        self.deposit.setEnabled(False)
        if issuance_id is not None:
            self._load_issuance(issuance_id)

    def done(self, result: int) -> None:
        self.camera.stop()
        super().done(result)

    def _scan_armory_card(self):
        payload = self.scan.text().strip()
        if not payload:
            QMessageBox.warning(
                self, "Scan Armory ID", "Scan or enter an Armory ID card."
            )
            self.scan.setFocus()
            return
        try:
            with db.session_scope() as session:
                person = services.personnel_by_armory_card(session, payload)
                person_id = person.id if person is not None else None
                person_name = person.display_name if person is not None else ""
                issuance = (
                    services.open_issue_for_person(session, person_id)
                    if person_id is not None
                    else None
                )
                issuance_id = issuance.id if issuance is not None else None
        except Exception as exc:
            QMessageBox.critical(self, "Armory ID lookup failed", str(exc))
            return
        if person_id is None:
            QMessageBox.warning(
                self,
                "Armory ID not found",
                "This card is not in the current armory unit's synchronized roster. "
                "Run synchronization and try again.",
            )
            self.scan.selectAll()
            self.scan.setFocus()
            return
        if issuance_id is None:
            self._clear_issue()
            self.summary.setText(
                f"NO OPEN ISSUANCE — {person_name} has no firearm to deposit."
            )
            self.summary.setStyleSheet("color: #b42318;")
            self.scan.selectAll()
            self.scan.setFocus()
            return
        self._load_issuance(issuance_id)
        self.scan.clear()

    def _clear_scan(self):
        self.scan.clear()
        self._clear_issue()
        self.scan.setFocus()

    def _clear_issue(self):
        self.current_issue = None
        self.firearm_table.setRowCount(0)
        self.ammo_table.setRowCount(0)
        self.firearm_widgets = []
        self.ammo_widgets = []
        self.ack_name.clear()
        self.identity.setChecked(False)
        self.acknowledged.setChecked(False)
        self.inspection.clear()
        self.discrepancies.clear()
        self.documents.clear()
        self.summary.setText("Scan the Armory Card to load the person's open issuance.")
        self.summary.setStyleSheet("")
        self.deposit.setEnabled(False)

    def _load_issuance(self, issuance_id: int):
        self.firearm_table.setRowCount(0)
        self.ammo_table.setRowCount(0)
        self.firearm_widgets = []
        self.ammo_widgets = []
        self.current_issue = None
        self.deposit.setEnabled(False)
        with db.session_scope() as session:
            issuance = services.transaction_by_id(session, issuance_id)
            if issuance is None:
                self.summary.setText("The open issuance no longer exists.")
                return
            self.current_issue = issuance
            self.summary.setText(
                f"{issuance.reference_number} · {issuance.personnel_name} · "
                f"rank {issuance.rank or '—'} · "
                f"{issuance.unit_name or 'No unit'} · issued "
                f"{issuance.transaction_at:%Y-%m-%d %H:%M} · "
                f"{issuance.mission_order_reference or 'Standalone issue'} · "
                f"purpose: {issuance.purpose or '—'}"
            )
            self.ack_name.setText(issuance.personnel_name)
            for line in issuance.lines:
                if line.firearm_id:
                    row = self.firearm_table.rowCount()
                    self.firearm_table.insertRow(row)
                    self.firearm_table.setItem(row, 0, _readonly(line.firearm_id_snapshot))
                    self.firearm_table.setItem(row, 1, _readonly(line.butt_number_snapshot))
                    self.firearm_table.setItem(row, 2, _readonly(line.firearm_type.title()))
                    self.firearm_table.setItem(row, 3, _readonly(line.serial_number_snapshot))
                    condition = QComboBox()
                    for key, text in services.CONDITIONS.items():
                        condition.addItem(text, key)
                    self.firearm_table.setCellWidget(row, 4, condition)
                    remarks = QLineEdit()
                    self.firearm_table.setCellWidget(row, 5, remarks)
                    self.firearm_widgets.append(
                        {
                            "line": line,
                            "condition": condition,
                            "remarks": remarks,
                        }
                    )
                elif line.ammunition_id:
                    row = self.ammo_table.rowCount()
                    self.ammo_table.insertRow(row)
                    self.ammo_table.setItem(
                        row, 0, _readonly(f"{line.ammunition_name} ({line.ammunition_caliber})")
                    )
                    self.ammo_table.setItem(row, 1, _readonly(line.lot_number))
                    self.ammo_table.setItem(row, 2, _readonly(str(line.quantity)))
                    quantity = QSpinBox()
                    quantity.setRange(0, line.quantity)
                    quantity.setValue(line.quantity)
                    self.ammo_table.setCellWidget(row, 3, quantity)
                    serviceability = QComboBox()
                    for key, text in services.AMMO_CONDITIONS.items():
                        serviceability.addItem(text, key)
                    serviceability.setCurrentIndex(
                        max(0, serviceability.findData(line.condition_status))
                    )
                    self.ammo_table.setCellWidget(row, 4, serviceability)
                    note = QLineEdit()
                    note.setPlaceholderText("Explain missing / damaged rounds")
                    self.ammo_table.setCellWidget(row, 5, note)
                    self.ammo_widgets.append(
                        {
                            "line": line,
                            "quantity": quantity,
                            "serviceability": serviceability,
                            "note": note,
                        }
                    )
        self.firearm_table.resizeRowsToContents()
        self.ammo_table.resizeRowsToContents()
        self.identity.setChecked(True)
        self.deposit.setEnabled(True)

    def _save(self):
        if self.current_issue is None:
            QMessageBox.warning(
                self, "Return", "Scan the Armory Card to load the open issuance."
            )
            self.scan.setFocus()
            return
        if not self.identity.isChecked():
            QMessageBox.warning(self, "Return", "Verify the returning person's identity.")
            return
        if not self.acknowledged.isChecked():
            QMessageBox.warning(self, "Return", "The person must acknowledge the deposit.")
            return
        if not self.ack_name.text().strip():
            QMessageBox.warning(self, "Return", "Enter the acknowledgement name.")
            return
        firearm_lines = []
        for widget in self.firearm_widgets:
            line = widget["line"]
            firearm_lines.append(
                {
                    "firearm_id": line.firearm_id_snapshot,
                    "butt_number": line.butt_number_snapshot,
                    "condition_status": widget["condition"].currentData(),
                    "inspection_remarks": widget["remarks"].text(),
                }
            )
        ammunition_lines = []
        for widget in self.ammo_widgets:
            ammunition_lines.append(
                {
                    "line_id": widget["line"].id,
                    "quantity": widget["quantity"].value(),
                    "serviceability": widget["serviceability"].currentData(),
                    "discrepancy_note": widget["note"].text(),
                }
            )
        try:
            with db.session_scope() as session:
                actor = session.get(LocalUser, self.actor_id)
                transaction = services.return_firearms(
                    session,
                    actor=actor,
                    issuance_id=self.current_issue.id,
                    firearm_lines=firearm_lines,
                    ammunition_lines=ammunition_lines,
                    identity_verified=self.identity.isChecked(),
                    acknowledged=self.acknowledged.isChecked(),
                    acknowledgement_name=self.ack_name.text(),
                    inspection_remarks=self.inspection.toPlainText(),
                    discrepancy_notes=self.discrepancies.toPlainText(),
                    supporting_documents=self.documents.text(),
                )
                self.transaction_id = transaction.id
        except Exception as exc:
            QMessageBox.critical(self, "Return failed", str(exc))
            return
        offer_receipt(self, self.transaction_id, generated_by=self.ack_name.text())
        self.accept()


class TransactionDetailDialog(QDialog):
    def __init__(self, parent=None, *, transaction_id: int):
        super().__init__(parent)
        self.transaction_id = transaction_id
        self.setWindowTitle("Transaction detail")
        self.setModal(True)
        self.resize(960, 700)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(10)
        with db.session_scope() as session:
            transaction = services.transaction_by_id(session, transaction_id)
            if transaction is None:
                root.addWidget(label("The transaction no longer exists.", "PageTitle"))
                close = button("CLOSE", primary=True)
                close.clicked.connect(self.accept)
                root.addWidget(close)
                return
            title = label(
                f"{transaction.transaction_type.title()} · {transaction.reference_number}",
                "PageTitle",
            )
            subtitle = label(
                f"{transaction.status.title()} · {transaction.transaction_at:%Y-%m-%d %H:%M} · "
                f"{transaction.personnel_name} · {transaction.unit_name}",
                "PageSubtitle",
                wrap=True,
            )
            root.addWidget(title)
            root.addWidget(subtitle)
            info = QFormLayout()
            info.setSpacing(6)
            rows = [
                ("Mission Order", transaction.mission_order_reference or "Standalone / none"),
                ("Purpose / reason", transaction.purpose or "—"),
                (
                    transaction.armorer_label,
                    f"{transaction.releasing_armorer} · "
                    f"{transaction.transaction_at:%Y-%m-%d %H:%M}",
                ),
                ("Receiving person", transaction.receiving_personnel),
                ("Acknowledged by", transaction.acknowledgement_name),
                ("Supporting documents", transaction.supporting_documents),
                ("Discrepancies", transaction.discrepancy_notes),
                ("TOWEMS reference", transaction.remote_reference or "Not yet synchronized"),
            ]
            for key, value in rows:
                info.addRow(key, label(str(value or "—"), wrap=True))
            root.addLayout(info)
            tabs = QTabWidget()
            firearms = QTableWidget(0, 5)
            firearms.setHorizontalHeaderLabels(
                ["Firearm ID", "Butt No.", "Type", "Serial No.", "Condition"]
            )
            for line in transaction.lines:
                if not line.firearm_id:
                    continue
                row = firearms.rowCount()
                firearms.insertRow(row)
                for column, value in enumerate(
                    [
                        line.firearm_id_snapshot,
                        line.butt_number_snapshot,
                        line.firearm_type.title(),
                        line.serial_number_snapshot,
                        line.condition_status.title(),
                    ]
                ):
                    firearms.setItem(row, column, QTableWidgetItem(str(value or "")))
            firearms.verticalHeader().setVisible(False)
            firearms.horizontalHeader().setStretchLastSection(True)
            tabs.addTab(firearms, "Firearms")
            ammo = QTableWidget(0, 6)
            ammo.setHorizontalHeaderLabels(
                ["Nomenclature", "Caliber", "Lot", "Quantity", "UoM", "Condition"]
            )
            for line in transaction.lines:
                if not line.ammunition_id:
                    continue
                row = ammo.rowCount()
                ammo.insertRow(row)
                for column, value in enumerate(
                    [
                        line.ammunition_name,
                        line.ammunition_caliber,
                        line.lot_number,
                        line.quantity,
                        line.unit_of_measure,
                        line.condition_status.title(),
                    ]
                ):
                    ammo.setItem(row, column, QTableWidgetItem(str(value or "")))
            ammo.verticalHeader().setVisible(False)
            ammo.horizontalHeader().setStretchLastSection(True)
            tabs.addTab(ammo, "Ammunition")
            root.addWidget(tabs, 1)
        actions = QHBoxLayout()
        receipt = button("OPEN / PRINT RECEIPT")
        receipt.clicked.connect(self._receipt)
        close = button("CLOSE", primary=True)
        close.clicked.connect(self.accept)
        actions.addWidget(receipt)
        actions.addStretch(1)
        actions.addWidget(close)
        root.addLayout(actions)

    def _receipt(self):
        offer_receipt(self, self.transaction_id)
