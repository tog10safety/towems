# TOWEMS Armory Desktop — Technical Documentation

Version 1.0.1
Application: TOWEMS Armory Management (offline desktop)
Platform: Windows 10 / 11, Python 3.11, PySide6 6.12, SQLite, SQLAlchemy 2.1

## 1. Purpose and boundaries

The desktop is an offline accountability ledger for the existing TOWEMS Armory
Management module. It is not a second TOWEMS server and does not own central
personnel, mission or inventory master data. The central Django application
remains authoritative for:

- units and personnel;
- mission orders, approvals and rosters;
- firearm and ammunition registers;
- personnel firearm designations.

The desktop is authoritative only for the accountability events it records while
disconnected: issuances and returns. Those events are uploaded with stable UUIDs
and then reconciled against a fresh scoped snapshot. Firearm and ammunition
inventory, personnel, inspections, stock adjustments and designations are
read-only on the desktop and are managed exclusively in TOWEMS.

Each installation is bound to exactly one armory unit, selected during first-run
setup. Registers, eligibility, open issues, reports and transactions are filtered
to that unit; the desktop has no multi-unit selector and refuses cross-unit
transactions.

## 2. Runtime architecture

```text
PySide6 screens
   │
   ├── services.py        local business rules, RBAC, audit, queue
   │     └── db.py        SQLAlchemy engine/session, backup, queue helpers
   │           └── SQLite armory.db
   │
   ├── reports.py         ReportLab PDF and openpyxl Excel output
   │
   └── sync.py            upload/download orchestration
         └── api_client.py    HTTPS JWT client, refresh-token vault
```

The GUI never calls HTTP directly. The synchronization page starts a `QThread`
worker; SQLite uses WAL and a 30-second busy timeout, so reads and local
transactions remain available while the worker is running.

### Desktop shell and service-window camera

The main window uses a horizontal `QToolButton` toolbar instead of a sidebar.
Each module icon is drawn at runtime by `toms_armory/ui/icons.py` as a coloured
rounded tile with a white glyph, so no external icon assets are required. The app
bar shows the TOWEMS brand and the current module name in large type;
`PageHeader` renders each module's short description and actions without
repeating the page title.

`toms_armory/ui/camera.py` embeds a `QCamera` / `QMediaCaptureSession` /
`QVideoWidget` preview in the dashboard's main body and beside the withdrawal and
deposit forms, so the armorer can keep the borrower in view while a transaction is
open. The camera list comes from `QMediaDevices.videoInputs()`. `DashboardPage`
starts the feed automatically in `showEvent`; **STOP** destroys the session, and
each transaction dialog's `done()` stops its camera. `DashboardPage.hideEvent`
plus the session-lock and close paths release the device, and a successful unlock
restarts it when the dashboard is active. When a transaction form opens from the
dashboard with a live feed, the dashboard releases the camera, the form starts its
own panel, and the dashboard resumes when the form closes. The panel stays usable
when no camera is present and reports camera errors without blocking armory work.
PyInstaller's PySide6 hook collects the multimedia DLLs and plugins; the spec
also lists `PySide6.QtMultimedia` and `PySide6.QtMultimediaWidgets` as hidden
imports.

### Application paths

`toms_armory/config.py` resolves writable state under
`%LOCALAPPDATA%\TOWEMS Armory Management` unless `TOWEMS_ARMORY_DATA_DIR` is set.
This keeps the installed executable read-only-safe and supports per-user data.

```text
armory.db        SQLite ledger
receipts/        generated transaction PDFs
exports/         generated report PDF/XLSX
backups/         database backups
logs/            application errors and headless sync log
```

## 3. Local database

SQLite schema created by `Base.metadata.create_all` in `toms_armory/models.py`.
Additive columns are applied by `db._ensure_lightweight_columns` for upgrades of
the first release.

| Table | Purpose | Key relationships / constraints |
| --- | --- | --- |
| `app_setting` | key/value settings | `key` primary key; `armory_unit_id` selects the one operating unit |
| `database_meta` | schema/version metadata | singleton |
| `local_user` | local authentication | unique username; PBKDF2 hash; role; active flag |
| `unit` | selected/downloaded armory unit | `remote_id` unique; acronym/name; other units are never an operating scope |
| `personnel` | downloaded/local people | `remote_id` unique; username and service number unique; `armory_card_number` copied from TOWEMS |
| `mission` | downloaded orders | `remote_id` unique; mission number unique; `order_ready` |
| `mission_personnel` | downloaded rosters | unique `(mission_id, personnel_id)` |
| `firearm` | local register | `remote_id`; `firearm_id` unique; serial unique case-insensitive; butt unique per type; custody/condition checks; basic-load round/magazine columns |
| `ammunition` | local lots | `remote_id`; ammunition ID unique; non-negative stock checks |
| `assignment` | designation history | active unique indexes on `(personnel_id, assignment_type)` and `firearm_id`; type check |
| `armory_transaction` | issue/return/adjustment header | unique local reference; UUID; remote ID; personnel/unit/mission snapshots; armorer and timestamp snapshots; sync state |
| `armory_transaction_line` | frozen item lines | firearm and ammunition snapshots; original-line link for returns |
| `firearm_inspection` | condition history | UUID, remote ID, firearm, transaction link |
| `audit_log` | local accountability trail | user, action, entity, before/after JSON, note |
| `sync_queue` | idempotent upload queue | UUID, action, payload, state, attempts, next attempt, last error |
| `sync_history` | synchronization runs | start/finish, status, counts, message and errors |

### Transaction snapshots

Transaction lines freeze:

- Firearm ID, butt number, serial number, firearm type
- manufacturer, model, caliber
- ammunition name, caliber, type, lot, unit of measure, quantity
- condition and inspection remarks

The transaction header also freezes the signed-in local user's display name in
`releasing_armorer` and the creation time in `transaction_at`. Receipts and the
detail view label these **Issued By** for an issuance and **Armorer on Duty** for
a return or adjustment.

This is deliberate: later registry edits cannot rewrite what was physically
issued or returned.

## 4. Business rules

### 4.1 Firearm identity

`firearm_identifier(serial)` normalizes trim/case and returns `PAF-<SERIAL>`.
The database rejects duplicate serials case-insensitively. Butt numbers are
compared after normalization inside `firearm_type`; the same value is allowed
for a rifle and a pistol.

### 4.2 Designations

Assignments are synchronized from TOWEMS and displayed read-only. The domain
validation below remains available to the central web workflow; it is not exposed
by the desktop UI:

1. Requires an active, authorised person and a firearm from the same armory unit.
2. Rejects retired, unserviceable, condemned or currently issued weapons.
3. Rejects a weapon actively designated to somebody else.
4. Closes the previous active assignment of the same type and clears the old
   firearm's `assigned_personnel_id`.
5. Replaces the designation with the current TOWEMS assignment.
6. Requires both a rifle and a pistol designation.

The operation is transactional. If the second designation fails, the first is
rolled back by the caller's session scope.

### 4.2a Basic load and Armory ID

Each firearm has `basic_load_rounds`, `basic_load_magazines` and an optional
magazine label, configured in the web Armory register. A positive round count is
the configuration gate: a zero-load firearm remains visible in the register and
on existing designations, but `basic_load_configured` is false, designation is
refused, and the issue flow marks it **BLOCKED** until the load is configured.
`basic_load_allocations_for_firearms` resolves the firearms actually selected
for a withdrawal to serviceable, unexpired lots of the matching caliber,
first-expiring-first, and may split one requirement across multiple lots. It
never changes stock; the issuance dialog only pre-fills checked quantities and
reports shortfalls, which the armorer can adjust. The compatibility wrapper
`basic_load_allocations` applies the same logic to the designated pair.

Designation creation generates a stable `PersonnelArmoryIdentity` with card
number `ARM-<year>-<six-digit user id>`. The web application renders the card as
a two-page CR80 PDF, each page 85.60 × 53.98 mm landscape: a sparse readable
front with the holder, Armory ID, large QR and both butt numbers, and a back with
the firearm particulars, basic load and acknowledgement. Its QR payload is
`TOWEMS-ARMORY:<card number>`. The desktop's USB keyboard-wedge scanner passes the
payload to `personnel_by_armory_card`, which resolves only active personnel in
the configured unit; the normal eligibility and blocker checks still apply.

### 4.3 Issuance

`issue_firearms` requires:

- an active/authorised person in the desktop's armory unit; identity verification;
  acknowledgement name matching the person's full name or username;
- a Mission Order, firearm and ammunition lot belonging to the same armory unit;
- mission roster membership and a ready Mission Order when a mission is used;
- a non-empty purpose when no mission is used;
- one active rifle and one active pistol, each with a basic-load requirement;
- each designated firearm supplied with matching Firearm ID and butt number when
  it is stored, serviceable and configured, or an unassigned, stored,
  serviceable, configured spare of the same type when the designation is
  unavailable;
- exactly one rifle and one pistol, with no firearm repeated in the transaction;
- any selected basic-load quantity backed by available, serviceable stock;
- serviceable/stored custody for every firearm;
- serviceable, unexpired ammunition with sufficient stock;
- no existing open issuance for the person and no selected firearm already on an
  open issuance.

It creates an open `issuance` transaction, freezes lines, creates inspection rows,
sets firearms to `issued`, decrements ammunition stock, increments
`quantity_issued`, audits each firearm and queues `transaction.issue`. A
replacement line carries an inspection remark naming the unavailable designated
firearm. `issue_readiness` and `available_replacement_firearms` build the
replacement choices offered by the withdrawal dialog.

### 4.4 Return

`return_firearms` requires an issuance belonging to the desktop's armory unit,
every firearm from the original issuance, matching butt numbers, identity
verification, acknowledgement, and a valid condition for each firearm. It:

- creates a closed `return` transaction linked to the original;
- returns firearms to `stored` with the inspected condition;
- creates inspection rows;
- adds only physically returned ammunition to stock;
- removes the full original issued quantity from `quantity_issued`;
- records each shortfall in `discrepancy_notes`;
- closes the original issuance.

### 4.5 Ammunition

A lot has `quantity_received`, `quantity_issued` and `stock_balance`. Direct
balance edits are not exposed in the desktop UI. Stock is changed on the desktop
only by the issue and return transactions; all other balances, adjustments and
serviceability changes are made in the TOWEMS web application.

### 4.6 Inspections

Inspection history is synchronized from TOWEMS and displayed read-only. An
issued weapon is inspected as part of its return. Inspections created as part of
issue/return are included in that transaction in TOWEMS; the desktop marks the
corresponding local inspection rows as synchronized when the transaction is
accepted.

## 5. Synchronization protocol

### 5.1 Authentication

`api_client.TowemsClient` uses the existing TOWEMS simple-JWT endpoints:

```text
POST /api/auth/token/          {"username": "...", "password": "..."}
POST /api/auth/token/refresh/  {"refresh": "..."}
```

The access token is kept in memory. The refresh token is stored through
`keyring` in Windows Credential Manager under service
`TOWEMS Armory Management`; the key includes the API base URL and username. If
the credential vault is unavailable, the session works only until the process
ends. The password is never persisted.

Remote API URLs must be HTTPS. Loopback HTTP is allowed for development.

### 5.2 Cycle

`SyncService.run` performs:

1. Load API base/username from settings, authenticate or restore a session.
2. Resolve the local first-run unit against the account's snapshot. Once linked,
   request `GET /api/armory/sync/snapshot/?unit=<id>`; an unfiltered lookup is
   used only for the initial unit match. Ambiguous matches abort the run.
3. Bootstrap the selected unit and its personnel so downloaded firearms,
   ammunition and designations can resolve their local relationships.
4. Process pending issue/return queue rows in ascending ID order, respecting
   `next_attempt_at`. Reference-data actions from older installations are
   rejected rather than uploaded.
5. Fetch the selected unit's snapshot again.
6. Merge that unit's personnel, firearms, ammunition, missions/rosters and
   assignments; preserve local custody/stock when a related local transaction is
   still unsynced. Other units are discarded client-side even if an older server
   ignores the unit filter.
7. Write `SyncHistory` and a local audit event.

### 5.3 Queue operations

The desktop uploads only these actions:

| Action | Central endpoint | Idempotency key |
| --- | --- | --- |
| `transaction.issue` | `POST /api/armory/issuances/` | transaction UUID (`sync_uuid`) |
| `transaction.return` | `POST /api/armory/returns/` | transaction UUID (`sync_uuid`) |

Reference data is download-only. Inventory, personnel and designation changes are
made in the TOWEMS web application; a stale queue row for those actions is marked
failed with an explanatory error and is never sent to the central register.

### 5.4 Error handling

| Error | Queue behaviour |
| --- | --- |
| 400/403/404/409 (permanent) | state `failed`, error retained; operator can fix and Retry Failed |
| 401 after refresh | authentication failure; remaining rows stay pending |
| 408/425/429/5xx | state `pending`, exponential backoff (2 min to 120 min) |
| Network failure | current row pending with backoff; cycle stops to avoid a retry storm |

`SyncQueue` rows are never deleted on success. They remain as an audit trail with
state `synced`. Local transactions are never deleted after upload.

### 5.5 Snapshot merge and conflict rules

- The first-run unit links by remote ID, then a unique exact acronym/name. If
  the account sees multiple units and the match is ambiguous, synchronization
  fails instead of choosing another unit.
- People link by remote ID, then username, then service number. Remote people not
  present in the snapshot are marked inactive locally; local-only people are
  preserved.
- Firearms link by remote ID, then serial. Registry fields and custody are
  updated unless a local transaction for the firearm is still unsynced.
- Ammunition links by remote ID, ammunition ID or natural lot tuple. Stock is
  preserved while a local issue/return/adjustment is unsynced.
- Missions link by remote ID/number; rosters are replaced from the snapshot.
- Assignments link by remote ID or matching local designation. Pending/failed
  assignment-state operations protect the local designation from being
  overwritten.
- A transaction already carrying a remote ID is not uploaded again.
- The central transaction UUID is unique; the API returns the existing row for a
  repeated issue/return/assignment/inspection/adjustment request.

## 6. Security

### Local authentication and RBAC

Passwords use PBKDF2-HMAC-SHA256 with 600,000 iterations, a per-password 16-byte
salt, and constant-time verification. Minimum length is 10 characters with at
least one letter and one digit. `local_user.must_change_password` forces a change
for accounts created by an administrator.

Roles:

| Role | Permissions |
| --- | --- |
| Local Administrator | read-only registers, issue, return, users, settings, audit, backup, sync |
| Armorer | read-only registers, issue, return, reports, sync |
| Supervisor | view and reports only |
| Viewer | view only |

`manage_users` is held only by the Local Administrator. Every other role can open
the user list for reference, but the add, edit and reset-password actions are
disabled and the service layer rejects those mutations.

Every service mutation calls `_check(actor, permission)`. The application UI does
not expose inventory, personnel, inspection, adjustment or assignment mutations;
those reference records are maintained in TOWEMS and synchronized read-only.

### Sessions and audit

- Idle timeout is configurable (default 15 minutes, minimum 1). Activity resets
  the timer; a lock dialog requires the same local account.
- Sign-in success/failure, CRUD, issue, return, inspection, adjustment, sync,
  backup and password changes write `audit_log` entries with before/after JSON.
- The audit table is append-only from the application's perspective; it is
  retained in backups and can be exported through Reports.

### Backup and recovery

`db.backup_database` uses the SQLite online backup API. It is safe while the
application is running. `db.restore_database` copies the selected backup over the
live database and reinitializes the engine; the UI requires a restart after a
restore. Backups are unencrypted SQLite files and must be protected as sensitive
armory data.

## 7. Reporting and receipts

`reports.write_receipt` creates an A4 PDF with:

- local and TOWEMS references;
- mission/standalone labelling and purpose;
- person, rank, unit, releasing armorer, acknowledgement;
- every firearm's ID, butt, type and serial;
- ammunition quantities and condition;
- discrepancy and inspection notes;
- signature blocks.

`write_report` produces landscape PDFs; `write_excel` creates an autofiltered,
frozen-header workbook. Reports are stored under `exports/` unless the user picks
another path.

## 8. Packaging

`towems_armory.spec` builds `dist/TOWEMS-Armory.exe` as a one-file, windowed
PyInstaller application. Resources (`logo.png`, `logo.ico`) are bundled under
`resources/` and resolved by `config.resource_path` for both source and frozen
runs.

`installer.py` / `installer.spec` builds `dist/TOWEMS-Armory-Setup.exe`. It is a
per-user installer: it copies the application and documentation under
`%LOCALAPPDATA%\Programs\TOWEMS Armory`, optionally creates Start Menu/Desktop
shortcuts and an optional Sunday 23:00 scheduled task, and writes a user
Add/Remove Programs entry and uninstaller. It does not require elevation.

## 9. Verification evidence

Last run in this workspace:

```text
Desktop: 39 passed
Central Armory: 57 passed
Frontend: production build completed successfully
Packaging: dist/TOWEMS-Armory.exe and dist/TOWEMS-Armory-Setup.exe rebuilt
successfully with PyInstaller after the toolbar and borrower-verification camera
changes; the build script's offscreen lifecycle test passed.
Headless smoke: --version exits 0; --sync-only initializes the DB and logs a
missing-session failure as expected.
```

The desktop suite mocks the central API for queue/merge testing. The central
suite exercises the real Django endpoints, serializers, idempotency and snapshot.
A live end-to-end test against a production TOWEMS instance requires real
credentials and approved test data and is therefore a deployment acceptance
step, not a developer unit test.

## 10. Known limitations and operational notes

- The TOWEMS JWT endpoint enforces the account's first-sign-in setup gate, not an
  interactive MFA challenge. Use a dedicated armory API account that has
  completed TOWEMS MFA enrolment and profile setup.
- Inventory, personnel, inspections, stock adjustments and designations are
  created and changed only in TOWEMS. The desktop displays the synchronized
  copies read-only and is used only for issue and return transactions.
- If the local setup unit name does not uniquely match a central unit and the
  account sees multiple central units, synchronization stops. Align the local
  unit acronym/name with the intended TOWEMS unit before retrying; the desktop
  will not fall back to another unit.
- The in-process scheduler requires the desktop application to be running. The
  installer's optional scheduled task (or a manually created task) provides
  unattended weekly execution.
- There is no automatic conflict-resolution UI for permanent 4xx upload errors;
  the error is retained in the queue for correction and **Retry Failed**.
- ReportLab uses standard PDF fonts; the interface itself uses Segoe UI.
