from __future__ import annotations

import pytest

from toms_armory import db, services
from toms_armory.api_client import ApiError
from toms_armory.models import (
    Ammunition,
    Assignment,
    Firearm,
    LocalUser,
    Personnel,
    SyncQueue,
    Transaction,
)
from toms_armory.sync import SyncService


UNIT = {"id": 10, "name": "Test Wing", "acronym": "TW", "parent_id": None}
PERSON = {
    "id": 20,
    "username": "soldier1",
    "full_name": "SSg Test Soldier",
    "last_name": "Soldier",
    "rank": "SSg",
    "serial_number": "900001",
    "branch_of_service": "PAF",
    "unit": 10,
    "contact_number": "",
    "is_active": True,
}
FIREARMS = [
    {
        "id": 40,
        "firearm_id": "PAF-RIFLE-001",
        "serial_number": "RIFLE-001",
        "butt_number": "R-1",
        "firearm_type": "rifle",
        "manufacturer": "Colt",
        "model": "M4",
        "caliber": "5.56",
        "assigned_unit": 10,
        "assigned_personnel": 20,
        "custody_status": "stored",
        "condition_status": "serviceable",
        "storage_location": "Armory",
        "basic_load_rounds": 180,
        "basic_load_magazines": 6,
        "basic_load_magazine_label": "Long Mag",
    },
    {
        "id": 41,
        "firearm_id": "PAF-PISTOL-001",
        "serial_number": "PISTOL-001",
        "butt_number": "P-1",
        "firearm_type": "pistol",
        "manufacturer": "Glock",
        "model": "17",
        "caliber": "9mm",
        "assigned_unit": 10,
        "assigned_personnel": 20,
        "custody_status": "stored",
        "condition_status": "serviceable",
        "storage_location": "Armory",
        "basic_load_rounds": 45,
        "basic_load_magazines": 3,
        "basic_load_magazine_label": "Pistol Mag",
    },
]
AMMUNITION = [
    {
        "id": 50,
        "ammunition_id": "AMM-0000000050",
        "nomenclature": "5.56 mm Ball",
        "caliber": "5.56",
        "ammunition_type": "Ball",
        "lot_number": "LOT-1",
        "unit_of_measure": "rounds",
        "quantity_received": 100,
        "quantity_issued": 0,
        "stock_balance": 100,
        "serviceability": "serviceable",
        "storage_location": "Armory",
        "owning_unit": 10,
        "responsible_custodian": None,
    }
]
MISSIONS = [
    {
        "id": 30,
        "mission_number": "MO-1",
        "title": "Range",
        "unit": 10,
        "order_ready": True,
        "personnel": [{"personnel": 20, "role": "Rifleman", "custom_role": ""}],
        "start_at": None,
        "end_at": None,
        "status": "approved",
        "approval_status": "approved",
        "mission_order_status": "signed",
    }
]


class FakeClient:
    """A central API double whose reference data is owned by TOWEMS."""

    def __init__(self, base_url: str):
        self.base_url = base_url
        self.username = ""
        self.next_transaction = 500
        self.next_line = 700
        self.firearms = {row["id"]: dict(row) for row in FIREARMS}
        self.ammunition = {row["id"]: dict(row) for row in AMMUNITION}
        self.assignments_store = [
            {
                "id": 60,
                "user": 20,
                "assignment_type": "rifle",
                "is_active": True,
                "assigned_at": "2026-11-28T12:00:00Z",
                "assigned_by_name": "Central",
                "notes": "",
                "firearm": {
                    "id": 40,
                    "firearm_id": "PAF-RIFLE-001",
                    "butt_number": "R-1",
                    "serial_number": "RIFLE-001",
                },
            },
            {
                "id": 61,
                "user": 20,
                "assignment_type": "pistol",
                "is_active": True,
                "assigned_at": "2026-11-28T12:00:00Z",
                "assigned_by_name": "Central",
                "notes": "",
                "firearm": {
                    "id": 41,
                    "firearm_id": "PAF-PISTOL-001",
                    "butt_number": "P-1",
                    "serial_number": "PISTOL-001",
                },
            },
        ]
        self.transactions: dict[int, dict] = {}
        self.ammunition_lines: dict[int, int] = {}
        self.fail_issue = False
        self.snapshot_unit_ids: list[int | None] = []

    def login(self, username: str, password: str):
        self.username = username

    def restore_session(self, username: str) -> bool:
        self.username = username
        return True

    def snapshot(self, unit_id: int | None = None) -> dict:
        self.snapshot_unit_ids.append(unit_id)
        return {
            "schema": 1,
            "units": [UNIT],
            "personnel": [PERSON],
            "firearms": list(self.firearms.values()),
            "ammunition": list(self.ammunition.values()),
            "assignments": list(self.assignments_store),
            "missions": MISSIONS,
        }

    def issue(self, payload: dict) -> dict:
        if self.fail_issue:
            raise ApiError("Central issuance was rejected.", status=400)
        for line in payload["firearms"]:
            if not any(
                row["user"] == payload["personnel"]
                and row["is_active"]
                and row["firearm"]["firearm_id"] == line["firearm_id"]
                for row in self.assignments_store
            ):
                raise ApiError(
                    f"{line['firearm_id']} is not designated to this person.", status=400
                )
        remote_id = self.next_transaction
        self.next_transaction += 1
        lines = []
        for line in payload["firearms"]:
            lines.append(
                {
                    "id": self.next_line,
                    "firearm_id_snapshot": line["firearm_id"],
                    "butt_number_snapshot": line["butt_number"],
                    "quantity": 0,
                }
            )
            self.next_line += 1
            for weapon in self.firearms.values():
                if weapon["firearm_id"] == line["firearm_id"]:
                    weapon["custody_status"] = "issued"
        for line in payload.get("ammunition", []):
            lot = self.ammunition[line["ammunition"]]
            lot["quantity_issued"] += line["quantity"]
            lot["stock_balance"] -= line["quantity"]
            remote_line_id = self.next_line
            self.next_line += 1
            self.ammunition_lines[remote_line_id] = line["ammunition"]
            lines.append(
                {
                    "id": remote_line_id,
                    "firearm_id_snapshot": "",
                    "ammunition": line["ammunition"],
                    "quantity": line["quantity"],
                }
            )
        data = {
            "id": remote_id,
            "reference_number": f"REMOTE-ISS-{remote_id}",
            "lines": lines,
        }
        self.transactions[remote_id] = data
        return data

    def return_firearms(self, payload: dict) -> dict:
        original = self.transactions.get(payload["issuance"])
        if original is None:
            raise ApiError("Original issuance not found.", status=404)
        remote_id = self.next_transaction
        self.next_transaction += 1
        lines = []
        for line in payload["firearms"]:
            lines.append(
                {
                    "id": self.next_line,
                    "firearm_id_snapshot": line["firearm_id"],
                    "butt_number_snapshot": line["butt_number"],
                    "quantity": 0,
                }
            )
            self.next_line += 1
            for weapon in self.firearms.values():
                if weapon["firearm_id"] == line["firearm_id"]:
                    weapon["custody_status"] = "stored"
        for line in payload.get("ammunition", []):
            ammunition_id = self.ammunition_lines.get(line["line"])
            if ammunition_id is None:
                raise ApiError("Original ammunition line not found.", status=400)
            lot = self.ammunition[ammunition_id]
            lot["stock_balance"] += line["quantity"]
            lot["quantity_issued"] -= next(
                (
                    item["quantity"]
                    for item in original["lines"]
                    if item.get("id") == line["line"]
                ),
                0,
            )
            remote_line_id = self.next_line
            self.next_line += 1
            lines.append(
                {
                    "id": remote_line_id,
                    "firearm_id_snapshot": "",
                    "ammunition": ammunition_id,
                    "quantity": line["quantity"],
                }
            )
        data = {
            "id": remote_id,
            "reference_number": f"REMOTE-RET-{remote_id}",
            "lines": lines,
        }
        self.transactions[remote_id] = data
        return data


@pytest.fixture()
def sync_data(database):
    with db.session_scope() as session:
        admin = services.create_initial_admin(
            session,
            username="admin",
            display_name="Test Administrator",
            password="StrongPass123",
            unit_name="Test Wing",
            unit_acronym="TW",
        )
        return {"admin_id": admin.id}


def _run(fake: FakeClient):
    return SyncService(lambda _base: fake).run(
        username="admin",
        password="test",
        base_url="http://127.0.0.1:8000/api",
    )


def _import_reference(fake: FakeClient | None = None) -> FakeClient:
    fake = fake or FakeClient("http://127.0.0.1:8000/api")
    result = _run(fake)
    assert result.status == "success", result.errors
    assert result.uploaded == 0
    with db.session_scope() as session:
        assert session.query(Firearm).filter(Firearm.remote_id.is_not(None)).count() == 2
        assert session.query(Ammunition).filter(Ammunition.remote_id.is_not(None)).count() == 1
        assert session.query(Personnel).filter(Personnel.remote_id == 20).count() == 1
        assert session.query(Assignment).filter(Assignment.remote_id.is_not(None)).count() == 2
    return fake


def _issue_and_return(sync_data):
    with db.session_scope() as session:
        admin = session.get(LocalUser, sync_data["admin_id"])
        person = session.query(Personnel).filter_by(remote_id=20).one()
        rifle = session.query(Firearm).filter_by(remote_id=40).one()
        pistol = session.query(Firearm).filter_by(remote_id=41).one()
        lot = session.query(Ammunition).filter_by(remote_id=50).one()
        issue = services.issue_firearms(
            session,
            actor=admin,
            personnel_id=person.id,
            mission_id=None,
            purpose="Range qualification",
            firearm_lines=[
                {
                    "firearm_id": rifle.firearm_id,
                    "butt_number": rifle.butt_number,
                },
                {
                    "firearm_id": pistol.firearm_id,
                    "butt_number": pistol.butt_number,
                },
            ],
            ammunition_lines=[{"ammunition_id": lot.id, "quantity": 10}],
            identity_verified=True,
            acknowledged=True,
            acknowledgement_name=person.full_name,
        )
        ammunition_line = next(line for line in issue.lines if line.ammunition_id)
        returned = services.return_firearms(
            session,
            actor=admin,
            issuance_id=issue.id,
            firearm_lines=[
                {
                    "firearm_id": rifle.firearm_id,
                    "butt_number": rifle.butt_number,
                    "condition_status": "serviceable",
                },
                {
                    "firearm_id": pistol.firearm_id,
                    "butt_number": pistol.butt_number,
                    "condition_status": "serviceable",
                },
            ],
            ammunition_lines=[
                {
                    "line_id": ammunition_line.id,
                    "quantity": 8,
                    "serviceability": "serviceable",
                }
            ],
            identity_verified=True,
            acknowledged=True,
            acknowledgement_name=person.full_name,
        )
        return issue.id, returned.id


def test_snapshot_scope_discards_other_units():
    fake = FakeClient("http://127.0.0.1:8000/api")
    other_unit = {"id": 11, "name": "Other Wing", "acronym": "OW", "parent_id": None}
    other_person = {**PERSON, "id": 21, "username": "outsider", "unit_id": 11}
    other_firearm = {
        **FIREARMS[0],
        "id": 42,
        "firearm_id": "PAF-OTHER-001",
        "serial_number": "OTHER-001",
        "assigned_unit": 11,
        "assigned_personnel": None,
    }
    other_ammo = {**AMMUNITION[0], "id": 51, "ammunition_id": "AMM-OTHER", "owning_unit": 11}
    other_assignment = {
        "id": 62,
        "user": 21,
        "assignment_type": "rifle",
        "is_active": True,
        "firearm": {"id": 42},
    }
    other_mission = {**MISSIONS[0], "id": 31, "mission_number": "MO-OTHER", "unit": 11}
    scoped = SyncService._scope_snapshot(
        {
            "units": [UNIT, other_unit],
            "personnel": [PERSON, other_person],
            "firearms": [*FIREARMS, other_firearm],
            "ammunition": [*AMMUNITION, other_ammo],
            "assignments": [*fake.assignments_store, other_assignment],
            "missions": [*MISSIONS, other_mission],
        },
        10,
    )
    assert [row["id"] for row in scoped["units"]] == [10]
    assert [row["id"] for row in scoped["personnel"]] == [20]
    assert {row["id"] for row in scoped["firearms"]} == {40, 41}
    assert [row["id"] for row in scoped["ammunition"]] == [50]
    assert all(row["firearm"]["id"] in {40, 41} for row in scoped["assignments"])
    assert [row["id"] for row in scoped["missions"]] == [30]


def test_sync_is_scoped_to_the_local_armory_unit(sync_data):
    fake = _import_reference()
    assert fake.snapshot_unit_ids[:2] == [None, 10]
    assert fake.snapshot_unit_ids[-1] == 10
    with db.session_scope() as session:
        unit = services.local_armory_unit(session)
        assert unit is not None
        assert unit.remote_id == 10
        assert session.query(Personnel).count() == 1
        assert session.query(Firearm).count() == 2


def test_central_reference_is_downloaded_without_uploading_it(sync_data):
    fake = _import_reference()
    with db.session_scope() as session:
        assert session.query(SyncQueue).count() == 0
        assert session.query(Firearm).filter_by(remote_id=40).one().firearm_id == (
            "PAF-RIFLE-001"
        )
        assert session.query(Ammunition).filter_by(remote_id=50).one().stock_balance == 100
        assert {
            row.assignment_type
            for row in session.query(Assignment).filter_by(is_active=True).all()
        } == {"pistol", "rifle"}
    assert fake.firearms[40]["custody_status"] == "stored"


def test_issue_and_return_upload_with_remote_mapping(sync_data):
    fake = _import_reference()
    issue_id, return_id = _issue_and_return(sync_data)
    result = _run(fake)
    assert result.status == "success", result.errors
    assert result.uploaded == 2
    with db.session_scope() as session:
        queue = list(session.query(SyncQueue).order_by(SyncQueue.id))
        assert {row.action for row in queue} == {
            "transaction.issue",
            "transaction.return",
        }
        assert all(row.state == "synced" for row in queue), [
            (row.action, row.state, row.last_error) for row in queue
        ]
        issue = session.get(Transaction, issue_id)
        returned = session.get(Transaction, return_id)
        assert issue.remote_id is not None
        assert issue.remote_reference.startswith("REMOTE-ISS")
        assert returned.remote_id is not None
        assert returned.remote_reference.startswith("REMOTE-RET")
        for line in issue.lines:
            assert line.remote_id is not None
        assert session.query(Transaction).count() == 2


def test_second_sync_does_not_duplicate(sync_data):
    fake = _import_reference()
    _issue_and_return(sync_data)
    service = SyncService(lambda _base: fake)
    first = service.run(
        username="admin", password="test", base_url="http://127.0.0.1:8000/api"
    )
    second = service.run(
        username="admin", password="test", base_url="http://127.0.0.1:8000/api"
    )
    assert first.status == "success"
    assert second.status == "success"
    assert first.uploaded == 2
    assert second.uploaded == 0
    with db.session_scope() as session:
        assert session.query(SyncQueue).filter(SyncQueue.state == "pending").count() == 0
        assert session.query(Transaction).count() == 2


def test_reference_upload_actions_are_refused(sync_data):
    fake = _import_reference()
    with db.session_scope() as session:
        db.enqueue(
            session,
            entity_type="firearm",
            entity_uuid="999",
            action="firearm.create",
            payload={"firearm_id": 999},
        )
    result = _run(fake)
    assert result.status == "partial"
    with db.session_scope() as session:
        row = session.query(SyncQueue).filter_by(action="firearm.create").one()
        assert row.state == "failed"
        assert "TOWEMS web application" in row.last_error


def test_permanent_transaction_error_marks_queue_failed(sync_data):
    fake = _import_reference()
    with db.session_scope() as session:
        admin = session.get(LocalUser, sync_data["admin_id"])
        person = session.query(Personnel).filter_by(remote_id=20).one()
        rifle = session.query(Firearm).filter_by(remote_id=40).one()
        pistol = session.query(Firearm).filter_by(remote_id=41).one()
        services.issue_firearms(
            session,
            actor=admin,
            personnel_id=person.id,
            mission_id=None,
            purpose="Rejected upload test",
            firearm_lines=[
                {
                    "firearm_id": rifle.firearm_id,
                    "butt_number": rifle.butt_number,
                },
                {
                    "firearm_id": pistol.firearm_id,
                    "butt_number": pistol.butt_number,
                },
            ],
            ammunition_lines=[],
            identity_verified=True,
            acknowledged=True,
            acknowledgement_name=person.full_name,
        )
    fake.fail_issue = True
    result = _run(fake)
    assert result.status == "partial"
    with db.session_scope() as session:
        failed = session.query(SyncQueue).filter(SyncQueue.state == "failed").all()
        assert len(failed) == 1
        assert "Central issuance was rejected" in failed[0].last_error
