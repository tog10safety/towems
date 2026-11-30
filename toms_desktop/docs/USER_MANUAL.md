# TOWEMS Armory Desktop — User Manual

Version 1.0.0

## 1. What this application does

TOWEMS Armory Desktop is the offline armory ledger for TOWEMS. It lets the
armorer keep working when the TOWEMS server or internet connection is down:

- view the synchronized firearm inventory, ammunition and personnel assignment registers;
- issue firearms and ammunition against a mission or a regular purpose;
- receive returns and reconcile ammunition;
- print receipts and PDF/Excel reports;
- review the local audit trail and transaction history;
- upload issuances and returns to TOWEMS and download updated personnel,
  missions, assignments, firearms and ammunition later.

Inventory, personnel and firearm assignments are **managed only in the TOWEMS web
application**. The desktop displays the synchronized copies as read-only. The
desktop is the exclusive place for firearm withdrawals and deposits.

The local database is the working copy. TOWEMS remains the central authority for
people, mission orders, inventory, assignments and master registers.

## 2. First run

1. Start the program from the Start Menu or desktop shortcut.
2. On the first run, create the local administrator:
   - display name and username;
   - optional rank;
   - password (at least 10 characters with letters and numbers);
   - armory unit name and acronym.
3. Sign in with that local account.

The local password protects this computer's armory database. It is separate from
the TOWEMS password used for synchronization.

The desktop is limited to the armory unit entered here. If the TOWEMS account
can see several units, use the intended unit's exact acronym or name so
synchronization can resolve it uniquely. If it cannot, synchronization stops
instead of downloading or transacting another unit's records.

Use **User Management** to create additional local accounts:

| Role | Use it for |
| --- | --- |
| Local Administrator | read-only registers, issue, return, users, settings, backup, sync |
| Armorer / Logistics NCOIC | read-only registers, issue, return, sync |
| Armory Supervisor | read-only oversight and reports |
| Viewer | read-only armory screens |

The first sign-in with an administrator-created account asks for a password
change.

## 3. Screen guide

The current module name is shown prominently in the top bar beside TOWEMS. Page
bodies start with a short description rather than repeating the module title.

### Dashboard

Shows a single strip of custody and stock metrics: firearms on the register,
stored, issued, open issues, ammunition rounds, inspection due and
unserviceable. It covers this desktop's armory unit only. Click a metric to jump
to that module. Pending and failed synchronization are shown in the top status
bar and the Sync module, not as dashboard cards. The module buttons across the
top are separated into operations, accountability and administration groups;
hover over an icon to see its full name.

**Borrower verification camera.** The panel on the right is the feed from the
camera mounted outside the service window. The feed starts automatically when the
dashboard opens; select the camera if more than one is listed. Confirm that the
person at the window matches the borrower named on the Armory Card before
releasing or receiving firearms. The same panel appears beside the withdrawal and
deposit forms so the borrower stays in view while a transaction is open, and it
takes over the live feed from the dashboard while the form is open. Press
**STOP** to release the camera; it also stops when you leave the dashboard or lock
the session and starts again when you return to the dashboard or unlock it. If no
camera is detected, check the USB cable and the Windows camera privacy settings,
then press the refresh button beside the camera list.

### Firearm inventory

- This register is synchronized from TOWEMS and is **view-only**.
- Registration, inspection, serial correction, transfer, condition changes and
  retirement are performed in the TOWEMS web application.
- Use the search, type and custody filters to find a weapon.
- The table always shows Firearm ID, Butt No., Type and Serial No.

### Ammunition inventory

- This register is synchronized from TOWEMS and is **view-only**.
- Registration, serviceability changes and stock adjustments are performed in
  the TOWEMS web application.
- Search by ammunition ID, nomenclature, caliber, type or lot.
- Filter by serviceability.

### Personnel assignments

Shows synchronized active designations and history for this armory unit.
Assignments and releases are performed exclusively in the TOWEMS web application;
the desktop only displays the current and historical rows. Personnel records are
not managed on the desktop.

Every authorised person should hold one designated rifle and one designated
pistol. A person without both is blocked from issue. A firearm with no basic
ammunition load configured remains visible but is marked blocked; the person
cannot be issued until the load is set in the web Armory register. The person's
Armory ID (`ARM-YYYY-NNNNNN`) and printable two-sided CR80 QR card are issued
by the web application and shown in this register after synchronization.

### Withdrawal / issuance

**WITHDRAW FIREARMS** opens the single-screen withdrawal form immediately;
there is no personnel list to open or select from. The same form is used for
normal, mission and emergency releases:

1. Choose the issuance basis first. No basis is preselected, and the Armory
   Card field and **SCAN CARD** button stay disabled until one is chosen:
   - **DEFCON / EMERGENCY** — no Mission Order. The transaction is recorded with
     the purpose `DEFCON / EMERGENCY ISSUE`.
   - **MISSION ORDER** — choose an approved Mission Order. The roster limits who
     may withdraw against it.
   - **REGULAR / NON-MISSION** — enter the purpose or authority before withdrawal.
2. Scan the QR code on the person's Armory ID card in the **Armory Card** field
   and press Enter, or choose **SCAN CARD**. The receiver's details, both
   designated firearms and the basic ammunition load are loaded immediately.
   For a mission withdrawal, choose the Mission Order before scanning.
3. Verify the receiver, Firearm IDs, butt numbers and serial numbers. The
   designated firearm is selected when it is stored, serviceable and has a basic
   load. If it is issued to someone else, unserviceable, retired or has no basic
   load, the row states the reason and offers **Select an available
   replacement…**. Choose an unassigned spare of the same type from this armory.
   The WITHDRAW button stays disabled until every unavailable designation has a
   replacement selected.
4. Review the ammunition table. Basic-load lots are pre-filled; set a quantity
   to zero to skip a lot or adjust it for the amount actually drawn. Stock
   shortfalls are shown below the table.
5. Choose **WITHDRAW**. The card scan records identity verification and the
   WITHDRAW action records the receiver's acknowledgement. The transaction is
   saved and the receipt can be generated immediately. The signed-in local user
   is recorded automatically as **Issued By**, with the transaction date and time.

A person with an open issuance cannot receive another until the return is
recorded. A replacement is a temporary issue, not a change of designation: the
original designation stays on the person's record, and the replacement must be
returned with the rest of the issue. The same firearm cannot appear on two open
withdrawals, and all firearms on an issue are returned together.

### Deposit / return

**RECEIVE RETURN** opens the deposit form immediately; there is no open-issue
list. Scan the person's Armory Card and the form loads that person's open
issuance, including any replacement firearm drawn with it.

1. Verify identity and the original issuance reference. The card scan records
   identity verification.
2. Record the condition of every firearm; all firearms must be returned.
3. Enter the quantity of each ammunition lot physically returned. Missing rounds
   are written as a discrepancy automatically.
4. Acknowledge the deposit and add any notes.
5. **DEPOSIT AND GENERATE RECEIPT**. The signed-in local user is recorded as
   **Armorer on Duty**, with the transaction date and time.

The receipt is saved under `%LOCALAPPDATA%\TOWEMS Armory Management\receipts`.

### Transaction history

Search by reference, person, Firearm ID, butt number, serial number or lot.
Filter by transaction type and status. The **Issued By / Armorer on Duty** column
shows the local user recorded against each transaction. Double-click a row to see
full detail and open/print its receipt; the detail view shows **Issued By** or
**Armorer on Duty** together with the transaction timestamp. A transaction stays
in this list after synchronization; the TOWEMS reference is shown when available.

### Reports

Choose a report, set the date range for assignments/transactions/audit, and use:

- **GENERATE PDF** for a landscape printable report;
- **EXPORT EXCEL** for an autofiltered workbook.

Reports include firearm identity fields, designation history, transaction
ledger, ammunition balances and the local audit trail.

### Synchronization

Shows pending/failed uploads, the last attempt, the next scheduled run, the
upload queue and history.

- **SYNC NOW** asks for the TOWEMS API address/username/password (password may be
  blank after the first successful sign-in) and runs immediately.
- **CONFIGURE** sets the HTTPS API address, API account, automatic sync and
  weekly day/time.
- **RETRY FAILED** returns failed operations to the queue after you correct the
  cause. Double-click a queue row to read its error.

Default schedule is Sunday 23:00. The scheduler runs while the application is
open. The installer can create a Windows task for `--sync-only` so the weekly
sync also runs when the desktop window is closed.

### User management

Everyone can open the user list. Only the Local Administrator can add or edit
accounts, change roles, deactivate accounts, or reset passwords; other roles see
a read-only list with the management buttons disabled. An administrator cannot
remove their own administrator access. New accounts must change the temporary
password at next sign-in.

### System settings

- organisation name and session timeout;
- automatic sync toggle and schedule summary;
- sync configuration dialog;
- change your password;
- backup database, restore database, open data/receipt folders;
- audit trail;
- application/data/database information.

Backups are consistent SQLite copies. Store them on controlled media. A restore
replaces the live database and requires an application restart.

## 4. Daily armory workflow

### DEFCON / emergency withdrawal

1. Synchronize so the person, designations, firearms and ammunition are current.
2. Withdrawal: choose **WITHDRAW FIREARMS**, then select **DEFCON / EMERGENCY**
   (it is not preselected).
3. Scan the person's Armory Card. Their designated rifle, pistol and basic load
   are filled automatically. If a designated firearm is unavailable, choose an
   available replacement of the same type.
4. Verify the details and choose **WITHDRAW**. The transaction is recorded with
   the emergency purpose and the receipt is available immediately.

### Mission withdrawal

1. Synchronize so the approved Mission Order and roster are current.
2. Choose **WITHDRAW FIREARMS**, select **MISSION ORDER**, and choose the
   approved order.
3. Scan a person on the roster. The Mission Order reference is recorded
   automatically. If a designated firearm is unavailable, select a replacement.
4. Verify the firearms and basic load, then choose **WITHDRAW**.

### Regular withdrawal

1. Choose **WITHDRAW FIREARMS**, select **REGULAR / NON-MISSION**, and enter the
   purpose or authority.
2. Scan the person's Armory Card and verify the loaded firearms and basic load.
   Select an available replacement if a designated firearm is unavailable.
3. Choose **WITHDRAW** and print or file the receipt if required.

### Return

1. Deposit / return: choose **RECEIVE RETURN**.
2. Scan the person's Armory Card to load the open issuance.
3. Confirm all firearms and the returning person.
4. Enter returned ammunition quantities.
5. Record condition and discrepancies.
6. Acknowledge and generate the deposit receipt.

## 5. Synchronization checklist

Before the first sync:

1. The TOWEMS account has completed first-sign-in setup and authenticator
   enrolment and can manage the armory.
2. The API base is the HTTPS TOWEMS `/api` address.
3. The local armory unit acronym/name uniquely matches the intended TOWEMS unit,
   or the account sees a single unit so it can be linked automatically. The
   desktop never operates on another unit.
4. You have the TOWEMS password for the first manual sync.

After a sync:

- **Upload queue** should show `Synced` rows and no failed rows.
- **History** shows uploaded/downloaded counts and status.
- New personnel eligibility, mission orders, assignments, firearms and
  ammunition appear in the local issuance and assignment views.
- Local transactions keep their original references and gain a TOWEMS reference.

If the queue contains a permanent error, read it, then use **RETRY FAILED** after
the central record has been corrected in TOWEMS. A network/5xx error is retried
automatically with backoff. The queue should contain only issuances and returns;
reference-data actions from an older installation are rejected because the
desktop cannot modify TOWEMS inventory, personnel or assignments.

## 6. Security and accountability

- Do not share local accounts. Every action writes the signed-in username.
- The session locks after the configured idle period; sign in again to continue.
- The local password is hashed with PBKDF2-HMAC-SHA256; it cannot be recovered.
- The first launch on a new armory workstation requires the one-time activation
  token issued in **Armory Management → Desktop App**. It is signed by TOWEMS,
  consumed once, and is not part of the installer file.
- The TOWEMS password is not stored. Only a refresh token is kept in Windows
  Credential Manager.
- Use the audit trail and reports when handing over or investigating a
  discrepancy.
- Back up before major data changes and before restoring.

## 7. Troubleshooting

| Symptom | Action |
| --- | --- |
| "No saved TOWEMS session" | Manual SYNC NOW → enter the TOWEMS password once |
| "The saved TOWEMS session has expired" | Enter the password again; tokens expire after 7 days of inactivity |
| "HTTPS" API error | Use `https://.../api` for a remote server; HTTP is loopback-only |
| Person has no designated rifle/pistol | Designate both weapons in the TOWEMS web application, then synchronize |
| "not included in Mission Order" | Synchronize and check the roster in TOWEMS |
| "already has open issue" | Record the return first |
| Queue failed: inventory/personnel/assignment action | Correct the record in TOWEMS, synchronize, and retry the transaction if needed |
| Receipt/PDF not opening | Check the receipts folder; PDF viewer association may be missing |
| Database will not open | Close other copies, restore a backup, check the data folder permissions |
| Application error | Read the latest log in `%LOCALAPPDATA%\TOWEMS Armory Management\logs` |

## 8. Data, backup and recovery

Data folder:

```text
%LOCALAPPDATA%\TOWEMS Armory Management
```

Backups: **System Settings → Security & backup → BACKUP DATABASE NOW**. Choose a
destination outside the live data folder where possible. To recover, use
**RESTORE DATABASE**, select the file, confirm, then close and reopen the
application.

The database contains sensitive armory records and password hashes. Protect
backups accordingly.

## 9. Print and export

Every issue and return can produce a PDF receipt immediately. Historical receipts
can be opened from Transaction History. Reports produce A4 landscape PDFs and
XLSX workbooks. All output is generated locally and does not require TOWEMS
connectivity.

## 10. Getting help

Include the following when reporting a problem:

- local reference number of the affected transaction;
- exact message from the queue or dialog;
- username/role (not the password);
- time of the action;
- relevant line from `logs\error-YYYYMMDD.log` or `logs\sync.log`.

Do not send the database or receipts unless the receiving authority is cleared to
handle armory records.
