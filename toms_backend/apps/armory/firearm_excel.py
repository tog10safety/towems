"""Excel template and bulk registration for firearms.

A workbook is validated row by row before anything is written. Serial numbers
are accepted only once across the whole firearm register, regardless of type or
unit; a serial already in the database is reported rather than updated. If any
row is invalid, the entire workbook is refused so a partial register never
reaches the armory.

The downloadable template carries live dropdowns for unit, firearm type and
condition, plus an instructions sheet. The importer still re-checks every value
because a workbook is operator-supplied data, not a trusted client.
"""

from __future__ import annotations

import datetime as dt
import re
from io import BytesIO
from types import SimpleNamespace

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils.dateparse import parse_date
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils.datetime import from_excel
from openpyxl.worksheet.datavalidation import DataValidation

from apps.armory import services
from apps.armory.models import Firearm, normalise_identifier
from apps.armory.serializers import FirearmSerializer
from apps.core.audit import snapshot
from apps.legacy.models import Unit

MAX_IMPORT_BYTES = 5 * 1024 * 1024
MAX_IMPORT_ROWS = 1000
MAX_ERRORS = 200
TEMPLATE_SHEET = "Firearms"
LIST_SHEET = "Lists"
INSTRUCTIONS_SHEET = "Instructions"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

TEMPLATE_COLUMNS = [
    ("serial_number", "Serial Number", True),
    ("butt_number", "Butt Number", True),
    ("firearm_type", "Firearm Type", True),
    ("manufacturer", "Manufacturer / Make", False),
    ("model", "Model", False),
    ("caliber", "Caliber", False),
    ("basic_load_rounds", "Basic Load Rounds", False),
    ("basic_load_magazines", "Basic Load Magazines", False),
    ("basic_load_magazine_label", "Magazine Description", False),
    ("date_acquired", "Date Acquired", False),
    ("acquisition_reference", "Acquisition Reference", False),
    ("condition_status", "Condition", False),
    ("assigned_unit", "Assigned Unit", True),
    ("storage_location", "Storage Location", False),
    ("date_last_inspected", "Date Last Inspected", False),
    ("remarks", "Remarks", False),
]

HEADER_ALIASES = {
    "serial": "serial_number",
    "serial no": "serial_number",
    "serial number": "serial_number",
    "butt": "butt_number",
    "butt no": "butt_number",
    "butt number": "butt_number",
    "type": "firearm_type",
    "firearm type": "firearm_type",
    "make": "manufacturer",
    "manufacturer": "manufacturer",
    "manufacturer make": "manufacturer",
    "model": "model",
    "caliber": "caliber",
    "rounds": "basic_load_rounds",
    "basic load rounds": "basic_load_rounds",
    "basic ammunition rounds": "basic_load_rounds",
    "magazines": "basic_load_magazines",
    "magazine count": "basic_load_magazines",
    "basic load magazines": "basic_load_magazines",
    "magazine description": "basic_load_magazine_label",
    "magazine label": "basic_load_magazine_label",
    "date acquired": "date_acquired",
    "acquisition reference": "acquisition_reference",
    "condition": "condition_status",
    "condition status": "condition_status",
    "condition serviceability": "condition_status",
    "serviceability": "condition_status",
    "unit": "assigned_unit",
    "assigned unit": "assigned_unit",
    "armory unit": "assigned_unit",
    "storage": "storage_location",
    "storage location": "storage_location",
    "date last inspected": "date_last_inspected",
    "last inspected": "date_last_inspected",
    "remarks": "remarks",
    "notes": "remarks",
}

def _normalise_header(value) -> str:
    text = str(value or "").strip().lower().replace("*", " ")
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


TYPE_LABELS = [("rifle", "Rifle"), ("pistol", "Pistol")]
CONDITION_LABELS = [
    ("serviceable", "Serviceable"),
    ("unserviceable", "Unserviceable"),
    ("maintenance", "Under maintenance"),
]

TYPE_MAP = {
    **{code: code for code, _label in TYPE_LABELS},
    **{_normalise_header(label): code for code, label in TYPE_LABELS},
}
CONDITION_MAP = {
    **{code: code for code, _label in CONDITION_LABELS},
    **{_normalise_header(label): code for code, label in CONDITION_LABELS},
}


def _normalise_lookup(value) -> str:
    text = str(value or "").strip().lower().replace("—", "-").replace("–", "-")
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def _as_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _as_int(value, *, field: str) -> int:
    if value is None or _as_text(value) == "":
        return 0
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a whole number.")
    text = _as_text(value).replace(",", "")
    try:
        number = float(text)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be a whole number.") from None
    if not number.is_integer() or number < 0:
        raise ValueError(f"{field} must be a whole number of zero or more.")
    return int(number)


def _as_date(value):
    if value is None or _as_text(value) == "":
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            converted = from_excel(value)
        except Exception:
            converted = None
        if isinstance(converted, dt.datetime):
            return converted.date()
        if isinstance(converted, dt.date):
            return converted
    text = _as_text(value)
    for pattern in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y"):
        try:
            return dt.datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    parsed = parse_date(text)
    if parsed is not None:
        return parsed
    raise ValueError("Use a date in YYYY-MM-DD form.")


def _flatten_errors(detail):
    if isinstance(detail, dict):
        for field, value in detail.items():
            for field_name, message in _flatten_errors(value):
                yield (field if field != "non_field_errors" else field_name), message
    elif isinstance(detail, (list, tuple)):
        for value in detail:
            yield from _flatten_errors(value)
    else:
        yield "row", str(detail)


def _units_for(user) -> list[Unit]:
    ids = services.user_unit_ids(user)
    if not ids:
        return []
    return list(Unit.objects.filter(id__in=ids).order_by("name", "acronym"))


def _unit_label(unit: Unit) -> str:
    return f"{unit.acronym} — {unit.name}" if unit.acronym else unit.name


def _build_unit_lookup(units: list[Unit]):
    exact: dict[str, Unit] = {}
    ambiguous: set[str] = set()

    def add(key: str, unit: Unit):
        normalised = _normalise_lookup(key)
        if not normalised:
            return
        if normalised in exact and exact[normalised].id != unit.id:
            ambiguous.add(normalised)
            return
        exact.setdefault(normalised, unit)

    for unit in units:
        add(str(unit.id), unit)
        add(unit.acronym, unit)
        add(unit.name, unit)
        add(_unit_label(unit), unit)
        add(f"{unit.acronym} - {unit.name}", unit)
    return exact, ambiguous


def _resolve_unit(raw, exact, ambiguous) -> Unit | None:
    text = _as_text(raw)
    if not text:
        return None
    key = _normalise_lookup(text)
    if key in ambiguous:
        raise ValueError(
            f"The unit “{text}” is ambiguous. Use the full acronym and name."
        )
    return exact.get(key)


def _style_header(cell):
    cell.font = Font(bold=True, color="FFFFFF")
    cell.fill = PatternFill("solid", fgColor="1F3A5F")
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def build_firearm_import_template(*, units: list[Unit]) -> bytes:
    """Build the downloadable .xlsx workbook with live reference lists."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = TEMPLATE_SHEET
    headers = [label for _field, label, _required in TEMPLATE_COLUMNS]
    sheet.append(headers)
    for cell in sheet[1]:
        _style_header(cell)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:P{MAX_IMPORT_ROWS + 1}"

    widths = {
        "A": 20,
        "B": 16,
        "C": 16,
        "D": 22,
        "E": 20,
        "F": 14,
        "G": 16,
        "H": 20,
        "I": 22,
        "J": 15,
        "K": 24,
        "L": 22,
        "M": 38,
        "N": 22,
        "O": 20,
        "P": 34,
    }
    for column, width in widths.items():
        sheet.column_dimensions[column].width = width
    sheet.row_dimensions[1].height = 34

    for row in range(2, MAX_IMPORT_ROWS + 2):
        sheet.cell(row=row, column=1).number_format = "@"
        sheet.cell(row=row, column=2).number_format = "@"
        sheet.cell(row=row, column=10).number_format = "yyyy-mm-dd"
        sheet.cell(row=row, column=15).number_format = "yyyy-mm-dd"

    lists = workbook.create_sheet(LIST_SHEET)
    lists.append(["Unit", "Firearm Type", "Condition"])
    for cell in lists[1]:
        _style_header(cell)
    for index, unit in enumerate(units, start=2):
        lists.cell(row=index, column=1, value=_unit_label(unit))
    for index, (_code, label) in enumerate(TYPE_LABELS, start=2):
        lists.cell(row=index, column=2, value=label)
    for index, (_code, label) in enumerate(CONDITION_LABELS, start=2):
        lists.cell(row=index, column=3, value=label)
    lists.column_dimensions["A"].width = 42
    lists.column_dimensions["B"].width = 18
    lists.column_dimensions["C"].width = 24
    lists.sheet_state = "hidden"

    type_validation = DataValidation(
        type="list",
        formula1=f"Lists!$B$2:$B${len(TYPE_LABELS) + 1}",
        allow_blank=False,
    )
    type_validation.error = "Choose Rifle or Pistol from the dropdown."
    type_validation.errorTitle = "Invalid firearm type"
    type_validation.prompt = "Choose Rifle or Pistol."
    type_validation.promptTitle = "Firearm type"
    sheet.add_data_validation(type_validation)
    type_validation.add(f"C2:C{MAX_IMPORT_ROWS + 1}")

    condition_validation = DataValidation(
        type="list",
        formula1=f"Lists!$C$2:$C${len(CONDITION_LABELS) + 1}",
        allow_blank=True,
    )
    condition_validation.error = "Choose a condition from the dropdown."
    condition_validation.errorTitle = "Invalid condition"
    condition_validation.prompt = "Choose the serviceability condition."
    condition_validation.promptTitle = "Condition"
    sheet.add_data_validation(condition_validation)
    condition_validation.add(f"L2:L{MAX_IMPORT_ROWS + 1}")

    if units:
        unit_validation = DataValidation(
            type="list",
            formula1=f"Lists!$A$2:$A${len(units) + 1}",
            allow_blank=False,
        )
        unit_validation.error = "Choose an assigned unit from the dropdown."
        unit_validation.errorTitle = "Invalid unit"
        unit_validation.prompt = "Choose the armory unit accountable for the firearm."
        unit_validation.promptTitle = "Assigned unit"
        sheet.add_data_validation(unit_validation)
        unit_validation.add(f"M2:M{MAX_IMPORT_ROWS + 1}")

    instructions = workbook.create_sheet(INSTRUCTIONS_SHEET)
    instructions.column_dimensions["A"].width = 118
    lines = [
        ("TOWEMS armory firearm bulk registration", True),
        ("", False),
        (
            "1. Fill one firearm per row on the Firearms sheet. Required columns are Serial Number, Butt Number, Firearm Type and Assigned Unit.",
            False,
        ),
        (
            "2. A serial number must be unique across every firearm type and every unit. A serial already in TOWEMS is reported, never updated or duplicated.",
            False,
        ),
        (
            "3. Butt numbers are unique within a firearm type; a rifle and a pistol may use the same butt number.",
            False,
        ),
        (
            "4. Firearm ID is generated automatically from the serial number (PAF-<serial>) and is not editable in the workbook.",
            False,
        ),
        (
            "5. Use the dropdowns for Firearm Type, Condition and Assigned Unit. Typing an unauthorised or unknown unit is refused.",
            False,
        ),
        (
            "6. Dates use YYYY-MM-DD. Basic load rounds and magazines are whole numbers of zero or more.",
            False,
        ),
        (
            "7. If any row is invalid, nothing is imported. Fix the rows named in the import window and upload the workbook again.",
            False,
        ),
    ]
    for index, (text, bold) in enumerate(lines, start=1):
        cell = instructions.cell(row=index, column=1, value=text)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        if bold:
            cell.font = Font(bold=True, size=14, color="1F4E78")

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def import_firearm_workbook(upload, actor, request=None) -> dict:
    """Validate and import an all-or-nothing firearm workbook.

    Returns ``{"created": n, "firearms": [...], "errors": [...]}``. The caller
    serialises the created model rows. Any error means no row was written.
    """
    errors: list[dict] = []

    def add_error(row_number, field, message):
        if len(errors) < MAX_ERRORS:
            errors.append({"row": row_number, "field": field, "message": message})

    def failure(message, field="file", row_number=0):
        add_error(row_number, field, message)
        return {"created": 0, "firearms": [], "errors": errors}

    if upload is None:
        return failure("Choose an .xlsx workbook to import.")
    if not str(upload.name or "").lower().endswith(".xlsx"):
        return failure("Upload an .xlsx workbook. Legacy .xls files are not supported.")
    if getattr(upload, "size", 0) > MAX_IMPORT_BYTES:
        return failure(
            f"Maximum file size is {MAX_IMPORT_BYTES // (1024 * 1024)} MiB."
        )

    head = upload.read(4)
    upload.seek(0)
    if head != b"PK\x03\x04":
        return failure("That file is not a valid .xlsx workbook.")

    try:
        workbook = load_workbook(
            BytesIO(upload.read()), data_only=True, read_only=True
        )
    except Exception:
        return failure(
            "The workbook could not be read. Download a fresh template and try again."
        )

    sheet = (
        workbook[TEMPLATE_SHEET]
        if TEMPLATE_SHEET in workbook.sheetnames
        else workbook.active
    )
    rows = sheet.iter_rows(values_only=True)
    header = next(rows, None)
    if not header:
        return failure("The workbook is empty.")

    column_map: dict[int, str] = {}
    for index, value in enumerate(header, start=1):
        field = HEADER_ALIASES.get(_normalise_header(value))
        if field:
            column_map[index] = field
    required = {
        field for field, _label, required_flag in TEMPLATE_COLUMNS if required_flag
    }
    present = set(column_map.values())
    missing = sorted(required - present)
    if missing:
        labels = {field: label for field, label, _required in TEMPLATE_COLUMNS}
        for field in missing:
            add_error(
                1,
                field,
                f"Missing required column: {labels.get(field, field)}.",
            )
        return {"created": 0, "firearms": [], "errors": errors}

    units = _units_for(actor)
    if not units:
        return failure("Your account has no authorised armory unit scope.")
    unit_lookup, ambiguous_units = _build_unit_lookup(units)

    valid_rows: list[tuple[int, FirearmSerializer]] = []
    seen_serials: set[str] = set()
    seen_butts: set[tuple[str, str]] = set()
    request_stub = SimpleNamespace(user=actor)

    for row_number, values in enumerate(rows, start=2):
        if row_number > MAX_IMPORT_ROWS + 1:
            add_error(
                row_number,
                "file",
                f"Import at most {MAX_IMPORT_ROWS} firearms per workbook.",
            )
            break
        raw = {
            field: values[index - 1] if index - 1 < len(values) else None
            for index, field in column_map.items()
        }
        if not any(_as_text(value) for value in raw.values()):
            continue

        serial = normalise_identifier(raw.get("serial_number"))
        butt = normalise_identifier(raw.get("butt_number"))
        type_value = _normalise_header(raw.get("firearm_type"))
        type_code = TYPE_MAP.get(type_value)
        row_failed = False

        if not serial:
            add_error(row_number, "serial_number", "Serial Number is required.")
            row_failed = True
        if not butt:
            add_error(row_number, "butt_number", "Butt Number is required.")
            row_failed = True
        if not type_code:
            add_error(
                row_number,
                "firearm_type",
                "Firearm Type must be Rifle or Pistol.",
            )
            row_failed = True
        unit_error = False
        try:
            unit = _resolve_unit(
                raw.get("assigned_unit"), unit_lookup, ambiguous_units
            )
        except ValueError as exc:
            add_error(row_number, "assigned_unit", str(exc))
            row_failed = True
            unit_error = True
            unit = None
        if unit is None and not unit_error:
            add_error(
                row_number,
                "assigned_unit",
                "Assigned Unit is required and must be inside your authorised scope.",
            )
            row_failed = True
        if row_failed:
            continue

        serial_key = serial.casefold()
        if serial_key in seen_serials:
            add_error(
                row_number,
                "serial_number",
                f"Serial Number {serial} appears more than once in this workbook.",
            )
            continue
        seen_serials.add(serial_key)
        existing = (
            Firearm.objects.filter(serial_number__iexact=serial)
            .only("firearm_id")
            .first()
        )
        if existing is not None:
            add_error(
                row_number,
                "serial_number",
                (
                    f"Serial Number {serial} is already registered as "
                    f"{existing.firearm_id}. Serial numbers are unique across every "
                    "firearm type and unit; nothing was imported."
                ),
            )
            continue

        butt_key = (type_code, butt.casefold())
        if butt_key in seen_butts:
            add_error(
                row_number,
                "butt_number",
                (
                    f"Butt Number {butt} appears more than once for "
                    f"{dict(TYPE_LABELS)[type_code]} in this workbook."
                ),
            )
            continue
        seen_butts.add(butt_key)
        butt_clash = Firearm.objects.filter(
            firearm_type=type_code, butt_number__iexact=butt
        ).first()
        if butt_clash is not None:
            add_error(
                row_number,
                "butt_number",
                (
                    f"Butt Number {butt} is already used by another "
                    f"{dict(TYPE_LABELS)[type_code]}."
                ),
            )
            continue

        condition_value = _as_text(raw.get("condition_status"))
        condition_code = ""
        if condition_value:
            condition_code = CONDITION_MAP.get(_normalise_header(condition_value), "")
            if not condition_code:
                add_error(
                    row_number,
                    "condition_status",
                    "Condition must be Serviceable, Unserviceable or Under maintenance.",
                )
                continue

        try:
            rounds = _as_int(
                raw.get("basic_load_rounds"), field="Basic Load Rounds"
            )
        except ValueError as exc:
            add_error(row_number, "basic_load_rounds", str(exc))
            continue
        try:
            magazines = _as_int(
                raw.get("basic_load_magazines"), field="Basic Load Magazines"
            )
        except ValueError as exc:
            add_error(row_number, "basic_load_magazines", str(exc))
            continue
        try:
            date_acquired = _as_date(raw.get("date_acquired"))
        except ValueError as exc:
            add_error(row_number, "date_acquired", str(exc))
            continue
        try:
            date_last_inspected = _as_date(raw.get("date_last_inspected"))
        except ValueError as exc:
            add_error(row_number, "date_last_inspected", str(exc))
            continue

        data = {
            "serial_number": serial,
            "butt_number": butt,
            "firearm_type": type_code,
            "assigned_unit": unit.id,
            "manufacturer": _as_text(raw.get("manufacturer")),
            "model": _as_text(raw.get("model")),
            "caliber": _as_text(raw.get("caliber")),
            "acquisition_reference": _as_text(raw.get("acquisition_reference")),
            "basic_load_rounds": rounds,
            "basic_load_magazines": magazines,
            "basic_load_magazine_label": _as_text(
                raw.get("basic_load_magazine_label")
            ),
            "storage_location": _as_text(raw.get("storage_location")) or "Armory",
            "remarks": _as_text(raw.get("remarks")),
        }
        if condition_code:
            data["condition_status"] = condition_code
        if date_acquired:
            data["date_acquired"] = date_acquired
        if date_last_inspected:
            data["date_last_inspected"] = date_last_inspected

        serializer = FirearmSerializer(
            data=data, context={"request": request_stub}
        )
        if not serializer.is_valid():
            for field, message in _flatten_errors(serializer.errors):
                add_error(row_number, field, message)
            continue
        valid_rows.append((row_number, serializer))

    if errors:
        return {"created": 0, "firearms": [], "errors": errors}
    if not valid_rows:
        return failure("The workbook has no firearm rows to import.")

    created = []
    try:
        with transaction.atomic():
            for row_number, serializer in valid_rows:
                firearm = serializer.save()
                services._audit(
                    action="register_firearm",
                    entity_type="armory_firearm",
                    entity_id=firearm.pk,
                    actor=actor,
                    before={},
                    after=snapshot(
                        firearm,
                        [
                            "firearm_id",
                            "serial_number",
                            "butt_number",
                            "firearm_type",
                            "manufacturer",
                            "model",
                            "caliber",
                            "assigned_unit_id",
                            "condition_status",
                            "basic_load_rounds",
                            "basic_load_magazines",
                            "basic_load_magazine_label",
                        ],
                    ),
                    reference=firearm.firearm_id,
                    note="Firearm imported from Excel.",
                    request=request,
                )
                created.append(firearm)
    except (IntegrityError, ValidationError) as exc:
        return failure(
            (
                "The workbook could not be imported because a serial number or "
                "butt number was registered at the same time. Nothing was imported; "
                "refresh the register and try again."
            )
        )
    return {"created": len(created), "firearms": created, "errors": []}
