# Back up and restore the isolated local workspace

These explicit commands back up the current Price Marketing preview database and restore a new, paused copy. They do not replace an existing file, start a server/model, send a message, charge, publish, control a client system or access the installed farm. The operation is local maintenance/handover preparation. Hosted production recovery and actual client export/deletion still need an agreed destination, access and applicable authorization.

Use the current source checkout or a newly built connected desktop package with Python 3.10+. Keep the matching source/package version and its service catalog/proof records available separately. With an extracted package, all database/backup/restore paths must be outside that package; use the private data directory printed by its launcher. The earlier delivered desktop v3 ZIP does not contain this tool. Native Windows execution and ACL behavior remain unverified; the recorded remote-control restriction was not retried.

From the checkout root, choose a new backup directory under an existing private parent:

```text
python tools/price_marketing_workspace.py backup --db data/price_marketing_desktop_test.sqlite3 --destination data/price-marketing-backup-20261028
python tools/price_marketing_workspace.py verify --backup data/price-marketing-backup-20261028
```

The tool uses SQLite's consistent snapshot API so committed WAL data is included while the preview is open. It checks the exact current isolated-preview schema, database integrity and foreign keys, then compares all table records against the pinned read transaction. It does not initialize or upgrade the selected source. The exact prior pre-acquisition schema is also supported without migration. Other older/partial databases need the matching/current preview opened first; arbitrary/farm databases and extra tables/views/triggers are rejected before their data is copied.

A successful backup contains exactly `workspace.sqlite3` and `manifest.json`. The manifest records the file checksum/size, schema fingerprint and logical table counts/hashes. It contains no printed customer payload, session link or credential. The database contains the complete selected workspace data: keep it private and outside public assets; do not publish or upload it. POSIX files/folders are created privately. Checksums detect change; they do not provide encryption or certify authenticity. Verification never follows a path supplied in metadata.

Restore beside the backup to a **new** file:

```text
python tools/price_marketing_workspace.py restore --backup data/price-marketing-backup-20261028 --destination data/price-marketing-restored-20261028.sqlite3
```

The original source and backup stay intact. All original enquiry, opportunity, discovery, proposal, costing, qualification, message, project, support and run histories are retained. The restored copy adds one processing-control pause event/version, labelled **Workspace restore**; the previous control history remains. In-flight or uncertain attempts are preserved for reconciliation. No attempt is retried or inferred complete. The private `<destination>.restore.json` receipt records the initial readback and this hold. It is a point-in-time receipt; normal later app writes can change the database checksum.

To inspect the restored copy explicitly, first stop your existing preview with Ctrl+C or choose unused ports. Then run:

```text
python tools/price_marketing_preview.py --db data/price-marketing-restored-20261028.sqlite3 --no-browser
```

Use the newly printed private owner link. Session tokens are not database records; an old link is not restored. Confirm **Processing paused**, compare the original records/history and reconcile prior outcomes. Unpausing is a separate explicit owner action and does not supply provider access, model-spend permission or any external-use authorization. The website demo remains prewritten; copied local records do not become live proof, payment, client acceptance or measured business outcomes.

For the extracted desktop package, create a new private data folder outside the package first, restore to `price_marketing_preview.sqlite3` in that folder, then explicitly launch `python connected_preview.py --data-dir "NEW_PRIVATE_DATA_FOLDER" --no-browser`. The packaged launcher reads that fixed database filename. The source-only `tools/price_marketing_preview.py` command above is not included in the desktop package. An occupied port is preserved; stop the preview you own or select unused ports.

The tool refuses existing destinations/receipts, backup-internal restore paths, aliases/hardlinks/special files, unsafe sidecars and public asset directories. Both backup and restore are bounded to a 64 MiB local workspace. Lock, copy, readback, checksum or final-write failures return no successful receipt. Failure cleanup removes only still-owned new files; another owner's replacement file is preserved. There is no automatic retry: inspect the error and original data, then explicitly choose a new private destination. Do not manually delete uncertain original records to make a check pass.

The restore requires a supported exact schema contract; it performs no silent migration. Changed catalogs/proof files still mark saved assessments/drafts stale through their existing checks. [Verification evidence](../verification/workspace-recovery-local.json) uses fictional inputs and simulated interruption only. Actual hosted backup scheduling, restoration access, recovery targets/retention and client sign-off remain separate requirements. No backup schedule is created here.

The acquisition-review extension adds one table to the existing workspace (44 schema objects). Current recovery accepts both that exact schema and the prior 42-object schema. An old valid backup restores unchanged as a new held copy; opening it explicitly with the current preview adds an empty acquisition ledger without clearing the hold. Current backups include saved acquisition reviews. See [the acquisition guide](connected-acquisition.md).
