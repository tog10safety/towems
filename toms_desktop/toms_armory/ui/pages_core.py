"""Dashboard, registers and designation screens."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import db, services
from ..models import Ammunition, Firearm, LocalUser
from ..security import has_permission
from .camera import CameraPanel
from .transactions import IssueDialog, ReturnDialog, TransactionDetailDialog
from .widgets import (
    DataTable,
    DebouncedSearch,
    PageHeader,
    Panel,
    StatCard,
    button,
    label,
)


class BasePage(QWidget):
    changed = Signal()
    navigate = Signal(str)

    def __init__(self, actor: LocalUser, parent=None):
        super().__init__(parent)
        self.actor = actor

    def refresh(self) -> None:
        pass

    def on_show(self) -> None:
        self.refresh()

    def permission(self, name: str) -> bool:
        return has_permission(self.actor.role, name)


class DashboardPage(BasePage):
    def __init__(self, actor: LocalUser, parent=None):
        super().__init__(actor, parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(14)
        header = PageHeader(
            "Armory dashboard",
            "Custody, stock and accountability at a glance.",
        )
        layout.addWidget(header)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(0)
        definitions = [
            ("firearms", "Firearms", "firearms", "Registered rifles and pistols"),
            ("stored", "Stored", "firearms", "Physically in the armory"),
            ("issued", "Issued", "transactions", "Custody outside the armory"),
            ("open", "Open issues", "return", "Awaiting deposit or return"),
            ("ammo", "Ammunition", "ammunition", "Rounds in stock"),
            ("due", "Inspection due", "firearms", "Not inspected in 30 days"),
            ("unserviceable", "Unserviceable", "firearms", "Maintenance or worse"),
        ]
        self.cards: dict[str, StatCard] = {}
        for index, (key, title, destination, hint) in enumerate(definitions):
            card = StatCard(title)
            card.setToolTip(hint)
            card.clicked.connect(lambda target=destination: self.navigate.emit(target))
            self.cards[key] = card
            grid.addWidget(card, 0, index)
        layout.addLayout(grid)
        lower = QHBoxLayout()
        lower.setSpacing(12)
        recent_panel = Panel("Recent transactions")
        self.recent = DataTable(
            ["Date", "Reference", "Type", "Personnel", "Status", "Firearms / ammunition"]
        )
        self.recent.setMinimumHeight(250)
        self.recent.doubleClicked.connect(self._open_transaction)
        recent_panel.add(self.recent)
        lower.addWidget(recent_panel, 3)

        right = QWidget()
        right.setMinimumWidth(320)
        right.setMaximumWidth(560)
        right.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(12)
        self.camera = CameraPanel()
        self.camera.setMinimumHeight(240)
        right_layout.addWidget(self.camera, 1)
        actions = Panel("Quick actions")
        self.issue_action = button("WITHDRAW", primary=True)
        self.issue_action.setToolTip("Open the withdrawal form")
        self.issue_action.clicked.connect(self._issue)
        self.issue_action.setEnabled(self.permission("issue"))
        self.return_action = button("RECEIVE")
        self.return_action.setToolTip("Open the deposit / return form")
        self.return_action.clicked.connect(self._receive)
        self.return_action.setEnabled(self.permission("return"))
        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        action_row.addWidget(self.issue_action, 1)
        action_row.addWidget(self.return_action, 1)
        actions.add_layout(action_row)
        right_layout.addWidget(actions)
        lower.addWidget(right, 2)
        layout.addLayout(lower, 1)

    def refresh(self):
        with db.session_scope() as session:
            data = services.dashboard(session)
        self.cards["firearms"].set_value(str(data["total"]))
        self.cards["stored"].set_value(str(data["stored"]))
        self.cards["issued"].set_value(str(data["issued"]))
        self.cards["open"].set_value(str(data["open_issues"]))
        self.cards["ammo"].set_value(f"{data['ammo_stock']:,}")
        self.cards["due"].set_value(str(data["inspection_due"]))
        self.cards["unserviceable"].set_value(str(data["unserviceable"]))
        rows = []
        ids = []
        for transaction in data["recent"]:
            items = len([line for line in transaction.lines if line.firearm_id])
            ammo = sum(line.quantity for line in transaction.lines if line.ammunition_id)
            rows.append(
                [
                    transaction.transaction_at.strftime("%m-%d %H:%M"),
                    transaction.reference_number,
                    transaction.transaction_type.title(),
                    transaction.personnel_name,
                    transaction.status.title(),
                    f"{items} firearm(s)" + (f" · {ammo} rounds" if ammo else ""),
                ]
            )
            ids.append(transaction.id)
        self.recent.set_data(rows, ids=ids, status_column=4)

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self.camera.start()

    def hideEvent(self, event):  # noqa: N802
        self.camera.stop()
        super().hideEvent(event)

    def _exec_transaction_dialog(self, dialog) -> int:
        # Only one process can hold the camera device, so a live dashboard feed
        # hands over to the form and resumes when the form closes.
        resume = self.camera.is_live
        if resume:
            self.camera.stop()
            dialog.camera.start()
        try:
            return dialog.exec()
        finally:
            if resume:
                self.camera.start()

    def _issue(self):
        dialog = IssueDialog(self, actor=self.actor)
        if self._exec_transaction_dialog(dialog) == QDialog.Accepted:
            self.refresh()
            self.changed.emit()

    def _receive(self):
        dialog = ReturnDialog(self, actor=self.actor)
        if self._exec_transaction_dialog(dialog) == QDialog.Accepted:
            self.refresh()
            self.changed.emit()

    def _open_transaction(self):
        transaction_id = self.recent.selected_id()
        if transaction_id:
            TransactionDetailDialog(self, transaction_id=transaction_id).exec()


class FirearmsPage(BasePage):
    def __init__(self, actor: LocalUser, parent=None):
        super().__init__(actor, parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(12)
        header = PageHeader(
            "Firearm inventory",
            "Synchronized from TOWEMS. View-only register; inventory changes are "
            "made in the TOWEMS web application.",
        )
        refresh = button("REFRESH")
        refresh.clicked.connect(self.refresh)
        header.add_action(refresh)
        layout.addWidget(header)
        filters = QHBoxLayout()
        self.search = DebouncedSearch("Search Firearm ID, butt, serial, model…")
        self.search.changed.connect(self.refresh)
        self.type = QComboBox()
        self.type.addItem("All firearm types", "")
        self.type.addItem("Rifles", "rifle")
        self.type.addItem("Pistols", "pistol")
        self.type.currentIndexChanged.connect(self.refresh)
        self.custody = QComboBox()
        self.custody.addItem("All custody states", "")
        self.custody.addItem("Stored", "stored")
        self.custody.addItem("Issued", "issued")
        self.custody.addItem("Retired", "retired")
        self.custody.currentIndexChanged.connect(self.refresh)
        filters.addWidget(self.search, 1)
        filters.addWidget(self.type)
        filters.addWidget(self.custody)
        layout.addLayout(filters)
        self.table = DataTable(
            [
                "Firearm ID",
                "Butt No.",
                "Type",
                "Serial No.",
                "Manufacturer / model",
                "Caliber",
                "Basic load",
                "Condition",
                "Custody",
                "Designated person",
                "Unit",
                "Last inspected",
            ]
        )
        layout.addWidget(self.table, 1)
        self.count = label("", "Muted")
        layout.addWidget(self.count)
        self.refresh()

    def refresh(self):
        with db.session_scope() as session:
            rows = services.firearm_rows(
                session,
                search=self.search.text(),
                firearm_type=self.type.currentData(),
                custody=self.custody.currentData(),
            )
            display = []
            ids = []
            for item in rows:
                display.append(
                    [
                        item.firearm_id,
                        item.butt_number,
                        item.firearm_type.title(),
                        item.serial_number,
                        f"{item.manufacturer} {item.model}".strip(),
                        item.caliber,
                        services.basic_load_label(item),
                        item.condition_status.title(),
                        item.custody_status.title(),
                        item.assigned_personnel.display_name if item.assigned_personnel else "",
                        item.assigned_unit.acronym if item.assigned_unit else "",
                        item.date_last_inspected.isoformat() if item.date_last_inspected else "—",
                    ]
                )
                ids.append(item.id)
        self.table.set_data(display, ids=ids, status_column=8)
        self.count.setText(f"{len(display)} firearm(s) in the current view.")



class AmmunitionPage(BasePage):
    def __init__(self, actor: LocalUser, parent=None):
        super().__init__(actor, parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(12)
        header = PageHeader(
            "Ammunition inventory",
            "Synchronized from TOWEMS. View-only lots, balances and serviceability; "
            "stock changes are made in the TOWEMS web application.",
        )
        refresh = button("REFRESH")
        refresh.clicked.connect(self.refresh)
        header.add_action(refresh)
        layout.addWidget(header)
        filters = QHBoxLayout()
        self.search = DebouncedSearch("Search ammunition ID, nomenclature, lot…")
        self.search.changed.connect(self.refresh)
        self.serviceability = QComboBox()
        self.serviceability.addItem("All serviceability states", "")
        for key, text in services.AMMO_CONDITIONS.items():
            self.serviceability.addItem(text, key)
        self.serviceability.currentIndexChanged.connect(self.refresh)
        filters.addWidget(self.search, 1)
        filters.addWidget(self.serviceability)
        layout.addLayout(filters)
        self.table = DataTable(
            [
                "Ammunition ID",
                "Nomenclature",
                "Caliber",
                "Type",
                "Lot No.",
                "Received",
                "Issued",
                "Balance",
                "UoM",
                "Serviceability",
                "Owning unit",
                "Storage",
            ]
        )
        layout.addWidget(self.table, 1)
        self.count = label("", "Muted")
        layout.addWidget(self.count)
        self.refresh()

    def refresh(self):
        with db.session_scope() as session:
            rows = services.ammunition_rows(
                session,
                search=self.search.text(),
                serviceability=self.serviceability.currentData(),
            )
            display = []
            ids = []
            for item in rows:
                display.append(
                    [
                        item.ammunition_id,
                        item.nomenclature,
                        item.caliber,
                        item.ammunition_type,
                        item.lot_number,
                        item.quantity_received,
                        item.quantity_issued,
                        item.stock_balance,
                        item.unit_of_measure,
                        item.serviceability.title(),
                        item.owning_unit.acronym if item.owning_unit else "",
                        item.storage_location,
                    ]
                )
                ids.append(item.id)
        self.table.set_data(display, ids=ids, status_column=9)
        self.count.setText(f"{len(display)} ammunition lot(s).")



class AssignmentsPage(BasePage):
    def __init__(self, actor: LocalUser, parent=None):
        super().__init__(actor, parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(12)
        header = PageHeader(
            "Personnel assignments",
            "Synchronized from TOWEMS for this armory unit. View-only designation "
            "history; assignments are managed in the TOWEMS web application.",
        )
        refresh = button("REFRESH")
        refresh.clicked.connect(self.refresh)
        header.add_action(refresh)
        layout.addWidget(header)
        filters = QHBoxLayout()
        self.search = DebouncedSearch("Search person, service number, firearm…")
        self.search.changed.connect(self.refresh)
        self.state = QComboBox()
        self.state.addItem("Active designations", "active")
        self.state.addItem("All history", "all")
        self.state.addItem("Closed only", "closed")
        self.state.currentIndexChanged.connect(self.refresh)
        filters.addWidget(self.search, 1)
        filters.addWidget(self.state)
        layout.addLayout(filters)
        self.table = DataTable(
            [
                "Assigned",
                "Personnel",
                "Service No.",
                "Armory ID",
                "Type",
                "Firearm ID",
                "Butt No.",
                "Firearm type",
                "Serial No.",
                "State",
                "Assigned by",
                "Released",
                "Notes",
            ]
        )
        layout.addWidget(self.table, 1)
        self.count = label("", "Muted")
        layout.addWidget(self.count)
        self.refresh()

    def refresh(self):
        with db.session_scope() as session:
            query = services.assignment_history(session)
            mode = self.state.currentData()
            needle = self.search.text().lower()
            rows = []
            for item in query:
                if mode == "active" and not item.is_active:
                    continue
                if mode == "closed" and item.is_active:
                    continue
                haystack = " ".join(
                    [
                        item.personnel.display_name,
                        item.personnel.serial_number,
                        item.personnel.armory_card_number or "",
                        item.firearm.firearm_id,
                        item.firearm.butt_number,
                        item.firearm.serial_number,
                    ]
                ).lower()
                if needle and needle not in haystack:
                    continue
                rows.append(item)
        display = []
        ids = []
        for item in rows:
            display.append(
                [
                    item.assigned_at.strftime("%Y-%m-%d"),
                    item.personnel.display_name,
                    item.personnel.serial_number,
                    item.personnel.armory_card_number or "Pending sync",
                    item.assignment_type.title(),
                    item.firearm.firearm_id,
                    item.firearm.butt_number,
                    item.firearm.firearm_type.title(),
                    item.firearm.serial_number,
                    "Active" if item.is_active else "Closed",
                    item.assigned_by,
                    item.released_at.strftime("%Y-%m-%d") if item.released_at else "",
                    item.notes,
                ]
            )
            ids.append(item.id)
        self.table.set_data(display, ids=ids, status_column=9)
        self.count.setText(f"{len(display)} assignment row(s).")
