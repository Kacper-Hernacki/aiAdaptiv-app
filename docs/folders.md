# Folder sync: your drive, with access levels

aiAdaptiv app works on top of the files your company already has. Point it at
a folder or a mounted network share, say which folders are at which access
level, and it keeps the knowledge base in step with the folder: new files are
added, changed files re-read, moved files re-levelled and deleted files
removed.

Supported files: Word (`.docx`), Excel (`.xlsx`), PDF, Markdown (`.md`) and
plain text (`.txt`). Older `.doc` and `.xls` files are skipped; save them as
`.docx` or `.xlsx`.

## 1. Folder levels in the policy

In `aiadaptiv.yaml`:

```yaml
folders:
  "": internal              # the synced folder itself
  Public: public
  Finance: confidential
  Finance/Payroll: restricted
  HR: restricted
```

- Paths are relative to the synced folder, and matching ignores case.
- The **longest matching folder wins**, so `Finance/Payroll/2026/march.xlsx`
  is `restricted` while `Finance/q1.xlsx` is `confidential`.
- A file that **no rule covers gets the highest level** (`restricted`). A
  folder you forgot to list is never exposed; add a rule to open it up.
- Change a rule and run sync again: the documents' levels change without
  re-reading the files.

## 2. Run it

With docker compose, set the folder in `.env`:

```bash
AIADAPTIV_DATA_DIR=/path/to/company/share   # mounted read-only at /data
AIADAPTIV_SYNC_EVERY=300                    # seconds between scans
```

`docker compose up` then starts the `sync` service, which re-scans the folder
every 5 minutes. For a network share (SMB/NFS), mount it on the host first and
point `AIADAPTIV_DATA_DIR` at the mount point.

By hand:

```bash
docker compose run --rm sync aiadaptiv sync /data --dry-run -v   # what would change
docker compose run --rm sync aiadaptiv sync /data                # sync once
```

Outside Docker: `aiadaptiv sync /path/to/folder [--every 300] [--dry-run] [-v]`.

## What gets indexed

- **Word:** paragraphs and tables in document order. Each table row becomes
  one line (`cell | cell | cell`). Headers, footers and comments are not read.
- **Excel:** every sheet. The first non-empty row is the header, and every
  later row is stored as `Sheet: Column: value; Column: value`, so an answer
  always knows which column a number came from. Formulas are read as their
  last saved values. At most 5,000 rows per sheet are indexed.

  Retrieval finds rows; it does not calculate. "What was North's revenue in
  March?" works. "What is the total revenue for the year?" only works if the
  total is in the sheet.
- Hidden files and folders (names starting with `.`) and Office lock files
  (`~$…`) are skipped.

## Notes

- Synced documents are separate from documents uploaded in the app; sync never
  touches uploads or another folder's documents.
- One unreadable file is reported and skipped; the rest of the sync goes on.
  If a changed file can't be read, the previous version stays.
- The access levels of the files in the share itself (Windows ACLs, SharePoint
  permissions) are not read yet. Levels come only from `folders:`.
