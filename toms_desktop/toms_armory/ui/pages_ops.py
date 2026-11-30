"""Withdrawal, deposit/return and transaction history screens."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QVBoxLayout,
)

from .. import db, services
from ..models import LocalUser
from .pages_core import BasePage
from .transactions import IssueDialog, ReturnDialog, TransactionDetailDialog
from .widgets import DataTable, DebouncedSearch, PageHeader, button, label


class IssuePage(BasePage):
    def __init__(self, actor: LocalUser, parent=None):
        super().__init__(actor, parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(12)
        header = PageHeader(
            "Firearm and ammunition withdrawal",
            "Open the withdrawal form, choose the issuance basis, then scan the "
            "Armory Card.",
        )
        new = button("WITHDRAW FIREARMS", primary=True)
        new.clicked.connect(self._new)
        header.add_action(new)
        if not self.permission("issue"):
            new.setEnabled(False)
        layout.addWidget(header)
        self.summary = label(
            "WITHDRAW FIREARMS opens the withdrawal form immediately. Choose "
            "Mission Order, DEFCON/emergency, or Regular, then scan the Armory "
            "Card to load the person and their firearms. If a designated firearm "
            "is unavailable, select an available replacement in the form.",
            "Muted",
            wrap=True,
        )
        layout.addWidget(self.summary)
        layout.addStretch(1)

    def _new(self):
        dialog = IssueDialog(self, actor=self.actor)
        if dialog.exec() == QDialog.Accepted:
            self.changed.emit()


class ReturnPage(BasePage):
    def __init__(self, actor: LocalUser, parent=None):
        super().__init__(actor, parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(12)
        header = PageHeader(
            "Firearm and ammunition deposit / return",
            "Open the deposit form, then scan the Armory Card to load the open issuance.",
        )
        receive = button("RECEIVE RETURN", primary=True)
        receive.clicked.connect(self._receive)
        header.add_action(receive)
        if not self.permission("return"):
            receive.setEnabled(False)
        layout.addWidget(header)
        self.summary = label(
            "RECEIVE RETURN opens the deposit form immediately. Scan the Armory "
            "Card to load that person's open issuance, verify every firearm and "
            "ammunition line, then deposit. Every firearm on the issue is returned "
            "together, including any replacement drawn with it.",
            "Muted",
            wrap=True,
        )
        layout.addWidget(self.summary)
        layout.addStretch(1)

    def _receive(self):
        dialog = ReturnDialog(self, actor=self.actor)
        if dialog.exec() == QDialog.Accepted:
            self.changed.emit()


class TransactionsPage(BasePage):
    def __init__(self, actor: LocalUser, parent=None):
        super().__init__(actor, parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(12)
        header = PageHeader(
            "Transaction history",
            "Issuance, return and adjustment records are retained locally after sync.",
        )
        refresh = button("REFRESH")
        refresh.clicked.connect(self.refresh)
        header.add_action(refresh)
        layout.addWidget(header)
        filters = QHBoxLayout()
        self.search = DebouncedSearch("Search reference, person, firearm, butt, serial, lot…")
        self.search.changed.connect(self.refresh)
        self.type = QComboBox()
        self.type.addItem("All transaction types", "")
        self.type.addItem("Issuance", "issuance")
        self.type.addItem("Return", "return")
        self.type.addItem("Adjustment", "adjustment")
        self.type.currentIndexChanged.connect(self.refresh)
        self.state = QComboBox()
        self.state.addItem("All statuses", "")
        self.state.addItem("Open", "open")
        self.state.addItem("Closed", "closed")
        self.state.currentIndexChanged.connect(self.refresh)
        filters.addWidget(self.search, 1)
        filters.addWidget(self.type)
        filters.addWidget(self.state)
        layout.addLayout(filters)
        self.table = DataTable(
            [
                "Date",
                "Reference",
                "Type",
                "Status",
                "Personnel",
                "Rank",
                "Issued By / Armorer on Duty",
                "Mission Order",
                "Purpose",
                "Firearms (ID / butt / type / serial)",
                "Ammunition",
                "Sync",
                "TOWEMS ref.",
            ]
        )
        self.table.doubleClicked.connect(self._detail)
        layout.addWidget(self.table, 1)
        self.summary = label("", "Muted")
        layout.addWidget(self.summary)
        self.refresh()

    def refresh(self):
        with db.session_scope() as session:
            transactions = services.transaction_rows(
                session,
                search=self.search.text(),
                transaction_type=self.type.currentData(),
                status=self.state.currentData(),
            )
            display = []
            ids = []
            for transaction in transactions:
                firearms = [
                    f"{line.firearm_id_snapshot} / {line.butt_number_snapshot} / "
                    f"{line.firearm_type.title()} / {line.serial_number_snapshot}"
                    for line in transaction.lines
                    if line.firearm_id
                ]
                rounds = sum(
                    line.quantity for line in transaction.lines if line.ammunition_id
                )
                display.append(
                    [
                        transaction.transaction_at.strftime("%Y-%m-%d %H:%M"),
                        transaction.reference_number,
                        transaction.transaction_type.title(),
                        transaction.status.title(),
                        transaction.personnel_name,
                        transaction.rank,
                        transaction.releasing_armorer,
                        transaction.mission_order_reference or "—",
                        transaction.purpose or "—",
                        "; ".join(firearms) if firearms else "—",
                        f"{rounds} rounds" if rounds else "—",
                        transaction.sync_state.title(),
                        transaction.remote_reference or "—",
                    ]
                )
                ids.append(transaction.id)
        self.table.set_data(display, ids=ids, status_column=3)
        self.summary.setText(f"{len(display)} transaction(s) in the local ledger.")

    def _detail(self):
        transaction_id = self.table.selected_id()
        if transaction_id is None:
            return
        TransactionDetailDialog(self, transaction_id=transaction_id).exec()
