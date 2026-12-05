# TOWEMS Offline Armory Management System (Desktop)

A standalone Windows desktop application for the Armory Management module of
TOWEMS. It runs fully offline on Python, PySide6 and SQLite, and synchronizes
accountability records with the existing TOWEMS Django REST API once a week or
on demand.

The desktop is the exclusive workstation for firearm withdrawals and deposits.
It downloads a read-only working copy of TOWEMS inventory, personnel and
assignments, records issuances and returns locally, and uploads only those
transactions. Inventory, personnel and assignment records are created and
maintained exclusively in the TOWEMS web application. There is no desktop
personnel-management screen; the only personnel view is the read-only
assignments register, and every desktop transaction is scoped to the one armory
unit configured during first-run setup.

The desktop does **not** replace TOWEMS and does **not** create duplicate central
armory tables. It uses the existing TOWEMS Armory models and adds only the
fields and the scoped snapshot endpoint required for offline idempotency and
reference download.

## Delivered components

| Component | Location |
| --- | --- |
| Python source | `toms_desktop/toms_armory/` |
| Automated tests | `toms_desktop/tests/` |
| Windows executable | `toms_desktop/dist/TOWEMS-Armory.exe` |
| Windows installer | `toms_desktop/dist/TOWEMS-Armory-Setup.exe` |
| Installer source | `toms_desktop/installer.py`, `toms_desktop/installer.spec` |
| Technical documentation | `toms_desktop/docs/TECHNICAL.md` |
| User manual | `toms_desktop/docs/USER_MANUAL.md` |
| Installation guide | `toms_desktop/docs/INSTALLATION.md` |
| Central backend changes | `toms_backend/apps/armory/` and migrations `0002`–`0003` |

## Main modules

1. Dashboard
2. Firearm inventory — view-only
3. Ammunition inventory — view-only
4. Personnel assignments — view-only
5. Firearm and ammunition issuance
6. Firearm and ammunition deposit / return
7. Transaction history
8. Reports (PDF and Excel)
9. Synchronization management
10. User management
11. System settings

The main window uses a horizontal toolbar with colour-coded module icons rather
than a text sidebar. The current module name is shown in large type in the top
bar beside TOWEMS, and module pages show only their short description and
actions. The dashboard includes a framed borrower-verification
camera for the USB camera mounted outside the service window, and the withdrawal
and deposit forms embed the same panel so the borrower stays in view during a
transaction. The feed starts automatically on the dashboard, can be stopped at
any time, and is released when the dashboard is left or the session is locked.

## Armory rules implemented

- Every issue and return records the signed-in local user automatically as
  **Issued By** or **Armorer on Duty**, with the transaction date and time.
- Only the Local Administrator can create, edit or deactivate local accounts and
  reset passwords; every other role has a read-only user list.
- **Firearm ID** is generated as `PAF-` + the normalized serial number, for
  example `PAF-AFP9028394892`.
- **Butt number** is unique inside each firearm type. A rifle and a pistol may
  share a butt number; two rifles may not.
- Every authorised person is required to hold exactly one designated rifle and
  one designated pistol before an issue is released.
- One firearm cannot be actively designated to two people, and one person cannot
  have two active designations of the same type.
- Reassignment closes the previous assignment row and preserves history.
- Withdrawal is mission-based, regular/non-mission, or DEFCON/emergency. No
  basis is preselected, and the Armory Card scan stays disabled until the
  armorer chooses Mission Order, DEFCON/emergency or Regular. Emergency
  withdrawal records the purpose
  `DEFCON / EMERGENCY ISSUE`; regular withdrawal records the entered purpose.
  A Mission Order links the issue to its approved roster.
- The withdrawal and deposit buttons open their forms directly; there is no
  personnel or open-issue list to select from.
- A designated firearm is issued when it is stored, serviceable and has a basic
  load. If a designated firearm is unavailable, the armorer may select an
  unassigned spare of the same type for that withdrawal only. Designations are
  made in TOWEMS, synchronized, and remain read-only on the desktop.
- Every firearm has a basic ammunition load configured in the web Armory
  register (for example 180 rounds of 5.56 mm with six long magazines). When a
  person is issued their designated firearms, the desktop pre-fills the
  ammunition lines from that load using serviceable, unexpired FEFO stock. The
  armorer can still adjust the quantities before release.
- Each designated person has a permanent, system-generated Armory ID
  (`ARM-YYYY-NNNNNN`). The web application prints a two-sided CR80 armory
  card with a large QR code; scanning that code in the desktop withdrawal
  dialog retrieves the person's designated firearms and applies their basic
  ammunition load. The card scan and WITHDRAW action record identity
  verification, acknowledgement and the transaction. A replacement firearm is
  frozen onto the issue and must be returned with the rest of that issue. A
  firearm cannot appear on two open withdrawals.
- Deposit / return also starts with an Armory Card scan, which loads the
  person's open issuance. All firearms from that issue must be physically
  verified and returned together, including any replacement.
- Returns reconcile every ammunition line; shortfalls become recorded
  discrepancies.
- Ammunition is never edited directly on the desktop. Only issue and return
  transactions move stock there.
- Every issue and return is audited locally and queued for TOWEMS. Inventory,
  inspections, stock adjustments, personnel and assignments are not uploaded by
  the desktop.

## Quick start from source

```bash
cd "Project TOWEMS/toms_desktop"
.venv/Scripts/python.exe -m toms_armory
```

The application stores its data under:

```text
%LOCALAPPDATA%\TOWEMS Armory Management\
    armory.db
    receipts\
    exports\
    backups\
    logs\
```

`TOWEMS_ARMORY_DATA_DIR` overrides that location for testing or a portable
deployment.

On first run the application asks for a local administrator, a local armory
unit, and a password of at least 10 characters containing letters and numbers.
The first account is local only. TOWEMS credentials are configured separately
under **Synchronization → Configure**.

The desktop operates on exactly one armory unit. All registers, open issues,
reports and transactions are scoped to that unit. When the TOWEMS account can
see more than one unit, the local acronym or name must uniquely match the
intended TOWEMS unit; otherwise synchronization stops rather than risking a
transaction against another unit.

## Synchronization

Configure the TOWEMS API address, for example:

```text
https://project-towems.online/api
```

Use an account that can manage the armory. The first **SYNC NOW** asks for the
TOWEMS password and stores only the resulting refresh token in Windows
Credential Manager. Later manual and scheduled runs reuse that token. The
password itself is never written to the database.

Default schedule: **Sunday at 23:00**, configurable in System Settings or the
Synchronization page. If the application is not running, install the optional
Windows scheduled task from the installer, or create one that runs:

```bat
"C:\Path\TOWEMS-Armory.exe" --sync-only
```

The headless mode writes its result to `logs\sync.log`.

Upload order is controlled and idempotent:

1. Issuances
2. Returns

Reference data is download-only. The desktop does not upload firearm or
ammunition registrations, personnel, designations, inspections or stock
adjustments; those records are created and maintained in the TOWEMS web
application. Each transaction carries the local UUID. TOWEMS returns the
existing record when the same UUID is received again, so a dropped response
cannot duplicate a transaction. Local transactions are never deleted after
upload.

## Central TOWEMS preparation

Apply the additive migration before starting the new backend:

```bash
cd "Project TOWEMS/toms_backend"
../.venv-toms/Scripts/python.exe manage.py migrate armory --settings=toms.settings.dev
```

Migration `0002` adds:

- `ArmoryTransaction.purpose`
- `ArmoryTransaction.sync_uuid` (unique, nullable)
- `PersonnelFirearmAssignment.sync_uuid` (indexed)
- `FirearmInspection.sync_uuid` (unique, nullable)

Migration `0003` adds:

- `Firearm.basic_load_rounds`, `basic_load_magazines` and
  `basic_load_magazine_label`
- the `PersonnelArmoryIdentity` table and a stable Armory ID for every person
  who already had an active designation

The printable card is rendered by the web application at:

```text
GET /api/armory/personnel/<user id>/armory-card/
```

It returns a two-page (front and back), landscape PDF. Every page is exactly
85.60 mm × 53.98 mm (CR80). The readable front carries the holder's rank and
name, Armory ID, both designated butt numbers and a large QR payload of
`TOWEMS-ARMORY:<armory id>`. The back carries the firearm particulars, basic
ammunition load, magazine allocation and the signed acknowledgement. Print
duplex on 0.76 mm CR80 card stock; PDF pages do not encode card thickness.

The snapshot endpoint is:

```text
GET /api/armory/sync/snapshot/
```

It returns the units, active personnel, firearms, ammunition, assignments and
mission orders/rosters in the signed-in account's armory scope. Add
`?unit=<remote unit id>` to restrict the response to one unit; the desktop uses
that filter after resolving its first-run unit. The endpoint is read-only and
requires an authenticated armory manager.

## Build

The virtual environment already contains the pinned dependencies.

```bash
cd "Project TOWEMS/toms_desktop"
.venv/Scripts/pyinstaller.exe --noconfirm --clean towems_armory.spec
.venv/Scripts/python.exe build_installer.py
```

`build_installer.py` packages `dist\TOWEMS-Armory.exe` and the documentation into
`dist\TOWEMS-Armory-Setup.exe`. The installer writes to
`%LOCALAPPDATA%\Programs\TOWEMS Armory` by default and does not require
administrator rights. Every rebuild then runs the offscreen PySide6 lifecycle
regression test; a failure makes the build exit non-zero.

## Tests and verification

```bash
cd "Project TOWEMS/toms_desktop"
.venv/Scripts/python.exe -m pytest tests -q
```

Current desktop suite: **39 passed**. It covers signed one-time enrollment and
unit binding, firearm identity and butt-number uniqueness, assignments and history, issue/return rules, unit-local transaction
and register scoping, ammunition reconciliation, basic-load FEFO allocation and
zero-load designation/issue blocking, replacement selection for unavailable
designations, duplicate-firearm refusal, Armory ID QR parsing and lookup,
password hashing, PDF/Excel output, HTTPS policy, backup, a full mocked
synchronization cycle, and the rule that reference records are downloaded but
never uploaded. The offscreen PySide6 lifecycle test additionally drives issue,
a scan-driven deposit, a partial ammunition return, a replacement withdrawal and
return, receipts, transaction history and PDF/Excel reports through the real
widgets, using a temporary database and no TOWEMS access. It also builds the
real main window to assert the horizontal toolbar, dashboard camera panel and
header page name, and checks that both transaction dialogs embed the camera
panel. It also verifies automatic armorer capture and read-only user management
for non-administrators.

Central Armory regression suite: **57 passed**.

```bash
cd "Project TOWEMS/toms_backend"
../.venv-toms/Scripts/python.exe -m pytest apps/armory/tests/test_armory.py -q
```

The frontend production build also succeeds after the optional purpose field was
added to the standalone issue modal:

```bash
cd "Project TOWEMS/toms_frontend"
npm run build
```

## Operating constraints

- TOWEMS personnel are downloaded and read-only on the desktop; there is no
  desktop personnel-management screen. Personnel selection remains available in
  the issuance and assignment views. Personnel and firearm assignments are
  created and changed only in the TOWEMS web application.
- The desktop is scoped to the armory unit configured at first run. It cannot
  issue, return, display or report another unit's records.
- Firearm and ammunition inventory records are downloaded and read-only on the
  desktop. Registration, inspection, transfer and stock adjustments are made
  only in the TOWEMS web application.
- The JWT endpoint requires the TOWEMS account to have completed its first-sign-in
  profile and authenticator setup. The API token flow follows the existing TOWEMS
  token contract and does not replace TOWEMS web MFA.
- The in-app scheduler runs while the desktop application is open. For a fully
  unattended weekly run, use the optional scheduled task.
- A remote API must use HTTPS. Plain HTTP is accepted only for `localhost` /
  `127.0.0.1` development.
- Backups are local SQLite copies. They contain armory data and password hashes;
  store and transfer them under armory control.

## Support

Use **System Settings → Audit trail** for local activity, **Synchronization →
Upload queue** for failed operations, and `logs\` for application errors. The
database can be backed up and restored entirely offline from System Settings.
