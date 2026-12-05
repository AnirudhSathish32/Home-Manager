# Open work

This is the only list of known open work, gathered from every doc on 2026-10-04. Feature docs describe what is built
and link here for what isn't. When an item is built, remove it from this list and describe it in its feature doc.

## Ingestion

- **Email ingestion (Gmail first)**, including bill notices from email (the exact amount and due date before paying,
  linked to their recurring bill). The approved design (on hold while you decide whether to include email):
  - Gmail API with your OAuth and the `gmail.readonly` scope only: no modify or send, and never mark read, move, label
    or delete.
  - The refresh token goes in Windows-protected credential storage, outside prompts and logs.
  - Bounded historical backfill, incremental cursors, rate limits, and a visible sync status that tells an empty result
    apart from incomplete sync.
  - Attachments are downloaded into the library like any capture, and processing stays local.
  - Before ingesting mail, set a retention and user-controlled deletion policy. Deleting mail at Google doesn't delete
    local evidence.
- **Split receipts and combined images can't be donated** yet ([evals](evals.md#donating-documents)).
- **Donate statements from the document page.** A bank or card statement can only be donated by checking it on the Donate
  page; the document page's **Donate** offers receipts, bills and pay stubs. Statement lines have no field-level
  correction trail, so a statement's confirmation can't yet stand for a check of each value
  ([evals](evals.md#donating-from-the-document-page)).
- **Which document languages are required?** This affects vision evaluation and parsing conventions.
- **A native folder picker** for choosing the library folder (paths are pasted today).
- **Ingestion by document content** ([bugs.md](bugs.md)). Today one pathway reads every document as if it might be a
  receipt. Offer letters, contracts and other keep-only documents should take a deterministic path to their folder.
  (Receipts now have kinds with their own forms: [documents](documents.md#receipt-kinds).)
- **Analytics on document details** (specs/document-forms D4): fuel-price history, miles per gallon, dining per person,
  grocery unit prices, rate history (APR, APY) and rewards tracking. The details are recorded and shown only.
- **Pay stubs, beyond the guards** (specs/document-forms non-goals): a second, focused vision pass over a pay stub's
  columns, and saved payroll templates per employer (`text_extraction_plan.md`).
- **Document-forms risks not handled** (specs/document-forms domain risks, decision D-P6):
  - mixed-purpose receipts (a gas-station store run, fuel points on a grocery receipt): the kind may flip between
    readings;
  - pump prepay or card holds: a prepay could be read as the total;
  - two copies of one dining receipt (merchant copy with the tip, customer copy): left to duplicate handling;
  - fuel prices printed with 9/10 of a cent, in litres, or with no unit: the fuel check is skipped when the unit isn't
    printed;
  - EBT/SNAP is sensitive: only the tender type is stored, and family routing and donation redaction don't treat it
    specially yet;
  - combined statements (several accounts or cardholders): the summary check may compare one account's totals with
    another's;
  - negative or retro pay lines have no rule of their own (the year-to-date comparison uses magnitudes).
- **Dining receipts and indentation, still open** (`specs/dining-receipt-indent` D2, D16; built:
  [documents](documents.md#receipt-kinds), [money](money.md#a-dining-receipt)):
  - Image readings take indent from the vision model alone: no OCR engine or word positions, so how often it gets
    indentation right on phone photos is unmeasured (donors don't check indents; a corpus run counts only whether items
    stay on their printed row, [evals](evals.md#receipt-items-on-their-printed-row)).
  - A repeated line (Bottled Water printed twice) read as one item of quantity 1 isn't handled.
  - No arithmetic cross-check catches a misread digit (a suggested-tip percentage × the subtotal; a subtotal read as
    $49.85 for $48.85). The check only compares what was read.
  - The printed "Total Item Count" isn't checked against the items.
  - Tax printed among other amounts on one line (a line with the subtotal, tax and total together) isn't separated into
    its figures, so the tax isn't read from it.
- **Document-forms follow-ups:** pay stub and statement details can't be corrected with Edit details (receipt details
  can); a reviewed receipt's new kind proposes summary details only, never item details (weights); a family member's
  copy of a gift-card receipt shows the amount paid, not the printed total; a full account number quoted inside an item
  row's citation isn't masked (product codes look the same); a document in a running batch whose reading hasn't
  started yet doesn't refuse a kind change (the kind still wins).
- **Complex PDF layout:** merged/stacked headers, wrapped cells, rich form-field association, cross-page tables in the
  reader itself (the transaction import links a table across pages for its own rows only,
  [documents](documents.md#transaction-imports)) and repeated-header/footer detection remain open. Shared native layout is connected to extraction, search and source
  highlighting; see the [text extraction plan](../text_extraction_plan.md) for implemented behavior and limits.

## Models and evals

- **Structured vision evaluation:** the vision model now reports validated table cells beside its text; paystub extraction
  copies current and YTD amounts from named cells when available. Run the [text extraction plan](../text_extraction_plan.md)
  evaluation gate on the local model and private corpus before default trust in its visual placement.
- **Decision model:**
  - check the `/v1/responses` log-probability shape against the installed LM Studio;
  - calibrate a chosen model on real documents before it gets any routing role;
  - the documents suite doesn't yet report decision-model calibration.
- **Choose how the app reads images.** The app still reads with `receipt-vision-v7-indent`, which splits printed rows on
  real receipts. Run `--formats` on the synthetic receipts and then on the donated corpus
  ([evals](evals.md#reading-formats)), and write the reading spec from the numbers. It decides the format, whether the
  model's positions are kept to highlight lines on the image, and how long receipts are read (strips, a zoomed re-read
  of rows that fail arithmetic).
- **Tables from positions.** `spans` asks for no tables, so its table measures read "not produced". If `spans` wins,
  the reading spec adds tables built from positions, as the text-PDF engine does.
- **PaddleOCR-VL as the image reader** (planned after the PDF table engine's last phase, FR-44). PaddleOCR-VL-1.8
  (released 2026-12-03, Apache-2.0) has two modes. Document parsing runs PP-DocLayoutV4 (34M parameters) to find regions
  and their reading order, then the 0.9B model reads each region; on a receipt the layout stage returns regions, not rows
  (the title, the header lines and the whole item block as one `table`). Text spotting runs the 0.9B model on the whole
  page with the prompt `Spotting:` and no layout stage, and returns each piece of text with a four-point box (eight
  `<|LOC_n|>` tokens, 0–1000 of the page, parsed by `paddlex` `post_process_for_spotting`). Spotting is the receipt
  reader: its pieces and boxes are the shape `spans` already turns into rows. The point is measured positions: with them a photographed receipt could go through the item engine like a
  text PDF, so its amounts come from code and the reasoning model only labels (kind, merchant, date, item names,
  categories, tax codes, returns). Today photos give no positions and the reasoning model reads their amounts. Compare it
  with a general vision model on the same runs (Qwen3.5-9B works in LM Studio today with no changes), and with TeleOCR
  for phone photos. What it needs, in the order to build it:
  - **Eval suite: models on any local server.**
    - One `[server] base_url` per run (`evals/run.py` `load_config`): a candidate needs its own vision and reasoning URL
      and provider, as decision models have `decision_url` and `decision_provider`. The guard already accepts any
      loopback port but the relay's.
    - `load_models` and the app's residency (`models/residency.py`) load and unload through LM Studio's own API only.
      Another server falls back to "relying on JIT loading", so LM Studio's model stays on the GPU beside it, which skews
      timings and fails cases as `memory`. Residency needs to unload LM Studio before calling another server.
    - `run.json` identity reads quantization from LM Studio's `/api/v0/models` only (`model_client.model_identity`); other
      servers record the ID alone.
    - No way to turn thinking off per candidate: the app never sends `chat_template_kwargs` (`enable_thinking: false`),
      which Qwen3.5 needs for reading on any server but LM Studio, where it is a manual setting.
  - **Eval suite: diagnose and improve each reading stage.** The current suite measures synthetic reading formats and
    end-to-end extraction, but each candidate runs the whole pipeline (`evals/run.py` `pipeline`), so a score change
    alone cannot say whether the reader, format parser, shared representation, handoff or reasoning caused it. Build a
    replayable evaluation around the existing production paths, including today's reader, before depending on a new
    specialist. Do not treat an end-to-end error as proof of a particular cause.
    - **Capture and replay.** Privately retain, per case and repeat, the raw reader answer, parsed output, shared
      representation, exact handoff sent to reasoning, and final output needed for comparison. Record model and server
      identity, sampling, preprocessing and coordinate transforms, and versions of the reader prompt, format parser,
      representation, handoff and extraction. Replay a saved raw answer through parser and representation variants;
      replay a fixed representation through handoff variants; and run reasoning candidates on the same saved handoff.
      These comparisons must avoid another reader call and must report incompatible or missing artifacts as such.
    - **Measure each boundary.** Use synthetic documents with known text and layout, plus raw-response fixtures with
      known parses. Check parser fidelity to the reader's output separately from the reading's accuracy against the
      source: missing or extra text, page and reading order, usable and correctly transformed boxes, split or merged
      rows, indent, cells, columns and relationships where ground truth exists. Measure what the representation and
      handoff preserve, omit or change, including traceable citations and input size. Mark unsupported or unchecked
      features as such, not correct. Reuse the existing transcription, receipt layout and table-placement graders.
    - **Cover text PDFs as well as images.** Evaluate PDF text extraction → shared representation → table engine →
      reasoning handoff → reasoning, alongside image reader → format parser → shared representation → table engine →
      handoff → reasoning. Replay saved PDF readings and representations to compare layout, engine and handoff changes
      on the same input, and compare PDF extraction changes against the same original and known synthetic layout.
      Reuse the existing native-PDF engine counts, old-versus-new statement reader comparison, layout generators and
      engine tests; they already measure rows, values and other outcomes, but do not provide the full persistent,
      stage-by-stage replay above. Distinguish PDF extraction errors from shared-layout, engine and reasoning errors;
      measure the shared stages across both source types and report cases the engines cannot place or do not support.
    - **Connect the stages to outcomes.** For the same cases, compare final checked fields and rows, missing or extra
      items, wrong-column and wrong money values, citation failures, review flags, processing failures and latency.
      Include a known-good synthetic reading or representation to test whether errors persist without reader mistakes.
      Show paired per-case changes and aggregate counts with denominators, document and photo-condition breakdowns,
      regressions and repeats. Identify plausible stages for investigation and supporting evidence, not a definitive
      root cause where several stages could explain the result. Keep held-out cases for checking generalization.
    - **Privacy and lifecycle.** Synthetic fixtures and results may be inspected by an agent. Donated documents and
      every content-bearing intermediate remain on the private corpus under its existing rules; only the allowlisted,
      counts-only `summary.json` may be shared. Extend its allowlist and small-cell suppression for any new metrics.
      Capture sensitive artifacts only through an explicit private-run option, and cover retention and donor withdrawal
      for every new artifact. The user runs private corpus evaluations in their own terminal.
  - **Eval suite: what running PaddleOCR spotting on the donated corpus needs.** The minimum, beyond the server items
    above (a vision URL and provider per candidate, unloading LM Studio before calling another server, model identity).
    Until the engines read photographed pages (below), such a run measures the reading and the reasoning model's amounts
    taken from it, not amounts from code.
    - **A `spotting` reading format** in `models/vision.py` (`FORMAT_READERS`, beside `spans`) with its own prompt
      version. It sends the image and `Spotting:` with no `response_format`; doubles an image under 1500 px on both sides
      and caps it at 2048×28×28 pixels, as `paddlex` `pre_process_for_spotting` does; keeps the `<|LOC_n|>` tokens in
      the streamed text; turns each piece's eight tokens (0–1000 of the image, corners TL, TR, BR, BL) into a box; and
      hands the pieces to `vision_layout.build_rows` as `spans` does, so rows, indent and positions come from the boxes.
      No tables, as for `spans`. Every format today asks for JSON, so this is also the first reading sent without a
      schema.
    - **A reading format per candidate.** `--formats` runs every candidate in every format (`evals/run.py`
      `format_variants`), so gemma would be asked to spot and PaddleOCR to follow the v7 prompt. A candidate needs its
      own `reading_format` in `models.toml`; the report keeps comparing formats without ranking them.
    - **Sampling per candidate.** PaddleOCR runs the model at temperature 0, the app at 0.1, and `[sampling]` applies to
      the whole run.
    - **The server setup in [evals](evals.md):** `llama-server` with `PaddlePaddle/PaddleOCR-VL-1.8-GGUF` and its
      `mmproj`, an alias, `--ctx-size 16384`, on a loopback port, and the GGUF card's `mmproj` pixel-limit setting for
      spotting where it applies.
    - **The order to run it:** `receipt_layout` with the spotting candidate beside `v7-lines` and `spans` (usable boxes,
      overlap with the drawn boxes, rows split or merged, money on its own row), then the synthetic documents suite, then
      the donated corpus in your own terminal.
  - **App: model servers other than LM Studio** (Ollama, vLLM). Streaming, `/v1/models` and the separate vision and
    reasoning URLs already work. Missing:
    - residency across servers, above; vLLM reserves about 90% of the GPU and serves one model per process, so it needs
      a fixed memory share;
    - Ollama's default context is a few thousand tokens and its OpenAI endpoint ignores the request's; the app can't set
      `num_ctx`, so an image and an 8,192-token answer don't fit unless the server is configured for it;
    - strict `json_schema` support to confirm per server (the schema-in-prompt fallback exists);
    - vLLM needs Linux or WSL2, so on Windows it sits behind a forwarded loopback port;
    - the GPU relay (`models/gpu_host.py`) also manages residency through LM Studio only.
  - **App: a PaddleOCR reader.** `paddlepaddle` is not needed: `paddleocr` 3.8 does not depend on it, its
    `engine="transformers"` runs both PP-DocLayoutV4 and the 0.9B model on PyTorch, and the layout model also ships as
    official safetensors and ONNX. Two shapes:
    - **Spotting (receipts):** PaddlePaddle's own GGUF (`PaddlePaddle/PaddleOCR-VL-1.8-GGUF`, BF16, 936 MB model and
      882 MB `mmproj`) on `llama-server`, which runs natively on Windows and speaks OpenAI chat. The app sends the image
      and `Spotting:` with no schema (pages under 1500 px on both sides doubled first, at most 2048×28×28 pixels, as
      `paddlex` does) and parses the location tokens itself. This fits the model transport once a reading can be sent
      without a JSON schema, plus the server and residency work above.
    - **Document parsing (statements, pay stubs, multi-column pages):** the `paddleocr` pipeline as a separate local
      service with its own client, following the `systemone` decision server (loopback only, `manage_loading=False`):
      `paddlex --serve --pipeline PaddleOCR-VL-1.8` (`POST /layout-parsing`, one request at a time), or a small wrapper
      around `PaddleOCRVL(engine="transformers")`. Its layout stage matters: with the 0.9B model fixed, the layout model
      alone moves photographed pages (Real5-OmniDocBench) from 74.07 to 92.05 and skewed pages from 48.74 to 91.66
      (arXiv 2606.23344). vLLM, SGLang and FastDeploy don't run on Windows (Docker or WSL only).
    - Settings choose the reader as the vision model with its own URL and Test connection.
  - **App: a photo reading in a shared document representation.** The goal is that a photographed
    page produces the same layout a text PDF does (`documents/pdf_layout.py`: words with boxes, lines with ids and boxes,
    page coordinates), so everything after the reading treats a photo like a text PDF. Not PaddleOCR's own output: line
    ids carry citations, the source viewer, corrections held across re-reads, search, the decision model, donations and
    the eval graders; PaddleOCR's formats differ by mode and version; and other specialists (dots.ocr, Chandra, GLM-OCR,
    Qwen `bbox_2d`) answer in other shapes, which the evals can only compare in one form.
    - **Complete the proposed path end to end.** Build the specialist reader and its format parser, convert its output
      into the shared document representation, project that representation into a reasoning handoff, and connect the
      representation to the viewer and layout-dependent engines. The existing vision reader, `spans` parser, row builder
      and text-PDF layout are starting points, not the complete path for PaddleOCR or photographed pages. Develop and
      evaluate these components alongside the replayable stage evaluations above; the eval changes alone do not create
      the reader or integration.
    - **Format parsers and shared layout.** Parse each distinct raw output format into common text pieces and boxes:
      spotting's location tokens, Qwen's `bbox_2d` spans (the `spans` format already does this), and later formats.
      Models sharing a format share its parser; output already in the common format needs validation. `build_rows`
      (`documents/vision_layout.py`) turns pieces into rows, indent and alignment, tilt included; the parser and
      `build_rows` own what differs on a photo (tilt, boxes reported by a model instead of PDF geometry), never the
      engines. Boxes are kept in the preserved image's coordinates through rotation and preview scaling.
    - **Keep the raw answer** with the reading, so a better parser rebuilds the layout from a saved reading without
      another vision call, as saved pipe-separated text is rebuilt today.
    - **The reasoning handoff is a projection of the shared representation.** Start comparisons with today's
      `{line_id, text, indent}` and available table cells; use the controlled eval above to decide what information the
      reasoning model needs. Keep source coordinates and provenance in the representation for the viewer and engines,
      even if the chosen handoff omits them.
    - **A reading version and engine identity** per format parser, working with History and Read again, and feeding the
      source viewer's image highlights.
    - **The engines then read photographed pages** by accepting this layout where they now require
      `page.method == "embedded_text"` with `native_page(page)` (`documents/extraction.py` 1512, 5885–5902,
      6062–6115), not through a second path. They find columns from each amount's own position. Spotting reports text
      instances, not words: it was trained on PP-OCRv5 detection labels, which box a run of text and break where the
      print has a gap, so an item and the price at the right edge are separate pieces while the words of "Bottled
      Water" are one. That gives each amount its own box, as the engines' runs need; measure it in `receipt_layout`
      before relying on it. When the engine finds no table on a photo, the reading falls back to the model's amounts, as
      today.
  - **A small local reasoning model, and the relay.** With amounts from the engine, receipts may need only a 2–4B
    reasoning model, which with the 0.9B reader could run on a member's own computer instead of through the relay.
    Testable before any of the above: text-PDF receipts already take amounts from the engine and labels from the model,
    so run their documents-suite cases (`evals/receipt_pdf_layouts.py`) and `receipt_kinds` and `receipt_tax_codes` with
    Qwen3.5-2B and 4B against gpt-oss-20b. Still open: the assistant, web lookups and other agents use the same reasoning
    model and would be weaker on a small one, so this needs a model per task; and a local reader means installing
    `llama-server` and the model on each member's computer. Spotting on a CPU through PyTorch in full precision is too
    slow to use (an 8-vCPU VM with no GPU produced about one token every 6 seconds, so tens of minutes per receipt); CPU-only
    reading means the GGUF on `llama-server`, which is unmeasured, and otherwise a GPU or the relay.
- **Evaluate the vision and reasoning models on real documents** (the donated corpus); accuracy has only been measured
  on synthetic data.
- **Goal: the app works nothing out itself.** Ideally the app works nothing out itself: every value comes from the document
  or from the person. A worked-out value is never read from the document, so a donation can't call it correct
  ([evals](evals.md#donating-from-the-document-page)). The places that work values out today (the audit of 2026-11-27):
  - a receipt's tip, worked out from two printed lines (`extraction.py` `worked_out_tip`);
  - a receipt's subtotal, filled in as the total less tax and tip when none is printed (`unprinted_amounts`);
  - a bill's new charges, when none is printed (the lines' sum or the amount due) or when worked out from the previous
    balance, payments and amount due;
  - a bill's amount due, worked out or set to the held new charges when no previous balance or payments are read;
  - a pay stub's taxes, deductions and total deductions, shown from its pay lines when the stub prints no total;
  - a bill's earlier balance, a sale's Paid after gift cards, and an item's quantity and unit price (shown only, never
    donated as fields).

  Document-page values that are worked out but show no "worked out" marker beside them:
  - the worked-out tip in the field list (the item table's foot marks it);
  - a worked-out receipt subtotal, anywhere;
  - a bill's new charges and amount due when worked out or substituted (only a reading note says so).
- **Judge.** No hand labels exist yet, so no judge is calibrated.
- **Assistant eval:** compare tool arguments, and add document-search questions.
- **Eval open questions:** candidate models, gate thresholds, eval temperature, task weights, and a latency limit
  ([evals](evals.md#open-questions)).
- **Donation consent:** fill in the retention date in [donation-consent.md](donation-consent.md) before the first
  donation.

## Money

- **Lines you add can't be money off.** An amount is entered positive and a bill line is always a charge, so a missed coupon, credit or
  discount can't be added as money off yet (OD-5).
- **A pay line you add has the category `other`.** It counts in its group's totals and the net check, but an added tax line isn't federal,
  state or Medicare withholding in "How your taxes were figured" or the tax-year projection, and an added pre-tax line doesn't lower FICA
  wages or count toward the HSA limit (OD-6). Wanted: a category choice on the form, or naming it from the description.
- **Undo for every correction in the History tab.** The page offers Undo only right after a save, and, for a line you added, on its
  History entries (OD-1). Wanted: Undo on every undoable entry.
- **A price correction or removal of a read line on a bill that counts its lines' sum doesn't move that sum** (OD-9). The total stays and
  the line's money is spread over the other lines; a line you add, change or remove does move it. Wanted: one rule for both.
- **Undoing a `total` correction on a bill after a line was added.** The total goes back to the corrected-from value, not to the lines'
  sum including the added line, until the next reading counts it again; no printed amount changes.

- **Recurring bills every N days** (user report, 2026-11-09). A recurring payment is weekly, monthly, quarterly,
  semiannual or annual only (`core/categories.FREQUENCIES`, the `recurring_obligations.frequency` check), so a bill that
  prints "every 45 days" can't be recorded as such. Wanted: an editable number of days, filled in with the model's
  reading of the printed schedule. Needs a spec (schema, the forecast's months-apart arithmetic, the Bills page).
- **Add missed transactions should stage, not post** (user report, 2026-11-09). Today the PDF import from the document
  page writes its rows straight to the account ([documents](documents.md#transaction-imports)), and can create the
  account. Wanted: the rows join the document's own record as a table you check, and count when you confirm the
  document. Needs a spec (it changes the import's write path and the statement record).
- **A watched folder's file overwritten in place is still a new version** (`specs/inbox-document-identity` OD-2, out
  of scope). A watched folder's file is copied, never moved, so a re-download that overwrites `statement.pdf` in
  Downloads becomes the next version of that document, as it did for the Inbox before
  ([documents](documents.md#watched-folders)). Wanted, if it matters: a watched-folder change is a new document when
  the earlier version has a record.
- **A file dropped again while its document is in Trash** (found in the `inbox-document-identity` code review, round 3;
  older than that feature). When the trashed document still holds the file's Inbox name, the same bytes dropped again
  match it: the scan reports the file unchanged, filing fails, nothing shows in the Library and the file stays in the
  Inbox. Wanted: a trashed document gives up its Inbox name, so the drop becomes a new document. A file whose
  document was released first already does ([documents](documents.md#the-managed-library)). Family deliveries pick
  their document by hash in `finance/family_routing.py` without skipping Trash either.
- **Per-currency totals.** Category totals, budgets and the Home dashboard are still per currency, with no USD total.
- **Statement accounts** (`specs/statement-accounts/spec.md`, approved 2026-10-26; plan in
  `plans/statement-accounts/plan.md`): built, with its screens ([money](money.md#new-statements-wait-for-you),
  [deleting](money.md#deleting-an-account), [ui](ui.md#pages)). One accepted gap remains:
  - **A value line above the transactions heading** (accepted gap, spec D6 Q7; it stays once the feature is built).
    The spec's FR-27 takes the row directly above a heading as the table's title, and a title that names a balance
    makes the table a balance table. So a statement that prints a value line such as `Ending Balance 1,000.00`
    directly above its transactions heading has none of that table's rows rebuilt, and the page falls back to the
    model's reading, the one that can take a running balance as an amount (the plan adds a record note saying so). Deferred
    fix: count the row above a heading as its title only when that row holds no amount-shaped word. A daily balance
    table's title (`DAILY ENDING BALANCE`) holds none, so it is still excluded. Whether real statements print a value
    line there is unverified (spec A1).
- **PDF transaction import, still open** ([documents](documents.md#transaction-imports)):
  - Scanned (vision) pages are listed but never imported; Record is the way to bring them in.
  - A second transactions heading below a native table: the next page still continues the **first** table, so a table
    with different columns could be read with the first one's. The preview shows each row's columns and signed amount.
  - Any later-page line with a date and an amount in the continued table's columns is counted, schedules included.
    The preview totals are the only check.
  - A card statement listed newest first can get dates a year off after the year rollover.
  - Import primary can leave a PDF never Recorded, so its balances are never checked. Record is in More actions.
  - Record finds an account by its institution text, ignoring case and spacing only. A PDF import account named
    differently ("Chase" for "JPMORGAN CHASE BANK") gets a second account and duplicate rows when the PDF is Recorded
    later, or nothing is published when the statement prints no currency.
  - The source badge fetches the full provenance for every imported transaction input in an open breakdown (one request
    each, up to 200). The trace could carry the page and row itself.
  - The import index's `refused` kind is read from the refusal message text (`pdf_import.REFUSED`), and the dialog finds
    an unread PDF by comparing the error text `Read this document first.`. Both want a structured value from the server.
  - The row status badges reuse existing statuses with the server's text; there is no vocabulary of their own yet.
  - Accuracy on real bank PDFs is unmeasured. The manual run covered only synthetic statements.
- **Record of a statement with no transactions.** With openai/gpt-oss-20b, Record of synthetic K (9 printed rows)
  once came back with an empty transactions list and the run succeeded. Nothing checks the row count against the
  printed rows; the balance check is the only catch. Found 2026-10-25 while tracing the K Record failure.
- **Bills and money in, still open** ([money](money.md#bills-and-their-lines)):
  - Linking a deposit to a pay stub by hand, for a split the stub doesn't print. A printed split is matched part by part
    ([money](money.md#money-in-and-paystubs)).
  - A bill line's person can be chosen only in the family's inbox, where the family's people are known; a person's own
    library shows who each line is for as printed.
  - A member's request to share a bill by line reaches the family's inbox when the inbox is next opened on the family
    computer, not at the moment their copy arrives.
- **Bill kinds, still open** ([documents](documents.md#bill-kinds)):
  - Only `rent` has its own form. Utility (electric, gas, water: meter reads and usage), phone (per-line plans and
    devices) and insurance (policy period and coverage) bills are read with the general form.
  - Family routing doesn't carry a bill's `bill_kind`, its lines' `line_type` or the bill's details yet: a rent bill
    sent to a member arrives with no kind, with the same lines, categories and amounts.
  - The rent form's live accuracy is measured only by the `document_forms` eval on synthetic RENT; run it on your own
    bill and compare ([evals](evals.md)).
- **Tax lines can't be corrected one by one** ([money](money.md#tax-codes-and-tax-lines), `specs/receipt-tax-codes` OD-4).
  The footer's Correct changes the receipt's total Tax, and Extract again reads the lines anew. A misread tax line's
  code, rate, taxable amount or amount, and an item's tax code, have no Correct control of their own. When a line is
  wrong, the lines no longer add up to the tax, the receipt falls back to sharing tax across the taxed items, and the
  issue says why.
- **Stale links a re-read doesn't remove** (`specs/dining-receipt-indent` D35, D38, D40; the receipt case is built:
  [money](money.md#reading-a-statement-or-receipt-again)):
  - A bill's payment link and a pay stub's deposit link go stale the same way when a re-read changes the amount; only
    receipts' links are tested and removed.
  - **Correct…** on a receipt's total leaves its links as they are (it is your own change; a gift-card receipt gets
    its "Amount paid" note as before), so a link can stay after you correct the total to something it no longer matches.
  - A re-read that changes only the date or the merchant isn't tested: the link's merchant and posting window aren't
    checked again, only the total.
  - The note about a removed link lives with the receipt's issues, so it is gone once you review the receipt or a later
    reading replaces them. No lasting history entry records the removal.
- **Family corrections.** Records corrected in the family library after they were sent need **Send** again.
- **Returns** ([money](money.md#returns)):
  - A credit smaller than its return receipt (a restocking fee kept) isn't matched automatically. The user links it by
    hand.
  - A return to a gift card or store credit has no card or bank credit to replace it, so its receipt counts as the
    refund.
  - A refund with no receipt takes its purchase's category, not the purchase's item categories.
  - A Sale or return correction flips a whole receipt. An exchange's single lines can't be flipped yet.
  - **Refund documents are misread** ([bugs.md](bugs.md)). A refund with cleanly extracted text, which says "refund"
    outright, wasn't recognized as one. The refund amount and the item (furniture) were missed. The refund reasoning
    needs another pass.

## PDF table engine

The engine reads bank and card statements from their printed columns, in Record and in PDF import (phase 1,
`specs/pdf-table-engine`; built: [documents](documents.md#statement-rows-from-the-printed-columns), [evals](evals.md#the-two-table-readers)),
and text-PDF pay stubs, with several stubs in one file split into their own records (phase 2, `specs/pdf-table-engine-paystubs`;
built: [documents](documents.md#pay-stub-rows-from-the-printed-columns), [documents](documents.md#several-pay-stubs-in-one-file),
[money](money.md#money-in-and-paystubs), [evals](evals.md#the-two-table-readers)),
and text-PDF bills, with several bills in one file split into their own records and a bill line's correction held when a new
reading moves it (phase 4, FR-41, `specs/pdf-table-engine-bills`; built: [documents](documents.md#bill-lines-from-the-printed-columns),
[documents](documents.md#several-bills-in-one-file), [money](money.md#bills-and-their-lines),
[money](money.md#reading-a-statement-or-receipt-again), [evals](evals.md#the-two-table-readers)),
and text-PDF receipts and invoices, with a file of several invoices split into their own records and a receipt item's correction held when a
new reading moves it (phase 5, FR-42, `specs/pdf-table-engine-receipts`; built:
[documents](documents.md#receipt-and-invoice-lines-from-the-printed-columns), [documents](documents.md#several-bills-in-one-file),
[money](money.md#item-categories-and-splits), [money](money.md#bills-and-their-lines),
[money](money.md#reading-a-statement-or-receipt-again), [evals](evals.md#the-two-table-readers)),
and text-PDF investment statements, with a file of several accounts split into one statement per account and a holding's correction held when a new reading
moves it (phase 6, FR-43, `specs/pdf-table-engine-investments`; built: [documents](documents.md#investment-holdings-from-the-printed-columns),
[planning](planning.md#reading-statements), [money](money.md#corrections), [evals](evals.md#the-two-table-readers)),
and the reader's own table finder, which no consumer decides from any more: no prompt, no anchoring and no
Tables-tab table comes from it, a confirmation's trade and a tax form's box answer Find from their saved locators, and the Tables
tab lists the engines' tables for every kind (the last phase, FR-44, `specs/pdf-table-engine-table-finder`; built:
[documents](documents.md#pdfs), [ui](ui.md#the-document-page)).
What is not built:
- **Remove the old statement path** (spec D4). The old reader (`pdf_import.analyze_legacy`, `finance/statement_rows.py`
  with its `Reading`, `heading_row`, `cut_at` and `rebuilt_pages`) stays only so the evals can compare it with the engine.
  Remove it, with the engine-fault fallback to it (FR-24: Record's use of the model's rows with the `REBUILD_FAILED` note,
  and PDF import's refusal), after you run `python -m evals.run` on your donated corpus in your own terminal and report
  that the engine is at least as good as the old reader on exact rows and on reconciled statements (the `table_readers`
  counts in `summary.json`). Until then nothing is removed. `scripts/statement_diagnose.py` still imports old
  `pdf_import` internals (`PageView`, `assign`, `is_heading`, `native_spec`) and `statement_rows` (`Reading`, `selected`,
  `rebuild`); move it to the engine first. The reader's own finder goes with it (FR-44's spec, OD-2): `pdf_layout.table_grid`
  and the reader's line shaping that uses it (table isolation, gutter refusal), which changes every new reading's lines and ids
  and so needs a new `PDF_VERSION` and **Read again** (OD-2's alternative A); FR-209's identity uses (evidence line, table and cell ids, an engine
  cell taking a native cell's id, a statement row's `cell_ids`, a PDF import table's id and saved locators, and PDF import's
  "not a transactions table" entries), with saved ids to migrate or keep resolving; the `documents/native_values.py` shims
  `anchor_rows` and `anchor_summary` (they take nothing; `tests/test_investment_engine_record.py`'s `anchoring` fixture
  and `tests/test_layout_consumers.py` still call them by name); and `tests/test_table_finder_sites.py`'s allowlist of the
  reading sites, which shrinks as each goes.
- **Accuracy on real statements is unmeasured.** The engine is proved on synthetic statements (the layout generator's
  200 seeded cases, the four `aligned` eval cases). `scripts/statement_diagnose.py` prints a statement's shapes and counts, never
  its text, for you to run on your own PDFs.
- **The next document kinds** (phase 1 spec FR-41 – FR-44; FR-40, pay stubs, is built as phase 2, FR-41, bills, as phase 4, FR-42, text-PDF receipts, as phase 5 and FR-43, investment statements, as phase 6; each needs its own approved spec and test contract first, OD-5):
  - FR-44 is built (the line above the list). What is left of it:
    - **How many of your purchase confirmations and tax forms are text PDFs with a headed column table is unknown (U1).** It
      can't be measured without opening your files. The effect is bounded: both kinds always wait for you.
    - **Confirmations and tax forms have no engine (OD-1's alternative).** They are read from their lines, each amount
      checked against its cited line and a trade's quantity × price ± fees, never from the printed grid. An engine trade
      table for confirmations and a 1099-B lot table for consolidated 1099s would each need their own spec and test
      contract, and an eval answers type (the answers format has none for either, OD-6).
    - **A multi-trade confirmation's columns can be swapped by the model (R1).** Net amount against principal on a CD or
      Treasury, where quantity × price isn't checked, can propose a wrong amount; it must still be printed in its cited line, and a
      confirmation waits for you.
    - **A 1099-B lot grid's proceeds or basis is not recorded as box amounts (R2).** A box needs a printed box number, counted
      once; the lot grid is detail the form reader doesn't record.
    - **Two tax forms sharing a box number: Find answers from the first saved one.** `GET /api/provenance/tax_form/{id}` with a
      box number (`2a`) takes the first saved box with it; the `FORM box N` name (`1099-DIV box 2a`) picks one.
    - **A receipt item has no provenance type.** `/api/provenance/` serves `receipt`, not `receipt_item`: Find on an item row
      lights its printed lines from the item's saved locator on the page, but the API can't be asked for one item.
- **Pay stubs (phases 2 and 3, `specs/pdf-table-engine-paystubs`, `specs/pdf-table-engine-paystubs-cleanup`): what is left.** The
  text-PDF path is the engine alone; the old path, the eval comparison with it, the grid fallback and the avoided layouts a, b, d, e
  and f are gone ([documents](documents.md#pay-stub-rows-from-the-printed-columns), [evals](evals.md#the-two-table-readers)).
  - **Accuracy on real stubs is unmeasured.** It is proved on the generator's seeded files, the hand-built pages of the
    unit tests and the five `aligned` eval files. Run `python -m evals.run` on your donated corpus in your own terminal and
    read the `pay_readers` and `guesses` counts. `scripts/statement_diagnose.py <pdf> paystub` prints a stub's shapes and
    counts (and the pages the engine does not trust) for a stub that reads badly. A real stub that used to read right only
    through the reader's printed tables, in a layout no fixture covers, now reads like flat text and may go to review.
  - **Layout (c), a headless stub whose hours or rate print on one row only.** One unheaded row forms no column; the generator
    keeps clear of it.
  - **Pay stub split edge cases.** A file whose only pay stub is rejected (VOID, or a duplicate) shows no library amount, as
    receipts do. A reissued stub with a different net pay counts (only exact duplicates stop counting). A merged part holding
    two stubs' lines (a merge of two stubs by the user) reads them as one record; its values are not asserted.
  - **`tests/test_tax_engines.py` has 8 failures** that also fail at the commit before this feature (44f40b0); they are not this
    feature's.
- **Receipts and invoices (phase 5, `specs/pdf-table-engine-receipts`): what is left.** A text-PDF receipt's and invoice's amounts come from
  the engine alone ([documents](documents.md#receipt-and-invoice-lines-from-the-printed-columns), [money](money.md#item-categories-and-splits)).
  - **How many of your receipts are text PDFs is unknown (U1).** The spec says you have not said this phase is worth building for your own
    receipts: it is built because the phase plan calls for it and invoices depend on it. `scripts/statement_diagnose.py <pdf> receipt` prints a
    receipt's or invoice's shapes and counts, never text, amounts, dates or digits; run it on a few of your PDFs to see.
  - **Accuracy on real receipts is unmeasured.** It is proved on the generator's 120 seeded files (`tests/test_receipt_engine_generator.py`),
    the hand-built pages of the unit tests and the five `aligned` eval files. Run `python -m evals.run` on your donated corpus in your own
    terminal and read the `receipt_tables` and `guesses` counts ([evals](evals.md#the-two-table-readers)).
  - **A product code needs at least four digits (D-P1).** A shorter leading run of digits (`1234` is a code, `12` is not) stays label text, so a
    short store code before a label is part of the label, and a dining order's `2 Burger` is not a quantity. A rule that read short codes
    would need a spec amendment that still keeps dining quantities.
  - **Lines after the first total (D-P2).** An amount line printed after the document's first total that is no anchor, joined line or row of
    another table is listed apart as an "after the total" line: no row and no note. A real item printed below the total is therefore not read.
  - **Receipts' member corrections have no API.** A receipt item's `member:<n>` correction is guarded like every other, but nothing in the
    app sets it: it comes only from the database or a family copy (D-P4), so the guard treats it like any, and a receipt has no endpoint
    to assign an item to a person.
  - **A receipt that can't be cross-checked waits in To check.** One with neither a subtotal nor a tax line, or with money off and no subtotal,
    has nothing to check its lines against, which is today's rule and not the engine's.
  - **A renamed kept line can keep a correction held.** A line kept for your work remembers which item it was by its description and its
    place among lines printing the same description and amount ([money](money.md#reading-a-statement-or-receipt-again)). The amount is
    always the printed one, but the description is the stored one, so if you renamed one of two same-named lines, a correction on the other
    can stay held when the receipt prints them again. It never lands on the wrong line; making the change again applies it.
- **Investment statements (phase 6, `specs/pdf-table-engine-investments`): what is left.** A text-PDF investment statement's holdings, quantities,
  prices, values, cost bases and ending value come from the engine alone, and a file of several accounts is split by the rule
  ([documents](documents.md#investment-holdings-from-the-printed-columns), [planning](planning.md#reading-statements),
  [money](money.md#corrections)). Scans, photographs and a text page with no holdings table read as before, with a note.
  - **How many of your statements are text PDFs, and of which shapes, is unknown (U1, U2).** `scripts/statement_diagnose.py <pdf> investment`
    prints a statement's shapes and counts, never text, amounts, quantities, dates or account digits; run it on a few of your statements to
    see, and whether your files hold several accounts.
  - **Accuracy on real statements is unmeasured (OD-6, U3).** It is proved on the generator's 120 seeded files
    (`tests/test_investment_engine_generator.py`), the hand-built pages of the unit tests and the four `aligned` eval files, all synthetic. The answers
    format accepts `investment_statement` for synthetic cases only: a donation offers none (`documents/donations.py RECORD_DOCUMENT_TYPES` is
    unchanged), so the donated corpus holds no investment statement and `python -m evals.run` on it cannot measure the `investment_tables` and
    `guesses` counts ([evals](evals.md#the-two-table-readers)). Measuring it needs a donation type for investment statements (record type,
    prefill, check form, export) and its own spec.
  - **Activity stays the model's (OD-3).** Contributions, withdrawals, dividends, fees and the other dated lines are an `activity` other
    table; the engine gives no activity rows, so each keeps the model's values with today's citation checks (an amount not printed in its cited
    line is retried, then fails the run).
  - **Purchase confirmations and tax forms are not on the engine (OD-11).** They are read from their lines, not from the
    printed grid (FR-44 above).
  - **Holding corrections have no undo (G7).** A correction of a holding's rate, maturity date or value is kept and put back after each
    reading, and held (with an issue on the statement) when a reading doesn't list the holding; nothing removes a correction, as a pay stub's
    line or a receipt's item has Undo for.
  - **Key moves flip back and forth when a ticker prints on one date only (R4).** A holding's key follows every reading: a statement that
    prints the ticker one month and omits it the next moves the key `id:…` → `name:…` → `id:…`. Its id, corrections, lots and history stay. A move
    happens only with exactly one statement holding of the same normalized name; any doubt makes a new holding and holds the old correction.
  - **Investment notes show on the document page only (R5).** The notes (guesses, unplaced lines, unclassified rows, the ending value printed
    twice, failed section totals, the split note) are in the run's result and `GET /api/investments/valuations/{id}`, shown on the document page under
    "Notes from the reading". The Investments page and Review show none.
  - **A headless table printing price left of quantity reads them swapped (R2, G1).** With no heading, price left of quantity and every
    quantity at two or more decimals, both orders hold the rounding range, so the value is right but quantity and price swap; a heading, one
    quantity with fewer decimals, or a quantity left of the price avoids it. The generator keeps clear of it.
  - **A user's own split survives an engine failure.** If the engine fails on a file you split yourself, your split is kept and each part is
    read like a scanned statement with the failure note; the rule never splits a file on failure (one part would delete your segments).
  - **`unresolved_columns` is waived on a text page of a part whose engine failed.** The printed grids are dropped for the part anyway, so the
    layout note that says columns could not be read would only repeat the failure note.
  - **A run can fail without a retry on the ending value.** The model is asked for the summary before the holdings table is chosen; when
    the model's ending value is the one kept and `choose` then moves the table so the printed value no longer replaces it, the final check fails
    the run ("Extraction failed validation: ending_value: …") with no correction turn left. The model's value is never stored unchecked; Extract
    again retries.
  - **Layouts the generator keeps clear of** (found by it; the suite does not cover them): a whole-number currency's summary flow or change
    under 1,000 (it prints without a separator, so the block drops it and C3 says the summary doesn't add up); summary column headings less than 15 pt
    apart (read as one run: the left column is taken and a false C2 or C3 issue follows); a summary block column whose edges lie within 14 pt of a table
    cell's (the two merge); a cost basis column with no gain column and no cost heading (read as `other`); more than six amount columns; a rate
    printed with more than two decimals (Record rounds it, with an issue); sections split over two pages; continuation pages in a file of several
    accounts; and a bond, accrued interest or a rounded price in a whole-number currency (`AVOIDED` in `evals/investment_pdf_layouts.py`).
  - **A holding two funds were already merged into stays as it was.** Before holding names kept their numbers, ticker-less
    `Target Date 2045 Fund` and `Target Date 2050 Fund` were one holding (`name:TARGET DATE FUND`). A later reading that lists both makes
    each its own holding and leaves the merged one unchanged (no rewrite of stored rows); archive it by hand
    ([money](money.md#corrections)). A holding two funds were merged into may carry a value correction made on the other fund; if it later moves
    to one fund's key and an older statement is extracted again, that correction can apply to the wrong fund. Archive merged holdings rather
    than extracting old statements again.
- **Bills (phase 4, `specs/pdf-table-engine-bills`): what is left.** A text-PDF bill's amounts come from the engine alone; the lines add
  up to the new charges (printed, or worked out), not the amount due as the phase 1 spec said
  ([documents](documents.md#bill-lines-from-the-printed-columns), [money](money.md#bills-and-their-lines)).
  - **Accuracy on real bills is unmeasured.** It is proved on the generator's 120 seeded files (`tests/test_bill_engine_generator.py`),
    the hand-built pages of the unit tests and the five `aligned` eval files. Run `python -m evals.run` on your donated corpus in your
    own terminal and read the `bill_readers` and `guesses` counts ([evals](evals.md#the-two-table-readers)), and run
    `scripts/statement_diagnose.py <pdf> bill` on a bill that reads badly: it prints shapes and counts, never text or amounts. It
    also answers how your multi-bill files lay out (one bill a page? keys printed?).
  - **Invoices** (D5) and **a file of several invoices** (D16) are built with text-PDF receipts (below), no longer on the older path.
  - **Budget or levelized billing** (D12): nothing new in code. A budget billing schedule is an other table that gives no lines, and
    a bill whose lines don't add up to its new charges goes to review as before.
  - **Two bills printed on one page** (D18) are not split by the rule: the page's bill gets a review reason (more than one due date,
    statement date or account) and **Split here** splits it by hand. The rule splits only between pages.
  - **A consolidated bill over several service accounts** is one bill, not one per account. **A previous balance isn't compared with the
    bill before it** in the same file (D19): a mismatch is common on real bills.
  - **Record-level corrections after a split change** (D20): when you change where the bills start, a bill whose part moved keeps the
    record, and the record-level corrections (due date, provider, amount due), of the bill that had its segment number before, as split
    receipts and pay stubs do. Line corrections are held per bill.
  - **Donating a file with several bills** isn't supported, as for receipts and pay stubs.
  - **An account number runs on to the next unlabelled word in its cell** ([documents](documents.md#several-bills-in-one-file)): in
    `Account Number 1234 5678 9012 12th St`, `12th` counts as part of the number, so the key is the wrong last four. Only a labelled
    field (`Service Address`, `Phone`, `Due Date`) or a `|` cell boundary ends the number. Found in code review round 3; not fixed.
  - **Phone numbers in a section title are matched narrowly** (plan G14, your decision H1): the last four digits must follow a group of
    exactly three, so a year range (`Charges 2025-2026`) and an account number (`Account 1234-5678-9012`) are not holders, and neither
    is an international number grouped like `20 7946 0958`. Widening it needs a spec amendment that still excludes year ranges.
  - **A holder is cut to 80 characters** (H2): a long title can lose the end of its phone number, and so its member match. Keeping the
    number would change the holder format and needs a spec amendment. The model's own holder has the same cut.
  - **Two layouts the generator found read wrong** (not generated, so the suite doesn't cover them): a section title printed above a
    heading that sits over the amount column alone is lost, so the rows get no section or holder; and a title-shaped key line (a masked
    `Account No. ****9012`, or `Due Date …`) directly above rows becomes a section title, a holder for a masked account. A fix would
    widen the heading shape in `charge_tables` or require a key line to sit within a line gap of its row, each with its own test pass.
  - **Held reasons of a deleted line.** Deleting a line removes its correction rows but not the reason a held correction left on the bill,
    which stays until the next reading.
  - **The eval's `checks_held` for bills is the lines check only**, because the answers hold no previous balance or payments for the
    carried check.
- **Two accounts in one layout** (test contract G10). A combined checking-and-savings statement whose accounts print
  the same columns is one table: its rows are recorded and the second account's first balance shows as a chain break
  ("the balance … doesn't follow from the row above"), not as the "may hold more than one account" issue, which is for
  tables with different columns. Splitting a statement into accounts stays a non-goal.
- **Layouts the engine does not read yet** (found by the layout generator; it keeps clear of each):
  - A column printed only on dateless rows (for example an end-of-day balance beside the last row of each day, with dates
    printed once a day) is never found; its amounts end up in the description. Columns are built from dated lines.
  - A two-digit year is placed only within the period's years, so a payment schedule dated in the next year has no year at
    all.
  - A last page of two or three rows with a money in/out pair and no heading leaves one column with one row, which
    isn't a column.
  - A table that switches to another column set in the middle of a page, starting a run of two or more rows, isn't cut
    (the plan's P6); no generated layout needs it, a real one might.
- **Not in phase 1 by design:** decimal-comma amounts (`1.234,56`) are rejected as unreadable; scanned (vision) pages keep
  the model's rows; per-institution templates.
- **Telling a page title from a section title.** A title directly above a table with no heading is used for its
  direction only when the balance chain or the printed summary checks it, so a headless card table whose only section
  title sits directly above it, with neither printed, takes the type's default instead of that section's direction
  (with an issue naming the title when the two differ).
- **Card headings `Charges | Credits` or `Purchases | Credits`.** The heading words for money out don't include
  "charge" or "purchase", so with two such columns the charges column is read as `other` and its rows are rejected as
  having no amount. Found by the SL-10 review; not changed.
- **Column totals are a loose check.** A total passes when any plausible group of rows adds up to it, so a misprinted
  total that happens to equal another group (a section total equal to every withdrawal above it) isn't caught. Deciding
  which rows each total covers was tried and gave false alarms on grand totals, per-page subtotals and pending rows;
  revisit with what the corpus run shows. A signed column whose amounts print CR or DR isn't checked.
- **Index backfill time.** `pdf_import.backfill` now runs the engine on every saved reading (`ANALYZER_VERSION = 3`), so
  the first start after the upgrade re-indexes every PDF reading. The time per reading on a large library was not
  measured; the backfill resumes after a restart.

- **Account holder and printed total, what is left** (`specs/bill-total-and-account-holder`; built: [money](money.md#bills-and-their-lines),
  [documents](documents.md#bill-lines-from-the-printed-columns), [family](family.md#family-inbox), [evals](evals.md)). An invoice's `bill_to`
  is not an account holder, a bill printing only a bare `Name:` or `Customer:` label still says Shared (OD-5), and a bill you confirmed or
  rejected before this existed shows Shared and keeps its old amount due until you set **Account holder** and the amount due by Correct (OD-8).
  A business or landlord printed as `Customer Name` shows its printed name instead of Shared (it matches nobody); Correct can clear it.
  The due-now line: a numeric date that could be read either way (`11/01/2026`) is read month first when it gives the due date (the model's
  due date, checked against its cited line, is preferred); only the first due-now line of a bill is kept; a photographed or scanned bill is
  helped only when the model cites a due-now line for the amount due (a bill whose model cites nothing of the kind reads as before); and
  a due-now line is not matched across a file of several bills except through each part's own lines. The Bills page and the forecast
  still follow the new charges (OD-1), so on a bill with a previous balance they differ from the page's Amount due. The user's
  own bill was never read (OD-10): if its charge lines add up to 62.91 rather than 1,667.91 it still goes to review.

## Planning and investments

- **Investment income modelled separately** in the forecast (`yield_bp`, `reinvest`, `investment_tax_percent`). The
  spec is in [planning](planning.md#planned-investment-income).
- **Forecast taxes** beyond the flat rate on tax-deferred withdrawals and pensions.
- **Not computed:**
  - the Education Savings Bond exclusion;
  - pension survivor benefits in the forecast;
  - the 10% additional tax on non-qualified 529 earnings;
  - separating paper I bonds bought with a tax refund.
- **What If doesn't model:**
  - the pre-2020 W-4;
  - payroll rounding to whole dollars;
  - state withholding formulas beyond brackets, deduction or exemption and typed credits;
  - state rules for pre-tax deductions.

## Taxes

- **Returns Engine 1 doesn't cover** (some fall back to Engine 2):
  - both spouses self-employed;
  - educator expenses on a joint return;
  - forcing the standard deduction;
  - the energy credit;
  - other credits typed in;
  - more than three AOTC students.

  Engine 2 also doesn't take other itemized deductions typed in.
- **MFS and QSS filing statuses** aren't offered (the engine supports them).
- **Retirement distributions** aren't split into IRA and pension.
- **State returns.** Full state returns: OpenTax has composers for IL, VA, CA, NY and PA, which aren't wired in.
  Everything else uses the simplified state return.
- **Form 2210:** there is no annualized-income method (Schedule AI).
- **Tax lots:** no wash sales, no specific identification, no basis adjustments.
- **RMD exceptions:** the still-working exception, inherited IRAs, the joint-life table, and QCDs.
- **Schedule C lines** for cost of goods sold, depreciation, home office and mileage.
- **Not built from the design:** an IRS Withholding Estimator adapter, and recalculation triggered by investment
  events.
- **Before distributing Home Manager:** offer OpenTax's source (AGPL §6), buy its commercial license, or replace the
  Engine 1 adapter ([taxes](taxes.md#engine-1-opentax)).

## Household

- **Product recall checks** (CPSC/FDA): undecided.
- **Returned items** ([household](household.md#returned-items)) are asked on the Inventory page only. They aren't in
  Review or its count yet.
- **Web search providers:** make search extensible through provider adapters so the app can support different search
  providers. Prioritize Exa first, and let users enter and manage their own Exa API key in Settings, with secure
  credential storage. Apply this to existing item, warranty and tax-table lookups; future Ask web search can use the
  same provider capability with appropriate privacy controls.
- **Brave free-tier limits:** unconfirmed.

## Security

- **The Brave API key in Windows Credential Manager** (it is an environment variable today).
- **OS-level confinement of the reader worker**, which has resource limits only today. The design:
  - a restricted Windows token and identity;
  - explicit file ACLs (read-only on the one snapshot, write only to the job's scratch space);
  - network denial;
  - a Job Object for process-tree cleanup and CPU and memory limits.

  The confinement must be validated by tests before claiming a sandbox.

## UI

- **Today:** live balances, customizable panels, a month-end projection, and a daily or weekly view.
- **Merchants** show as the statement's upper case (server display text; a merchant-naming decision).
- **UX findings from the 2026-09-30 review that the redesign left open:**
  - **One action, many names:** Read, Record, Count it, Reject, Remove; and "Reconcile now" means two things.
  - **Forms:** some form errors are still toasts instead of messages next to the field (the Money screens, Investments,
    Inventory and Settings show them by the field). Asset currencies are free text.
  - **Deep links** from Today, To check and Search open the Documents library, which leaves out receipts and statements.
  - **Dead ends:** no link from a receipt to its matched charge, and CSV/XLSX files can't be opened.
  - **Internal wording** in the document page's default tab and in Processing titles.
  - **Not built:** a first-run welcome, a `?` shortcut overlay, a non-modal drawer, and skeletons.

## App server

- **Uvicorn and `Connection: close` clients** (found 2026-10-18 while building the agent test instance): a client that
  sends `Connection: close` (curl, urllib) asks uvicorn to close right behind a multi-segment reply such as
  `index.html`, which hits the Windows loopback segment loss ([development](development.md#windows-loopback-resets)):
  a 19 s stall, then a reset. Browsers and the project's own clients keep connections alive and aren't affected;
  `scripts/test_instance.py` uses a keep-alive client that closes first.

## Database

These are left over from the 2026-09-30 audit ([development](development.md#database-checks)):
- **`library_query()`** is one 70-line SQL string with about 30 correlated subqueries. It was left alone on purpose;
  revisit only if the library page gets slow with real data.
- **Run `scripts/db_checks.py` on your live data** yourself, and paste the output redacted as you like.

## Tests

- **`test_receipt_kinds.py::test_sc18_a_kind_change_waits_for_a_reading_of_the_same_document` fails now and then**
  (found 2026-10-20 while building bill kinds): it counted 8 model requests instead of 7 in a broad run, then passed
  alone. It likely counts requests as soon as the run reports `running`, before the held request reaches the stub;
  wait for the stub to receive it before counting.
