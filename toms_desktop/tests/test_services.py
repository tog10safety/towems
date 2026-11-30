from __future__ import annotations

from datetime import date

import pytest

from toms_armory import db, services
from toms_armory.models import (
    Ammunition,
    Assignment,
    Firearm,
    LocalUser,
    Mission,
    MissionPersonnel,
    Personnel,
    Setting,
    SyncQueue,
    Transaction,
    Unit,
)
from toms_armory.security import hash_password, verify_password


def _actor(session, base):
    return session.get(LocalUser, base["admin_id"])


def _assign(session, base, rifle_id=None, pistol_id=None):
    return services.assign_designated_firearms(
        session,
        actor=_actor(session, base),
        personnel_id=base["person_id"],
        rifle_firearm_id=rifle_id or base["rifle_id"],
        pistol_firearm_id=pistol_id or base["pistol_id"],
    )


def _issue(session, base, *, purpose="Range practice", ammo=10, mission_id=None):
    return services.issue_firearms(
        session,
        actor=_actor(session, base),
        personnel_id=base["person_id"],
        mission_id=mission_id,
        purpose=purpose,
        firearm_lines=[
            {
                "firearm_id": base["rifle_firearm_id"],
                "butt_number": base["rifle_butt"],
            },
            {
                "firearm_id": base["pistol_firearm_id"],
                "butt_number": base["pistol_butt"],
            },
        ],
        ammunition_lines=(
            [{"ammunition_id": base["ammo_id"], "quantity": ammo}] if ammo else []
        ),
        identity_verified=True,
        acknowledged=True,
        acknowledgement_name=base["person_name"],
    )


def test_basic_load_allocations_follow_designated_firearms(base_data):
    with db.session_scope() as session:
        rifle = session.get(Firearm, base_data["rifle_id"])
        pistol = session.get(Firearm, base_data["pistol_id"])
        rifle.basic_load_rounds = 180
        rifle.basic_load_magazines = 6
        rifle.basic_load_magazine_label = "Long Mag"
        rifle_lot = session.get(Ammunition, base_data["ammo_id"])
        rifle_lot.stock_balance = 500
        pistol.basic_load_rounds = 42
        pistol.basic_load_magazines = 4
        pistol.basic_load_magazine_label = "Mags"
        _assign(session, base_data)
        services.register_ammunition(
            session,
            actor=_actor(session, base_data),
            nomenclature="9mm Ball",
            caliber="9mm",
            ammunition_type="Ball",
            lot_number="PISTOL-LOT-1",
            unit_of_measure="rounds",
            quantity_received=100,
            unit_id=base_data["unit_id"],
        )
        session.flush()
        quantities, shortfalls = services.basic_load_allocations(
            session, base_data["person_id"]
        )
        assert shortfalls == []
        assert sum(quantities.values()) == 222
        assert services.basic_load_label(rifle) == "180 rds 5.56 · 6 Long Mag"
        assert services.basic_load_label(pistol) == "42 rds 9mm · 4 Mags"


def test_armory_card_qr_resolves_the_designated_person(base_data):
    with db.session_scope() as session:
        person = session.get(Personnel, base_data["person_id"])
        person.armory_card_number = "ARM-2026-000001"
        session.flush()
        card_number = services.parse_armory_card_payload(
            "towems-armory: arm-2026-000001\n"
        )
        assert card_number == "ARM-2026-000001"
        assert services.personnel_by_armory_card(
            session, "TOWEMS-ARMORY:ARM-2026-000001"
        ).id == person.id
        assert services.personnel_by_armory_card(session, "not-a-card") is None


def test_local_unit_setting_is_written_once_before_flush(base_data):
    with db.session_scope() as session:
        setting = session.get(Setting, "armory_unit_id")
        assert setting is not None
        session.delete(setting)
        session.flush()
        first = services.local_armory_unit(session)
        second = services.local_armory_unit(session)
        assert first is not None and first.id == base_data["unit_id"]
        assert second is not None and second.id == first.id
    with db.session_scope() as session:
        rows = session.query(Setting).filter_by(key="armory_unit_id").all()
        assert len(rows) == 1
        assert rows[0].value == str(base_data["unit_id"])


def test_firearm_identifier_and_butt_rules(base_data):
    with db.session_scope() as session:
        actor = _actor(session, base_data)
        rifle = session.get(Firearm, base_data["rifle_id"])
        assert rifle.firearm_id == "PAF-RIFLE-001"
        assert rifle.butt_number == "R-1"
        with pytest.raises(services.ArmoryError, match="butt number"):
            services.register_firearm(
                session,
                actor=actor,
                serial_number="RIFLE-002",
                butt_number="R-1",
                firearm_type="rifle",
                manufacturer="Colt",
                model="M4",
                caliber="5.56",
                unit_id=base_data["unit_id"],
            )
        # The same butt number is allowed for a different firearm type.
        pistol = services.register_firearm(
            session,
            actor=actor,
            serial_number="PISTOL-002",
            butt_number="R-1",
            firearm_type="pistol",
            manufacturer="Glock",
            model="19",
            caliber="9mm",
            unit_id=base_data["unit_id"],
        )
        assert pistol.firearm_id == "PAF-PISTOL-002"
        with pytest.raises(services.ArmoryError, match="serial number"):
            services.register_firearm(
                session,
                actor=actor,
                serial_number="rifle-001",
                butt_number="R-9",
                firearm_type="rifle",
                manufacturer="Colt",
                model="M4",
                caliber="5.56",
                unit_id=base_data["unit_id"],
            )


def test_assignment_requires_both_and_preserves_history(base_data):
    with db.session_scope() as session:
        _assign(session, base_data)
        active = services.active_assignments(session, base_data["person_id"])
        assert {row.assignment_type for row in active} == {"rifle", "pistol"}
        second_rifle = services.register_firearm(
            session,
            actor=_actor(session, base_data),
            serial_number="RIFLE-002",
            butt_number="R-2",
            firearm_type="rifle",
            manufacturer="Colt",
            model="M4A1",
            caliber="5.56",
            unit_id=base_data["unit_id"],
        )
        second_rifle.basic_load_rounds = 180
        second_rifle.basic_load_magazines = 6
        second_rifle.basic_load_magazine_label = "Long Mag"
        session.flush()
        _assign(session, base_data, rifle_id=second_rifle.id)
        active = services.active_assignments(session, base_data["person_id"])
        rifle_ids = [row.firearm_id for row in active if row.assignment_type == "rifle"]
        assert rifle_ids == [second_rifle.id]
        history = services.assignment_history(session, base_data["person_id"])
        assert len(history) == 3
        assert sum(1 for row in history if not row.is_active) == 1
        old = next(row for row in history if not row.is_active)
        assert old.firearm_id == base_data["rifle_id"]
        assert old.firearm.assigned_personnel_id is None


def test_cannot_designate_one_person_without_both(base_data):
    with db.session_scope() as session:
        with pytest.raises(services.ArmoryError, match="one designated rifle"):
            services.assign_designated_firearms(
                session,
                actor=_actor(session, base_data),
                personnel_id=base_data["person_id"],
                rifle_firearm_id=base_data["rifle_id"],
                pistol_firearm_id=None,
            )


def test_zero_basic_load_blocks_designation_and_issue(base_data):
    with db.session_scope() as session:
        rifle = session.get(Firearm, base_data["rifle_id"])
        rifle.basic_load_rounds = 0
        session.flush()

        with pytest.raises(services.ArmoryError, match="basic ammunition load"):
            _assign(session, base_data)

        rifle.basic_load_rounds = 180
        session.flush()
        _assign(session, base_data)

        # Existing designations stay visible, but a zero load blocks release.
        # The retained magazine metadata must not be presented as a load.
        rifle.basic_load_rounds = 0
        session.flush()
        assert services.basic_load_label(rifle) == "Not configured"
        person = session.get(Personnel, base_data["person_id"])
        summary = services.designation_summary(session, person)
        assert summary["ready"] is False
        assert any(
            "basic ammunition load" in blocker.lower()
            for blocker in summary["blockers"]
        )
        assert services.active_assignments(session, person.id)

        with pytest.raises(services.ArmoryError, match="basic ammunition load"):
            _issue(session, base_data)


def test_replacement_firearm_must_be_available_and_unique(base_data):
    with db.session_scope() as session:
        admin = _actor(session, base_data)
        spare = services.register_firearm(
            session,
            actor=admin,
            serial_number="RIFLE-SPARE-002",
            butt_number="R-8",
            firearm_type="rifle",
            manufacturer="Colt",
            model="M4A1",
            caliber="5.56",
            unit_id=base_data["unit_id"],
        )
        spare.basic_load_rounds = 10
        session.flush()
        _assign(session, base_data)
        session.get(Firearm, base_data["rifle_id"]).condition_status = "unserviceable"
        session.flush()

        rifle_line = {
            "firearm_id": spare.firearm_id,
            "butt_number": spare.butt_number,
        }
        pistol_line = {
            "firearm_id": base_data["pistol_firearm_id"],
            "butt_number": base_data["pistol_butt"],
        }
        with pytest.raises(services.ArmoryError, match="Only one rifle"):
            services.issue_firearms(
                session,
                actor=admin,
                personnel_id=base_data["person_id"],
                mission_id=None,
                purpose="Replacement test",
                firearm_lines=[rifle_line, rifle_line, pistol_line],
                ammunition_lines=[],
                identity_verified=True,
                acknowledged=True,
                acknowledgement_name=base_data["person_name"],
            )

        transaction = services.issue_firearms(
            session,
            actor=admin,
            personnel_id=base_data["person_id"],
            mission_id=None,
            purpose="Replacement test",
            firearm_lines=[rifle_line, pistol_line],
            ammunition_lines=[],
            identity_verified=True,
            acknowledged=True,
            acknowledgement_name=base_data["person_name"],
        )
        assert {
            line.firearm_id_snapshot for line in transaction.lines if line.firearm_id
        } == {spare.firearm_id, base_data["pistol_firearm_id"]}
        assert spare.custody_status == "issued"
        designated = session.get(Firearm, base_data["rifle_id"])
        assert designated.custody_status == "stored"
        assert designated.condition_status == "unserviceable"


def test_duplicate_active_firearm_is_refused(base_data):
    with db.session_scope() as session:
        _assign(session, base_data)
        other = services.create_personnel(
            session,
            actor=_actor(session, base_data),
            username="soldier2",
            rank="Cpl",
            first_name="Other",
            middle_name="",
            last_name="Soldier",
            serial_number="900002",
            branch="PAF",
            unit_id=base_data["unit_id"],
        )
        with pytest.raises(services.ArmoryError, match="already designated"):
            services.assign_designated_firearms(
                session,
                actor=_actor(session, base_data),
                personnel_id=other.id,
                rifle_firearm_id=base_data["rifle_id"],
                pistol_firearm_id=None,
            )


def test_regular_issue_requires_purpose_and_identity(base_data):
    with db.session_scope() as session:
        _assign(session, base_data)
        with pytest.raises(services.ArmoryError, match="purpose"):
            _issue(session, base_data, purpose="")
        with pytest.raises(services.ArmoryError, match="acknowledgement"):
            services.issue_firearms(
                session,
                actor=_actor(session, base_data),
                personnel_id=base_data["person_id"],
                mission_id=None,
                purpose="Range",
                firearm_lines=[
                    {
                        "firearm_id": base_data["rifle_firearm_id"],
                        "butt_number": base_data["rifle_butt"],
                    },
                    {
                        "firearm_id": base_data["pistol_firearm_id"],
                        "butt_number": base_data["pistol_butt"],
                    },
                ],
                ammunition_lines=[],
                identity_verified=True,
                acknowledged=True,
                acknowledgement_name="Wrong Name",
            )
        with pytest.raises(services.ArmoryError, match="identity"):
            services.issue_firearms(
                session,
                actor=_actor(session, base_data),
                personnel_id=base_data["person_id"],
                mission_id=None,
                purpose="Range",
                firearm_lines=[],
                ammunition_lines=[],
                identity_verified=False,
                acknowledged=True,
                acknowledgement_name=base_data["person_name"],
            )
        transaction = _issue(session, base_data)
        assert transaction.status == "open"
        assert transaction.remote_id is None
        rifle = session.get(Firearm, base_data["rifle_id"])
        assert rifle.custody_status == "issued"
        lot = session.get(Ammunition, base_data["ammo_id"])
        assert lot.stock_balance == 90
        assert lot.quantity_issued == 10
        with pytest.raises(services.ArmoryError, match="open issue"):
            _issue(session, base_data)


def test_desktop_transactions_and_registers_are_limited_to_its_unit(base_data):
    with db.session_scope() as session:
        other_unit = Unit(name="Other Wing", acronym="OW")
        session.add(other_unit)
        session.flush()
        other_person = services.create_personnel(
            session,
            actor=_actor(session, base_data),
            username="other.unit",
            rank="Cpl",
            first_name="Other",
            middle_name="",
            last_name="Unit",
            serial_number="900099",
            branch="PAF",
            unit_id=other_unit.id,
        )
        assert other_person.id not in {
            row.id for row in services.personnel_rows(session)
        }
        with pytest.raises(services.ArmoryError, match="only for"):
            services.issue_firearms(
                session,
                actor=_actor(session, base_data),
                personnel_id=other_person.id,
                mission_id=None,
                purpose="Cross-unit test",
                firearm_lines=[],
                ammunition_lines=[],
                identity_verified=True,
                acknowledged=True,
                acknowledgement_name=other_person.full_name,
            )


def test_mission_issue_does_not_require_purpose_and_uses_roster(base_data):
    with db.session_scope() as session:
        _assign(session, base_data)
        mission = Mission(
            mission_number="MO-2026-001",
            title="Range qualification",
            unit_id=base_data["unit_id"],
            order_ready=True,
        )
        session.add(mission)
        session.flush()
        session.add(
            MissionPersonnel(
                mission_id=mission.id,
                personnel_id=base_data["person_id"],
                role="Rifleman",
            )
        )
        session.flush()
        transaction = _issue(session, base_data, purpose="", mission_id=mission.id)
        assert transaction.mission_order_reference == "MO-2026-001"
        assert transaction.purpose == ""
        # A person outside the roster is refused.
        outsider = services.create_personnel(
            session,
            actor=_actor(session, base_data),
            username="outsider",
            rank="Cpl",
            first_name="Out",
            middle_name="",
            last_name="Sider",
            serial_number="900003",
            branch="PAF",
            unit_id=base_data["unit_id"],
        )
        with pytest.raises(services.ArmoryError, match="not included"):
            services.issue_firearms(
                session,
                actor=_actor(session, base_data),
                personnel_id=outsider.id,
                mission_id=mission.id,
                purpose="",
                firearm_lines=[
                    {
                        "firearm_id": base_data["rifle_firearm_id"],
                        "butt_number": base_data["rifle_butt"],
                    }
                ],
                ammunition_lines=[],
                identity_verified=True,
                acknowledged=True,
                acknowledgement_name="Out Sider",
            )


def test_return_reconciles_ammunition_and_discrepancies(base_data):
    with db.session_scope() as session:
        _assign(session, base_data)
        issuance = _issue(session, base_data, ammo=10)
        ammo_line = next(line for line in issuance.lines if line.ammunition_id)
        result = services.return_firearms(
            session,
            actor=_actor(session, base_data),
            issuance_id=issuance.id,
            firearm_lines=[
                {
                    "firearm_id": base_data["rifle_firearm_id"],
                    "butt_number": base_data["rifle_butt"],
                    "condition_status": "serviceable",
                },
                {
                    "firearm_id": base_data["pistol_firearm_id"],
                    "butt_number": base_data["pistol_butt"],
                    "condition_status": "serviceable",
                },
            ],
            ammunition_lines=[
                {
                    "line_id": ammo_line.id,
                    "quantity": 8,
                    "serviceability": "serviceable",
                    "discrepancy_note": "Two rounds consumed on range.",
                }
            ],
            identity_verified=True,
            acknowledged=True,
            acknowledgement_name=base_data["person_name"],
        )
        assert result.status == "closed"
        assert issuance.status == "closed"
        lot = session.get(Ammunition, base_data["ammo_id"])
        assert lot.stock_balance == 98
        assert lot.quantity_issued == 0
        assert "not returned 2" in result.discrepancy_notes
        assert session.get(Firearm, base_data["rifle_id"]).custody_status == "stored"
        with pytest.raises(services.ArmoryError, match="already closed"):
            services.return_firearms(
                session,
                actor=_actor(session, base_data),
                issuance_id=issuance.id,
                firearm_lines=[
                    {
                        "firearm_id": base_data["rifle_firearm_id"],
                        "butt_number": base_data["rifle_butt"],
                    },
                    {
                        "firearm_id": base_data["pistol_firearm_id"],
                        "butt_number": base_data["pistol_butt"],
                    },
                ],
                ammunition_lines=[],
                identity_verified=True,
                acknowledged=True,
                acknowledgement_name=base_data["person_name"],
            )


def test_stock_adjustment_is_a_transaction_and_queue_entry(base_data):
    with db.session_scope() as session:
        transaction = services.adjust_ammunition(
            session,
            actor=_actor(session, base_data),
            ammunition_id=base_data["ammo_id"],
            new_balance=140,
            reason="Physical count correction",
        )
        lot = session.get(Ammunition, base_data["ammo_id"])
        assert lot.stock_balance == 140
        assert lot.quantity_received == 140
        assert transaction.transaction_type == "adjustment"
        queued = session.query(SyncQueue).filter(SyncQueue.action == "ammunition.adjust").one()
        assert queued.state == "pending"
        assert queued.entity_uuid == transaction.uuid


def test_password_hashing_is_salted_and_verifiable():
    first = hash_password("StrongPass123")
    second = hash_password("StrongPass123")
    assert first != second
    assert verify_password("StrongPass123", first)
    assert not verify_password("wrong", first)
    assert first.startswith("pbkdf2_sha256$600000$")


def test_downloaded_personnel_identity_is_read_only(base_data):
    with db.session_scope() as session:
        person = session.get(Personnel, base_data["person_id"])
        person.remote_id = 7001
        with pytest.raises(services.ArmoryError, match="maintained in TOWEMS"):
            services.update_personnel(
                session,
                actor=_actor(session, base_data),
                personnel_id=person.id,
                rank=person.rank,
                first_name="Changed",
                middle_name=person.middle_name,
                last_name=person.last_name,
                branch=person.branch_of_service,
                unit_id=person.unit_id,
                contact=person.contact_number,
                is_authorized=person.is_authorized,
                is_active=person.is_active,
            )
        updated = services.update_personnel(
            session,
            actor=_actor(session, base_data),
            personnel_id=person.id,
            rank=person.rank,
            first_name=person.first_name,
            middle_name=person.middle_name,
            last_name=person.last_name,
            branch=person.branch_of_service,
            unit_id=person.unit_id,
            contact=person.contact_number,
            is_authorized=False,
            is_active=True,
        )
        assert updated.is_authorized is False
