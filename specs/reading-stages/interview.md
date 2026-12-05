# Interview: reading stages (naive staged pipeline, then per-stage evals)
Date: 2026-12-05 · Status: complete

## Summary
Every reading becomes a chain of named, versioned stages. Text PDF: PDF extraction → shared representation → table engine →
handoff → reasoning. Photo or scan: image reader → format parser → shared representation → table engine → handoff → reasoning.
The first build is naive: it changes nothing a user sees and nothing recorded for documents read today, but gives every stage
a defined output and version. The eval suite is then upgraded so it can (1) compare vision and reasoning models, each at its
own stage on the same saved inputs, including models on servers other than LM Studio; (2) show how to improve each stage
iteratively; and (3) run on the user's own receipts donated through the Donate tab. This interview covers four features,
specced and built in order (D13).

## Decisions
| # | Area | Question | Answer | Source |
|---|------|----------|--------|--------|
| D1 | Money | When a photo has boxes and the engine finds a table, whose amounts are recorded? | Shadow: the engine runs for comparison; recorded amounts stay the reasoning model's. Going live on photos is a later, separate decision based on eval numbers. | user |
| D2 | Scope | Which image reader feeds the app's photo path? | `v7-lines` only (today's reader). `spans` (and `spotting`, D12) are eval-only. Choosing the app's reader stays the open-work item "Choose how the app reads images", decided from eval numbers. | user |
| D3 | Data | What is the shared representation? | A new, small, versioned shared page type (lines with stable ids, text pieces with boxes when known, reading order, source, coordinate system). Each reader's own output (`PDFLayout` for text PDFs, the raw reply for photos) is turned into it by a pure, versioned converter or format parser. Engines, handoff and viewer read only the shared type. Saved readings are converted on load; no database migration. Chosen for scaling with new models and maintainability over extending `PDFLayout`. Keep the first version minimal (only what engines, handoff and viewer use); add fields with a version bump when a real reader needs them. | user (after asking which scales better) |
| D4 | Data | What does the app keep of the image reader's raw reply? | Only the raw reply of a successful reading: the reply the reading was parsed from. Failed attempts (e.g. a first try before the rescue prompt) are not kept. Stored in the reading's own run folder beside `result.json`; deleted with the reading or document; never sent anywhere except as D5 allows. | user (changed from "every attempt" at read-back) |
| D5 | Privacy | May raw replies leave the run folder? | Yes, in donations, but only when the donor redacted nothing. Any redaction drops the raw replies from that donation (the reply was read from the unredacted original). The Donate page says plainly that the model's reading of the text is included, and `docs/donation-consent.md` gains a line about it before the first such donation. Never in `.hmshare` or family copies. | user (pushed back once on redaction; user chose the guard) |
| D6 | Scope | How much of the photo engine goes into the app? | The app's photo path has the engine stage, which records "not run: no positions" (no boxes from `v7-lines`). The code that runs the engines on a photo page with boxes is built and tested, but only the eval suite calls it. No saved shadow rows and no UI. | user |
| D7 | Data | What may change for documents read today? | Nothing. For text PDFs and `v7-lines` photos the handoff to the reasoning model, the line ids, the engine rows and the recorded fields stay byte-identical, proved on every existing synthetic generator and eval case before and after. Saved readings open, cite and extract again as now, with no Read again and no migration. New stored content is only the raw reply (D4) and each reading's stage record. | user |
| D8 | Privacy | When and where does the eval save each stage's output? | Synthetic runs always capture. Donated-corpus runs capture only with an explicit flag, into `results/<run_id>/stages/` inside the corpus. When a donor withdraws, their captured outputs are deleted from every run with their cases. Replay reads only from a run folder, never from the app's library. | user |
| D9 | Goal | What must the eval suite accomplish? | (1) Compare and contrast models for the vision and reasoning steps. (2) Give information to improve the stages iteratively. (3) Test on a corpus of receipts of the user's choosing, using the bundle created in the Donate tab. | user (own words) |
| D10 | Goal | How do the reports serve D9? | Vision candidates scored at the reading/shared-page boundary; reasoning candidates replayed on the same saved handoff. One-stage A/B: change one stage and replay it on saved earlier outputs, with paired per-case changes against baseline and denominators. A synthetic per-stage scorecard against known truth, plus known-good-input runs. A private where-to-look list in `report.md`: plausible stages with evidence, never "this stage caused it". On the corpus, paired counts against final answers in `summary.json`, within its allowlist and small-number hiding. | delegated (default: mapped from D9; user gave goals instead of picking options) |
| D11 | Scope | What does "a corpus of my choosing" add? | Nothing new. Today's Donate bundle → `evals/intake.py` (second check, dev/test split) → `evals/run.py --case` is enough; the goal is running the new stage reports on it. | user |
| D12 | Scope | Which models must be comparable, and where? | Include models on other local servers, eval suite only: per-candidate server URL and provider, unloading LM Studio before calling another server, model identity for other servers, thinking off per candidate, per-candidate reading format and sampling. Add `spotting` as an eval-only reading format beside `spans` (own prompt version, location-token parser into the shared page type) so PaddleOCR-VL on `llama-server` can be scored. The app keeps LM Studio and `v7-lines`; app support for other servers stays in open-work. | user (warned it roughly doubles the effort) |
| D13 | Priority | Order of the features? | (1) `reading-stages` (app): shared page type, converters and parsers, stage record, raw replies, both paths, strictly identical output. (2) `stage-replay-evals`: capture, replay, one-stage A/B, synthetic scorecard, where-to-look, vision and reasoning compared on saved inputs. (3) `eval-model-servers`: per-candidate servers plus `spotting`. (4) `donate-raw-replies`: D5. Order 1 → 2 → 3; 4 any time after 1. (3) and (4) may be specced while (2) is built. Each goes through its own spec, approval, plan and approval. | user |
| D14 | Failures | Raw reply can't be saved (disk full, too large)? | The reading still succeeds; its stage record says the raw reply is missing. | delegated (default: a saved reading matters more than its replay material) |
| D15 | Failures | The converter fails on a saved reading at load? | A defect: tests cover every saved layout version; at run time the extraction fails with a clear error rather than guessing. | delegated (default: D7 forbids silently changing output) |
| D16 | Data | Which path do scanned PDF pages take? | Pages read by vision take the photo path; text pages in the same file take the PDF path. | delegated (default: follows today's per-page `method`) |

## Main flow
1. A text PDF is read: PDF extraction produces its own output (`PDFLayout`) → a versioned converter produces the shared page →
   the engines read the shared page → the handoff (today's projection) goes to the reasoning model → the record is made,
   identical to today. The reading's stage record lists each stage's version and status.
2. A photo (or a scanned page) is read with `v7-lines`: the raw reply is kept (successful readings only) → the `v7-lines`
   format parser produces the shared page (lines with ids, no boxes) → the engine stage records "not run: no positions" →
   the same handoff → reasoning → the record, identical to today.
3. The eval suite runs a case: every stage's output is captured (always on synthetic; with a flag on the corpus). A
   candidate can be swapped at one stage and replayed on the saved earlier outputs without calling earlier models.
4. Reports: per-stage scorecard on synthetic; paired A/B per case; vision and reasoning candidates compared at their own
   stage; private where-to-look list; counts-only `summary.json`.
5. With `eval-model-servers`, a PaddleOCR-VL candidate on `llama-server` reads with `spotting`; its pieces become the shared
   page with boxes, and the eval runs the engines on it (shadow), comparing with `spans` and `v7-lines`.

## Failures and edge cases
- Raw reply can't be saved → reading succeeds, stage record says it is missing (D14).
- A reading attempt fails to parse and the rescue prompt succeeds → only the successful reply is kept (D4).
- All attempts fail → the reading fails as today; no raw reply kept (D4).
- Converter fails on a saved reading → clear extraction error, treated as a defect (D15).
- Photo with no boxes → engine stage "not run: no positions" (D6).
- Donation with any redaction → no raw replies in it (D5).
- Donor withdraws → captured stage outputs deleted from every run (D8).
- A stage output missing or from an incompatible version during replay → reported as such, not scored (open-work).
- Mixed PDF (text and scanned pages) → each page takes its own path (D16).

## Acceptance checks (user's words)
- The eval suite lets me compare different models for the vision and reasoning steps.
- It gives me information to iteratively improve the stages we are building.
- I can test it on a corpus of my own receipts using the Donate tab's bundle.
- Proposed by interviewer, accepted at read-back:
  - `reading-stages`: identical output on all synthetic cases; each reading has a stage record with each stage's version and status.
  - `stage-replay-evals`: one-stage replay calls no model; the synthetic scorecard runs; `summary.json` passes its allowlist with the new counts.
  - `eval-model-servers`: a PaddleOCR candidate on `llama-server` scores in `receipt_layout` beside `spans`.

## Non-goals and follow-ups
- Engine amounts recorded on photos (going live): later, from eval numbers (D1).
- Changing the app's photo reader, or a Settings choice of reader (D2).
- Shadow rows saved in the app, or any UI for them (D6).
- App support for other model servers (Ollama, vLLM, llama-server), residency across servers, the GPU relay (D12).
- PaddleOCR document parsing (`paddlex --serve`) as a service; a small local reasoning model per member.
- Tilt or perspective correction for the engines on photos (naive first).
- Raw replies in `.hmshare` or family copies (D5).
- New corpus selection (by bundle, donor or named sets) or intake changes (D11).

## Open questions
- None blocking. Retention date in `docs/donation-consent.md` is still unfilled (existing open-work item) and must be set
  before the first donation, including one with raw replies.

## Repository context
- `docs/open-work.md` "Models and evals" → "PaddleOCR-VL as the image reader": the source of the stage list, eval
  capture/replay, privacy rules and the PaddleOCR server and spotting details.
- `src/home_manager/documents/pdf_layout.py:106` `PDFLayout`: today's text-PDF layout, pinned to `source="pdf_text"`,
  `pdf_canvas` coordinates, with PDF-only fields (`characters`, `coverage`, PDF issues, the reader's own `tables`).
- `src/home_manager/documents/pdf_reader.py:23` `PDFPage` / `PDFResult`: pages with lines (ids `page-N-line-M`), optional
  `vision_tables` and `layout`; `PDF_VERSION = "pdf-pages-v4-indent"`.
- `src/home_manager/documents/layout_context.py:12` `native_page` (engines accept only `embedded_text` pages with a layout);
  `:18` `project_page`, today's handoff projection.
- Engines: `documents/table_engine.py` (tolerances in font sizes, `:30–33`), `charge_tables.py`, `pay_tables.py`,
  `item_tables.py`, `holding_tables.py`; each refuses non-`embedded_text` pages. They use the layout's `words`, `lines`,
  `characters`, `page_to_preview`, `tables`, `issues`, `blocks`.
- `src/home_manager/models/vision.py`: `VISION_VERSION = "receipt-vision-v7-indent"`; `READING_FORMATS` are eval-only
  (`:25`); `parse_spans`, `_spans_reading` (`spans` not saved: `exclude=True`, `:127`); `FORMAT_READERS`; `reading_format()`
  switched only by evals.
- `src/home_manager/documents/vision_layout.py` `build_rows`: pieces → rows, indent, alignment, tilt; works in character
  widths and text heights, so pixel or 0–1000 frames give the same rows.
- `src/home_manager/documents/vision_tables.py`: today's image "table" step: the model's claimed cells, "text evidence,
  never pixel geometry".
- `src/home_manager/documents/receipt_service.py`: parse runs, run folders, `result.json`, History and Read again.
- `model_runs` table (`library/migrations/010_model_runs.sql`, `050_strict_tables.sql`): timings and tokens only, no raw reply.
- `src/home_manager/documents/donations.py`: donations build from `parse_runs.result_json`, not the run folder;
  `documents/donation_worker.py` burns redaction into page images.
- `evals/run.py`: `pipeline` (each candidate runs the whole chain), `format_variants`, `load_config`, `--case`,
  `--keep-outputs`, `--formats`; `evals/report.py` (`summary.json` allowlist, `MIN_CELL = 3`); `evals/intake.py`
  (bundle intake, dev/test split); `evals/guard.py` (local-only guard).
- `docs/evals.md` "The private corpus": results in `results/<run_id>/` inside the corpus; only `summary.json` may leave.

## Rejected ideas
- Extending `PDFLayout` with an image source: PDF-only fields and per-reader branches pile up as models are added (D3).
- "Lines only" shared representation: the photo engine could never run (D3).
- Keeping failed raw replies: changed at read-back to successful readings only (D4).
- Raw replies staying local only: user wants them in (unredacted) donations (D5).
- Dormant shadow storage and UI in the app (D6).
- LM-Studio-only model comparison for now: user wants other servers in this effort (D12).
