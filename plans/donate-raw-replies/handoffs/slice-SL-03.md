```yaml
slice: SL-03
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 31d839f
end_head: d658382          # the slice commit; the handoff commit follows it (see git log)
commit: d658382
checks:
  - command: ".venv/bin/python -m pytest tests/test_donate_raw_replies_export.py -k \"ch or reader\" -q"
    exit_code: 0           # 25 passed (15 ch + 10 reader), 2 warnings, 27.15 s (final run, after the lint fix)
  - command: ".venv/bin/python -m pytest tests/test_reading_stages.py tests/test_reading_stages_leaks.py tests/test_reading_stages_static.py tests/test_reading_stages_retention.py -q"
    exit_code: 0           # 82 passed, 2 warnings, 88.58 s (run before the one-line lint fix to a test; the leaks edit was already in)
  - command: ".venv/bin/python -m ruff check src/home_manager/documents/reading_stages.py tests/test_donate_raw_replies_export.py tests/test_reading_stages_leaks.py"
    exit_code: 0           # after fixing one B023 in the new test
escalations: []
```

# SL-03 handoff: the reader of the replies a donation carries (P1)

## What was done
Committed as d658382. No `donations.py`, API, page or `evals/` change.

- `src/home_manager/documents/reading_stages.py` (new section "The replies a donation carries", before "Removal"; `import stat` added):
  - `read_reply_file(path)` is `path.read_bytes()`, the one read of a donated reply and the monkeypatch point.
  - `DonatedReply(page, region, attempt, prompt_version, data)` with a `name` property `page-<p>[-region-<r>]-<attempt>.txt`. `Donated(replies, reason)`.
  - `donation_replies(store, run_id, result)`, with `result` the parse run's `result_json` dict. It never raises.
    - Units come from `read_result(result)`: each region (or the whole page) of a non-`embedded_text` PDF page, or of page 1 of a receipt. No units gives `text_only`, decided before the record is read (G-2: a text PDF with no record is `text_only`).
    - `record()` returning None gives `no_record`.
    - Every unit is checked with no short-circuit. `unreadable` (an `OSError` from `read_reply_file`, or from `lstat` other than not-found) beats `incomplete`.
    - A unit is `incomplete` when it has no `image_reader` entry, the status is not `kept`, or the file name is not REPLY_FILE-shaped or is not `reply_name(page, region, attempt)`.
    - It is also `incomplete` when the record's `bytes` is not a plain int in 0..1 MiB, the file is absent or not a regular file (`lstat` + `S_ISREG`, so a link is refused), or `st_size != bytes`.
    - It is `incomplete` when the bytes read are not that length, or are not valid UTF-8 (G-1).
    - A record entry for a unit the reading does not have, a unit listed twice and a malformed entry all give `incomplete`.
    - Success returns the replies sorted by `(page, region or 0)`.
    - Any other exception, for example `read_result` failing or an invalid run id, gives `unreadable`.
    - The only log line is `raw reply not donated run=<id> error=<class>`, once per call. It never holds a path or text.
  - `raw_replies()`, `record()` and the other functions are untouched (G-11).
- `tests/test_reading_stages_leaks.py`: the expected set gains `read_reply_file`, with the same "one `path.read_bytes`" assertion for it. This is the only edit to that file.
- `tests/test_donate_raw_replies_export.py`: 10 new `test_reader_*` tests, with the existing `test_ch_*` untouched.
  - Fixture readings: photo, photo with rotation, rescue, mixed PDF, two-page scanned PDF and text PDF, each byte-identical to the run-folder file. Prompt versions equal the record's.
  - `text_only` > `no_record` with the record removed.
  - SC-05 at function level on real fixture runs, V1, V1b, V2, V2b, V3, V4, V4b, V6, V7, V8 (two variants), V9 and V10, plus a directory and a link in place of the file, malformed record shapes and a bad `prompt_version`.
    - Faults are made and undone in one run folder (`faulted`).
    - V9 also asserts that page 1's intact reply is not returned.
  - A `PermissionError` monkeypatched for one name gives `unreadable` and one log record, exactly `raw reply not donated run=<id> error=PermissionError`, with no marker and no tmp path.
    - G-2 `unreadable > incomplete` is asserted on a two-unit reading.
  - A `lstat` `PermissionError` is `unreadable`. Garbage input, None, an invalid run id and a bad store never raise and log once.
  - FX-HUGE gives `incomplete`, and a reply that failed to write at reading time (`write_atomic` patched) gives `incomplete`.
  - G-11: `raw_replies` still lists a size-altered reply.
  - SC-03-V2 at function level, hand-made: a PDF result with an embedded page 1 and vision pages 2 and 3, with page 3 read in two regions. Replies come back as pages 2, 3 and 3 with names `page-2-main.txt`, `page-3-region-1-main.txt` and `page-3-region-2-rescue.txt`, the rescue kept as `rescue`, non-ASCII bytes intact. A record that disagrees with the reading in three ways (a region fewer, a page whole against regions, an entry for a text page) is `incomplete`. A reading of only text pages is `text_only`.
- A mutation check: removing the UTF-8 decode made the SC-05 test fail. The source was restored afterwards.

## Decisions and deviations for the verifier
- **`prompt_version` is validated** (`[A-Za-z0-9._-]{1,64}`, a str) and a bad one makes the unit `incomplete`. P1's list does not name it. I added it because SL-05's intake refuses a whole bundle on a malformed `prompt_version`, so an unvalidated tampered record could otherwise make the export produce a bundle intake refuses. It never fires on a record the app wrote. Remove it if you prefer P1 literally.
- **`attempt`** must be `main` or `rescue`, else `incomplete`. This is implied by the REPLY_FILE shape check but is stated explicitly.
- **Symlinks** are `incomplete`, because `lstat` is used instead of `is_file`. A stricter reading of "not a regular file".
- **`unreadable` covers `lstat` errors other than not-found.** P1 names only `read_reply_file`'s `OSError`. A permission failure on the run folder is the same kind of fault.
- `region` keys the record by value, so a record with a bool or list page or region is a malformed entry (`incomplete`), not an exception.
- The static guard from CK-STATIC.2 holds: `donation_replies` and its helpers call only `lstat`, never `read_bytes`/`read_text`/`open`.

## Notes for later slices
- SL-04 calls `reading_stages.donation_replies(self.store, parse_run_id, json.loads(result_json))` and uses `reply.name`, `reply.data`, `reply.page`, `reply.region`, `reply.attempt` and `reply.prompt_version`. `Donated.reason` is one of `text_only`, `no_record`, `unreadable` or `incomplete`. `redacted` is the export's own decision.
- The `reader` fixture helpers in the test file (`donated`, `outcome`, `faulted`, `edit_record`, `readers`) live in `test_donate_raw_replies_export.py`, not in the fixtures module. SL-04 can import from the fixtures only; copy or move them if needed.
- The full suite was not run (targeted only, per instructions). The pre-existing 2 warnings are the starlette/anyio deprecations.

## Open issues
None. No escalation: the plan and contract matched the code.
