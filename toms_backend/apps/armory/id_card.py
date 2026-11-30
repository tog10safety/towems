"""Printable two-sided CR80 armory identification cards.

The web application owns the card identity and renders the PDF. The front
follows the final TOWEMS Armory Card design: the holder's name and service
details occupy the left column, a square profile photo sits at the upper right,
a large QR code is at the lower left, and the Armory ID and each designated
firearm's butt number occupy the right column.

The back carries the issued-firearm table, the acknowledgement terms, the
signature line, and a PAF-branded Code 128 block immediately to the left of
that line. The barcode is based on the acknowledgement date and the holder's
service number; it appears only after every active designation has been
acknowledged and signed, never while acknowledgement is pending.

Both pages are exactly 85.60 x 53.98 mm (CR80), landscape. The supplied design
is 243.0 x 153.5 pt; it is scaled by less than 0.3 percent onto the exact CR80
page so existing printers and card stock keep their established size.
"""

from __future__ import annotations

import os
from io import BytesIO
from pathlib import Path

import qrcode
from django.conf import settings
from PIL import Image
from reportlab.graphics.barcode import createBarcodeDrawing
from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from .models import PersonnelArmoryIdentity, PersonnelFirearmAssignment

CARD_WIDTH_MM = 85.60
CARD_HEIGHT_MM = 53.98
CARD_SIZE = (CARD_WIDTH_MM * mm, CARD_HEIGHT_MM * mm)
QR_PREFIX = "TOWEMS-ARMORY:"

#: The supplied design's page geometry. Everything below is laid out in this
#: coordinate space and then scaled onto the exact CR80 page.
PDF_WIDTH = 243.0
PDF_HEIGHT = 153.5
SCALE_X = CARD_SIZE[0] / PDF_WIDTH
SCALE_Y = CARD_SIZE[1] / PDF_HEIGHT

NAVY = HexColor("#1F3864")
MID = HexColor("#BFBFBF")
GREY = HexColor("#444444")
LIGHT = HexColor("#E7E6E6")
INK = HexColor("#111111")
TABLE_HEADER = HexColor("#212121")
BARCODE_PURPLE = HexColor("#8F00FF")
BARCODE_TEXT = HexColor("#575656")

_FONTS_READY = False
FONT_REGULAR = "Helvetica"
FONT_BOLD = "Helvetica-Bold"


def _ensure_fonts() -> None:
    """Use Arial when it is installed, matching the supplied design.

    Helvetica is metrically compatible and remains the fallback, so a minimal
    Linux server can still print a complete card if the Microsoft fonts are not
    installed.
    """
    global _FONTS_READY, FONT_REGULAR, FONT_BOLD
    if _FONTS_READY:
        return
    _FONTS_READY = True
    roots = [
        Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts",
        Path("/usr/share/fonts/truetype/msttcorefonts"),
        Path("/usr/share/fonts/truetype/microsoft"),
        Path(settings.LEGACY_STATIC_DIR) / "fonts",
    ]
    regular = None
    bold = None
    for root in roots:
        if regular is None:
            for name in ("arial.ttf", "Arial.ttf", "ArialMT.ttf"):
                candidate = root / name
                if candidate.is_file():
                    regular = candidate
                    break
        if bold is None:
            for name in ("arialbd.ttf", "Arial Bold.ttf", "Arial-Bold.ttf"):
                candidate = root / name
                if candidate.is_file():
                    bold = candidate
                    break
        if regular is not None and bold is not None:
            break
    if regular is None or bold is None:
        return
    try:
        pdfmetrics.registerFont(TTFont("ArmoryArial", str(regular)))
        pdfmetrics.registerFont(TTFont("ArmoryArial-Bold", str(bold)))
        FONT_REGULAR = "ArmoryArial"
        FONT_BOLD = "ArmoryArial-Bold"
    except Exception:
        # Typography is not worth losing a printable card over; retain the
        # baked-in Helvetica faces.
        FONT_REGULAR = "Helvetica"
        FONT_BOLD = "Helvetica-Bold"


def _from_top(value: float) -> float:
    """Convert a top-down design coordinate to ReportLab's bottom-up space."""
    return PDF_HEIGHT - value


def qr_payload(identity: PersonnelArmoryIdentity) -> str:
    return f"{QR_PREFIX}{identity.card_number}"


def _branding_candidates() -> list[Path]:
    return [
        Path(settings.LEGACY_STATIC_DIR) / "logo.png",
        Path(settings.BASE_DIR) / "static" / "logo.png",
        Path(settings.BASE_DIR).parent / "static" / "logo.png",
        Path(__file__).resolve().parents[3] / "static" / "logo.png",
    ]


def _branding_path() -> Path | None:
    for candidate in _branding_candidates():
        if candidate.is_file():
            return candidate
    return None


def _draw_logo(
    pdf: canvas.Canvas,
    path: Path | None,
    x: float,
    y: float,
    width: float,
    height: float,
) -> None:
    if path is None or not path.exists():
        return
    try:
        image = ImageReader(str(path))
        image_width, image_height = image.getSize()
        if not image_width or not image_height:
            return
        scale = min(width / image_width, height / image_height)
        draw_width = image_width * scale
        draw_height = image_height * scale
        pdf.drawImage(
            image,
            x + (width - draw_width) / 2,
            y + (height - draw_height) / 2,
            width=draw_width,
            height=draw_height,
            preserveAspectRatio=True,
            mask="auto",
        )
    except Exception:
        # A missing or corrupt branding asset must never prevent a card from
        # being printed. The textual card remains complete without it.
        return


def _wrap(pdf: canvas.Canvas, text: str, font: str, size: float, width: float) -> list[str]:
    words = str(text or "").split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and pdf.stringWidth(candidate, font, size) > width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def _fitted_size(
    pdf: canvas.Canvas,
    text: str,
    font: str,
    preferred: float,
    minimum: float,
    max_width: float,
) -> float:
    size = preferred
    while size > minimum and pdf.stringWidth(text, font, size) > max_width:
        size -= 0.2
    return size


def _draw_fitted(
    pdf: canvas.Canvas,
    text: str,
    x: float,
    y: float,
    font: str,
    preferred: float,
    minimum: float,
    max_width: float,
) -> float:
    size = _fitted_size(pdf, text, font, preferred, minimum, max_width)
    pdf.setFont(font, size)
    pdf.drawString(x, y, text)
    return size


def _draw_centered_fitted(
    pdf: canvas.Canvas,
    text: str,
    center_x: float,
    y: float,
    font: str,
    preferred: float,
    minimum: float,
    max_width: float,
) -> float:
    size = _fitted_size(pdf, text, font, preferred, minimum, max_width)
    pdf.setFont(font, size)
    pdf.drawCentredString(center_x, y, text)
    return size


def _assignment_rows(user) -> list[PersonnelFirearmAssignment]:
    rows = list(
        PersonnelFirearmAssignment.objects.select_related("firearm")
        .filter(user=user, is_active=True)
        .order_by("assignment_type")
    )
    # Match the design's rifle-first presentation regardless of the database's
    # alphabetical pistol/rifle ordering.
    rows.sort(key=lambda row: {"rifle": 0, "pistol": 1}.get(row.assignment_type, 2))
    return rows


def _butt_number(firearm) -> str:
    return str(getattr(firearm, "butt_number", "") or "").strip() or "NOT SET"


def _profile_avatar_reader(user):
    """Return a square-cropped reader and the buffer that owns its bytes."""
    try:
        profile = user.profile
    except Exception:
        return None, None
    filename = str(getattr(profile, "avatar_filename", "") or "").strip()
    if not filename or Path(filename).name != filename:
        return None, None
    path = Path(settings.LEGACY_UPLOAD_DIR) / "avatars" / filename
    if not path.is_file():
        return None, None
    try:
        image = Image.open(path)
        image = image.convert("RGBA")
        side = min(image.size)
        if side <= 0:
            return None, None
        left = max(0, (image.width - side) // 2)
        top = max(0, (image.height - side) // 2)
        image = image.crop((left, top, left + side, top + side))
        image.thumbnail((600, 600), Image.LANCZOS)
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        buffer.seek(0)
        return ImageReader(buffer), buffer
    except Exception:
        return None, None


def _signature_state(assignments):
    """Return (signed, latest_acknowledgement, signature_path).

    A card is signed only when every active designation has been acknowledged.
    If a new firearm is added later, the old signature cannot silently stand in
    for the new designation.
    """
    acknowledged = [
        row
        for row in assignments
        if row.acknowledged_at is not None and row.acknowledgement_signature
    ]
    if not acknowledged or len(acknowledged) != len(assignments):
        return False, None, None
    latest = max(acknowledged, key=lambda row: row.acknowledged_at)
    filename = Path(str(latest.acknowledgement_signature)).name
    path = Path(settings.LEGACY_SIGNATURE_DIR) / "armory" / filename
    if not path.is_file():
        return False, latest, None
    return True, latest, path


def _signature_reader(path: Path):
    try:
        image = Image.open(path)
        image = image.convert("RGBA")
        image.thumbnail((1400, 560), Image.LANCZOS)
        width, height = image.size
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        buffer.seek(0)
        return ImageReader(buffer), buffer, width, height
    except Exception:
        return None, None, 0, 0


def _barcode_value(user, identity: PersonnelArmoryIdentity, date_value) -> str:
    digits = "".join(ch for ch in str(getattr(user, "serial_number", "")) if ch.isdigit())
    if not digits:
        digits = "".join(ch for ch in str(getattr(user, "username", "")) if ch.isdigit())
    if not digits:
        digits = "".join(ch for ch in identity.card_number if ch.isdigit())
    if not digits:
        digits = identity.card_number
    day = date_value.strftime("%y%m%d") if date_value is not None else "000000"
    return f"{day}{digits[-8:]}"


def _card_surface(pdf: canvas.Canvas) -> None:
    pdf.setFillColor(white)
    pdf.rect(0, 0, PDF_WIDTH, PDF_HEIGHT, fill=1, stroke=0)
    pdf.setStrokeColor(black)
    pdf.setLineWidth(0.75)
    pdf.rect(3.0, 3.0, 237.0, 147.5, fill=0, stroke=1)


def _draw_header(
    pdf: canvas.Canvas,
    brand: Path | None,
    *,
    title: str = "ARMORY CARD",
    show_brand: bool = True,
) -> None:
    pdf.setFillColor(NAVY)
    pdf.rect(5.65, _from_top(26.98), 231.31, 20.98, fill=1, stroke=0)
    pdf.setFillColor(white)
    pdf.setFont(FONT_BOLD, 9.0)
    pdf.drawString(11.72, _from_top(19.92), title)
    if not show_brand:
        return
    pdf.setFont(FONT_REGULAR, 5.0)
    pdf.drawString(127.15, _from_top(19.42), "TOWEMS ARMORY MANAGEMENT")
    _draw_logo(
        pdf,
        brand,
        215.7,
        _from_top(24.4),
        15.87,
        15.83,
    )


def _draw_profile_photo(pdf: canvas.Canvas, user) -> None:
    left = 100.7
    top = 29.0
    size = 25.15
    reader, buffer = _profile_avatar_reader(user)
    if reader is not None:
        pdf.drawImage(
            reader,
            left,
            _from_top(top + size),
            width=size,
            height=size,
            preserveAspectRatio=True,
            mask="auto",
        )
        _ = buffer  # Keep the bytes alive until drawImage has consumed them.
    else:
        pdf.setFillColor(HexColor("#F2F2F2"))
        pdf.rect(left, _from_top(top + size), size, size, fill=1, stroke=0)
        name = str(getattr(user, "get_full_name", lambda: "")() or "").strip()
        initials = "".join(part[0] for part in name.split() if part)[:2].upper()
        if not initials:
            initials = "PAF"
        pdf.setFillColor(MID)
        pdf.setFont(FONT_BOLD, 9.0)
        pdf.drawCentredString(
            left + size / 2,
            _from_top(top + size / 2) - 3.2,
            initials,
        )
    pdf.setStrokeColor(black)
    pdf.setLineWidth(0.75)
    pdf.rect(100.32, _from_top(top + size + 0.38), 25.9, 25.91, fill=0, stroke=1)


def _draw_qr(pdf: canvas.Canvas, identity: PersonnelArmoryIdentity) -> None:
    left = 13.15
    top = 65.72
    size = 58.7
    try:
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=10,
            border=2,
        )
        qr.add_data(qr_payload(identity))
        qr.make(fit=True)
        image = qr.make_image(fill_color="black", back_color="white").convert("RGB")
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        buffer.seek(0)
        pdf.drawImage(
            ImageReader(buffer),
            left,
            _from_top(top + size),
            width=size,
            height=size,
            preserveAspectRatio=True,
        )
    except Exception:
        pdf.setStrokeColor(black)
        pdf.setLineWidth(0.6)
        pdf.rect(left, _from_top(top + size), size, size, fill=0, stroke=1)
        pdf.setFillColor(GREY)
        pdf.setFont(FONT_REGULAR, 4.0)
        pdf.drawCentredString(
            left + size / 2,
            _from_top(top + size / 2),
            "QR UNAVAILABLE",
        )
    pdf.setFillColor(GREY)
    pdf.setFont(FONT_REGULAR, 3.0)
    pdf.drawCentredString(left + size / 2, _from_top(138.4), "SCAN AT ARMORY")


def _draw_butt_value(pdf: canvas.Canvas, firearm, baseline: float) -> None:
    if firearm is None:
        pdf.setFillColor(MID)
        _draw_fitted(
            pdf,
            "NOT DESIGNATED",
            86.15,
            baseline,
            FONT_BOLD,
            9.0,
            6.0,
            146.8,
        )
        return
    pdf.setFillColor(INK)
    _draw_fitted(
        pdf,
        _butt_number(firearm),
        86.15,
        baseline,
        FONT_BOLD,
        16.02,
        7.0,
        146.8,
    )


def _draw_front(
    pdf: canvas.Canvas,
    user,
    identity: PersonnelArmoryIdentity,
    assignments: list[PersonnelFirearmAssignment],
) -> None:
    _draw_header(pdf, _branding_path())
    _draw_profile_photo(pdf, user)

    name = " ".join(
        part
        for part in [str(getattr(user, "rank", "") or "").strip(), user.get_full_name()]
        if part
    ).strip() or str(getattr(user, "username", "") or "")
    pdf.setFillColor(INK)
    _draw_fitted(pdf, name, 9.6, _from_top(36.43), FONT_BOLD, 10.0, 6.4, 88.0)

    details = "  ·  ".join(
        part
        for part in [
            f"SN {user.serial_number}" if getattr(user, "serial_number", "") else "",
            str(getattr(user, "branch_of_service", "") or "").strip(),
            str(getattr(getattr(user, "unit", None), "acronym", "") or "").strip(),
        ]
        if part
    )
    if details:
        pdf.setFillColor(GREY)
        _draw_fitted(pdf, details, 9.6, _from_top(47.23), FONT_REGULAR, 5.5, 3.6, 91.1)

    _draw_qr(pdf, identity)

    # Keep the ARM ID below the profile-photo frame. At its old baseline the
    # number ran under the photo, making both the number and the portrait hard
    # to read after printing.
    arm_id_top = 64.4
    pdf.setFillColor(GREY)
    pdf.setFont(FONT_REGULAR, 9.0)
    pdf.drawString(86.15, _from_top(arm_id_top), "ARM ID:")
    pdf.setFillColor(INK)
    _draw_fitted(
        pdf,
        identity.card_number,
        121.2,
        _from_top(arm_id_top),
        FONT_REGULAR,
        9.0,
        5.8,
        111.8,
    )

    pdf.setStrokeColor(NAVY)
    pdf.setLineWidth(0.5)
    pdf.line(86.15, _from_top(67.55), 232.98, _from_top(67.55))

    by_type = {row.assignment_type: row.firearm for row in assignments}
    pdf.setFillColor(NAVY)
    pdf.setFont(FONT_BOLD, 4.0)
    pdf.drawString(86.15, _from_top(73.15), "RIFLE BUTT NR")
    _draw_butt_value(pdf, by_type.get("rifle"), _from_top(87.57))
    pdf.setFillColor(NAVY)
    pdf.setFont(FONT_BOLD, 4.0)
    pdf.drawString(86.15, _from_top(107.57), "PISTOL BUTT NR")
    _draw_butt_value(pdf, by_type.get("pistol"), _from_top(123.43))


def _draw_table(
    pdf: canvas.Canvas,
    rifle: PersonnelFirearmAssignment | None,
    pistol: PersonnelFirearmAssignment | None,
) -> None:
    left = 8.7
    right = 236.1
    col1 = 76.22
    col2 = 148.25
    col3 = 193.28
    top = _from_top(30.53)
    header_bottom = _from_top(40.13)
    row1_top = _from_top(40.62)
    row1_bottom = _from_top(53.65)
    row2_top = _from_top(54.15)
    row2_bottom = _from_top(67.55)

    pdf.setFillColor(MID)
    pdf.rect(left, header_bottom, right - left, top - header_bottom, fill=1, stroke=0)
    pdf.setFillColor(LIGHT)
    pdf.rect(left, row1_bottom, right - left, row1_top - row1_bottom, fill=1, stroke=0)
    pdf.setFillColor(white)
    pdf.rect(left, row2_bottom, right - left, row2_top - row2_bottom, fill=1, stroke=0)

    pdf.setStrokeColor(black)
    pdf.setLineWidth(0.5)
    for y in (top, header_bottom, row1_top, row1_bottom, row2_top, row2_bottom):
        pdf.line(left, y, right, y)
    for x in (left, col1, col2, col3, right):
        pdf.line(x, row2_bottom, x, top)

    headers = ["ISSUED FIREARM", "SERIAL NR", "BASIC AMMO", "NR OF MAG"]
    centers = [
        (left + col1) / 2,
        (col1 + col2) / 2,
        (col2 + col3) / 2,
        (col3 + right) / 2,
    ]
    pdf.setFillColor(TABLE_HEADER)
    for text, center in zip(headers, centers):
        _draw_centered_fitted(
            pdf,
            text,
            center,
            _from_top(38.53),
            FONT_BOLD,
            5.5,
            4.0,
            (col1 - left) if center < col1 else 40.0,
        )

    def draw_row(row, baseline):
        firearm = row.firearm if row is not None else None
        if firearm is None:
            type_label = "Rifle" if baseline > 94 else "Pistol"
            first = f"{type_label}: NOT DESIGNATED"
            serial = "—"
            basic = "—"
            magazine = "—"
        else:
            make_model = " ".join(
                part
                for part in [firearm.manufacturer, firearm.model]
                if str(part or "").strip()
            ).strip() or firearm.firearm_id
            first = f"{row.get_assignment_type_display()}: {make_model}"
            serial = firearm.serial_number or "—"
            basic = (
                f"{firearm.basic_load_rounds} rds"
                if firearm.basic_load_rounds
                else "Not set"
            )
            magazine = (
                f"{firearm.basic_load_magazines} "
                f"{firearm.basic_load_magazine_label or 'Mags'}"
                if firearm.basic_load_magazines
                else "—"
            )
        pdf.setFillColor(INK if firearm is not None else GREY)
        _draw_fitted(pdf, first, 13.7, baseline, FONT_REGULAR, 5.72, 4.0, 58.0)
        _draw_fitted(pdf, serial, 81.32, baseline, FONT_REGULAR, 5.5, 4.0, 62.0)
        _draw_centered_fitted(
            pdf, basic, centers[2], baseline, FONT_REGULAR, 5.72, 3.8, 39.0
        )
        _draw_centered_fitted(
            pdf, magazine, centers[3], baseline, FONT_REGULAR, 5.72, 3.8, 37.0
        )

    draw_row(rifle, _from_top(52.45))
    draw_row(pistol, _from_top(65.85))


def _draw_authenticity_barcode(
    pdf: canvas.Canvas,
    value: str,
    brand: Path | None,
    x: float = 54.0,
    bottom: float = 8.5,
) -> None:
    """Draw the PAF seal, unit label, purple Code 128 bars and value.

    This mirrors the mission-order authenticity block, reduced to the card's
    signature area. It sits immediately before the signature line rather than
    at the far-left edge, and its compact 54-point width gives the bars a
    cleaner, thinner print at CR80 size.
    """
    _draw_logo(pdf, brand, x, bottom + 19.5, 7.5, 7.5)
    pdf.setFillColor(BARCODE_TEXT)
    pdf.setFont(FONT_REGULAR, 4.5)
    pdf.drawString(x + 10.5, bottom + 25.5, "PHILIPPINE")
    pdf.drawString(x + 10.5, bottom + 21.2, "AIR FORCE")
    try:
        drawing = createBarcodeDrawing(
            "Code128",
            value=value,
            width=54.0,
            height=6.0,
            quiet=False,
            humanReadable=False,
        )
        if drawing.contents:
            drawing.contents[0].barFillColor = BARCODE_PURPLE
        drawing.drawOn(pdf, x, bottom + 7.0)
    except Exception:
        pass
    pdf.setFillColor(BARCODE_TEXT)
    _draw_fitted(
        pdf,
        value,
        x,
        bottom + 1.2,
        FONT_REGULAR,
        4.5,
        3.5,
        54.0,
    )


def _draw_back(
    pdf: canvas.Canvas,
    user,
    identity: PersonnelArmoryIdentity,
    assignments: list[PersonnelFirearmAssignment],
) -> None:
    _draw_header(
        pdf,
        None,
        title="ISSUED FIREARMS  ·  BASIC LOAD",
        show_brand=False,
    )

    by_type = {row.assignment_type: row for row in assignments}
    _draw_table(pdf, by_type.get("rifle"), by_type.get("pistol"))

    pdf.setStrokeColor(HexColor("#545454"))
    pdf.setLineWidth(0.35)
    pdf.line(9.05, _from_top(74.5), 233.55, _from_top(74.5))

    pdf.setFillColor(NAVY)
    pdf.setFont(FONT_BOLD, 5.0)
    pdf.drawString(9.1, _from_top(87.57), "ACKNOWLEDGEMENT")

    terms = (
        "I certify that I received the firearms, magazines and ammunition listed above "
        "with complete spare parts in good condition. I am responsible and pecuniarily "
        "liable for loss or damage of this card and the borrowed firearm/s. This card is "
        "nontransferable; when in possession of the armorer, all items issued will be "
        "certified as received by me."
    )
    size = 4.61
    lines = _wrap(pdf, terms, FONT_REGULAR, size, 224.4)
    while len(lines) > 4 and size > 3.8:
        size -= 0.1
        lines = _wrap(pdf, terms, FONT_REGULAR, size, 224.4)
    pdf.setFillColor(INK)
    pdf.setFont(FONT_REGULAR, size)
    baseline = _from_top(96.78)
    for line in lines[:4]:
        pdf.drawString(9.1, baseline, line)
        baseline -= 5.9

    signed, latest, signature_path = _signature_state(assignments)
    if signed and latest is not None:
        _draw_authenticity_barcode(
            pdf,
            _barcode_value(user, identity, latest.acknowledged_at),
            _branding_path(),
        )

    pdf.setStrokeColor(black)
    pdf.setLineWidth(0.4)
    pdf.line(119.05, _from_top(141.55), 233.57, _from_top(141.55))
    pdf.setFillColor(GREY)
    pdf.setFont(FONT_REGULAR, 5.0)
    pdf.drawCentredString(176.31, _from_top(147.6), "Signature of Borrower")

    if signed and signature_path is not None:
        reader, buffer, image_width, image_height = _signature_reader(signature_path)
        if reader is not None and image_width and image_height:
            max_width = 100.0
            max_height = 18.0
            scale = min(max_width / image_width, max_height / image_height)
            draw_width = image_width * scale
            draw_height = image_height * scale
            pdf.drawImage(
                reader,
                176.31 - draw_width / 2,
                13.5 + (18.0 - draw_height) / 2,
                width=draw_width,
                height=draw_height,
                preserveAspectRatio=True,
                mask="auto",
            )
            _ = buffer
    else:
        pdf.setFillColor(MID)
        pdf.setFont(FONT_REGULAR, 3.2)
        pdf.drawCentredString(176.31, 29.0, "PENDING ACKNOWLEDGEMENT")

    pdf.setFillColor(GREY)
    pdf.setFont(FONT_REGULAR, 3.0)
    pdf.drawString(
        9.1,
        3.6,
        f"{identity.card_number}  ·  NON-TRANSFERABLE - SYSTEM GENERATED",
    )


def build_armory_card_pdf(
    user, identity: PersonnelArmoryIdentity | None = None
) -> bytes:
    """Render both sides of one exact CR80 (85.60 x 53.98 mm) armory card."""
    _ensure_fonts()
    identity = identity or getattr(user, "armory_identity", None)
    if identity is None:
        raise ValueError("The personnel record has no armory identity.")
    assignments = _assignment_rows(user)
    if not assignments:
        raise ValueError("The personnel record has no active firearm designation.")

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=CARD_SIZE)
    pdf.setTitle(f"TOWEMS Armory Card {identity.card_number}")
    pdf.setAuthor("TOWEMS Armory Management")
    pdf.saveState()
    pdf.scale(SCALE_X, SCALE_Y)
    _draw_front(pdf, user, identity, assignments)
    pdf.restoreState()
    pdf.showPage()

    pdf.saveState()
    pdf.scale(SCALE_X, SCALE_Y)
    _draw_back(pdf, user, identity, assignments)
    pdf.restoreState()
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()
