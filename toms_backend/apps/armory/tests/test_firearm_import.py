"""Excel firearm bulk registration: template, validation and uniqueness."""

from __future__ import annotations

from io import BytesIO

import pytest
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook, load_workbook

from apps.armory.firearm_excel import TEMPLATE_COLUMNS
from apps.armory.models import Firearm

pytestmark = pytest.mark.django_db

HEADERS = [label for _field, label, _required in TEMPLATE_COLUMNS]


def workbook_bytes(rows: list[dict]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Firearms"
    sheet.append(HEADERS)
    for row in rows:
        sheet.append([row.get(header, "") for header in HEADERS])
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def row(unit, **overrides):
    data = {
        "Serial Number": "IMP-RIFLE-0001",
        "Butt Number": "IR-001",
        "Firearm Type": "Rifle",
        "Manufacturer / Make": "Colt",
        "Model": "M4A1",
        "Caliber": "5.56mm",
        "Basic Load Rounds": 180,
        "Basic Load Magazines": 6,
        "Magazine Description": "Long Mag",
        "Condition": "Serviceable",
        "Assigned Unit": f"{unit.acronym} — {unit.name}",
        "Storage Location": "Armory A",
        "Remarks": "Bulk import test",
    }
    data.update(overrides)
    return data


def upload(api, rows, name="firearms.xlsx"):
    api.get("/api/auth/csrf/")
    token = api.cookies[settings.CSRF_COOKIE_NAME].value
    return api.post(
        "/api/armory/firearms/import/",
        {
            "file": SimpleUploadedFile(
                name,
                workbook_bytes(rows),
                content_type=(
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                ),
            )
        },
        format="multipart",
        HTTP_X_CSRFTOKEN=token,
    )


def test_template_downloads_with_live_firearm_dropdowns(as_user, logistics, unit, creator):
    response = as_user(logistics).get("/api/armory/firearms/import-template/")
    assert response.status_code == 200
    assert "spreadsheetml" in response["Content-Type"]
    assert "attachment" in response["Content-Disposition"]

    workbook = load_workbook(BytesIO(response.content))
    assert workbook.sheetnames == ["Firearms", "Lists", "Instructions"]
    assert workbook["Lists"].sheet_state == "hidden"
    headers = [cell.value for cell in workbook["Firearms"][1]]
    assert headers == HEADERS
    validations = workbook["Firearms"].data_validations.dataValidation
    assert len(validations) >= 3

    list_values = {
        cell.value
        for row_cells in workbook["Lists"].iter_rows()
        for cell in row_cells
        if cell.value
    }
    assert f"{unit.acronym} — {unit.name}" in list_values
    assert "Rifle" in list_values
    assert "Serviceable" in list_values

    assert as_user(creator).get(
        "/api/armory/firearms/import-template/"
    ).status_code == 403


def test_bulk_import_creates_firearms_in_one_batch(as_user, logistics, unit):
    response = upload(
        as_user(logistics),
        [
            row(unit),
            row(
                unit,
                **{
                    "Serial Number": "IMP-PISTOL-0001",
                    "Butt Number": "IP-001",
                    "Firearm Type": "Pistol",
                    "Manufacturer / Make": "Glock",
                    "Model": "17",
                    "Caliber": "9mm",
                    "Basic Load Rounds": 45,
                    "Basic Load Magazines": 3,
                    "Magazine Description": "Pistol Mag",
                },
            ),
        ],
    )
    assert response.status_code == 201, response.content
    body = response.json()
    assert body["created"] == 2
    assert len(body["firearms"]) == 2
    assert Firearm.objects.filter(
        serial_number__in=["IMP-RIFLE-0001", "IMP-PISTOL-0001"]
    ).count() == 2
    firearm = Firearm.objects.get(serial_number="IMP-RIFLE-0001")
    assert firearm.firearm_id == "PAF-IMP-RIFLE-0001"
    assert firearm.basic_load_rounds == 180
    assert firearm.registered_by_id == logistics.id
    assert firearm.assigned_unit_id == unit.id


def test_serial_duplicate_is_refused_across_firearm_types(as_user, logistics, unit):
    Firearm.objects.create(
        serial_number="IMP-DUPLICATE-1",
        butt_number="D-001",
        firearm_type=Firearm.TYPE_RIFLE,
        assigned_unit=unit,
    )
    response = upload(
        as_user(logistics),
        [
            row(
                unit,
                **{
                    "Serial Number": "imp-duplicate-1",
                    "Butt Number": "D-002",
                    "Firearm Type": "Pistol",
                },
            )
        ],
    )
    assert response.status_code == 400, response.content
    body = response.json()
    assert body["created"] == 0
    assert any(
        "unique across every firearm type" in error["message"]
        for error in body["errors"]
    )
    assert Firearm.objects.filter(serial_number__iexact="imp-duplicate-1").count() == 1


def test_duplicate_serial_inside_workbook_imports_nothing(as_user, logistics, unit):
    response = upload(
        as_user(logistics),
        [
            row(unit, **{"Serial Number": "IMP-SAME-1", "Butt Number": "S-001"}),
            row(
                unit,
                **{
                    "Serial Number": "IMP-SAME-1",
                    "Butt Number": "S-002",
                    "Firearm Type": "Pistol",
                },
            ),
        ],
    )
    assert response.status_code == 400, response.content
    assert not Firearm.objects.filter(
        serial_number__iexact="IMP-SAME-1"
    ).exists()
    assert "appears more than once" in str(response.json()).lower()


def test_import_accepts_blank_optional_columns(as_user, logistics, unit):
    response = upload(
        as_user(logistics),
        [
            {
                "Serial Number": "IMP-MINIMAL-1",
                "Butt Number": "M-001",
                "Firearm Type": "Pistol",
                "Assigned Unit": f"{unit.acronym} — {unit.name}",
            }
        ],
    )
    assert response.status_code == 201, response.content
    firearm = Firearm.objects.get(serial_number="IMP-MINIMAL-1")
    assert firearm.condition_status == Firearm.CONDITION_SERVICEABLE
    assert firearm.storage_location == "Armory"
    assert firearm.basic_load_rounds == 0


def test_one_bad_row_leaves_the_whole_workbook_unimported(as_user, logistics, unit):
    response = upload(
        as_user(logistics),
        [
            row(unit, **{"Serial Number": "IMP-GOOD-1", "Butt Number": "G-001"}),
            row(
                unit,
                **{
                    "Serial Number": "IMP-BAD-1",
                    "Butt Number": "",
                },
            ),
        ],
    )
    assert response.status_code == 400, response.content
    assert not Firearm.objects.filter(
        serial_number__in=["IMP-GOOD-1", "IMP-BAD-1"]
    ).exists()
    assert any(
        error["field"] == "butt_number" and error["row"] == 3
        for error in response.json()["errors"]
    )


def test_unit_outside_the_callers_scope_is_refused(as_user, logistics, other_unit):
    response = upload(
        as_user(logistics),
        [
            row(
                other_unit,
                **{"Serial Number": "IMP-OUTSIDE-1", "Butt Number": "O-001"},
            )
        ],
    )
    assert response.status_code == 400, response.content
    assert not Firearm.objects.filter(
        serial_number__iexact="IMP-OUTSIDE-1"
    ).exists()
    assert "authorised scope" in str(response.json()).lower()


def test_import_requires_armory_management(as_user, creator, unit):
    response = upload(
        as_user(creator),
        [row(unit, **{"Serial Number": "IMP-NO-RIGHT-1", "Butt Number": "N-001"})],
    )
    assert response.status_code == 403
    assert not Firearm.objects.filter(
        serial_number__iexact="IMP-NO-RIGHT-1"
    ).exists()
