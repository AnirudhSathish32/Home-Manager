---
slice: SL-01
result: ready_for_verification
provider: claude
model: claude-sonnet-5-5
model_family: anthropic
helper_subagents: 0
start_head: b6628f68391004fcbf0f291350df27737d7d185c
end_head: df1d7edf16b9817dd88dd660ba97847b99bb8138 (handoff-only commit after ee0be4535a285324746f70b793cd7af322c2c7ad)
commit: ee0be4535a285324746f70b793cd7af322c2c7ad
checks:
  - command: ".venv/bin/python -I tests/table_finder_baseline.py"
    exit_code: 0
  - command: ".venv/bin/python -I tests/table_finder_baseline.py /tmp/sl01/baseline-b.json (determinism: second run, `cmp` against the committed file)"
    exit_code: 0
  - command: ".venv/bin/python -m pytest tests/test_table_finder_record.py -k pcheck -q"
    exit_code: 0
  - command: "git diff --quiet b6628f68391004fcbf0f291350df27737d7d185c -- src"
    exit_code: 0
escalations: []
g16_cf_label_cross_checks: 1
---

# SL-01: characterization baseline, fixtures, P-checks

No `src/` change. No premise failed (CH-1 – CH-4, CH-7 all hold on START_HEAD code), so there is no STOP.

## What was built
- `tests/table_finder_fixtures.py` (P9): builders CF-GRID, CF-LABEL, TX-1099, LN-GRID (ST-FAULT is `sf.w_pages`, G12), each page ending with the words-only
  footer; stubs `stub_cf_grid` (with `amount_1` for SC-190 variant (c)), `stub_cf_label`, `stub_tx`, `stub_ln`, `stub_w(which=RIGHT|BAL|DIR)`, citing lines found by a
  needle in the request's own lines; `TODAY_*` (CH premises) and `EXP_*` (after-values, contract arithmetic in comments) as hand-written literals; `pcheck_*`.
  The C-no-grid / C-no-anchor / C-cited / C-docs helpers are **not** written yet: nothing in SL-01 uses them (the P9 text lists them with the fixtures); SL-02
  adds them where its tests first need them.
- `tests/table_finder_baseline.py` (P8): the capture functions (`capture`, `capture_run`, `capture_requests`, `capture_resolved`, `old_reader`, `rebuilt`,
  `capture_table_readers`, `new_fixtures`, `named`, `capture_generated`) are importable for SL-03; `main()` writes the JSON, exits 1 writing nothing on a premise
  or harness failure. An optional argv path writes a second copy (used for the determinism check).
- `tests/table_finder_data/baseline.json`: written by the script on START_HEAD, byte-identical on a second run (`cmp`).
- `tests/test_table_finder_record.py`: 13 tests, all `pcheck`.

## What the baseline holds (keys of the JSON)
`ch1` CF-GRID, CF-LABEL, `g16_cf_label_cross_checks`; `ch2` TX-1099; `ch3` ST-FAULT-RIGHT / -BAL / -DIR; `ch4` LN-GRID; `ch5.named` S, S+DAILY, W (no fault), BL-UTIL,
RC-ONLINE, IN-BROK, PS, plus CF-GRID, CF-LABEL, TX-1099, LN-GRID; `ch5.generated` bill 120, receipt 120 (invoices included), investment 120, paystub 120, statement
200 (every file at the committed seed; all 680 recorded with status `succeeded`, none `raised`); `ch6` old reader on 15 statement fixtures and the statement
generator's 200 files, `rebuild_s`, `table_readers` (the eval's summary counts over the synthetic corpus, 7 statements); `ch7` S and RC-ONLINE id -> word ids.
Per file (`capture`): status, error, document_type, publication, whole saved `result`, every `financial_evidence_links.locator_json` (record_type + locator, no run id),
ledger transactions, per request {schema, line ids, `reported_tables` ids without `-layout-table-`, `grid_tables` (the `-layout-table-` ids, an addition to the
contract's list so the guard can say exactly what went), `content_keys`, `headings_sentence`}, and the reading's `PDF_VERSION` and per-page layout sha256. The
extraction version and the model server port are not stored.

## Premises (all hold)
- CH-1: CF-GRID publication `blocked` with the contract's reason; notes hold the unresolved-amount note; CF-LABEL one trade, 250495. **G16: CF-LABEL `cross_checks` = 1** (CF-GRID today 0; the contract's expected after-values 2 and 1 are consistent with "one per trade whose quantity x price +/- fees holds").
- CH-2: TX-1099 records 1a (41250) and 1b (30000), not 2a; the left-out note is present.
- CH-3: ST-FAULT with STUB-W-BAL today's amounts `[-120000, 250000, 15000]`.
- CH-4: LN-GRID has `Monthly payment has no unambiguous native source cell; check its column.`
- CH-7: S's transaction locators name `page-1-layout-table-1-row-…` cells; all 35 (S) and 25 (RC-ONLINE) ids resolve to word ids.

## Notes for later slices (things SL-01 found, not decisions)
- TX-1099's page carries the reader's `unresolved_columns` layout issue (box 2a's row has three blank cells, by the contract's G5 design). It is still a native
  page and the P-check allows exactly that issue for that fixture only. The record notes on TX-1099 today include `Page 1 PDF layout needs review: unresolved_columns.`
- The stubs cite the confirmation / tax / loan currency on the footer line (quote `US dollars`): the contract says "744", but line 744 prints no currency and the
  citation check wants the value in its quote. The expected values are untouched; only the cited line of one summary field differs from the contract's wording.
- Request `lines` are `{line_id, text}` dicts except the PurchaseDescription request, whose `lines` are plain texts; `capture_requests` stores them as given.
- ST-FAULT-RIGHT / -BAL / -DIR all record the same three amounts today (`[-120000, 250000, 15000]`): under the fault the grid anchors every amount.
- The baseline script takes ~13 minutes (680 recordings, 215 old-reader reads, the eval run).

## Open issues
- **`baseline.json` is 34.9 MB** (paystub files 12 MB, statement 7 MB, bill 6 MB, receipt 3.5 MB, investment 4.8 MB). It is committed as the plan says. If the
  orchestrator wants it smaller, the file can be gzip-wrapped or the request `lines` stored as hashes, but then SL-03 could not print line-id differences for (c)
  classification; left as is.
- `docs/open-work.md` shows an uncommitted edit in the shared checkout that is not SL-01's; it was not staged or committed here.
