```yaml
slice: SL-08
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 5f4a7ab
end_head: ab4abf9   # the test commit; this handoff is committed on top in a separate commit
commit: ab4abf9
leak_found: false
changed_files:
  - tests/test_reading_stages_retention.py     # new: SC-13 (.1 - .5, V1), SC-17 (backup and share)
  - plans/reading-stages/handoffs/slice-SL-08.md
checks:
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_retention.py -q"
    exit_code: 0     # 9 passed, 0 failed (17 s); run 3 times
  - command: ".venv/bin/python -m pytest tests/test_backup.py tests/test_trash.py tests/test_family_hub.py -q"
    exit_code: 0     # 46 passed, 0 failed (33 s)
  - command: ".venv/bin/python -m ruff check tests/test_reading_stages_retention.py"
    exit_code: 0
escalations: []
```

## Result

Tests only; no `src/` change, no existing test or fixture file edited (`tests/reading_stages_fixtures.py` untouched). No file was found leaving its run folder.

`tests/test_reading_stages_retention.py` builds one synthetic library (`Source`): PH-1 read with R-MAIN (reply `raw-reply-page-1-main.txt` and `stage-record.json` kept, then Recorded so its original is cited) and TP-1 (read: a record, no reply). Every test starts by asserting those files exist, so the scans below look at something.

- **SC-13.1 database.** No TEXT/BLOB value of any table (and no byte of the database file or its WAL) holds `ZQX-RAW-PH1`, the file names, `stage-record`/`raw-reply`, or the record's own version strings (`handoff-1`, `v7-lines-parser-1`, `pdf-converter-1`); `parse_runs` has no stage/raw/record column and no `result_json` has a stage or raw-reply key. Over the whole library folder the marker is only in the one reply file, and the only reply/record-named files are the three directly in run folders.
- **SC-13.2 backup.** The manifest's `extracted/` entries are exactly `extracted/<photo run>/preview.png`; no reply/record file or marker anywhere in the backup folder, its database snapshot clean. A self-check monkeypatches `BackupService.write` to copy the reply in and the same check fails (so the pass is not vacuous). The source keeps reply and record.
- **SC-13.3 share.** The `.hmshare` is decrypted with `DecryptingReader` and its entry names and bytes listed: `extracted/` entries are only the preview; no reply/record names or markers; its database clean; after `open_share` the new library has no reply/record file.
- **SC-13.4 family.** A real Mom-hub/Dad push (loopback, as CH-5's script does). Cited originals are `[PH-1's hash]` = CH-5 `family_push.cited_blobs` = `original_hash` = what the hub holds; the hub's `blobs/` is exactly that one sealed blob and decrypts to PH-1's bytes. No reply/record file or marker anywhere under the family folder (member database copy included). `seal_copy` and `seal_blob` output, decrypted, hold no marker or file name. TP-1's run folder is not sent (it is not cited, and only cited originals travel).
- **SC-13.5 Trash.** Trash move keeps the folder (restorable); Empty trash returns `{"deleted": 1, "cleanup_pending": 0}`, `extracted/<run>` is gone, the `parse_runs` row and `trash_cleanup` queue are empty, the control document's folder (reply-less TP-1, record) is byte-identical (SHA-256 tree) and still loads with its record. SC-13.5-V1 (an addition): a reply that cannot be unlinked stays queued (`cleanup_pending: 1`, folder still there) and `trash.cleanup` removes it later.
- **SC-17 (backup, then share, SC-17.4).** `restore_backup` / `open_share` into a new folder, a `Manager` opened on it: no reply/record file anywhere under it (marker scan too); only the photo's `preview.png` under `extracted/`, byte-equal to the source's; `record` is None and `raw_replies` is [] for both readings; `get`, `saved_lines`, `citation_lines`, `viewer_context` (PDF) and search hits equal the source's; the stored extraction run recorded before the backup equals the source's (succeeded); a forced Record on both sides gives equal stripped run, evidence links, ledger and request bodies. The source library is untouched (reply bytes, record, `raw_replies`).

## Judgement calls (differences from the plan's / contract's wording)

1. **TP-1's Record in SC-17 is weaker than PH-1's.** The contract says both readings were Recorded. TP-1 is a statement and the only reasoning stub reachable without the generator's heavy stub builders is the receipt one, so its Record ends `failed` on both sides. SC-17 therefore compares the status, error, evidence links, ledger and request bodies of that failed Record between the two libraries (equal), and the successful-Record proof (stored run and forced Record) is PH-1's. TP-1 is also not Recorded in the source before the backup: Recording it would add it to the cited set and change SC-13.4's blob set from CH-5's. A statement-grade stub could replace this; it needs no `src/` change.
2. **SC-13.4 "the sealed DB copy and the uploaded blobs".** The hub has the member database already decrypted; the test scans that and also decrypts a fresh `seal_copy` / `seal_blob` of Dad's library. The "uploaded blobs" are read from the hub's `blobs/` (sealed, decrypted with the family key), since the upload outbox is not part of the sent set once received.
3. **"Record's unique version strings"** are taken as the version strings of the stages this feature adds (`format_parser`, `converter`, `handoff`); the five pre-existing saved-reading constants are legitimately in the database and excluded.
4. **Added beyond the contract:** SC-13.5-V1 (trash retry) and the backup planted-leak self-check.
5. SC-13.1's "unique version strings" and the share/backup scans read file bytes; they do not parse the family `.hmfamily` outbox on Dad's side (it is the same sealed copy `seal_copy` produces, which is checked).

## Open issues

- None blocking. I ran only the SL-08 row's two commands and focused checks, never the full suite.
- `docs/open-work.md` and `plans/reading-stages/progress.yaml` show as modified in the tree: not mine, never staged.
