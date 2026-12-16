```yaml
slice: SL-06
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 222bbc0
end_head: 34d6ba8          # the slice commit; the handoff commit follows it (see git log)
commit: 34d6ba8
checks:
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_retention.py -q"
    exit_code: 0           # 14 passed (9 existing + 5 new test_sc15_*), 2 warnings, 33.7 s
  - command: ".venv/bin/python -m pytest tests/test_reading_stages_static.py -q"
    exit_code: 0           # 20 passed, 10.1 s (the E1 guard does not trip: the retention file is new since its base)
  - command: ".venv/bin/python -m ruff check tests/test_reading_stages_retention.py"
    exit_code: 0
  - command: "git diff --quiet 222bbc0 -- src evals docs specs"
    exit_code: 0
escalations: []
```

# SL-06 handoff: SC-15, shares, backups and family copies hold no reply bytes (FR-15)

## What was done
Tests only, committed as 34d6ba8: five `test_sc15_*` tests appended to `tests/test_reading_stages_retention.py` (+ imports `io`, `zipfile` and `donate_raw_replies_fixtures as drf`). No `src/`, `evals/`, docs, spec, plan or approvals change. `progress.yaml` shows modified in the working tree (not mine; not staged).

- **State (`Donated`).** A `drf.library` with FX-PH (marker `ZQX-RAW-DON-PH-1`) and FX-MX (`…MX-1`), a finished hand check of each, and one saved zip from `manager.donations().export`. The constructor asserts the premise first (C-ZIP): the zip has two `raw-replies/` members that hold exactly the two markers, `with_reading` 2, the zip sits under `Donations/exports/`, the run folders keep both replies, and no other file under `Donations/` holds a reply.
- **SC-15.1 backup.** No entry named `raw-reply-*`, no `Donations/` entry, no file in the unpacked folder holds a marker, `raw-reply-page` or `raw-replies/`, none equals a `Donations/` file by SHA-256; the only `extracted/` entries are the two `preview.png`; the snapshot database holds no marker; the source run folders are byte-unchanged afterwards.
- **SC-15.2 share.** The same assertions over the decrypted entries (`share_entries`); the sealed file shows no marker, `raw-reply-page` or `Donations`; the opened library has no reply file, no `Donations/` and no marker.
- **SC-15.3 family push.** Dad's library (`Manager` plus the SC-13.4 family flow) holds the same state and joins a family; after a real push: the hub's blob names equal the two cited originals (`cited_blobs`), `missing_blobs == []`, and every sealed payload (blobs, `seal_copy`, `seal_blob`, decrypted with `read_sealed`) plus the member DB copy and everything under the family folder passes the same search. The payload set is the CH-5 `family_push` shape (the sealed originals the records cite, no run-folder file), with two originals instead of PH-1's one.
- **SC-15.4 C-DB.** `database_leaks` is empty after the export, and both exports are recorded (`exported_in`), so the database did know of the donation.
- **SC-15.5 control.** `BackupService.write` patched to plant (a) a run folder's reply, as the reading-stages `leaking` double does, and (b) the saved zip under `Donations/…`. The SC-15.1 check raises `AssertionError` for each, and the planted reply is found by marker search. A `problems()` call also flags a reply in a payload, a `Donations/` entry and a zip's bytes.

## Notes for the verifier
- **The saved zip is deflated**, so its own bytes show no marker; a plain byte search over a leaked copy of it would pass. The search therefore opens any zip it meets (`reply_bytes`) and also matches by name and SHA-256. The control (b) relies on that.
- **Hash match excludes files the library keeps outside `Donations/`.** A check folder's page image equals the library's own `preview.png`, which a backup rightly holds, so those hashes are not counted as "from `Donations/`".
- The family test calls `drf.df._models(dad, local_model)`, the same private helper `drf.library` uses, to set the model doubles on `dad`.
- Not run: any other file (targeted tests only). The full suite is the orchestrator's.

## Findings
None. A backup, a `.hmshare` and a family push of a library holding a saved donation file with replies hold no reply and nothing from `Donations/`. No `src/` change was needed, none was made.
