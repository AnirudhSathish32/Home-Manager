```yaml
slice: SL-01
result: blocked            # one named premise fails: CH-3 "R-HUGE's result_json equals R-MAIN's" (and R-EDGE). The script exits 1 and writes nothing, as the plan says it must.
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: 11bf791
end_head: 89556d8        # the code commit; this handoff is committed on top of it in a separate commit
commit: 89556d8          # tests/reading_stages_fixtures.py + tests/reading_stages_baseline.py
changed_files:
  - tests/reading_stages_fixtures.py   # new
  - tests/reading_stages_baseline.py   # new
  - plans/reading-stages/handoffs/slice-SL-01.md   # new (this file)
  # no tests/reading_stages_data/**: the script wrote nothing because a premise failed. No src/, evals/, scripts/ change.
checks:
  - command: ".venv/bin/python -I tests/reading_stages_baseline.py"
    exit_code: 1                 # the full run (all 680 generator cases, ~35 min); only the four R-HUGE/R-EDGE premise lines; nothing written (tests/reading_stages_data/ does not exist)
  - command: "git diff --quiet b98b017 -- src evals scripts"
    exit_code: 0
  - command: "git diff --quiet b98b017 HEAD -- src tests evals scripts   # the plan's precondition, run before any edit"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_pdf.py tests/test_document_groups.py tests/test_regions.py -q"
    exit_code: 0                 # 19 passed
escalations:
  - id: E1
    kind: premise failure (plan P11 / contract CH-3), needs a human decision, possibly a contract amendment
    summary: "R-HUGE (1,048,577 bytes) and R-EDGE (1,048,576 bytes) cannot be read by today's code through tests/model_server.py."
```

## Result

Blocked on one premise. Everything else in SL-01 is built and was exercised, but the plan says a failed premise means the script exits 1
and writes nothing, so no `tests/reading_stages_data/**` is committed and the slice is not done.

### E1: R-HUGE and R-EDGE fail at b98b017 (needs a decision)

CH-3's premise is "R-HUGE's `result_json` equals R-MAIN's". At b98b017 it does not:

```
CH-3 PH-1/R-HUGE is read: ('failed', 'Model stream event line exceeded the size limit.')
CH-3 PH-1/R-EDGE is read: ('failed', 'Model stream event line exceeded the size limit.')
```

Cause: `tests/model_server.py` sends a raw reply as **one** SSE `data:` event, and the model client refuses any wire line over 65,536 bytes
(`models/model_stream.py:74-76`, `readline(65537)`). So no reply above about 64 KiB can pass through the contract's double, whatever its
JSON. It is not today's behaviour at 1 MiB: `MAX_TEXT_BYTES` is 4 MiB and `VisionText` caps lines at 1,000,001 characters.

Evidence (scratch, not committed): a throwaway loopback server that streams the same bytes in 8,000-character events reads PH-1 at b98b017
with R-MAIN, R-HUGE and R-EDGE all `succeeded`, and R-HUGE's and R-EDGE's stripped `result_json` equal R-MAIN's.

I did not work around it. The contract's Doubles table fixes `local_model` + `raw_outputs` for these replies, so a different double is a
contract/plan change. Options for the human:

- **A (smallest):** amend the contract's Doubles row so R-HUGE/R-EDGE are delivered as a chunked stream, and add an opt-in key to
  `tests/model_server.py` (for example `state["chunk_bytes"]`; default behaviour unchanged). That file is an existing test helper, so it joins the
  P12 / SC-14.3 edit list.
- **B:** add the chunking double to `tests/reading_stages_fixtures.py` (a file this slice already owns) and use it only for R-HUGE and R-EDGE,
  here and in SC-05 later. No existing file changes, but the contract's wording about the double still changes.
- **C:** drop R-HUGE/R-EDGE from the baseline and prove FR-11's `too_large` with a unit test of the keeper. Weaker, because the end-to-end
  size path would be untested.

After a decision: a one-line change in `ch3()` (the two cases read through the chunked double) and a re-run of the same command, about 25 minutes. Nothing else needs
to change: with R-HUGE and R-EDGE set aside, every other premise held in two scratch runs (see "Verification beyond the commands").

## What was built

`tests/reading_stages_fixtures.py` (importable by later slices; synthetic only):
- Markers `ZQX-LINE-<case>` and `ZQX-RAW-<case>`; the stripped-field list (`stripped`, `strip_run`, `anonymised`).
- PH-1 replies as raw strings: `R-MAIN` (shadowed `ZQX-RAW-PH1` key before the real `lines`, plus `tables`), `R-BAD` (truncated JSON with
  `ZQX-RAW-BAD`), `R-RESCUE` (shadowed `ZQX-RAW-RESCUE`), `R-HUGE`/`R-EDGE` (padded to exactly 1,048,577 / 1,048,576 bytes), `ph1_reasoning_stub()`
  (the breakfast stub B0 with its first line's text `ZQX-LINE-PH1`, so citations match), and the SC-03-V1 reply with invalid tables.
- Inputs: TP-1, TP-U-OVL (real overlapping draws), TP-U-UNI/TP-U-DEG through `injected_issue(code)` (the issue-injection double that wraps
  `ReceiptService.child`), TP-V (a real pipe-table PDF: today's layout finds no table, so no injection is needed; `plain_tables=True` is there if
  a different layout ever does), TP-NL, MX-1, SC3-PDF, RG-1 (two receipts, `prepared.json` has two regions), GR-1, PH-2 (a one-piece receipt,
  `grocery/clean/0`), SP-1, and replies for each.
- `saved_readings(real)`: the thirteen SC-09 rows built from the version table (git-history shapes) over the committed v7 captures and two real
  readings; `bind_hash`, `install` (writes a `parse_runs` row in the old shape).

`tests/reading_stages_baseline.py` (shape of `tests/table_finder_baseline.py`: `-I`, `sys.path` set-up, importable capture functions, `main()`
only as a script, temporary libraries, loopback stub): CH-1 (680 generator cases, the synthetic eval PDFs, TP-U x3, TP-V, MX-1), CH-2 (62 image
cases, the three `reading_format_data` inputs, the three rescue cases), CH-3, CH-4 (13 saved readings), CH-5 (API bodies, history, Settings, SC-13.4's
sealed blob set), CH-6, CH-7, SC-03-P `parsers.json`, every premise, and the writer for the files P11 lists. It exits 1 and writes nothing when a
premise fails. `--quick` (two cases per generator) and a target-folder argument exist so the script's own machinery can be checked without touching
`tests/reading_stages_data/`.

## Choices a reviewer should look at (none changes a spec or plan requirement)

1. **Size.** Full engine/finance dumps are about 1 MB a case (they carry the layout). Every capture keeps `sha256` + size of any part over 3,000
   characters, and the parts of a short list or dict to a depth (`bounded`, `bounded_case`), so any difference is seen and says where. Reasoning
   requests are stored as sha256 of the whole masked body plus schema, content keys, line ids and table ids (a byte-exact oracle, not the text).
   Estimated total about 14 MB gzip for CH-1.
2. **Image eval cases, Record.** There is no per-case reasoning stub for the 62 image cases, so Record uses one generic by-schema stub
   (`stub_receipt`, built from the reading's own lines). 56 of 62 record `succeeded`; 6 end `failed` with a validation error, which is captured
   (status, error, every request). The synthetic eval PDFs are captured on the read side plus the `table_readers` eval's counts, no Record
   (no per-case stubs exist). Several-region eval images get the same stub on every region.
3. **Stripped:** `model_identity` too (it hashes the server's metadata, which includes the port, so it differs per run); model_runs timing and token
   columns (the real columns of migration 010); Settings' profile id; 32-hex ids are renumbered by first appearance (`anonymised`).
4. `GET /api/vision-settings` answers 405 today (PUT only): captured as 405. Settings `GET` is `/api/settings`.
5. SC-13.4's oracle: PH-1 read (R-MAIN) and recorded on Dad's computer, family push through a real hub: the sealed blob set is exactly the PH-1
   original (`34b86805...969a`), held by the hub afterwards.
6. `check_pins()` is not here: it needs `SharedPage` and belongs to SL-02 (P12 lists it with the fixtures file, the SL-01 row does not).
7. `.gitattributes` has `tests/reading_format_data/** -text` but nothing for `tests/reading_stages_data/**`; I did not touch it (outside this slice's
   files). When the data is written it should get the same `-text` line so a Windows checkout cannot rewrite the JSON.

## Verification beyond the commands (scratch, nothing committed)

- Two `--quick` runs written to separate folders, with R-HUGE/R-EDGE set aside: no other premise failed in either; this found three sources of
  non-determinism (the model identity, model_runs timings, Settings' profile id), all now stripped. After the fixes each capture (CH-3, CH-2, CH-4,
  CH-5, SC-13.4, CH-7, the specials, the eval PDFs, `parsers.json`, and the first two cases of each generator) is byte-identical when computed twice.
  A full double run (about 50 minutes) was not done; it should be before the data is committed.
- Premises that held at b98b017: every generator page is `embedded_text`; TP-U-OVL/-UNI/-DEG each `native_page` false with the code present; TP-V
  `native_page` false with vision tables and no layout table; the three `reading_format_data` captures equal the committed `v7_*` files; each rescue case
  makes the two-request sequence for its rescued page; SC-03's `vision_table_invalid`; SC-04's exact failure text; RG-1 has two regions, PH-1/PH-2 none;
  the thirteen saved readings all load; no TP-NL page is a native page; CH-7's refusal text, `page-N/` bytes not counted, crash-before ends `interrupted`
  with today's message, crash-after publishes on `recover()`.

## Open issues

- E1 above.
- The final full run of the official command (after the determinism fixes) went through all 680 generator cases and every other premise, and
  printed exactly the four R-HUGE/R-EDGE lines above. The data files have therefore never been written by the full run, only by the `--quick` scratch runs.
- `plans/reading-stages/progress.yaml` and `docs/open-work.md` were not touched by this slice.
