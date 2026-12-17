# Documents

How a file gets into the library, how it is read and turned into ledger records, how it is checked and reviewed, and
how its text is searched. What the records mean for money is in [money](money.md). Every model runs locally: LM Studio
on this PC, or on the shared GPU computer ([family](family.md#shared-gpu)).

The pipeline: capture immutable bytes → read (vision transcription, PDF text, CSV/XLSX rows) → classify → typed
extraction in chunks → deterministic checks and the decision model → counted automatically or sent to Review → file
the managed copy → index the text.

## The managed library

Code: `library/storage.py`, `library/managed_library.py`, `library/scanner.py`, `library/organization.py`,
`library/trash.py`, `core/folders.py`.

The library folder you choose in **Settings → Library folder** contains `Library/` with these folders:

```text
Inbox/                       the only way documents enter (plus watched folders)
Unfiled/
Money (the ledger counts and reconciles these)
  Receipts/
  Bills/
  Bank_Statements/
  Credit_Card_Statements/
Documents (papers kept because they matter)
  Housing/  Insurance/  Investments/  Loans/  Taxes/
  Jobs/<Employer>/Paystubs/ and Jobs/<Employer>/Documents/   (see taxes.md, "Jobs and pay stubs")
```

The retired `Income` folder is emptied at startup into `Jobs`. Bills is an active money folder, shown in Receipts & statements. The original nested layout
(`01_Banking/…`) survives only as `LEGACY_HIERARCHY`, so old folder names in history still resolve. Where the database,
blobs and settings live is in [operations](operations.md#where-things-live).

- **Inbox.** Drop PNG/JPEG, PDF, CSV or XLSX files directly into `Library/Inbox`. They are captured automatically
  while the app runs, or you can choose **Processing → Scan Inbox**.
  - Subfolders, links and unsupported formats are reported, not silently traversed.
  - Files are hashed, fsynced, verified and registered before anything else happens to them.
  - The Inbox monitor captures a file once two looks in a row see it unchanged.
- **Year/month folders.** Category folders are organized by the document's own date, for example
  `Receipts/2026/09/2026-09-22__Cafe__Receipts__….png`.
  - The date is the ledger record's: purchase date for receipts, period end for statements, issue date otherwise, or
    the cited date the document was filed with.
  - `Inbox` and `Unfiled` stay flat. A document with no known date stays at the top of its category until a date is
    known.
  - A move that empties a month or year folder removes that folder.
  - At startup every file, including older versions' copies, is checked and moved into its month.
- **Automatic filing.** After extraction, a document with a cited classification and an unambiguous merchant or issuer
  and date is filed. A recognized bill files to Bills even without an issuer or date. Other missing or unknown
  identities go to Unfiled. No confidence threshold is invented.
- **Manual filing.** **Move** moves the app-owned library file. A manual choice takes precedence over automatic filing
  for that exact captured version, including after reprocessing. Changed content needs a fresh choice.
- **File names.** Trusted code picks an allow-listed folder and generates the name from validated dates, a
  conservative merchant or issuer label, a content-hash suffix and the document id.
  - The extension is kept. Original file names and account references are never embedded.
  - Digits are removed from model-derived labels so account numbers can't leak through merchant text.
  - A deterministic full-hash fallback handles name collisions without overwriting anything.
- **Evidence never changes.** Library copies don't share an inode (no hard links) with the immutable blobs, so editing
  a managed copy can't change the evidence.
  - An edited managed file blocks movement rather than being overwritten. Rescan it through Inbox, or restore the
    expected copy.
  - A file that changes while it is still in the Inbox creates a new captured version, and the earlier bytes stay in
    the evidence store.
  - **A file dropped in under a name an earlier, already filed file used is a new document**, never that document's
    next version: banks name every download alike (`document.pdf`). The filed document gives up the Inbox path it no
    longer holds (`Store.publish`, `RELEASED_PATH`). The same bytes as one of those filed documents dropped again are
    that document, unchanged, and their Inbox copy is consumed. A family delivery follows the same rule
    (specs/inbox-document-identity FR-01 – FR-05).
  - **Only an edit to a file still in the Inbox is a version.** A file filed or archived out of the Inbox never gets
    a next version under its old name; a different file under that name is a new document.
- **Documents merged before that are split once, by an upgrade (migration 080).** Before capture changed, each
  download called `document.pdf` became the next version of the first one. The upgrade gives every merged-in file a
  document of its own; edits made in the Inbox before filing stay versions of their document.
  - **The earliest file keeps the document id**, so links and bookmarks to the old id still open it.
  - **Every record follows its file**: the reading, statement, receipt or pay stub record, rows and their evidence,
    filings, folder choices, history and duplicate links move with the version they were made from. Nothing is
    deleted, and blobs and Library files keep their bytes.
  - **Trash is kept on every piece.** A merged document in Trash leaves each split document in Trash.
  - **A failed upgrade leaves the library as it was**, with a recovery message. Opening the library again after it
    has been upgraded changes nothing.
  - **The Library copies are renamed to their own id.** A copy named `…__d<n>` keeps `n` from the merged document,
    so on the next start each split copy is renamed to its own document id, durably like any move. The rename never
    overwrites: a file already at the new name blocks it and both stay.
  - To see what an upgrade would split or did, run `scripts/document_splits.py`
    ([development](development.md#database-checks)).
- **Durable organization.** Every move records an intent first (version hash, source path, target, action, reason).
  - On Windows, a non-overwriting rename is used for existing managed files.
  - New copies are staged, flushed, hash-verified and published atomically.
  - The database records the final path only after verification.
  - Startup retries pending or blocked intents. Repeated scans and recovery never create duplicate copies.

### Watched folders

Besides Inbox, you can register folders outside the library on **Processing → Watched folders** (`sources` table,
migration 053). Code: `Store.create_job(root)`, `Scanner.run(job, root, recursive)`, `Manager.check_sources`.

- **Copied, never changed.** Files are copied, never moved, renamed or deleted, so the folder is left exactly as it was.
- **Subfolders** are read when "Include subfolders" is on.
- **Other file types** are listed but don't make the scan partial.
- **Missing files.** A file that disappears from a watched folder is marked missing, and its library copy stays.
- **When it looks.** The `inbox-monitor` thread looks at each enabled folder every 10 ticks (about 30 seconds), using
  the same two-matching-looks rule as Inbox. It also rescans every folder once after the app starts and every
  `rescan_hours` (a profile preference, default 6). That rescan is the source of truth.

### Duplicate links

`occurrence_links` records two documents found to be the same, without merging anything:
- `same_bytes`: identical bytes at two paths, for example a file in Downloads that was also dropped in Inbox. It is
  recorded at capture, and the two share one blob and one reading.
- `same_record`: you verify a receipt matched to a charge whose transaction came from another document (a statement
  or CSV export). Rejecting the match rejects the link.

The document page lists every link under "Also found". Different files describing the same purchase are handled by
transaction fingerprints and reconciliation ([money](money.md#what-counts)).

### Browsing the library

The Documents page lists All documents, Inbox, Unfiled and Trash, plus the folders. Counts and paging cover the whole
library, not just the visible page.

- **Row names.** Each row is named **Merchant - Location - Description**, for example "Target - Main St W -
  Snacks/Office".
  - The merchant is the seller printed on the receipt, or inferred from a house brand or the file's name
    ([Merchant from the file name](#merchant-from-the-file-name)) and flagged for you to confirm.
  - The location is the store's street name (no building number, city or postal code), or Online for delivery
    orders. It is left out when no street is printed.
  - The description is one or two words for what was bought.
  - **Edit description…** replaces the description. **Edit details** on the document page corrects the merchant,
    location and date.
  - A file holding several receipts is titled "First merchant + N more" (see
    [Several receipts in one file](#several-receipts-in-one-file)).
  - A bank or card statement is named by its account: the institution and the account's last four, such as
    "Chase 3456", followed by your own description if you set one. The model's description isn't used.
- **Row details.** Under the name: the file name (as the library names it now: the organized copy's name once the
  file is filed in a folder, else the name it was added with; an Unfiled copy's `Document__…` name isn't shown, and a file still in the Inbox keeps its own name), type, the document's own date, amount, and one state such as Not
  read yet, Needs review or Recorded. Hover the state for per-step detail.
- **Row actions.** Each row offers one next step (Read, Record, Import transactions or Restore) and a **More actions**
  menu with Versions, Move and Delete. Select rows to read, record, move, delete or combine several at once.
  **Record selected** reads any unread selections, then records them sequentially in one model job. Read alone
  leaves documents in Inbox. Successful extraction without a ledger publication shows **Filed — not tracked**,
  with no Record action and no inclusion in Ready to record.
- **Live counts.** A persistent `library_version` in settings changes on captures, filing and reading/recording
  updates. The poll refreshes sidebar counts and the list even when work finishes between polls.
- **Read under a filter.** Under Inbox → Not read yet, a just-read row remains visible until manual refresh or a
  filter change. A toast explains that it is ready to record and still in Inbox.
- **Filters.** Filter by state or document date. Sort by date, name, recently added or path. Receipts show their
  reconciliation status ("Matched to a charge", "Match proposed", "Several possible charges", "No matching charge
  yet"). Unfiled documents show why they are unfiled. On the redesigned screen (Records v2, [ui](ui.md#pages)) the
  folder, filters, sort and page are kept in the URL, and a strip above the list counts what is waiting with **Read
  all**.
- **Virtual folders.** A manual folder choice is a fixed folder identifier; it never becomes an operating-system path,
  a shell command or a file name.

### Trash

- **Delete** asks for confirmation, naming the document. **Delete to Trash** removes it from active views and future
  reading batches, but keeps the originals, the reading history and the file on disk.
- Trash offers **Restore** and **Empty trash…**. Empty trash permanently removes every trashed document in that
  section (Documents, or Receipts & statements) after confirmation: managed copies, preserved versions, readings,
  text-index passages and ledger records. The other section's Trash is left alone.
  - Evidence still used by other documents is kept. External originals and backups are untouched.
  - Edited managed files block deletion, so the edits can be saved first.
  - Running background work must finish first. Interrupted removal is retried at restart or on the next Empty trash.
- Moving a document to Trash also deletes its donation checks, whether built from your review or made by hand, with their
  page images, and those of any later page grouped under it. Restore doesn't bring them back; Empty trash removes any left
  ([evals](evals.md#donating-from-the-document-page)). A folder of page images that no check has is removed when the library opens.
- A rescan never brings back a trashed entry. Restoring keeps a manual folder choice if the source hash still matches.
- The model can't delete or restore anything. Moves, deletes and restores are recorded in `library_events`.

### Schema upgrades and recovering from a failed one

Each script in `library/migrations/` runs in its own transaction and records its number in `PRAGMA user_version`. How
to write one is in [development](development.md#adding-a-migration). Before upgrading, the app:
1. runs `PRAGMA quick_check`, and never upgrades a database that fails it;
2. saves a complete copy, `inventory.before-v<latest>.sqlite3`, beside the database. An existing copy is kept, because
   it may predate an earlier upgrade that was interrupted; it is replaced only if it is unreadable.

After a successful upgrade, the two newest copies are kept. These copies are for upgrade recovery, not backups (use
**Settings → Backup & restore** for backups).

If a step fails, the app still starts. The alert names the step that stopped and the pre-upgrade copy
(`storage.MigrationError`), and the log records the step and the error class. Every earlier step stays applied, the
failed step is rolled back, and the next start tries again from there. To recover:
1. Close the app.
2. Leave the library folder and its `inventory.before-v…` copy unchanged.
3. Either update Home Manager to a version with the fix and start it again, or restore a backup into a new folder
   (**Settings → Backup & restore**).

Don't delete the pre-upgrade copy until the library opens normally.

## Reading documents

**Read newly scanned images automatically** (Settings → Local models) reads each new capture. **Processing → Read all
documents** reads existing captures, and **Read selected** in Documents reads only the chosen ones. Identical bytes
share one reading. Missing model settings don't stop capture, but reading needs a configured model.

A version can have several readings (Read again, or a newer reader). The document page opens the reading that was
recorded last, so a later reading nobody recorded never hides the record; with none recorded it opens the newest.
Its Saved readings list (History tab) marks each recorded one, and choosing another reading shows that reading's record or Record it.

Every reading, from any reader, keeps the same evidence:
- the input hash, reader and model versions, and status;
- line or cell references, so every later value can cite its source;
- `succeeded` means the declared scope was read, not that the reading is correct;
- `partial` lists what was left out;
- an empty result says whether the content was empty, unreadable, unsupported or failed. Nothing is truncated
  silently.

**Reading stages.** Behind that evidence every reading is a chain of named, versioned stages, and nothing a user sees
or any saved record changed when they were built (the output of every synthetic generator and eval case is
byte-identical):
- **Text PDF page:** PDF extraction → converter → shared page → table engine → handoff → reasoning.
- **Photo, scanned PDF page or image-group page:** image reader → format parser → shared page → table engine → handoff →
  reasoning. On a photo the table engine stage reads "not run" with the reason `no_positions`: the app reads photos with
  `v7-lines`, which gives no boxes, so amounts on a photo still come from the reasoning model as before.

- **The shared page** (`documents/shared_page.py`, `SHARED_PAGE_VERSION` 1). One small type that every reader of a page
  leaves behind, so the engines, the handoff, the source viewer, search and the finance table layers read one shape and
  never a reader's own model. It holds the page's lines (the saved ids and indent), text pieces with boxes when the reader
  gave them, positioned lines and blocks, grids (tables, each tagged with who found it: `pdf_text`, `vision_model` or
  `text_separators`), the coordinate system with the map to the saved preview, a position review, and an engine
  verdict: `eligible`, `no_positions`, `untrusted_positions` or `model_tables_preferred`. It is not `PDFLayout`
  extended: it has no per-character list and no PDF-only coverage word or issue code. Fields are added with a version
  bump when a real reader needs them.
- **Converters** (`documents/page_converters.py`). Pure, versioned steps from a saved reading to the shared page, run
  when a reading is loaded, with no migration and nothing rewritten: `pdf-converter-1` for an embedded-text page and
  `saved-image-converter-1` for every saved image, image-group, OCR and scanned-PDF-page reading. The result is cached
  by the identity of the page's parts. A version string or layout issue code a converter doesn't know raises
  `ConversionError`; a reading is never converted by guessing. Showing such a reading (`GET /api/receipt-runs/{id}`) is
  refused with "This reading can't be shown: stage converter failed for reading …" and extracting from it fails with the
  same message, which holds no page text; the log line names the run, the converter and its version. A defect, not a
  reason to read again.
- **Format parsers** (`documents/format_parsers.py`). `parse_reply` checks a reply's shape exactly as the image reader
  always has, and `FORMAT_PARSERS` turn a reply into a shared page: `v7-lines-parser-1` for the app's format, and
  `spans-parser-1`, `v6-text-parser-1` and `layout-text-parser-1` for the formats only the evals read
  ([evals](evals.md#reading-formats)). The `spans` parser keeps the answered boxes as pieces, in the preserved image's
  coordinates through rotation and scaling, and builds rows with `build_rows`. A reply that doesn't fit raises an error
  whose text holds no part of the reply.
- **The shadow engine** (`documents/shadow_engine.py`). `shadow_engine_rows` runs the two table engines on a shared page
  that has boxes (a `spans` reading) and returns their rows. Nothing in the app calls it; only the evals do. It saves,
  records and shows nothing, and no amount from a photo is ever kept.
- **Handoff.** The reasoning model's lines are a projection of the shared page (`handoff-1`: `{line_id, text, indent}` plus
  available table cells). Source coordinates stay on the shared page for the viewer and the engines. The browser's own
  source viewer (`trace.js`) still reads the saved `PDFLayout` from the API ([open work](open-work.md)).

**Raw replies and the stage record** (`documents/reading_stages.py`). Both live only in the reading's run folder
(`extracted/<run id>/`) and are for code and later evals: nothing shows them on any page or returns them from any API, and
the only functions that read them are `record(store, run_id)` and `raw_replies(store, run_id)`.
- **Raw reply.** The text a vision model answered is written as `raw-reply-page-N[-region-M]-main|rescue.txt` as soon as it
  parses, before `result.json`, one file for each successful attempt (a failed attempt is not kept), so a better parser can
  rebuild the page without another vision call. Embedded-text PDF pages have none. A reply over 1 MiB (UTF-8) is not
  written and its record entry says `missing` with the reason `too_large`; a failed write says `missing` with
  `write_failed` and leaves no `.pending` file. The reading succeeds either way and is unchanged.
- **Stage record.** A reading that publishes gets `stage-record.json` beside them: for each page (and region), each stage's
  name, version and status (`ran`, `eligible` or `not_run` with its reason), and for the image reader the model, prompt
  version, attempt and the raw reply's status, file and size. It holds no reply text. A reading made before this, a run that
  didn't publish and a record that couldn't be built or written have no record (`record` returns none); a failure there is
  logged with the run id and the error's class and never fails the reading.
- **Removal.** A run that fails, is cancelled or times out removes its own replies and record in the same handler that
  sets its status (`ReceiptService.discard`). It removes only those two kinds of file (and their `.pending` leftovers),
  directly inside the run folder. If a removal fails it is logged once and left for the sweep. A crash leaves the run
  `running`; at the next library open `recover()` publishes it or marks it `interrupted` exactly as before and removes
  nothing, so a run it marks `interrupted` that later publishes keeps its replies and record.
- **Active runs and the sweep.** `ReceiptService.run` holds its run id in a set of the runs active in this process, on
  whatever thread runs it, until its handler has finished. When a library opens, after every `recover()`, `reading_stages.sweep`
  removes the replies and record of each `failed`, `cancelled` or `interrupted` run that isn't in that set, and nothing
  else (never a `queued`, `running`, `succeeded` or `partial` run). It is the only place besides a run's own handler that
  removes them, it is safe to run again, and it never stops the library opening: a removal that fails is logged and tried
  again at the next open.
- **Never copied.** Replies and records stay out of backups (which keep only each run's `preview.png`), `.hmshare` files,
  family copies (the database and the originals they cite), and are not in the database, so a restored backup or an
  opened share starts without them (a reading there has no record, and everything else about it is the same). The one
  place a reply leaves the run folder is a donation file, and only for a document the donor blacked nothing out on: the
  file's `raw-replies/` holds the replies, byte for byte, and the manifest's `raw_replies` lists them (they are left out
  when redacted, because the model read the unredacted original). The eval's `--donated-readings` run reads them back. The donation's own export reads them through
  one function here (`donation_replies`), which hands over nothing unless every reply the record lists is present, as
  large as recorded and valid UTF-8; the rest of a donation still comes from `parse_runs.result_json`. The file and its
  download are the only carrier: [donating documents](evals.md#donating-documents). A document in the Trash keeps its run
  folder, replies included, so it can be restored; emptying the Trash removes the folder.
- **Never in text.** Reply text is not in a log line, status, error message, repr, record, API response or model prompt.

### Images (vision transcription)

Code: `documents/receipt_service.py`, `documents/receipt_worker.py`, `models/vision.py`.

- **Lines and reported tables.** The vision model returns `lines`, each `{text, indent}`, and table header/row cells
  with zero-based source line indexes. The app joins the lines' texts with line breaks to make the full text, so line
  ids (`line-N`), `model_text`, search, citations and the Tables view are the same as before. A text with a line break
  inside becomes several lines with the same indent, and the table indexes count the final lines. The app accepts cells
  only when they match exact, ordered substrings of their lines and rectangular header widths. Invalid tables are
  discarded with a review issue while the full text remains available. The model does not choose titles, folders,
  dates, currencies or totals.
- **One line per printed row.** Both prompts say a visual line spans the page: an item and its price, or a label and
  its amount, are one text ("Coffee $14.95", "Total: $52.76"). A list of lines otherwise tempts a model to give the
  price at the right edge an entry of its own, and then no item has a price and no total line has an amount.
- **Indent.** Both prompts (the main one and the one rescue call) ask for each line's indent: 0 for a line at the main
  left edge (centered headings and footers too), 1 for a line printed further right under the line above it (the sides,
  modifiers and notes under a menu item), 2 for deeper. The indent is data beside the text, never leading spaces, so
  quotes, `count_lines`, regexes and table-cell checks see the same text. An indent that isn't a whole number from 0 to
  2, or a line with no `indent` key, is stored as unknown for that line and the reading is kept. An answer in the old
  `{full_text}` shape is invalid and gets the rescue call, which asks for `lines` and no tables. A blank answer fails
  with "Model response was blank." Lines from OCR, embedded PDF text and readings saved before this change have no
  indent (unknown) and behave as before.
- **Reading versions.** Images are read under `receipt-vision-v7-indent`. A new reading is never served from an
  older version's run, so **Read again** on an image read before creates a run under the new one; the old reading
  stays under History.
- **Other reading formats are for the evals.** The app reads every image with the v7 lines above. `v6-text`,
  `layout-text` and `spans` exist in `models/vision.py` only so the evals can compare them
  ([evals](evals.md#reading-formats)). Nothing in a setting, the API or a page selects one, and a reading made under
  another format never reaches your library (the evals read in throwaway ones). Which way the app
  reads is decided later, from those results.
- **Stages.** An image is read in the photo chain ([Reading documents](#reading-documents)): the vision reply is kept in the
  run folder, parsed by `v7-lines-parser-1`, and its engine stage is recorded as not run because the reply has no boxes. The
  lines, ids and tables saved are the ones the reader has always saved.
- **Server requirements.** It needs a server with streaming chat completions, image input and JSON-schema output. The
  app doesn't download or load weights.
- **Codes.** QR codes and barcodes are decoded independently, and their payloads are added as inert text with their
  exact bytes and polygons. Links are never followed.
- **What is kept.** Each result keeps the source hash, dimensions, rotation, preview, full text, line ids, validated
  `vision_tables` version 1, endpoint, model id and prompt version. Each line keeps its indent when it has one. Each
  cell has a stable ID, exact quote and source line ID. These are model reports, not independently located image
  regions; no coordinates or confidence scores are invented.
- **Rotating.** The document page compares the transcription with the preserved image. You can rotate the image and
  create a new reading under **History**.
- **Text view.** Each line is shown indented one step per level (the source viewer sets `data-indent` from the line's
  indent, 1 or 2, and CSS pads it). The text itself is not changed, so copying and Find stay exact. Lines with no
  indent or an unknown one sit at the left edge.
- **Tables view.** The source viewer offers Image, Text and Tables. Tables show copied headings, blank cells, page
  labels and links to the original text lines. Missing or rejected table structures have an explanatory state.
  Saved text with explicit pipe separators and recognizable headings can supply the same validated table view and
  reasoning input without another vision call; it is labeled as reconstructed from text separators. Original text
  and saved parse JSON remain unchanged. Whitespace alone is insufficient to reconstruct columns.
- **Failures.** Blank or invalid output, and interrupted or token-truncated streams, fail without publishing partial
  text or replacing an earlier good reading. `[unreadable]` and `[no visible text]` markers produce partial results
  for you to inspect.
- **Limits.** Image preparation runs in a bounded child process:
  - one PNG/JPEG frame, 24 megapixels, 40,000 pixels per side, 180 seconds, and a 2 GiB Windows worker limit;
  - requests send the whole oriented preview, up to 16 MiB, with 8,192 output tokens and 15 minutes without socket
    activity;
  - outputs are limited to a 64 MiB preview, 4 MiB of JSON and 2 GiB of extraction artifacts in total.
- **Requests.** Requests go only to a validated `http://127.0.0.1:PORT/v1` URL or the shared GPU host on the tailnet.
  They bypass proxies, reject redirects and offer the model no tools.

Workers have resource limits, but they are not an OS security sandbox; see [open work](open-work.md). Synthetic tests
check the plumbing and evidence, not model accuracy.

### PDFs

`documents/pdf_reader.py` reads page by page:
- a page with a usable text layer uses its embedded text;
- `pdf-pages-v3-layout` and newer reads also retain native character indexes, words, geometry, ordered blocks and conservative tables in `page.layout`, before document classification;
- scanned or near-empty pages are transcribed by the vision model, and each line keeps its indent ([Images](#images-vision-transcription));
  embedded-text pages have none. New reads are `pdf-pages-v4-indent`; a `pdf-pages-v3-layout` reading still opens,
  extracts and shows its layout;
- explicit pipe-delimited rows in embedded text are retained as cells when their header and width agree;
- evidence ids are `page-N-line-M`;
- native layout IDs are separate, so existing text citations remain stable; new native and scanned pages both have rendered previews with saved coordinate transforms;
- ambiguous native layout or possible image-only content creates a review issue that prevents automatic record verification;
- no page is silently skipped, and long PDFs are analysed in chunks.
- a read PDF with a transactions table can also be imported as account transactions with no model; see [Transaction imports](#transaction-imports).
- a bank or credit-card statement PDF recorded as a statement takes its transactions from the same table rules, on every page with a text layer; see [Statement rows from the printed columns](#statement-rows-from-the-printed-columns).
- each page goes through the stage chain of [Reading documents](#reading-documents) by how it was read: an embedded-text page through `pdf-converter-1` to the shared page, which the engines, the handoff and search read in place of `page.layout`; a scanned page through the photo chain, with the replies of its vision attempts kept per page (and per region). A page of an old `pdf-pages-v1` or `-v2-tables` reading, which has no layout, converts with no positions and is never read by an engine.

Classification, typed extraction, general reasoning and search now use the same readable native layout. Table headings
are repeated with each extraction chunk. Code copies amounts only from the engines' tables, one engine per kind of
document (statements, pay stubs, bills, receipts and invoices, investment statements), keeping
Current separate from YTD, quantities separate from prices, and debits/credits separate from running balances.
The printed tables the reader itself finds (`pdf_layout.table_grid`, which needs a heading from a word list) decide no value
and are in no prompt: they are kept for citations (their line, table and cell ids, which every saved record resolves
through), for the old statement reader and for PDF import's "not a transactions table" entries. A purchase confirmation's
trades and a tax form's boxes are read from their lines, each amount checked against its cited line and, for a trade,
its quantity × price ± fees, and both always wait for you; no trade or box is dropped for a grid heading outside a word
list. Ambiguous roles and unaccounted rows require review. Nearby non-table pay lines are extracted separately.
Columns may be packed tightly, as payroll sites print This period and YTD: an amount never shares a cell with the
amount or label after it, and a heading that runs into the next ("this period year to date") is split where the
cells below it fall into separate columns (right-aligned amounts may reach past their heading). A label wider than its
heading may run right (and a wide amount left) as long as it stays clear of the neighbouring headings. Text printed in
pieces with wide gaps continues the text cell before it while it ends before the next column's heading begins. Two tables
sharing rows (a payslip's Earnings beside its Deductions) are read as two tables. A section label alone on its row
("Statutory", "Voluntary") stays in its table when amount rows follow it, and needs no record. Rows after a blank
stretch (a section after a blank row, the totals at the foot of a mostly empty box) continue the table above when
they line up with its columns and each prints two amounts or more or is a section label; a details box right above
the heading row isn't part of it. One body row is a table when it prints two amounts or more (a benefits table's Co
Match 401K). Where no table is found (a statement's continued page with no heading, or a page whose Deposits column is
empty), a gutter splits the page into columns only when the right side is more than the amounts of the rows on its
left: amounts that each sit on a row printed to their left stay on that row's line, so the model never has to pair
them back up. A reading saved before this needs **Read again**.

**Tables** shows the tables the engines read on the page for the record shown, for every kind of document, each captioned
`Page N · Table k · Read from the printed columns` with its column roles and guesses. Click a value to highlight its actual
words on the saved page preview. A text page the engines read no table on shows "No table was read from the printed columns
on this page. The extracted text is available in Text.", or the page's vision tables if it has any; a PDF reading saved
before native layout evidence says to **Read again**. The tab no longer shows the reader's printed tables. **Original** opens the
preserved PDF; **Text → Original text order** shows historical text and citations. Rerun ledger extraction for the new amount
mappings. User-reviewed records keep their existing replacement protection; Find from a record still lights the words of a
printed-table row or cell it cites, resolved through the saved layout.

Stacked headers, wrapped cells, rich forms and cross-page table linkage remain follow-up work. Overlapping or damaged
native geometry uses original text with review issues.

Text size is the size each glyph is drawn at: PDFium's reported font size times the scale of the glyph's matrix
(text matrix and graphics state), or the height of the font's loose glyph box when that is more than twice as large
(a scale inside the font, such as a Type 3 font's FontMatrix, which the matrix doesn't include). A bank's statement
sets its font at 0.24 pt and draws it about 10 pt tall, and read at 0.24 pt every gap was a word break, kerning looked
like overlapping text, and no row or table was found. Turned text (a
reference number printed up the margin) still flags the page for review, but it is kept out of the rows: each run is
a line of its own after the page's other text, and only a table it lies across is refused. See the [implementation status and remaining design](../text_extraction_plan.md).
Mixed digital/scanned PDFs, positioned tables, shuffled streams, crop/rotation transforms, compatibility, ledger publication,
search and browser highlights are covered by synthetic tests; live-document accuracy remains to be evaluated.

### Transaction imports

**Import transactions** on a CSV, XLSX or PDF previews and imports account transactions from the preserved copy (CSV and
XLSX: `finance/tabular.py`; PDF: `finance/pdf_import.py`, below). No model is involved. The dialog (`openImport` in
`library.js`) and the API (`POST /api/documents/{id}/transaction-import/preview` and `…/transaction-imports`) are the
same for all three.

**CSV and XLSX**
- **Mapping.** Column mapping is detected or chosen. Date order is inferred only when the whole column is unambiguous.
  The sign convention is explicit, and each rejected row comes with a reason.
- **CSV** is read with the standard `csv` module as strings. Raw values such as `(1,234.56)` and `03/04/2026` are kept
  as they are, along with duplicate headers, empty cells, leading zeros and quoted newlines.
- **XLSX** is read with the standard library's `zipfile` and XML parser, under size and ratio limits.
  - No DOCTYPE processing, no formula evaluation, and no macros or external links.
  - Formula results can't become authoritative without review.
- **Re-importing never duplicates.** Transactions have a source-independent fingerprint (see
  [Typed extraction](#typed-extraction)).

**PDF**

A PDF is imported from its **saved reading** (`finance/pdf_import.py analyze`, an adapter over the table engine, [Statement
rows from the printed columns](#statement-rows-from-the-printed-columns); pure code, nothing decoded in the request). It makes no model or network call, and never touches the Inbox or Library file. A PDF stays a document that
is read and recorded as before: it is not a table file, and `needs_text` and `ready_for_ledger` return the same PDFs
(a PDF the import marked `imported` is still recordable, and still counts as ready for the ledger).
- **What is read.** Only `embedded_text` pages. A scanned page is listed ("Page N is a scanned page; no rows imported.
  Use Record for scanned statements.") and contributes nothing. A PDF read before native layout was saved is blocked
  until **Read again**.
- **Tables and rows.** The engine finds the tables and rows (columns by alignment, with or without headings: Record reads
  the same ones). `analyze` shows each engine table as one table per page: the first page's is listed (page, headings,
  row count) and ticked by default, named after the reader's native table it sits on (`transactions`) or
  `page-N-import-table-M` (`rebuilt`); every later page's is a `continuation` linked to it ("continued from page N",
  `page-N-import-continuation`), however its headings are printed. A row's key is `<table id>:<row>`, unique across pages;
  its row number is the reader's for a native table and counts from 0 for the others (the saved import records keep
  them). Other tables (summaries, fee and daily balance tables, a payment schedule dated outside the printed period ±
  7 days) are listed as "not a transactions table" and give no rows. A balance column is never an amount; the balance
  chain, the printed summary or the headings decide which columns are money in and out.
- **Lines that fit no column.** A printed line with a date and an amount that is no row of any table (an amount
  across two columns, a courtesy line) is not a row and can't be imported: it is an issue with code `unplaced_line`, its
  page and its text, and a pending-transactions row is one too. The counts gain `unplaced` (present when there are any),
  and imported + duplicates + rejected + unplaced + left out = lines seen.
- **The money issues Record raises** are the preview's issues too, and are saved with the import: a balance chain break
  (`balance_chain_break`, with the row as the import numbers it), a printed total the rows don't add up to
  (`total_mismatch`), two chains that don't join (`two_accounts`), signs only the headings or the type give
  (`roles_differ`, `signs_unchecked`, `lead_title_unchecked`) and a row printed twice (`duplicate_row`). One is shown only when every table it is
  about is imported, and none unticks rows.
- **Dates, amounts and signs are exact.** A four-digit year is read as printed. A date without a year (or with a
  two-digit year) takes its year from the **printed statement period**, and waits for the year you choose only when no
  period is printed; the current year is never assumed. The day/month order is the one a day over 12 decides, else the
  one that fits the period, else the one the account's earlier statements decided (`ledger.pdf_state` looks it up by the
  account's last four), and only then a required choice. Amounts go through `core/money.to_minor`. A balance chain or a printed
  summary that fixes the columns decides the sign first; otherwise Debit and Credit columns decide it, and a single
  Amount column takes the row's own marker, its section title, then the chosen account's default (card: positive is
  money out; checking or savings: positive is money in; other types ask), which you can change. The choice is offered whenever any selected
  table has an Amount column, even when another one has Debit and Credit columns. A row whose date or amount does not fit is
  rejected with a reason, never guessed.
- **A number inside the description.** In a row not on a native table, an amount-shaped word that continues the
  description's printed text (joined to the word before it, closer than 1.5 font sizes, in a run that starts in the
  Description column) is description text, not an amount: `09/18 ACCTVERIFY PPD ID 1234567890 0.36` is 0.36 with that
  description, where it used to be rejected. It stays the row's amount only when its whole box lies inside one amount
  column's span (Amount, Debit or Credit; no tolerance) and it is the row's only amount-shaped word centred in an
  amount column (`09/22 LONG DESCRIPTION 12.34`). A Balance column is never an amount column. A joined amount that
  is the row's only amount but crosses its column's edge is rejected with "The amount is printed against the
  description, so it can't be told apart from it." (the row is listed, not lost). An amount printed apart from the
  description inside an amount column is rejected as before. Record rebuilds its rows the same way ([Typed
  extraction](#typed-extraction)). Because this changes what the analyzer finds, `ANALYZER_VERSION` was bumped to 2, and the table engine took it to 3: every PDF
  reading is indexed again at the next start, and the picker shows `indexing: true` until that is done. The reader before
  the engine is kept as `analyze_legacy` for the eval comparison and `finance/statement_rows.py`.
- **Flagged pages.** Rows from a page with a layout issue (other than the harmless `unresolved_columns` on a page whose
  rows are rebuilt) start unticked, with the page's message. Ticked rows import like any other.
- **Account.** The dialog ignores the remembered CSV account. An account is preselected only when exactly one active
  account in the document's currency has its last four printed in the reading ("ending in 4821", `XXXX4821`, `*4821`,
  …) and the dialog says where ("Matched …4821 printed on page 1"). When several accounts print it, the one this same
  file's rows were imported into before is preselected ("…; this file's rows were imported into it before"), so a second
  Add missed transactions shows those rows as already recorded rather than New. Otherwise Import waits for a choice. **New
  account…** prefills the last four and creates the account inside the import request itself, in the same database
  transaction as the rows. A refused or failed import leaves no account. A different currency on the document blocks
  the import; no conversion.
- **Duplicates.** A row already recorded by a CSV/XLSX import, a statement or an earlier PDF import is not inserted
  again, and its evidence is linked. The preview names the source ("Already recorded from import …") and totals money in
  and out for these rows apart from the ticked New ones. A manual entry
  with the same values is replaced, as for CSV. A statement row not yet counted says so.
- **Refusals** name the next step and write nothing: recorded as a receipt, bill, pay stub, tax form or investment
  statement; in Trash; the reading, document or preserved blob changed since the preview; over 20,000 rows or 2,000
  characters in a cell; nothing to import; and a fault in the engine itself ("This PDF's rows couldn't be read from its
  printed columns. Read it again, or use Record."), which is logged with the exception and the reading's id and never any
  text. A PDF recorded as a statement, or not recorded, can be imported.
- **Atomic and recorded.** The account, rows, evidence and the `transaction_imports` record (reading, tables, each
  table's columns in `mappings`, year, sign, ticks and counts, in `mapping_json` and `issues_json` with `kind: "pdf"`)
  are one transaction. It takes the write lock before checking the reading, so a reading saved meanwhile waits for the
  import to finish. Reconciliation runs after. Re-importing the same PDF inserts nothing, reports all duplicates and adds a record.
- **Where a row came from.** Each row's evidence keeps the document, reading, page, table, row and the cell, word or
  line ids. The source badge reads `Imported · <file> page N` (plus `continued from page M`) and links to the page with
  those lines lit ([ui](ui.md#whats-built), "Provenance").

**Entry points.** The picker (Transactions → Import, Accounts → Import an export and each account's own button) lists
CSV and XLSX files and the read PDFs that have a transactions table, labelled **PDF** (a PDF recorded as a statement
included), from
`GET /api/finance/import-candidates` (`indexing: true` while older readings are still being checked). A small
derived index (`pdf_import_index`, migration 072; a library that applied it under its first number, 071, gets bill
kinds' 071 at its next start and keeps its index) holds each reading's table count, printed last fours and currency so
the picker and the library need not analyze readings on every request. It is rebuilt when a reading is saved, at
start for older readings, and when `ANALYZER_VERSION` changes. On a PDF the import is a correction to its recording,
so it is called **Add missed transactions**: it adds the rows the recording left out and changes no recorded row
(those are fixed with Correct). It is offered only once the PDF is **recorded** (as a statement; a PDF recorded as a
receipt, bill or pay stub is refused). Until then its **library row** offers Read or Record and nothing more, and its
**document page** shows **Add missed transactions** turned off beside **Record it**. Once recorded, it
(`doc.pdf_import`, computed by the server) is the row's step (**Add missed**) and the page's primary button when the
reading has a transactions table and exactly one saved account matches by last four and currency; otherwise it is in
More actions and a secondary button on the page. Its dialog is titled **Add transactions the reading missed**. The
picker still opens the same dialog as **Import transactions**, which says **Read this document first** with a
**Read** button for a PDF with no reading, reads it, and shows the preview in the same dialog. A CSV or XLSX row's
step is **Add missed** too, opening the dialog as **Add missed transactions**.

### Several receipts in one file

A file can hold several receipts: a feeder or scan-app PDF with one receipt per page, a flatbed scan or photo with
several receipts on it, or receipts stacked in one tall image. Each one is recorded as its own receipt.

1. **Pieces of paper (reading, no model).** `documents/regions.py` looks for separate pieces of paper on a coarse grid
   of the image (numpy only), inside the bounded reader child. It splits only where the split is plain:
   - On a contrasting background (scanner lid open, a dark table), each separate bright area big enough to be a
     receipt is one region.
   - On a background as light as the paper, only side-by-side receipts with a clear full-height gap are separated.
     Light backgrounds are never cut horizontally.

   Each region is cropped (`region-N.png`, or `page-N-region-M.png` for a scanned PDF page) and transcribed on its own.
   Lines stay numbered across regions, and `regions` in the reading records each region's box and line range. An
   image with one piece of paper reads exactly as before.
   Each region's reply is kept as `raw-reply-page-N-region-M-…` and has its own entry in the stage record.
2. **Receipts in the text (extraction).** The file is classified once. A receipt file may hold several receipts if it
   has more than one page or region, or more than one total line (not a subtotal or total tax). In that case one
   `ReceiptStarts` question, asked chunk by chunk, lists the first line of each receipt. Code then checks the answer:
   - A start within two lines of a page or region break moves to that break.
   - A part with no total, payment or balance line joins its neighbour: a heading joins the receipt after it, and a
     second page joins the receipt before it.
   - If the answer is unusable, the file is split at its page and region breaks.

   Every part is classified before any is read. If one part is not a receipt, the file is read as one document.
   Otherwise each part is read on its own lines and published as receipt segment N (`receipts.segment`,
   `UNIQUE(blob_hash, segment)`, migration 054).

**Reviewing the split.** `document_segments` records each part's first and last line.
- Until you confirm, each receipt carries the note "split from a file holding several" and waits in Review.
- **Confirm split** on the document's page drops the note.
- **Merge with next** or **Split here** (at a line) saves your own split. It takes precedence over the model's on later
  readings, and the file is recorded again.
- A segment that a later reading no longer finds stops counting (it is restored if found again). A receipt you already
  decided keeps your decision, with a note to check the split.

In the library, the file has no single amount, its date is the earliest receipt's, and it is filed under the first
receipt's merchant and date. Code: `ExtractionService.segments`, `split`, `confirm_split`, `set_split`;
`GET/PUT /api/documents/{id}/segments`, `POST …/segments/confirm`. Donating split receipts is not supported yet.

### Several images as one document

A long receipt photographed in parts, or a document scanned one page per image, can be read as one document whose pages
are those images (`documents/grouping.py`, migration 055).

- **Suggested, never automatic.** After each capture, images from the same folder are suggested as a group when their
  names continue one numbered series (`IMG_0012`, `IMG_0013`; `scan (1)`, `scan (2)`; `receipt_p1`, `receipt_p2`) and
  they were saved within two minutes of each other. Suggestions wait in Review under **Images that look like one
  document**, with **Combine** or **Keep separate**. A dismissed suggestion is never made again.
- **Combining directly.** In the library, select 2 to 20 PNG or JPEG images and choose **Combine as pages**. Pages go in
  file-name order.
- **Reading.** A confirmed group is read under its first page, the lead, with parser version `receipt-images-v3-indent`. A group read under `receipt-images-v2-tables` stays readable (it
  is never run again, only published when an interrupted run is recovered).
  - Each page is prepared by its own bounded worker child and transcribed.
  - Each page's vision replies are kept in the lead's run folder as `raw-reply-page-N-…`, with one stage record for the group
    ([Reading documents](#reading-documents)).
  - The result has the PDF's page-aware shape (`pages`, line ids `page-N-line-I`), and each line keeps its indent.
  - `page_hashes` names each page's bytes. `options_json` holds them in order, so reordering creates a new reading.
  - Codes decoded from the pages are not carried into the combined result.
- **Records.** The lead carries the reading and the records. Later pages are hidden from lists and counts, and a later
  page's own receipt stops counting. A later page recorded as another type keeps its record.
- **Changing it.** The document page shows its pages. You can move a page earlier or later (this reads the group
  again), or use **Separate pages** to make each image its own document again.

Code: `Groups.suggest`, `create`, `set_status`, `reorder`; `ReceiptService.run` with `combine_pages`;
`Manager.read_group`. API: `GET/POST /api/document-groups`, `PATCH /api/document-groups/{id}`,
`GET /api/documents/{id}/group`, `GET /api/receipt-runs/{id}/pages/{n}`.

## Typed extraction

Code: `documents/extraction.py`, `finance/ledger.py`.

- **Two steps.** Extraction classifies the document, then extracts only that type's schema (receipt, bank statement,
  credit card statement, bill, pay stub, investment or loan statement, tax form, contract terms…) in bounded chunks with
  task-specific output limits. A failed chunk is corrected on its own.
- **Bills** are read line by line (`BillLine`: description, amount, category, `line_kind`, `line_holder`) with their
  provider, account digits, dates, period, amount due and new charges, and recorded as a receipt with
  `document_kind='bill'` ([money](money.md#bills-and-their-lines)).
- **Deterministic checks:**
  - every citation is an exact quote. How a citation is written is repaired first, never what it says
    (`repair_quotes`): one layer of wrapping quotation marks is dropped; a table cell's id cited as the line becomes
    its row's line; a quote that is in its line once spacing, the " | " cell separators, currency symbols and case
    are ignored (a table row quoted with plain spaces, or "Total 31.20" for a scan's split "T OTAL 31.20") becomes the
    line's exact text there, when found in one place only; and a quote found that way in no part of its cited line but
    in exactly one other line cites that line (a miscounted line id). The error names which way a citation failed: a
    line id that isn't in the lines, or a quote that isn't in its line. When a citation still fails, the one correction
    request shows the model the exact text of each line it misquoted;
  - every amount is printed in its cited line;
  - names appear in their citation;
  - an item's code and quantity drop the transcription's `[unreadable]` marks (`readable_text`), so a mark copied as a
    code is no code, never one that would match other items' products;
  - dates are unambiguous ISO dates;
  - the currency is explicit, or taken from a known account for statements;
  - document arithmetic reconciles: receipt totals, item sums, statement opening and closing balances, pay stubs, and
    a bill's lines against its new charges.
- **Identifying fields that still fail after the correction** (names, dates, currency, account reference, a bill's
  invoice number, bill-to and printed paid/unpaid status) are left missing with a "… was not used" note, whether
  they failed a check or the schema itself (such as a value with an ambiguous status). The record goes to Review
  instead of the whole document failing. Amounts and rows still fail it.
- **Problems** mark the record `needs_review`. A missing currency blocks publication. Records you already reviewed are
  never overwritten. How a second reading replaces the first is in
  [money](money.md#reading-a-statement-or-receipt-again).
- **The finance store** holds accounts (last four digits only), merchants, statements, transactions, receipts and
  items, recurring obligations, evidence links and review history.
  - Money is stored as integer minor units with an ISO currency; database checks reject floats.
  - Review states are `proposed`, `needs_review`, `verified` and `rejected`.
- **Transaction fingerprint.** A transaction's fingerprint is source-independent: account, date, amount, currency, and
  ordinal among equal entries. So a CSV row and the same statement row are one transaction, while two equal purchases
  on one day stay distinct.
- **Reconciliation** runs after each import and extraction, or from **Reconcile now**. It matches:
  - receipts to transactions, by exact amount, posting window and merchant, and bills to their payments;
  - pay stubs to their deposits;
  - transfers and card payments between owned accounts, which are excluded from spending;
  - refunds to their purchases;
  - recurring payments.

  Scores are integer rule points, not probabilities. Several plausible matches create an open question and no link.
  Rejected links are never proposed again.

### Counted automatically or reviewed

An extracted record counts in your finances automatically ("Checked automatically") when every deterministic check
passes:
- its required fields are present (for a receipt: merchant, date and total);
- at least one arithmetic cross-check ran and agreed (subtotal, tax and tip equal the total, or items equal the
  subtotal; statement balances reconcile);
- nothing was ambiguous or dropped;
- the decision model doubted nothing.

Anything else goes to Needs review, with the reasons listed. Correcting a field with **Edit details** clears the
reasons about that field; when none remain, the record passes. Only your own decisions stop a later extraction from
rewriting a record.

### Receipt kinds

Code: `documents/extraction.py` (`receipt_kind`, `RECEIPT_FORMS`, `receipt_details`), `documents/dining_total.py`,
`finance/ledger.py`, `app/manager.py` `change_kind`. Specs: `specs/document-forms`, `specs/dining-receipt-indent`.

- **Four kinds.** `fuel`, `dining`, `grocery` or `general`. The kind isn't shown on the document page; it is decided
  from three signals (`receipt_kind`), and each receipt of a file split into several gets its own kind:
  - **The model's proposal.** The classifier proposes a kind, citing the lines that show it (no extra model call). It
    is usable only when it is one of the four and every citation is an exact quote of its line. A null or `general`
    proposal is no signal.
  - **What the receipt prints** (`printed_kind_of`, `KIND_CLUES`). Weighted patterns: fuel has volume at a price
    (`10.312 GAL @`, 2), a price per gallon or litre, a pump number and a grade (1 each); dining has a tip or gratuity
    line (2), a server, a table number and guests (1 each); grocery has weight pricing (`lb @`, `/kg`, 2), a bag fee,
    a bottle deposit or CRV, and EBT or SNAP (1 each). Each pattern counts once. The printed kind is the top score
    when it is at least 2 and beats every other kind's.
  - **This merchant's kind** (`Ledger.remembered_kind`). The kind of the merchant's receipts you settled, by
    merchant key: confirmed by you, or kind changed by you. None when they don't all agree.

  With no usable proposal, a printed kind on two clues or more (a score of 3) is used, else the merchant's kind,
  else `general`, with no note. A usable proposal is used unless the printed kind contradicts it: then the printed
  kind wins, or the proposal when the merchant's kind sides with it, with the note "Receipt kind: the reading
  proposed …, but its printed lines look like …" and the receipt in Review. An unusable proposal the printed kind
  agrees with is used with no note. Otherwise it is read as the printed kind, the merchant's kind or `general`, with
  the note "Receipt kind: … was not used" and the receipt in Review.
- **Each kind has its own form**: the receipt summary plus its printed fields, each optional and never filled in.
  - fuel: volume and its unit (gallon or litre), price per unit, grade, pump number, fuel amount. The fuel sale is one
    item, in `transportation`; a row that cites only the pump line is left out, with a note. Check: volume × price,
    rounded half-up to the cent, equals the fuel amount within a cent (skipped when the unit isn't printed).
  - dining: the included gratuity's words and amount, party size, server, table. The check is subtotal + tax + tip +
    included gratuity = total. A blank tip line stays missing, never 0. The total and the tip are decided by code from
    the printed lines (`dining_total.decide`, run when the reading is recorded; the model proposes, the code decides):
    - **The charged total.** A **pre-tip amount** is a printed Total or Grand Total line (never Subtotal, Total Tax,
      Total Item Count or Total Savings) or a printed Bill, Amount due or Balance due line. Only these labels count: a
      card terminal's "Amount: $52.76" is never one. A **post-tip total** is a printed total line larger than the
      nearest pre-tip amount before it, in reading order. The latest one is the receipt's total, cited to its whole
      line, whether or not a tip line is printed (a receipt printing Bill $52.76 and then Total $61.55 counts $61.55).
      With one printed total, or a later total equal to the pre-tip amount, the total is read as before. When an
      earlier pre-tip amount disagrees with the nearest, the total still follows the rule, but no tip is worked out,
      with the issue "The receipt prints different amounts before the tip ($52.76 and $50.00), so the tip wasn't
      worked out." (the earlier amount first).
    - **The tip.** A printed tip is kept. When the post-tip total and the pre-tip amounts agree, a tip line is printed
      and the tip is missing or unusable (blank, unreadable, cited only to a suggested-tip table, or failing its
      checks), the tip is **worked out** as the post-tip total less the nearest pre-tip amount. It is stored, marked
      worked out and citing both lines; the footer's Tip row shows "Worked out: Total $61.55 − Bill $52.76" and the
      dining check's trace names both lines ("Tip (worked out)"). It passes into the subtotal + tax + tip = total check
      like a printed one, and the receipt always goes to Review with "Tip $8.79 was worked out from Total $61.55 less
      Bill $52.76, not printed; check it." A printed tip that, with the bill, doesn't make the total adds "Tip ($X) and
      the bill ($Y) don't make the total ($Z)." With no tip line printed the tip stays missing, never invented; the
      gap is the footer's "Not matched to an item". A tip the reading took that is not less than the total (a "Tip: $"
      line read with the total under it) is never used: it would leave nothing for the items. It is missing, with "The tip
      the reading took ($X) is not less than the total ($Y), so it was not used."
    - **Suggested-tip table.** A block of lines offering tip percentages ("18.00% of sale: $8.79 Total $61.55"), with or
      without a "Suggested Tip" or "Tip Guide" heading, is never the source of the total or the tip. A total or tip the
      model cited only to such lines is not used, with the note "The total the reading took from the suggested-tip
      table was not used." (or "tip"). The model is not asked again: a rejected total becomes the post-tip total when
      there is one, else the nearest pre-tip amount printed before the table, else it is missing; a rejected tip is
      missing, so it may be worked out.
    - **Correcting.** **Correct…** on Tip or Total works as always: a corrected tip replaces the worked-out one and its
      marker, its Review reason goes (it starts with "Tip", like every issue the correction clears), the checks are not
      re-run, and later readings keep your correction. A difference over a cent shows the footer's "Doesn't add up".
    - **Receipts read before this** keep their total, tip and splits until read again. **Extract again** (extraction
      version `typed-extraction-v57-dining-indent`) applies the rules; no migration rewrites a receipt.
  - grocery: per item, weight, unit and price per weight; a line sold as several units checks count × unit price
    against its line total. Deposits, bag fees and member savings are rows of their own; the savings total is kept.
  - general: today's form.
  - Every kind: tenders (gift card, including a shop or cash card, EBT, card, cash) are kept with their amounts and last
    four digits only, never as items (`extraction.receipt_tenders`), and the total is the printed sale total before any
    of them is taken off. A gift card lowers what the receipt counts ([money](money.md#gift-cards)). Until extraction
    version `typed-extraction-v58-tenders-every-receipt` only a grocery receipt read them; a receipt read before keeps
    its reading until **Extract again**.
- **Lines printed under an item.** Each line the extraction model gets carries its `indent` beside `line_id` and `text`
  when it is known; a reading without indent sends today's payload. Every receipt form's row instruction says a line
  indented under an item with no price of its own belongs to that item (cited with it) and is never an item; a priced
  indented line keeps the old rules (a count line belongs to its item, any other priced line is its own row). The code
  backs this up on receipts only: a row whose cited lines all have a known indent of 1 or more, none printing an amount,
  with a kept row before it, is dropped, its lines join the previous item's citation, and each drop adds a note ("“Fresh
  Berry Pancakes” is printed under “Georgia Peach Stack” with no price of its own, so it was kept with that item, not
  as an item."; at most three, then "and N more"). A line whose indent is unknown is never dropped, and bills and other
  kinds are unaffected.
- **Stored** in `receipts.receipt_kind` and `details_json` (one entry per kind read, so an undo of a kind change brings
  the earlier kind's details back), and `receipt_items.details_json` (migration 070). A worked-out tip is marked in
  `receipts.tip_worked_out_json` (migration 081: the two lines' amounts), and a kind change keeps the items'
  categories it needs for Undo in `record_corrections.item_categories_json`. Decimals that aren't money keep
  their printed text; amounts are integer minor units. Receipts read before migration 070 have no kind until read again.
- **Changing the kind** (the document page's **Correct…** form, `PATCH /api/receipts/{id}/kind`) reads that receipt again from its saved
  transcription with the new kind's form, never the image. The change is a correction with Undo, written with the
  reading, and later readings keep it. It is refused (409) while any reading of the same file is queued or running.
  On a receipt you reviewed, the amounts, items and review state stay; the new details wait as a proposal until
  **Apply details** (`POST /api/receipts/{id}/details/apply`), itself a correction with Undo that changes no amount.
- **Details that can't be read.** If the kind's new fields fail their checks after the one correction request, the
  receipt is published with today's fields and rows only, and the note "Document details could not be read". The same
  holds for the new pay stub and statement fields.

### Counts on their own line

Code: `documents/extraction.py` (`COUNT_LINE`, `count_lines`, called from `normalize` after the items).

Many receipts print an item's count and price each on the line under it (`211180042 LILIFE VEGET BF $37.71`, then
`9 @ $4.19 ea`). The instructions for every receipt form tell the model that such a line belongs to the item above,
with its count as quantity and its price each as unit_price, citing both lines, and is never an item of its own.
When the model still reads the item without a count, `count_lines` looks at the lines the item cites and, if no other
item cites it, the next printed line. A line holding only a count and a price each (`9 @ $4.19 ea`, `2 @ 1.50`,
`3 x 0.99 EA`) gives the item its quantity and unit price only when count × price, rounded half-up, makes its printed
line total within a cent; the line is added to the item's citation and it counts as a cross check. Otherwise nothing
changes, and the table shows Qty 1 as before. Bills are not read this way.

### Repeated item lines

Code: `documents/extraction.py` (`repeated_rows`, called in `extract` after the item rows, before the purchase description).

A receipt can print the same item twice, each its own line with its own price (two `POWER CLIPS W/GRIP 3PK` at 1.25).
The instructions say repeated identical rows are separate entries, but a model can still list such a row once,
especially when a scan reads each printed cell on a line of its own. The receipt then lacks an item, and its total
shows up under "Not matched to an item". On a receipt the item engine didn't read (a scan, or a PDF that holds only an
image), each row's block is its lines from the first it cites to the last. Another block printing the same text line for
line is the row again, and is added as its own item, citing that block, in printed order, when:
- the row is a priced item: its line total, other than zero, is printed in its lines, and its first line names it
  (`names_item`). The name is read as the item engine reads a label: the words before the line's last amount
  (`line_label`), as tax marks and units print after the price, so `3 MUSKETEERS 2.00` and `1.5L WATER 2.00` keep
  their numbers. The line names the item when the description's words printed in that label hold more than half the
  description's letters. A description word is printed there when it is a label word (`TEA 2.00` for Tea), is inside
  one of four letters or more (`MILKGAL` for Milk), is shortened to one of three letters or more with the same first
  letter and its letters in order (`WHL` for Whole, `MLK` for Milk, `BNLS` for Boneless), or is one of several words
  whose initials are one (`GV` for Great Value). As any short word could be a tax mark the receipt doesn't declare, a
  shortened word or initials count only beside a description word printed as it is, or a second supporting word:
  `GV MLK 3.49` names Great Value Milk and `GV EGGS 2.99` Great Value Eggs, while `MLK 3.49`, `BEF 4.29` and `BF NT
  4.29` alone name nothing. A line whose words aren't the description's names nothing either: `QTY 1 PRICE 1.25` or
  `GROCERY 1.25` for Apple, or `GV WHL MILK 3.49` for a row the model called "Dairy". Letters are counted, never
  digits, and a size or pack count (digits and a unit or pack word: `1000ML`, `12OZ`, `3PK`) is no part of the
  name, so `1000ML 3.49` doesn't name Milk 1000ML, while a name joining digits to other letters (`7UP`) is one.

  A line that only prints a price names nothing: `1.25 T`, `1.25 ea`, `€1.25 each`, a whole-number price (`601 each`
  in yen) or a mark before the price (`BF 4.29` is 2 of RUFFLES BF's 9 letters, and doesn't name Beef). A
  one-letter word (the T of T-SHIRT) never counts.
  - The receipt's marks (`receipt_marks`) are only the sure ones: its tax lines' and legend's codes, its rows' codes,
    and a mark after a decimal amount (`1.25T`). A word printed before a price is never taken for a mark, as it may
    end a name (`GREEN TEA 4.00`). A product code of four or more digits opening a line is part of the label.
  - A line the item engine reads as a summary amount, payment or reference price names no item (`anchor_kind`,
    `reference_line` in `documents/item_tables.py`): `SUBTOTAL 1.25`, `GST 5% 0.35`, `SALES 7.75% TAX 0.35`, `T = GA TAX
    7.75000 on $12.99 1.01`, `VISA ****4821`, `Regular Price 1.25`, while `TOTAL GREENS 3.00` is a product. A fee or money off (`BAG FEE
    0.10`) is a summary line only below the subtotal, so above it, it is an item like any other.
  - An unpriced side line ("No Allergies") is never copied;
- none of the block's lines is cited by another row or by a summary field, and each citation's quote is printed in its
  new line (spacing aside);
- it is printed above the first line citing the subtotal, tax, tip or total, and above the first printed subtotal, tax,
  tip or total line, cited or not (its amount on the line, or alone on the next line, as a scan splits it; a TOTAL
  column heading over the items is neither). A receipt with no cited summary amount has no boundary, so nothing is
  added there (a customer copy printed below the total is never read as more items).

The record gets the note "“POWER CLIPS W/GRIP 3PK” is printed again with the same amount, and the reading listed it
once; it was added as a second item. Check it." Two rows citing the very same lines, where the block is printed again
and nothing cites the copy, are split the same way: the second row cites the copy. That changes no item or amount, so it
adds no note. A receipt the item engine read
needs none of this, because the engine adds a printed row that no row took ([Receipt and invoice lines from the printed
columns](#receipt-and-invoice-lines-from-the-printed-columns)).

### Merchant from the file name

Code: `documents/extraction.py` (`file_seller`, `ExtractionService.seller_from_file`, called from `publish`).

A snippet of an online order often prints no seller at all, while the file is named for it (`walmart.com order.png`).
When a receipt's text gives no merchant (not the summary, the classifier or the seller question), the name the file was
dropped in with (`occurrences.relative_path`, which keeps it after the file is organized) is read:
- a web address in it names its site: `walmart.com` is Walmart, `best-buy.com` is Best Buy, or the merchant already in
  the ledger that spells it (`homedepot.com` is The Home Depot);
- otherwise words of the name that spell a merchant already in the ledger (`Target_receipt.jpg` is Target).

Words such as receipt, order, screenshot, scan and IMG never name a seller, and a name with neither gives none. The
receipt goes to review with "Merchant Walmart was taken from the file name “walmart.com order.png”, not printed; confirm
it with Edit details." A merchant found in the text always wins over the file name.

### Tax codes on receipts

Code: `documents/extraction.py` (`Item.tax_code`, `TaxLine`, `TaxCodeMeaning`, `TAXED_RULE`, `tax_codes`, `unmarked_item`),
`finance/ledger.py` (`publish_receipt`). Spec: `specs/receipt-tax-codes`. What is done with them is in
[money](money.md#tax-codes-and-tax-lines).

- **What is read.** Each receipt item also gets `tax_code`, the code printed beside its price exactly as printed (BF,
  T, A, N), or none. Every receipt form (general and the fuel, dining and grocery kinds, not bills) also gets
  `tax_lines`, each printed per-code line with its code, rate, taxable amount and amount ("T = GA TAX 7.75000 on $12.99
  $1.01"), and `tax_legend`, each printed meaning of a code ("T = TAXABLE", "N = NON-TAXABLE"). All are optional, and
  every one cites its line. The instructions say that a tax line is one that prints the tax for one code, never a single
  TAX line, a total or a line with no code, and that a food-stamp, EBT or SNAP meaning is never a legend entry.
- **The item's `taxed` answer** (`TAXED_RULE`, in the instructions and in the schema the model is given): true or
  false only when the receipt says what the item's code means, a legend or a tax line printed for its code. A
  food-stamp or EBT mark such as F or E never means untaxed on its own. Otherwise the answer is null.
- **Checks** (`tax_codes`, in `normalize` after the items):
  - an item's code is kept only when it is printed as its own mark in a line the item cites ("4.29B" is a B mark. The T
    of "WATER FILTER" isn't a T mark). When the model gives no code, or one not printed there, the code printed as its own
    mark just before or after the price ending a line the item cites is used instead ("BF" in "RUFFLES BF $4.29", "X" in
    "MILK 3.49 X", `code_beside_price`). It must hold one of the codes the receipt's tax lines or legend print, the item's
    lines must agree on it, and units (LB, EA, OZ…) and count lines ("10 @ $4.19 ea") are never read as codes. Otherwise
    the issue is "Item n tax code was not printed where it was cited and was left out.";
  - an item amount copied with its mark joined or beside it ("1.25T", "4.29 BF", which the instructions ask to copy as
    printed) is read as the amount alone, and the mark is the item's code when the model gave none (`without_mark`,
    `unmarked_item`). The code is then checked as above. A currency code ("25.00 USD"), a unit ("3.49 EA") or a credit or
    debit mark ("12.00CR") is never taken off. Before this, such an amount failed to read, so the item had no line total
    and all of the receipt went under "Not matched to an item";
  - a tax line needs a code printed in its citation, else "Tax line n code was not printed where it was cited, so the tax
    lines were not used." and none are kept. Its rate, taxable amount and amount are each kept only when printed in a
    citation, else "Tax line n amount was not printed where it was cited and was left out." (an amount left out leaves the
    line with none);
  - a legend entry needs its code printed in its citation, and is ignored when its quote names food stamps, EBT or SNAP.
- **What the record gets.** `tax_source` (`tax_lines`, `legend` or `printed`) and, with tax lines, the `taxed` flag of
  every item worked out from them, ignoring the model's. A receipt that prints its tax lines but no tax total (the
  model's tax is missing) gets their sum as its tax, when every line's amount was read. With a legend, the `taxed` flag
  follows the legend. The rules are in [money](money.md#tax-codes-and-tax-lines).
- **A tax or subtotal the model didn't read** (`unprinted_amounts`). With no subtotal printed, the item lines stand for
  it. When the model leaves the tax out (often by putting a single TAX line among the tax lines, with no code, where it
  isn't used), yet the total is more than the subtotal (less discounts, plus tip), the gap is the tax if a transcribed
  line naming tax ends with exactly that amount: "TAX 0.73" on a 19.39 subtotal and a 20.12 total, or "B = GA TAX 3.
  75000 on $13.77 $0.52" under a 13.77 item and a 14.29 total with no subtotal printed. That line is added to the
  receipt's citations. A subtotal that isn't printed is the total less tax and tip (plus an order-wide discount), and the
  item lines are checked against it: "Item line totals (13.77 USD) do not equal the subtotal worked out from the total
  less tax (14.47 USD)." sends the receipt to review. With no tax read, it is the item lines when they make the total. A
  check of a value worked out here counts only when the tax was read (the item lines and the read tax making the printed
  total), so with a worked-out tax the receipt is verified only when its item lines add up to a printed subtotal or
  another check holds. With no such line the issue is "Tax was not read, but the total is 2.82 USD away from the
  subtotal; check the tax with Edit details." ("from the item lines" with no subtotal printed) and the receipt goes to
  review, never verified with its tax left out. A dining receipt with a gratuity is left as read. The instructions also
  say that a single TAX line is the summary's tax.
- **Rates split by the scan.** A rate the transcription printed with a space after its point ("3. 75000") is read as
  3.75000, not 3.
- **Stored** in `receipt_items.tax_code`, `receipt_tax_lines` and `receipts.tax_source` (migration 075), written with the
  reading like the other read fields. A reading that fails before publishing changes none of them.
- **Details that can't be read.** If the new fields fail their checks after the one correction request, the receipt is
  published with today's fields and rows only, as for the kinds' details: no codes or tax lines, `tax_source`
  `printed`, and the model's `taxed` answers.
- **Run reuse.** Tax codes came with `typed-extraction-v33-tax-codes` (later `typed-extraction-v39-receipt-printed-signs`, which
  added the missing tax and subtotal and the printed signs; then `typed-extraction-v40-statement-fixes`, which stopped an
  example account number in the instruction from being copied and told card statements from bank ones; then
  `typed-extraction-v41-closing-date-period`, which dates a statement's rows from its closing date alone; then
  `typed-extraction-v42-short-year-period`, which reads a period printed with two-digit years; then
  `typed-extraction-v43-zero-lines`, which leaves out lines printing only zero amounts; then
  `typed-extraction-v44-two-digit-years`, which reads dates printed with two-digit years; then
  `typed-extraction-v45-printed-labels`, which reads a card's minimum payment and due date from their labels; now
  `typed-extraction-v46-rates-and-codes`, which leaves out rate rows and stops flagging period and barcode lines), so a receipt read by an earlier version is read again when it is next extracted.
- **Measured** by the `receipt_tax_codes` eval, on synthetic receipts ([evals](evals.md)).

### Bill kinds

Code: `documents/extraction.py` (`bill_kind`, `BILL_KINDS`, `BILL_FORMS`, `RENT_ROWS`, `bill_dates`, `bill_lines`),
`finance/ledger.py` (`bill_summary`), `app/manager.py` `change_kind`. Spec: `specs/bill-kinds`. What a rent bill reads
and how it counts: [money](money.md#bills-and-their-lines). A text-PDF bill's amounts come from its printed columns
([below](#bill-lines-from-the-printed-columns)), and a file of several bills is one bill each ([below](#several-bills-in-one-file)).

- **Two kinds.** The classifier also proposes a bill's kind, citing the lines that show it (a heading or line naming
  rent, a resident or a lease charge): `rent` or `general` (no extra model call). An uncited, mis-cited or unlisted
  proposal is read as `general`, with the note "Bill kind: … was not used" and the bill in Review; no proposal is
  `general` with no note. An invoice is always `general`.
- **Each kind has its own form.** `rent` is the bill summary plus previous balance, payments received and monthly
  rent, and its lines carry a rent type, period and usage (`RentBillLines`). `general` is the bill form as before. A
  rent form that fails after its correction request is read with the general form, with a note and the bill in Review.
- **Stored** in `receipts.bill_kind` and `receipt_items.line_type` (migration 071, two nullable columns, no rebuild);
  the kind's details in `details_json` under the kind, as a receipt kind's are. Bills read before migration 071 have no
  kind, keep their values and keep the page's old rows until read again; the extraction version changed, so Extract
  again reads them anew, keeping a person's line corrections.
- **Changing the kind** works as for receipts: the document page's **Bill kind** control (`PATCH /api/receipts/{id}/kind`
  with `rent` or `general`) reads the bill again from its saved transcription with that form, is refused (409) while a
  reading of the same file is queued or running, is kept across readings and can be undone. A bill's lines change only
  when it is read: a reviewed bill's kind change and Apply details leave its lines as they are, and undoing back to
  general clears its lines' rent types. Invoices have no kind control.

### Pay stub and statement fields

Code: `documents/extraction.py` (`PayValue`, `this_period_guards`, `pay_details`, `statement_details`),
`finance/document_checks.py`, `finance/document_traces.py`, `core/identifiers.py`.

- **Printed dates.** The model writes dates as YYYY-MM-DD and is told a two-digit year is 20YY (`11/23/26` is
  2026-11-23). A date it gives back as printed is still recorded when it can be read only one way
  (`one_way_date`: one part over 12 is the day, a two-digit year is 20YY), so `Payment Due Date: 11/23/26` gives
  2026-11-23. A date either order could read (`12/05/26`) stays unrecorded, with the issue "… is not an unambiguous ISO
  date".
- **A card's minimum payment and due date from their printed labels.** When the reading leaves either out, the value
  printed right after `Minimum Payment Due` (or `Minimum Payment`, `Minimum Amount Due`) or `Payment Due Date` is
  recorded (`printed_value`, `PRINTED_LABELS`), with a note naming its line, and the reading's issue about it goes. Only
  when the lines print one value after the label: two different ones record neither. A due date either order could read
  takes the order the statement's rows were read in.

- **Pay stubs** keep, for each earning line, its printed hours and rate; the paid-time-off and sick-leave balances;
  each direct-deposit split (account last four digits and amount); and for every pay amount the row label and column
  heading it was printed under, each cited (from the validated table cell where there is one). Checks: hours × rate
  per earning line, and the splits' sum against net pay. This period is guarded against year-to-date and annual
  amounts ([money](money.md#money-in-and-paystubs)).
- **Bank statements** keep the account type (from printed words only, else `other`), deposits, withdrawals, interest
  earned, fees and APY. An answer that is the printed words themselves ("Chase Savings") counts by the one type word
  in it, when its citation prints that word too. Check: opening + deposits − withdrawals = closing, only when all four are printed, beside the
  check from the transaction rows.
  - The printed type is the account's: a savings or money-market statement records into a savings account, and
    checking or `other` into checking (`ledger.PRINTED_ACCOUNT_TYPES`). A checking account that a later statement prints
    as savings, or the other way round, takes the printed type. Its name follows only while it is still the default
    name (`retype_account`).
  - The document page shows the account type with the statement's fields. A bank statement offers no statement
    balance, minimum payment or due date, and a card statement offers no opening or closing balance
    (`ledger.OTHER_STATEMENT_FIELDS`).
- **Statement rows the model skipped.** After Record, any line the model was given that holds a date anywhere in it (not
  right after a digit or `/`), prints an amount other than the date, and isn't a balance or total line is checked. If no transaction or summary field cites it, the model
  is asked once more for the rows in those lines alone, with the printed period (`missed_statement_lines`,
  `missed_rows`). Rows it finds are checked like the others and placed in printed order. Any still left out become a
  review note quoting up to three of them. The instruction also names small amounts, such as account-verification
  deposits and their reversals, as rows.
- **Amount or running balance.** A row read from one flat line (not a table cell) whose amount is the last of two or
  more amounts printed with cents after its date is sent to review: on a line such as `09/18 DEPOSIT 0.02 0.38` the
  last is the balance (`balance_taken`). The instruction says so too.
- **Account numbers.** The last four are the printed number's own. When the model gives four digits from inside a
  longer number it cites (1234 of 000009000123456), the number's last four are kept instead. Digits printed in none of
  the quoted lines are never kept: the quote's one printed number gives the last four (XXXX7890 gives 7890), and with
  several or none, no account is suggested (`core/identifiers.last_four`). The instruction carries no example number,
  which a model could copy.
- **Card statements** keep the purchase and cash-advance APRs, credit limit, available credit and rewards (points stay
  text). Check: previous − payments − credits + purchases + fees + interest = statement balance, when all are printed.
- **Nothing counts differently**: the new fields are shown, checked and traced only.
- **Identifiers.** Account, card and routing numbers, employee IDs and SSNs are never stored outside the saved
  transcription: only last four digits are kept, and identifier fields' citations, new details and their part of the
  saved reading are masked to their last four digits (`core/identifiers.py`). The saved transcription and its search
  index keep the document as printed.
- **Each check is a figure** on the record (`checks`), traced by `receipt.fuel`, `receipt.dining`, `receipt.unit_line`,
  `receipt.paid`, `paystub.hours`, `paystub.deposits` and `statement.summary` ([ui](ui.md#trace-contract)).

### Statement rows from the printed columns

Code: `documents/table_engine.py` (columns, rows, lines that are not rows), `finance/statement_tables.py` (what the columns
mean, the period, the date order, notes and issues), `finance/statement_dates.py` (dates and the shape Record reads),
`documents/extraction.py` (`read`, `publish`, `normalize`), `finance/provenance.py`. The rows come from the saved
reading's words and their positions, with no model and no network. The same input always gives the same rows, ids and
evidence (Extract again on an unchanged reading changes nothing).

- **Which pages.** Recording a bank or credit-card statement PDF takes the rows of every `embedded_text` page that holds
  a transactions table from the printed columns, a page flagged for overlapping or rotated text included. A page where
  no table is found, a scanned (`vision_model`) page and a reading saved without layout keep the model's rows and the
  missed-row check; a text page with no table adds the note "Page N: no table was found in the printed columns, so its
  rows are the reading's; check them." A reading with no layout adds "Read this document again to take its rows from
  the printed columns." Readings made before this are read again on **Extract again**; a statement you confirmed or
  rejected is not rewritten. Extract again never reuses a run of an older
  `EXTRACTION_VERSION` (`documents/extraction.py`).
- **Columns are found by alignment, not headings.** Amounts that line up by right edge, left edge or centre on at least
  two dated rows (one, with a heading over them) are a column; the date column is the dates at the left, a second date
  column is the posted date, and the text between is the description. The tolerance is `ALIGN = 0.75` font sizes
  (`table_engine.py`), which the layout generator confirmed (0.5 and 1.0 read the same 200 statements). Headings only
  name columns and break ties. A table continues over later pages at the page's offset, with or without a repeated
  heading; a heading with another number of columns, or another column set, starts a table of its own.
- **What each amount column is.** For each transactions table the roles (balance, money in, money out, one signed
  amount, other) are the first of: the assignment under which every printed running balance follows from the one above
  (two or more links); the one that makes the printed summary hold (opening + in − out = closing, card: previous −
  payments + charges = new, and any column totals); the one with the most holding links; the heading words; the
  statement type's default. A balance column and an `other` column (a rate, a foreign amount) are never amounts, and a
  column headed Balance is never money however its numbers add up (`Balance Transfers` is not such a heading; it is a
  kind of charge). A printed balance marked `DR` is a bank balance
  overdrawn and one marked `CR` a card balance in the holder's favour; both are negative (a card's balance is what is
  owed), in the running balances and in the opening and closing balances alike. A single unsigned amount column takes each row's sign from its own marker (`CR`/`DR`, minus, parentheses), then its
  section title (payments and credits are money in; purchases, charges, fees and interest are money out; `Credit Card`
  in a title names the card and says nothing), then the type's default. A title directly above a table with no heading may be a page's title (`Credit Card Activity`), so its
  direction is used only when the balance chain or the printed summary checks it (it always marks pending rows). When
  nothing checks it and it would have given other signs, that is an issue naming the title. A `CR` printed in a money-out
  column is money in, and a `DR` in a money-in column money out. Where roles can't be told, nothing is guessed: the rows are listed, or recorded from the headings or
  the type with a review reason saying why.
- **Values.** The date is the printed date; the description is the printed description, with wrapped lines joined and a
  check number kept in it; the amount is in minor units. A dateless row takes the date of the row above, with a record
  note ("Page P row R: no date is printed; it takes D from the row above"). A date with no year, or a two-digit year,
  takes its year from the period. The period is the printed one (the line outside every table with exactly two dates
  and no amount; two-digit years count, read as 20YY, when the dates are at most 100 days apart, as in
  `Opening/Closing Date 09/27/26 - 10/26/26`), else the model's summary period. A statement that prints only its closing date (many card statements)
  places them in the 62 days up to the closing date the model read, or the 92 days up to its due date when that is all
  it read; without that, every such row waited for a year and the statement recorded none. The printed period is also the record's: if the reading gave another,
  the record notes it ("The printed statement period … was recorded; the reading gave …"). The day/month order is the one a day over 12 decides, else the one
  under which every date falls within the period (± 7 days) and rows don't run backwards, else the order last decided
  for the same account's other statements (`statement_tables.prior_order`, at most ten, newest first), else the rows
  are not recorded and one issue per page says so. The balance a row prints is kept as `balance_minor` in its
  evidence and shown beside the amount, never read as one. A date line with no amount joins an amount line directly
  below it; with none it is a rejected row.
- **Opening and closing balances.** The statement's recorded opening (card: previous) and closing (new) balances are the
  ones it prints, from a balance line inside the table or one above it, with or without a date. If the reading gave
  another value, the record notes it ("The printed opening balance … was recorded; the reading gave …").
- **The model decides nothing there.** Its rows on a page the engine read change no date, amount or direction and add
  no rows. One that matches no engine row (by page, date and amount) becomes a record note ("The reading listed a row
  the printed columns don't have…"); notes show with the record but are not reasons for review. An engine row the model
  didn't list is still recorded. A page the engine recorded none of its rows from (the columns' roles or the date order
  couldn't be told) is the exception: its rows are the reading's, with a record note saying so, and the page's issue
  still sends the statement to review. Before, both were dropped and the statement had no rows at all.
- **Lines that are not recorded** are review issues, and the statement needs review. Nothing printed is dropped
  silently: every line with a date and an amount is a recorded row, a rejected row, a balance line, a column total, a
  row of another table, or an **unplaced line** ("Page P: a printed line wasn't placed in any column, so it wasn't
  recorded: "…""). Rejected rows keep PDF import's reasons (two amounts in a column, both debit and credit, an
  impossible date, an unreadable amount, a currency other than the statement's) and add a page and row number counted
  from 1 on that page's table. A pending transaction ("Pending transactions" section) is listed, not recorded. A
  balance break is one issue at the first row where a printed balance doesn't follow from the one above ("Page P row R:
  the balance … doesn't follow from the row above"). Two chains that don't join are one issue ("This PDF may hold more
  than one account…") and both tables' rows are recorded. A printed column total that isn't the sum of the column's
  printed amounts is an issue ("Page P: the printed total … doesn't match the rows above it…"), however the roles were
  decided. Each amount counts with its printed sign (a reversal printed with a minus, or a CR in a money-out column,
  counts against the total). Which rows a total covers isn't decided: it holds when any plausible group adds up to it
  (the table's rows, those above it, its page's, those since the column's previous total, or the section above it, with
  or without pending rows, or the last few sections above it), so only a total that no group adds up to is an issue. A
  total printed with `CR` in a money-out column is a net reversal. The printed summary's column totals are added the
  same way, so a correct net total beside a reversal never stops the summary from deciding the roles. A signed column whose amounts print
  CR or DR isn't checked. A page with a layout issue other than `unresolved_columns`
  still gives its rows and the statement needs review, naming the page. The same row printed on two pages or tables is
  recorded twice with an issue naming both places.
- **Other tables are not read as transactions:** a balance table (dates and one amount column, no descriptions), a
  fee or interest summary, a list of checks that repeats main-table rows, and a payment schedule (rows all dated outside
  the period ± 7 days; with no period nothing is a schedule). A section title (`Daily ending balance`) or a balance
  line in a table is a hint, not an exclusion: a table with descriptions whose balances chain is still read.
- **A rate is never a row.** A row the reading lists with a percentage for its amount (an APR line it took for a payment)
  is not recorded; one note counts them instead of an issue or note per line.
- **Lines the reading missed** (`missed_statement_lines`) are dated lines that print money once every date is taken out:
  a number with a decimal point or a thousands comma, not a rate. A period line (`09/27/26 - 10/26/26`) prints only
  dates and a mailing barcode only bare codes, so neither is asked about again or listed as missed.
- **Lines printing only zero amounts are no rows** (`table_engine.zero_line`): a line whose every amount is zero and
  whose other text in an amount column is only dashes, such as a card's interest charge calculation printed under the
  charges (`Purchases 19.99% (v) 10/26/26 - 0 -`). No payment is zero, so such a line is not recorded and gives no review
  reason; one note per page counts them ("Page P: N lines printing only zero amounts … were not recorded").
- **Checks** run on the engine's amounts. The arithmetic check is skipped when a printed line wasn't recorded, so it
  never reports a false mismatch.
- **If the engine fails** (an exception) the model's rows are used on every page with one issue ("The rows couldn't be
  rebuilt from the printed columns…"); the failure is logged by class and place, never with document text. The model's
  rows are then anchored to a native table like any other reading, so a native table whose columns the reader couldn't
  resolve leaves them out for review.
- **Evidence.** A row's evidence link keeps `{rebuilt, page, table_id, row, balance_minor, line_ids, word_ids, cell_ids,
  quotes}`: every line the row cites (a wrapped row cites all of them) and one quote per line. A row that is one row of a
  native table, with every word in its cells, cites those cells (`cell_ids`) and no words; any other row, wrapped over
  several table rows or with words outside the cells, cites every word. `GET /api/provenance/transaction/{id}` gives
  `document: {id, page, lines, cells}`: the document, the row's page, its line ids, and the words or table cells to
  highlight. A trace's **Open source** link for such a row adds them to `?lines=`, and the document page lights them.

### Pay stub rows from the printed columns

Code: `documents/pay_tables.py` (tables, rows, totals, blocks, the summary box, unplaced lines), `finance/paystub_tables.py` (which
tables are pay tables, what each column is, the guesses, and the cells Record reads), `documents/extraction.py` (`anchor_paystub`,
`guess_groups`, `pay_tables_for_viewer`), `documents/layout_context.py`. Like the statement engine it reads the saved reading's
words and their positions, with no model and no network; the same input gives the same tables, roles, guesses and evidence.

- **Which pages (one path).** Every `embedded_text` page of a pay stub PDF that holds a pay table takes its amounts from the
  engine. Every other page of a text PDF stub is read like flat text, with the column checks in
  [money](money.md#money-in-and-paystubs): a page with no pay table, a reading saved without layout, and a page whose tables the
  engine does not trust (a page with a pay table none of whose columns is this period, year to date, hours or rate). The
  reader's own printed tables (`table_grid`) are no longer used for a text-PDF pay stub: once the stub is classified, the
  model is shown the engine's cells only, never those tables (the classification request, made before the kind is known,
  still sees them). A scanned or photographed stub keeps the model's vision tables, on its own pages too when it is mixed
  into a text PDF. A text page without a pay table adds the note "Page N: no pay table was found in the printed columns, so its
  amounts are the reading's; check them." If the engine raises, every page of the stub is read like flat text with the note "The
  pay table couldn't be read from the printed columns, so the reading's amounts were used; check them." (logged by class, never
  with document text). Readings made before extraction version `typed-extraction-v37-paystub-one-row-headings` are read again on
  **Extract again**; a stub you confirmed or rejected is not rewritten.
- **Rows.** A row is a label followed by amounts, found by alignment alone; no date or heading is needed. A number joined to
  letters (`401K`, `403(b)`) is label text, never an amount. A whole number (`80` hours) is an amount only in a column: a line of
  one integer starts no row, and a column of integers that no decimal column lies within 0.75 font sizes of counts when a
  heading sits over it or two rows line up in it; one printed alone under no heading (`SECTION 125`, one row of `40`) stays
  label text. A row printed in whole numbers only (`Regular 100 1300`, no decimal amount) is read under a heading: a whole number
  within 0.75 font sizes of a decimal column's edge is an amount of that column (`100` under `20.00`); a column made only of
  such rows is kept only with a heading over it and two rows lined up in it; and the row is a pay row only when every one of its
  numbers is read as an amount. A details-box line (`Federal Allowances 2`) above the first heading, or a number under no
  heading, stays text. Columns are amounts that line up by right edge, left edge or centre; headings, when printed (one or two lines, or
  one line of words that fall over two or more columns, such as "This Period Year To Date"), only label them. A column of one row has the second point of support (`choose_alignments`) from a heading run only when its edge
  lines up with the amount's; where two close headings read as one run (`This Period Year to Date`), the edge of a piece of the run (`This Period`) counts too. A text line at the table's left edge above a row is a section title and the rows' section; an indented text line under
  a row joins that row's label (a wrapped label). A different column set starts a table of its own (stacked Earnings / Taxes /
  Deductions tables); so does a heading after a totals line, so a leave table whose columns line up with a pay column doesn't merge with it: two or more
  runs of words, or one run that holds a leave or deposit heading word (accrued, accrual(s), balance(s), used, available, remaining, carryover, deposit(s), account,
  routing; whole words, any case), does not start at the label column, and has a piece or an aligned word over each amount of the pay line after it (`Used Balance`, a phrase
  at one pitch), never a section title, however long; a one-run title without such a word never cuts, however it is placed. A table continues over later pages, with or without a repeated heading, only when the page's first
  rows line up with the open table's columns at a page offset within the alignment tolerance (0.75 font sizes); a page whose
  columns sit further off starts a table of its own. A page
  holding two tables next to each other (earnings left, taxes and deductions right) is read as two blocks, each row holding
  only its own block's words. Totals lines (Gross Pay, Total Earnings, Total Taxes, Total Deductions, Net Pay, also lettered)
  are totals with a value per column, not pay lines; a table ends after its net pay.
- **Pay tables and others.** A table is a pay table when a column of it is a pay column (below), its headings name this
  period or year to date, or it sits beside a pay table. Direct-deposit and leave-balance tables are other tables: their rows
  are no pay lines.
- **What each column is** (from the printed numbers; the model decides nothing). In order: hours × rate equals a third column
  (that column is this period, the hours column hours, the rate column rate; when two such products share the hours column,
  because the hours equal the stub's year-to-date multiple, the first triple's product is this period and the other's year to
  date, a guess unless a heading names them); a column whose printed section totals each equal the rows they cover (the rows
  since the previous total, or since the previous total or section title, whichever adds up) is a pay column; of two pay
  columns, this period is the one with the smaller magnitude on more rows (a row votes when its two amounts share a sign,
  both negative included; mixed-sign rows and totals don't vote); headings break any tie and are the only guide when nothing else decides; one pay
  column with no heading is this period. Any other column (year-to-date hours, an employer-cost column that fails the totals)
  is `other` and never money. When the numbers decide against the headings, the numbers win. When they cannot decide (two
  pay columns, no voting row, no heading), the column smaller on more rows is this period, and on a tie the left one.
- **The summary box.** A small table printed across the stub, two rows (this period, year to date) and at least four amount
  columns, where the largest amount on each row is the sum of three others, is a summary box and not a table. Its columns are
  gross, taxes, deductions and net by their heading words where printed (they must agree with the sums), else by the sums
  (net is the largest of the other three on the this-period row), and taxes before deductions when nothing else says.
- **Where the totals come from.** Gross, net, taxes and deductions are the pay table's totals line in the matching column
  when exactly one is printed; else the summary box; else the model's value with today's checks. When a totals line and the
  box print different amounts, the one the pay lines add up to is kept, with a note. A single combined deductions total still
  never fills pre-tax deductions.
- **What the model does.** It classifies each pay line (group, category) and cites its row; every this-period, year-to-date,
  hours and rate value is copied from that row's cell in its column. A blank cell stays blank. An engine row that no model
  line cites is still recorded, in the group of its section title, else the group under which the stub's totals hold, else the
  group of the line next to it.
- **Guesses are notes.** Wherever the engine or Record has to choose it picks its best choice, writes it down and says so; a
  guess is never a review reason. The kinds (`details.guesses` on the record, each with the page, the table and the note text):
  `headings_overruled` (the numbers decided against the headings), `columns_guessed` (the numbers could not tell the two
  columns apart), `group_guessed` (an unclassified row's group), `box_columns_guessed` (the summary box's taxes and
  deductions told by order) and `split_changed` ([below](#several-pay-stubs-in-one-file)). The note texts are also in
  `details.notes`, shown under the stub's fields. The evals count every guess and how often it was right
  ([evals](evals.md#the-two-table-readers)).
- **Review.** Today's checks run on the copied values, unchanged: earnings against gross, gross less deductions and taxes
  against net, per column; hours × rate; the guards of [money](money.md#money-in-and-paystubs). A stub goes to review from
  this feature only when its printed numbers still do not add up after the best guesses. Notes, not review reasons: a printed
  section total its rows do not add up to ("Page P: the printed total "…" … doesn't match the lines above it, which add up to
  …"), and an **unplaced line** (a label and an amount that is no row, total, heading, summary box line or other-table row:
  "Page P: a printed line wasn't placed in any column, so it wasn't recorded: "…"").
- **Evidence.** Every copied value cites its printed words (or its native cell when the row is one native row), and a pay
  line's row label and column heading cite the label's and the heading's words (a wrapped label cites every line). The
  document page lights them. The Tables tab of a stub the engine read shows the engine's tables and summary box with each
  column's role and the guesses beside the table ([ui](ui.md#observability-components)).
- **Checking it on a real stub.** `python scripts/statement_diagnose.py "<pay stub PDF>" paystub` prints the engine's shapes
  and counts only (columns and their roles, how roles were decided, rows, totals, blocks, summary boxes, unplaced lines, guesses
  by kind, how many stubs the file splits into, and the pages the engine does not trust), never a heading word, label,
  amount, date or employer, so its output can be pasted anywhere.
- **Known limits.** Each ends in a guess or a note, never an invented number.
  - A table continues the open table of the previous page only at a page offset within the alignment tolerance (0.75 font
    sizes). A later page whose columns sit further off starts a table of its own, even when it is the same table printed
    shifted; a page that starts another table within that offset is read as a continuation.
  - A whole number printed within 1.5 font sizes after an amount in the same run (`25.00 40` in tight columns) stays inside the
    amount's run and is not seen as a column.
  - A section title that holds one of the leave and deposit heading words, starts right of the label column, and has a word
    lined up by one edge with each amount of the row below it (the same edge for every amount) is cut as a heading: the row below it goes to its own table or is
    unplaced, with the note. A section title without such a word ("Health Insurance Premiums", "Reimbursements") never is, wherever it is placed, and neither is a
    title at the label column. A leave or deposit heading without any of the words, printed as one run, is not cut either: its table merges with the pay columns.
  - A headless stub whose hours or rate print on one row only has no column to form from one unheaded row.
  - A page the engine does not trust is read like flat text: its amounts come from the model with the column checks, with the
    "no pay table" note (a summary box on the page still gives its own cells). A stub that read right only through the reader's
    printed tables, in a layout no fixture covers, now reads flat and may go to review. Accuracy on real stubs is unmeasured
    ([open work](open-work.md#pdf-table-engine)).
  - With the engine down, the column checks on the flat lines run only while the part's classification is still pay stub; a
    part re-classified to another kind keeps the flat behaviour it had before.

### Several pay stubs in one file

Code: `documents/paystub_split.py` (`stub_parts`), `documents/extraction.py` (`ExtractionService.segments`, `split`,
`set_split`, `confirm_split`), `finance/ledger.py` (`publish_income`, `retire_segments`), migration 077.
A file such as a year of stubs in one PDF is recorded as one pay stub each.

- **Finding the stubs (no model).** The rule reads the transcribed lines only, so it works on text PDFs, scans and photos.
  A stub starts at a line with a pay date label (pay date, check date, payment date, pay period, period ending) and a date. A
  start opens a new stub only after the open stub has printed its net pay (a net pay label and an amount, or the label alone
  on its line): a stub prints both a pay date and a pay period, and a later page repeats its heading, so those continue the
  stub. Each stub's first line then moves up over its employer heading lines (at most four, on the same page, never past
  the previous stub's net pay). A part left without a net pay line joins the stub before it (the first joins the next). If the
  rule raises, the file is read as one stub with the note "Where each pay stub starts couldn't be read, so the file was read as
  one." A part the model classifies as something other than a pay stub makes the file read as one document, as for receipts.
- **Each stub is a record of its own** (`income_records.segment`, unique with the file, migration 077: every earlier record
  became segment 0, unchanged). Each part is read on its own lines (the engine on text pages), checked, matched to its own
  deposit, counted as money in on its own pay date, and has its own review status. Extract again on an unchanged reading
  gives the same records, line ids and notes.
- **No review for the split.** Unlike receipts, a split pay stub does not wait in Review: it carries the record note "Split from
  a file holding several pay stubs", which is not a review reason. The document page offers **Confirm split** (drops the note),
  **Merge with next** and **Split here** as for receipts; your own split wins on later readings and the file is recorded
  again. The split panel names the stubs (employer · pay date · net pay). When you change where the stubs start, the
  next reading adds a `split_changed` guess note to each stub ("You changed where the pay stubs in this file start; the file
  was read with your split.").
- **A stub a later reading no longer finds** stops counting (it is restored if found again), with the note "… no longer finds
  this pay stub; check how the file was split." A stub you decided keeps your decision and gets the same note.
- **VOID stubs.** A stub with a line whose whole text is VOID (case-insensitive, `*` and `-` around it allowed; a VOID inside a
  sentence does not count) is recorded with the note "This pay stub is printed VOID, so it doesn't count." and is rejected
  automatically, so it counts nowhere; a stub you decided is left alone.
- **Duplicates.** A stub with the same employer, pay date, net pay and currency as another stub that counts (in this file or
  another) is recorded with its lines, noted "This pay stub repeats the one paid by …, so it doesn't count." and rejected
  automatically; the first recorded stub counts. If the first is rejected, the duplicate counts on its next Extract again.
  Only exact duplicates stop counting: the same employer and pay date with another net pay (a reissued stub) counts, and the
  later one carries the note "Another pay stub from … has the same pay date."
- **In the library** the file has no single amount, its date is the earliest non-rejected stub's pay date, and it is filed
  under the first stub's employer and pay date (a file with one non-rejected stub shows that stub's amount). The file's
  shown reconciliation status is the worst of its stubs'; a stub with no deposit has none. A file whose only pay stub is
  rejected shows no library amount, as receipts. Tax tables are looked up for the tax year of every stub.
  Donating a file with several pay stubs is not supported.

### Bill lines from the printed columns

Code: `documents/charge_tables.py` (rows, columns, sections, holder titles, totals, summary anchors, other tables, unplaced lines),
`finance/bill_tables.py` (which tables are charge tables, what each column is, the rate rule, the guesses and the cells Record reads),
`documents/extraction.py` (`anchor_bill`, `bill_tables_of`, `bill_lines`, `bill_unplaced_notes`), `documents/layout_context.py`,
`finance/document_traces.py` (the quantity × unit price and worked-out checks). Spec: `specs/pdf-table-engine-bills`. Like the statement and
pay stub engines it reads the saved reading's words and their positions, with no model and no network; the same input gives the same tables,
roles, guesses and evidence. What a bill counts and how it is checked: [money](money.md#bills-and-their-lines).

- **Which pages (one path).** Every `embedded_text` page of a text-PDF bill, general or rent, that holds a charge table takes its
  amounts from the engine. Every other page is read like a photographed bill: the model's values with the citation checks, never
  the reader's printed tables (`table_grid`). A text page with no charge table adds the note "Page N: no charge table was found in the
  printed columns, so its amounts are the reading's; check them." If the engine raises, every page of the bill is read that way with the
  note "The charge lines couldn't be read from the printed columns, so the reading's amounts were used; check them." (logged by class,
  never with document text), and a file of several bills is still split. A layout note on a page of an engine-read bill that says only
  `unresolved_columns` is not a review reason, on every text page of the file, with a charge table or not; any other layout issue
  still sends the bill to review. A photographed or scanned bill, and a bill with no text page, is read as before. **Invoices
  (`invoice_marker`, `invoice_number` or `invoice_total` read) are read by the item engine**, not this one: a text-PDF bill the model's
  summary reads as an invoice is read again with the item engine's tables ([below](#receipt-and-invoice-lines-from-the-printed-columns)).
  Bills read before extraction version `typed-extraction-v56-money-sign-rule` are read again on **Extract again**; a bill you confirmed or
  rejected is not rewritten.
- **Rows.** A row is a label at the left followed by an amount in an amount column, found by alignment alone; no date or heading is
  needed. A date printed on the line (`Rent 10/01/2026 - 10/31/2026 $1,450.00`) is label text, never an amount. A number followed in its own
  run by a word other than `CR` or `DR` (`3,200 GAL`, `500 kWh`, `450 min`) is usage: label text, never money. Where such numbers line up
  in a column of their own, they are that column's values with the unit kept as printed, so the quantity column can be found; they are
  still never money. Columns are amounts that line up by right edge, left edge or centre; headings, when printed (one or two lines, or
  one line of words that fall over several columns), only label them, and their wording is never required. A text line at the label
  column's left edge followed by a row is a **section title** and the rows' section; an indented text line directly under a row joins
  its label (a wrapped label). A line starting `total`, `subtotal` or `total for`, or ending `total`, is a total with its value, not a
  row. A table continues over later pages as the pay stub engine's does, and a table that runs on over several bills of one file keeps
  each bill's sections and sums to its own bill: a section title never reaches a row of a later bill.
- **Which column is the charge** (from the printed numbers; the model decides nothing). In order: **(a)** quantity and rate: a pair of
  columns whose product equals a third column on every row printing all three (a rate may print four decimals) are quantity and unit
  price, the third is the charge; **(b)** the column whose signed amounts add up to the bill's new charges (printed, or worked out when
  not printed, below), else to the amount due when neither is available, or whose printed subtotals each equal the rows they cover; when
  a table runs over several bills, every bill's rows must add up to that bill's own new charges, printed on whichever page of that bill (a
  summary on page 2 decides a table on page 1) and read where the bills start, including where you saved a split of your own; **(c)** headings break a tie and are the
  only guide when (a) and (b) decide nothing; **(d)** one amount column is the charge. Every other column (a last-year column, meter
  reads, days) is `other` and never money. When two columns both add up and no heading decides, the right-most is the charge and a note
  says so (a `charge_column` guess). A table with no charge column (a usage history, a payment history, a budget billing schedule) is
  an other table and gives no lines.
- **Money off.** A row printed with a minus sign, parentheses or `CR` is money off. An unsigned row under a section title naming credits,
  discounts or adjustments is money off; a row printed with an explicit `+` (or `DR`) is a charge wherever it sits. Every other row is a charge. A row printed as money off is recorded as a `credit` line (rent
  type `credit` on a rent bill) whatever the model called it, with the note ""D" is printed as money off, so it was recorded as a credit."
  when the model said otherwise. An unsigned row the model calls a credit stays money off, and the lines check judges it.
- **Summary lines.** A line whose whole label is a fixed phrase and that prints an amount is a summary anchor, never a charge row,
  wherever it is printed: above the charges, below them, on a remittance stub, on another page. The phrases are whole labels, case
  ignored, with dates, dot leaders, `$`, a colon and separating dashes taken out (`ANCHOR_WORDS` in `documents/charge_tables.py`):
  - **previous balance:** previous balance, balance forward, last bill, previous bill amount;
  - **payments:** payment, payments, payment received, payments received, payment thank you, payments thank you;
  - **new charges:** new charges, current charges, total current charges, total new charges;
  - **amount due:** amount due, total amount due, total due, balance due, amount to pay, total amount to pay, payment due.
  A label that only holds one of these inside a sentence (`Your previous balance was paid in full 82.10`: a multi-word phrase and three more
  words) is no anchor and no charge row: it is an unplaced line. A line that applies only after a date or if paid late (`If paid after
  10/15/2026, pay $102.55`, `Late fee after 10/15/2026`, `If paid late, pay …`, `If not paid by the due date`; `LATE_WORDS`) is nothing:
  not an anchor, not a charge, and never the amount due.
- **The key lines.** A line whose text starts with one of these labels directly followed by its value (dot leaders, a colon or `#` allowed) is
  a key line, not a charge (`KEY_LABELS`, used by the split, [below](#several-bills-in-one-file)): **due date** (due date, payment due
  date, payment due); **statement date** (statement date, bill date, billing date); **account** (account number, account no., account
  no, account #, account). A key word inside a sentence or after other words (`Previous Statement Date …`) is no key line.
- **Headings and credit words.** Headings only break ties (FR-105 c): charge-like words are `charge(s)`, `amount`, `current`, `this bill`,
  `this period`, `total`; other-column words are `last year`, `previous`, `prior`, `usage`, `rate`, `kwh`, `meter`, `reading`, `days`
  (`CHARGE_HEADS`, `OTHER_HEADS` in `finance/bill_tables.py`). A credit section title holds `credit(s)`, `discount(s)` or `adjustment(s)`
  (`CREDIT_SECTION`). All the lists above are whole words, case-insensitive and kept in one place each, so a new word is one edit.
- **Holders.** A section title is a **holder title** when it prints a phone number: grouped digits ending in a group of exactly four, which
  directly follows a group of exactly three (`555-201-1111`, `(555) 201-1111`, `201-1111`; an optional `+1` and area code), or masked
  (`xxx-xxx-1111`, `***-1111`, `•••• 1111`) or after `ending`, `ending in` or `ends in` (`Line ending 1111`); or when it prints no
  number but the model's holder for some row of that section holds a word printed in the title. A year range (`Charges 2025-2026`), a
  bare four-digit year and an account number (`Account 1234-5678-9012`) are not phone numbers, so they make no holder title; an
  `Account ****9012` is (masked). The title's holder is the title as printed, whitespace collapsed, cut to 80 characters, so family
  routing finds the member by the number's last four digits; a title longer than 80 characters can lose the end of its number. Every
  row under a holder title takes that holder, whether the model gives the row a holder or none (and an engine row no model line cites
  too), and cites the title line as well as its own. When the model's holder for such a row disagrees with the title (it agrees when the
  last four digits match where both print digits, else when a word of it is printed in the title), the title wins and the bill gets the
  note "Line N: the holder X differs from its section title; the title's holder Y was used." (N is the line's position on the
  bill). A row under no holder title keeps the older rule: the model's holder is kept only when printed in the row's own lines.
- **What the model does.** It classifies each charge row (description, category, line kind or rent type, holder, period, usage) citing
  the row's first line; the description is its own. Every amount, quantity and unit price is copied from the row's cell in its role
  column, and a blank cell stays blank. A model line citing a total, a summary line, a section title or a key line is left out, with a
  note ("… is a printed total, not a charge"); two model lines on one row keep the first, with a note; a line citing a line that is no
  row keeps its value only when its amount is printed in the cited line. An engine row no model line cites is still recorded: its
  description is the printed label, its kind is `credit` or `other`, it has no category of its own, with the note "Page N: the printed
  charge line "…" wasn't classified, so it was recorded as other." (an `unclassified_row` guess).
- **A rate with more decimals than the currency allows.** Judged by value: a rate that is a whole number of minor units (`0.12`, `0.1200`) is
  stored exactly in `unit_price_minor`, with no printed text kept. Any other (`0.1430`, 14.3 cents) is kept exactly as printed in the
  line's details (`details.unit_price.text`) and `unit_price_minor` is that rate rounded half up (14); no "more precision" issue is raised
  for it, quantity × unit price is checked on the printed rate, and the line shows the printed rate (sent by the server; a unit price
  you correct replaces it while the correction applies, and the product check uses the same rate).
- **Summary amounts.** Amount due, new charges, previous balance and payments come from their anchors, else the model's value with the
  usual checks. Previous balance and payments are kept on a bill of either kind, so the carried check and the page's carried rows run
  wherever they are printed. When previous balance, payments or new charges print more than one value, the first on the bill's first
  page in reading order is used, with the note "The previous balance is printed as A and B; A, the first on page N, was used." and the
  checks judge it. When the **amount due** prints more than one value, the value that makes the bill's checks hold is used: the carried
  check (previous balance − payments + new charges = amount due) when the other three are printed, else the lines check when it runs
  against the amount due; if no check decides, the first `total`-worded one (`Total Amount Due`, `Total Due`, `Total Amount to Pay`),
  with the note "The amount due is printed as X and Y; X, the total, was used.", else the first on the bill's first page, with the note
  "The amount due is printed as X and Y; X, the first on page N, was used." (an `amount_due` guess). Only printed values decide; the
  model's never does. A value printed several times alike is one value, with no note.
- **The due-now line and the printed total.** A line whose label is a new-charges or amount-due phrase followed by `due`, `due on`, `due
  by` or `payable by` and a date (`Current Charges due 11/01/2026 $62.91`, `New Charges Due Nov 1, 2026 62.91`) is a **due-now line**
  (`charge_tables.due_now_of`; the label is cleaned as the anchor labels are, so `Current Charges - due 11/01/2026` is the same line; summary
  anchor kind `due_now`, with its printed date). It is never a charge row, never the new charges and
  never an amount-due anchor, so it can't be counted twice; `Amount Due by 11/01/2026` stays an amount-due anchor and a late line is
  never a due-now line. A bill's **amount due is the total it prints**, not the due-now part: when an amount due is printed it is chosen
  as above; when none is printed but a due-now line is, the amount due is previous balance − payments + new charges when all three are
  printed (a printed 0.00 counts; note "The amount due is worked out as previous balance P − payments R + new charges N = A.", and the
  carried check is not run on it), else the printed new charges (`Total Current Charges 1,667.91`), else the due-now amount; when that
  total differs from the due-now amount the bill adds the note "The bill prints Current Charges due 11/01/2026 62.91 and a total of
  1667.91; the total is the amount due." Amounts are never added except in that worked-out total, so a `Total Amount Due 147.55` that
  already holds the previous balance stays 147.55. The due-now amount is kept in the details (`due_now`: `minor`, `date`, `label`,
  `locator`) when it differs from the amount due, shown one row below **Amount due** with its Find, and a payment of exactly it matches
  the bill like a payment of the amount due ([money](money.md#bills-and-their-lines)). **What counts doesn't change**: the new charges,
  so a due-now amount is never counted (not through the model's new-charges answer, not through the fallback to the amount due). The
  due date stays the model's answer kept by the usual date check; when it is missing or was dropped the due-now line's date is the due
  date, cited to that line (a due-now date before the issue date is left out with it, like any due date before the issue date), and when both are kept and differ the bill adds the note "The bill also prints Current Charges due
  11/01/2026." The due-now line's date is never the issue date. A numeric date that could be read either way is read month first.
  A photographed, scanned or engine-failed bill has no engine anchors: the same label rule is applied to the lines its amount due and
  new charges cite. A new-charges answer citing a due-now line is dropped with a note (also on a text page where the engine found the due-now
  line but no new-charges line); a charge row the model took from a due-now line is left out with a note; a due-now amount keeps its sign by one rule
  (the rule every printed amount follows, [money](money.md#money-rules)) on text and photographed pages alike: it is negative when any negative mark is printed (a minus before or after the `$`, parentheses, a trailing minus or `CR`), however many,
  and positive with none (`-$62.91`, `$-62.91`, `($62.91)`, `(-62.91)`, `($-62.91)`, `62.91-`, `-62.91-`, `62.91 CR` and `$-62.91 CR` are all credits, never two marks cancelling, and match no payment). An ISO code
  before or after the amount must be the bill's currency, as must a `$`; an amount that is not valid money (unpaired parentheses, another currency, too many decimals) is left out of the details with the review
  issue "Due now: …". A previous balance or payments amount that is not valid
  money is left out of that calculation with its usual review issue and never fails the reading; an amount due citing one beside a new-charges
  answer citing a `Total ...` line is replaced by the total as above; with nothing else read, a due-now amount counts nowhere (the bill
  goes to review with the reason "New charges: the bill's new charges were not read, and its amount due is the due-now amount …"). A
  bill that cites no due-now line reads exactly as before.
- **New charges not printed.** A bill that prints no new charges but prints its previous balance, payments (a printed 0.00 counts) and
  amount due has them worked out as amount due − previous balance + payments (payments by magnitude), with the note "New charges aren't
  printed; worked out as amount due A − previous balance P + payments R = N." The lines must add up to that value, and it is what counts; the
  carried check is not run (it would hold by construction), and the lines check's working shows the subtraction. Without a printed
  previous balance or payments the older rule stands (the lines against the amount due; the lines' sum counts).
- **Guesses are notes.** Wherever the engine or Record has to choose it picks its best choice, writes it down and says so; a guess is never a
  review reason. The kinds (`details.guesses` on the record, each with the page, the table and the note text): `charge_column` (two
  columns both add up, or the columns could not be told apart: the right-most), `unclassified_row` (an engine row the model did not
  classify), `amount_due` (the first of several printed values) and `split_changed` ([below](#several-bills-in-one-file)). The notes are
  also in `details.notes`. The evals count every guess and how often it was right ([evals](evals.md#the-two-table-readers)).
- **Review.** The usual checks run on the copied values, unchanged: the lines against the new charges, the carried check, quantity × unit
  price (rounded half up to the minor unit), the dates, the guards of [money](money.md#bills-and-their-lines). A bill goes to review from
  this feature only when its printed numbers still do not add up after the best guesses, when a line correction of yours is held after a
  new reading ([money](money.md#reading-a-statement-or-receipt-again)), or when a split boundary is uncertain ([below](#several-bills-in-one-file)).
  Notes, not review reasons: an unplaced line (a label and an amount that is no row, total, summary line, key line or other-table row:
  "Page N: a printed line wasn't placed in any column, so it wasn't recorded: "…""), a printed subtotal its rows do not add up to, an
  unclassified row, a column guess, a money-off row the model called a charge, a holder the title overruled.
- **Evidence.** Every copied amount cites its printed words, so Find lights them, and a wrapped label cites every line. The reader may save a
  right-aligned column apart from its labels as one layout line per column, so a row can list several evidence lines (label first) and
  an anchor's label and amount can be on different lines. Amount due cites the anchor's amount.
- **Checking it on a real bill.** `python scripts/statement_diagnose.py "<bill PDF>" bill` prints the engine's shapes and counts only: per
  page the charge tables (each column's edges and zone as a percentage of the page width, its role and how it was decided), counts of rows,
  totals, section titles, wrapped labels, summary anchors by kind, other tables and unplaced lines; the guesses by kind; how many bills the
  file splits into and their pages; per page which keys it prints (due date, statement date, account) and whether each equals the open
  bill's or differs, never the value; and which uncertain-boundary rules fired (a to d). It never prints a label, heading word,
  provider, amount, date or account digit, so its output can be pasted anywhere, and it needs no model.
- **Known limits.** Each ends in a guess or a note, never an invented number.
  - A section title directly above a heading printed over the amount column alone (`Charge`, or two lines `This` / `Charge`) is lost: such a
    heading isn't heading-like to the shared table code, so the title's next line is a text line, not a row, and the rows get no section
    (a phone bill's holder title in that place gives rows with no holder). A heading with a word at the label side too (`Description …
    Charge`) keeps the title.
  - A key line that is shaped like a title (a masked `Account No. ****9012`, or `Due Date 07/20/2026`) is not consumed as a key, so when
    rows follow it directly it becomes a section title: the masked account is a holder title by the phone rule above, so a continuation
    page's repeated header that ends with the account line directly above the first row gives those rows the account as their holder. A
    summary or anchor line between the key lines and the rows avoids it.
  - The year-range and account-number exclusion makes the phone rule narrower than "any digit groups ending in four": an international number
    grouped like `20 7946 0958` is not a holder title either.
  - A holder title longer than 80 characters is cut at 80, which can drop or cut the phone number at its end. The model's own holder has the
    same cut.
  - Two misread layouts the generator found are described in [open work](open-work.md#pdf-table-engine).
  - **The account-name line.** On every bill that isn't an invoice, text or photographed, a transcribed line that starts with `account name`,
    `account holder`, `account holder name`, `customer name` or `name on account` (case ignored; a colon, dot leaders or a dash may follow)
    and a value holding a letter gives the bill's **account holder** (`charge_tables.ACCOUNT_HOLDER_LABELS`, `account_holder_of`, beside
    the anchor and key-label lists). The value ends before the next label printed on the same line (`Account Name: JORDAN A RIVERA Account
    Number …` is `JORDAN A RIVERA`) and is cut at 80 characters. It is read by code, not asked of the model. The first such line in reading
    order counts; a different value printed later adds the note "The account name is printed as X and Y; X, the first, was used."
    A label inside a sentence or after other words (`Your account name is …`) is no account-name line, and a bare `Name:` is none either.
    It is kept in the details (`account_holder`: `text` and `locator`), never in a line's holder, and each part of a file of several bills
    reads only its own lines. How it is matched and shown: [money](money.md#bills-and-their-lines). The diagnose `bill` mode counts the
    account-name lines and the due-now lines per page, never a name, label, amount or date.
  - Photographed and scanned bills, invoices and decimal-comma amounts are not read from columns. Accuracy on real bills is unmeasured
    ([open work](open-work.md#pdf-table-engine)).

### Several bills in one file

Code: `documents/bill_split.py` (`bill_parts`), `finance/bill_tables.py` (`split_anchors`, `bill_starts`), `documents/extraction.py`
(`ExtractionService.bill_parts`, `run`, `split`, `set_split`, `confirm_split`, `filing_identity`), `finance/ledger.py` (`bill_twin`,
`mark_bill_void`, `mark_bill_duplicate`, `retire_segments`). Spec: `specs/pdf-table-engine-bills`. A file such as a year of monthly bills
in one PDF is recorded as one bill each. The split shares `document_segments` and its calls with receipts and pay stubs; a receipt file
splits exactly as before.

- **Finding the bills (no model).** The rule reads the transcribed lines and their pages only, so it runs on every bill file: a text PDF, a
  scanned PDF and a combined-image document ([several images](#several-images-as-one-document)) all split the same way, each part of a
  scanned or combined-image file being read like a photographed bill; a single image is one page and is never split. A **key line**
  (the labels [above](#bill-lines-from-the-printed-columns)) gives its page's value of that key: dates are compared as dates and an account
  by the last four digits of its whole printed value (`****9012` counts, and so do `1234 5678 9012`, `XXXX XXXX 9012` and the alphanumeric `AB1234-5678-9012`,
  `AB1234 5678 CD9012`: every word made of digits, hyphens and masking characters, or of letters mixed with digits, up to the first word that is none of those, so a
  following field's digits (`Service Address 12 Main St`) are not part of it). The value also stops at the end of its table cell: a separator may sit between the
  label and the value (`Account Number | AB1234-5678-9012`), but a cell after the value (`AB1234-5678-9012 | 12 Main St`, `... | 212-555-0123`) is another field and adds
  nothing to it. `Account no. xxxx 3456` keys `3456`, while `Account no. xxxx 345` has fewer than four digits and is no key; a first word with no digit and no masking
  (`Service 1234`) is no key. A **page starts a new bill** when one of its key lines prints a value that differs from the value the open bill already printed for that key
  (the first differing key in the order due date, statement date, account); a page that prints only equal values, keys the open bill
  hasn't printed or no keys continues the open bill (a remittance stub, a repeated header, a usage history page). A billing or service
  period is no key. The rule splits only between pages: two bills printed on one page stay one bill. On a text PDF the rule also reads
  the engine's summary anchors, so a bill whose `Amount Due` label and amount sit in separate layout lines (a heading over the amount
  column makes the reader save the column's amounts as lines of their own) still counts as printing its amount due. Each part must print
  an amount due of its own (an anchor or a due-now line, never a late-payment line): a part without one joins the part before it, and the first part, if it
  has none, joins the next. A file with one bill reads exactly as without the rule. At most 200 bills per file.
- **Uncertain boundaries go to review**, never a silent guess. Each gives the bill concerned one review reason, worded with its page and
  printed values: **(a)** a page whose key lines print two values of one key: "Page N prints more than one due date (A, B), so it may hold
  more than one bill; check it and split it on the document's page." (a statement date, or an account as `ending A, ending B`, likewise;
  not split); **(b)** a part joined to its neighbour because it prints no amount due: "Page N prints its own due date (A) but no amount due, so
  it was read with the bill before it; check how the file was split." ("with the bill after it" when the first part joins the next; a
  part with no key at all says "Page N prints no amount due, …"); **(c)** one bill whose new-charges anchors print different values on
  different pages with no key line telling the pages apart: "This bill prints new charges of A and B on different pages, so the file may
  hold more than one bill; check it and split it on the document's page."; **(d)** the rule raises, or finds more than 200 bills: the
  file is read as one bill with "Where each bill starts couldn't be read, so the file was read as one; check whether it holds more than one
  bill." A split you made or confirmed raises none of these. The rule's reasons are dropped when the file falls back to one document.
- **Each bill is a record of its own** (`receipts.segment`, as for pay stubs). Every part is classified before any is read. A part the model
  classifies as something other than a bill makes the file read as one document with the note "A part of this file is not a bill, so the
  file was read as one document." A file of several **invoices is split too** ([below](#receipt-and-invoice-lines-from-the-printed-columns)):
  a file that prints an invoice number is split by the same rule with two more keys, and when every part reads as an invoice each is recorded
  as an invoice of its own. Only a file mixing invoices with other bills is not split: if some parts read as an invoice (`invoice_marker`,
  `invoice_number` or `invoice_total` read) and some do not, the whole file is read as one document with the note "A part of this file is
  an invoice, so the file was read as one document." Otherwise each part is read on its own lines: its own bill kind, the engine's rows,
  totals and anchors whose lines lie in the part (the engine reads the file once; a table cut by your split gives each part its own
  rows), the amount-due and worked-out rules on its own anchors, its own checks, and is published with its own review status, payment
  match, recurring bill and counting on its own due date. A run that fails part-way publishes nothing: every bill of the file, the bills it retires, where the parts sit and the run's success are one transaction, so
  a failure after the first bill leaves the earlier state exactly as it was.
- **No review for a certain split.** A bill split from a file by the rule with none of the reasons above carries the record note "Split from a file
  holding several bills", which is not a review reason. The document page's split panel names the bills (provider · due date · amount due as the
  server sends it, with its currency code), says "This file holds N bills", offers **Confirm split** (drops the note and the reasons,
  judging each bill by its own checks), **Merge with next** and **Split here**, and shows no "waits in To check" warning for bills. A bill
  read as one with a reason (a), (c) or (d) also shows the panel ("This file may hold more than one bill") with **Split here**, so you can split it
  ([ui](ui.md#the-document-page)); a part joined by reason (b) does not offer it. Your own split wins on later readings and the file is
  recorded again; when you change where the bills start, the next reading adds a `split_changed` guess note to each bill ("You changed
  where the bills in this file start; the file was read with your split."). If your saved split no longer matches the text, the file is
  split again by the rule with the note "How you split this file no longer matches its text, so it was split again."
- **Reading again.** Extract again on an unchanged reading gives the same records (ids, segments), lines, notes and split. A bill a later
  reading no longer finds stops counting (rejected automatically; restored if found again) with the note "The latest reading of this file no
  longer finds this bill; check how the file was split."; a bill you decided keeps your decision and gets the same note. A file you decided
  as one bill before this feature, that the rule now splits, becomes several bills: its record keeps segment 0 and its id, and the others are
  new, so its first bill is counted as you decided it and the others are added.
- **VOID bills.** A bill with a line whose whole text is VOID (`*` and `-` around it allowed; inside a sentence it doesn't count) is recorded with the
  note "This bill is printed VOID, so it doesn't count." and rejected automatically, so it counts nowhere; a bill you decided is left alone. This
  applies to every non-invoice bill, photographed or scanned too.
- **Duplicates.** A non-invoice bill with the same provider, due date (else issue date), amount due and currency as another bill that counts
  (and the same account last four when both print one), in this file or another, is recorded with its lines, noted "This bill repeats the
  one from P due D (A), so it doesn't count." and rejected automatically; the first recorded counts. If the first is rejected, the duplicate
  counts on its next Extract again. Only exact duplicates stop counting: the same provider, account and due date with another amount due (a
  corrected bill) counts, and the later one carries the note "Another bill from P has the same due date." Two bills of one file for
  different accounts with the same dates both count. Two invoices never match.
- **In the library** a file holding several bills has no single amount; its date is the earliest non-rejected bill's due date (its counting
  date) and it is filed under the first non-rejected bill's provider and that bill's due date (its issue date when it prints none): a
  file whose first bill is due 2026-07-20 goes to `Bills/2026/07/2026-07-20__<provider>…`. Its shown due date and period are the first non-rejected bill's.
  A review decision never renames the file: rejecting the first bill refiles it under the next one the next time the file is
  extracted or filed again. A file with one non-rejected bill shows that bill's amount, and a file of one bill is filed under its
  statement date as before.
- **Known limits.**
  - **After you change the split,** a bill whose part moved keeps the record, and the record-level corrections (a corrected due date,
    provider or amount due), of whatever bill had its segment number before, as split receipts and pay stubs do. Line corrections are held
    per bill by the rule in [money](money.md#reading-a-statement-or-receipt-again).
  - Two bills on one page are not split by the rule; **Split here** does it by hand. A bill's previous balance is not compared with the bill
    before it in the same file. A consolidated bill over several accounts is one bill.
  - Donating a file with several bills or several invoices is not supported. A file mixing invoices with other bills stays one document.

### Receipt and invoice lines from the printed columns

Code: `documents/item_tables.py` (rows, columns, joined lines, anchors, other tables, after-total lines, unplaced lines; every word list below),
`finance/receipt_tables.py` (which column of an item table is the line total, the quantity and the unit price, money off, lines worked out, the guesses and
the cells Record reads), `documents/bill_split.py` (the invoice split), `documents/extraction.py` (`anchor_items`, also for an invoice with
`invoice=True`, and `ExtractionService.bill_parts`), `finance/document_traces.py`. Spec: `specs/pdf-table-engine-receipts`. Like the statement, pay stub and
bill engines it reads the saved reading's words and their positions, with no model and no network; the same input gives the same tables, roles, guesses,
notes and evidence. What a receipt or invoice counts and how it is checked: [money](money.md#item-categories-and-splits) and
[money](money.md#bills-and-their-lines).

- **Which pages (one path).** Every `embedded_text` page with layout of a text-PDF receipt (general, grocery, dining or fuel) or invoice that holds an item
  table takes its amounts from the engine. After the model classifies the document it is shown the engine's item tables as cells instead of the reader's
  printed tables, and classifies each row (description, category, product code, tax code, `taxed`, `returned`, a grocery item's weight unit, a fuel
  line's grade) citing it. Every line total, quantity, unit price, discount, weight and price per weight is copied from the row's cell in its role
  column, or from its joined count or weight line; a blank cell stays blank, and the model's numbers decide nothing there. The description is the model's.
  Every other page, a reading saved with no layout, a photographed or scanned receipt or invoice and a file combined from several images are read as
  before: the model's values with the citation checks. A text page with no item table adds the note "Page N: no item table was found in the printed
  columns, so its amounts are the reading's; check them." Nothing is added when the engine reads the page and finds a table.
- **Rows.** A row starts at a visual line whose first run is text (the label, after an optional product code) and that holds an amount in a later run; no
  date or heading is needed. Columns are amounts that line up by right edge, left edge or centre (the statement engine's tolerance); a whole number and a
  decimal in one column are one column; headings, when printed (one or two lines, or one run over several columns), only label them, and their wording is
  never required.
  - **A product code** is a run of at least four digits with no decimal point printed before the label (`071057174 RUFFLES`, a UPC or SKU): label text kept
    as the item's code, never money. A shorter leading number (`2 Burger`) is label text.
  - **The tax-code mark** is one to three capital letters printed directly after the amount, apart from it (`4.29 BF`) or joined to it (`12.99T`). It is the
    row's mark, never label text and never part of the amount. A mark is never `CR`, `DR`, a unit word (`LB`, `LBS`, `KG`, `OZ`, `EA`, `G`, `L`, `ML`, `QTY`, `PC`,
    `PCS`, `GAL`) or a currency code. **A whole number is read the same way** (a currency with no minor unit, `601 T`, `601T`): the item engine reads the
    whole number as the amount and `T` as its mark, but only in the line's last run, where a tax mark sits after the line total, and never `AM` or `PM` (a
    time such as `10 AM` stays text). A code-like word in the label (`12AB`, `12 AB`, a code before the label) stays label text, and a whole number is
    money only when it lands in an amount column, as for any whole number.
  - **Never money:** a percentage (`8.25%`), a number joined to or followed by a unit word (`2.31 lb`, `10.312 GAL`; weight and volume lines are
    [below](#receipt-and-invoice-lines-from-the-printed-columns)), a date, a phone number, an amount printed inside the label outside every amount column
    (`T = GA TAX 7.75000 on $12.99 1.01`: `$12.99`).
  - **Lines under a row.** A line directly under a row (within two and a half font sizes) with no amount in an amount column joins that row's label and
    citations: a wrapped label, or a **side line** (`No onions`), whether or not it is printed further right. A line printed further right under a row that
    has its own amount in an amount column (`+ Cheese 1.00`) is a row of its own. A **count line** (`10 @ 4.19 ea`, `2 @ 1.50`, `3 x 0.99 EA`; `@`, `x` or `×`,
    then `ea`, `ea.`, `each` or `/ea`) gives its row the quantity and the unit price, a **weight line** (`2.31 lb @ 0.59/lb`: units `lb`, `lbs`, `kg`, `g`,
    `oz`, the price per the same unit) the weight, its unit and the price per weight, and a **volume line** (`10.312 gal @ 3.499/gal`: units `gal`,
    `gallon(s)`, `l`, `ltr`, `litre(s)`, `liter(s)`) a fuel line's volume and price, when count × price (weight × price per weight) rounded half up makes the
    row's amount within one minor unit; otherwise it is an unplaced line. A **reference line** names a printed reference price under a row (`Regular Price 15.99`;
    `regular price`, `reg price`, `reg`, `was`, `list price`, `orig`, `original price`, `compare at`) and is never money. A line joined to a row cites its own
    printed words, so Find on an item lights all of its printed lines.
- **Summary lines.** A line whose whole label is one of these phrases and that prints an amount is an **anchor**, never an item, wherever it is printed
  (`ANCHOR_WORDS` in `documents/item_tables.py`; whole labels, case ignored, with `$`, a colon, dot leaders, amounts, masked numbers, percentages and a `#`
  with its number taken out). The first match in this order wins:
  - **information** (prefix: the label starts with it): total savings, you saved, your savings, savings, item count, total items, items sold, number of items;
  - **balance due:** balance due, remaining balance, balance remaining;
  - **tender** (prefix): visa, mastercard, master card, amex, american express, discover, debit, credit, credit card, cash, change, change due, gift card, ebt,
    snap, paid with, amount paid, paid, payment, payments, deposit, deposits, tendered (a masked card number such as `VISA ****4821` follows the card name);
  - **tip:** tip, tips, tip amount;
  - **gratuity:** gratuity, service charge, auto gratuity, included gratuity;
  - **subtotal:** subtotal, sub total, sub-total, merchandise subtotal, items subtotal, item subtotal, order subtotal;
  - **tax:** tax, taxes, sales tax, total tax, tax total, estimated tax, vat, gst, hst, pst, and a **coded tax line** `X = … TAX …` (`T = GA TAX 7.75000 on $12.99
    1.01`: the code is one to three letters or digits before the `=`; the amount is the line's last, never the taxable amount in the label);
  - **order discount** (only between the first subtotal and the first total): discount, discounts, promotion, promotions, coupon, coupons, promo, order discount;
  - **summary charge** (only between the first subtotal and the first total): shipping, shipping & handling, shipping and handling, delivery, delivery fee, service
    fee, handling, surcharge, fee, fees, bag fee, bottle deposit, crv, estimated shipping;
  - **total:** total, grand total, order total, total due, amount due, invoice total, total amount.
  Outside that span a line with such a label is not an anchor. A row printed after the
  document's first total anchor in reading order is never an item: a line with an amount after it that is no anchor, joined line or row of another table is
  listed apart as an **after-the-total line** (a count in the diagnose output, no row, no note). On a dining receipt a `Total` printed after a tip is still a total
  anchor, and which total counts is the dining rule's ([money](money.md#a-dining-receipt)).
- **Which column is what** (`finance/receipt_tables.py`; the printed numbers decide, the model decides nothing). In order: **(a)** quantity and unit price: a pair of
  columns whose product equals a third column on every row printing all three (half up, within one minor unit) are quantity and unit price, the third is the
  line total; **(b)** the column whose signed amounts add up to the **subtotal**: the printed one (or the printed one plus an order discount the subtotal has
  already taken off), else the subtotal worked out from the printed values (total − tax − tip − gratuity − summary charges + order discount) when the total is
  printed; for an invoice the invoice subtotal, else the invoice total − tax − summary charges + discount; **(c)** headings break a tie and are the only guide
  when (a) and (b) decide nothing; **(d)** one amount column is the line total. Which of a quantity and unit price pair is which: the column printing whole numbers or fewer decimals is the
  quantity; failing that a heading; failing that the left one. Every other column is **other** and
  never money (a "was" price, savings, points). A quantity and a unit price printed with no heading, in no column of their own (a lone number in each, no other row
  aligned with it), are read as the row's quantity and unit price only when their product, rounded half up to the places the row's line total prints, is that line total
  and no other pair on the row fits equally well (`2` and `3.459` before `6.92`); otherwise they stay unread. When two columns both add up and no heading decides, the right-most is the line total and a note says so (an
  `item_column` guess). The headings that decide, whole words, case ignored: **line total** (`total`, `amount`, `ext`, `extended`, `line total`, `sum`; `price` only
  when it is the one money heading), **other** (`was`, `reg`, `regular`, `list`, `orig`, `original`, `savings`, `you save`, `points`, `msrp`), **quantity** (`qty`,
  `quantity`, `count`, `units`, or `#`). A table with no item column (a savings summary, a points table, a delivery schedule) is an **other table** and gives
  no lines.
- **A line total worked out.** When an item table prints a quantity and a unit price but no line total column, and the printed amounts do not add up to the
  subtotal but quantity × unit price, half up, of every row adds up to it exactly, each row's line total is that product, marked worked out in its details with the
  note "Line N: no line total is printed; worked out as Q × P = T, which with the other lines makes the subtotal S." (a `line_total_worked_out` guess on
  every such row). Otherwise nothing is worked out: the printed amount is the line total and the item-sum check judges it. Money is never worked out any other way.
- **Money off.** A row printed with a minus (leading or trailing, `0.50-`), parentheses or `CR`, or an unsigned row whose label starts with `coupon`,
  `discount`, `savings`, `you saved`, `instant savings`, `promo` or `markdown`, is money off and its amount is negative; an explicit `+` or `DR` is an amount
  as printed. Where the money off goes is the model's answer as before (a row of its own, or the item's `discount`), with the amount from the print: an item's
  `discount` is the printed money-off row right under it when the model gave one and its amount matches, and otherwise none (a number the model gave is never copied,
  even one printed in the item's own line); a row the model
  calls an item but the print marks money off is recorded as money off with the note ""X" is printed as money off, so it was recorded as money off." (an
  invoice's, as a `credit` line). A returned item keeps its own rule ([money](money.md#returns)).
- **Unit prices.** A unit price with more decimals than the currency allows (`0.085`, `3.459`) is kept exactly as printed text in the item's details and
  its `unit_price_minor` is that price rounded half up; the product check uses the printed price.
- **Summary amounts** come from their anchors: the subtotal, tax, tip, gratuity, order discount and total; an invoice's invoice subtotal, invoice tax, invoice
  total, payments received and balance due; each coded tax line's amount; each tender's amount (its type and last four are the model's, kept only when printed).
  When one kind prints more than one different value, the first on the document's first page in reading order is used with a note naming the others. On a dining
  receipt the total and tip are decided by the dining rule from the printed lines, as before; the anchors do not override it. Else the model's value with the
  citation checks.
- **Summary charges** (shipping, handling, a bag fee) are recorded as an item of their own, described by the printed label, marked as a summary charge in its
  details; it is never part of the item-lines-to-subtotal check and is added in the total check ([money](money.md#item-categories-and-splits)).
- **Nothing dropped silently.** Every line on a text page that holds a label and an amount is an item row, an anchor, a row of another table, a joined line, an
  after-the-total line or an **unplaced line**, listed in a note: "Page N: a printed line wasn't placed in any column, so it wasn't recorded: "…"" (a note, not a
  review reason). A page with an item table lists the unplaced lines of that page; a page with no item table lists none. A row the model did not classify is
  still recorded with its printed label and no category of its own, with the note "Page N: the printed item line "X" wasn't classified, so it was recorded with
  its printed name." (an `unclassified_row` guess). A model line citing an anchor or a total ("Subtotal") is left out with a note; a model line citing no
  engine row keeps its amount only when that amount is printed in the line it cites.
- **Failure.** If the engine raises, the whole receipt or invoice is read like a photographed one with the note "The item lines couldn't be read from the printed
  columns, so the reading's amounts were used; check them." (logged by class and run id, never with document text); in a file of several, every part is read that
  way and the split is unchanged. A page with no item table adds its own note (above) and no review reason.
- **Several receipts in one file** are split as before (the model's `ReceiptStarts`, page and region breaks, the split note until confirmed, your own split
  winning). The engine reads the file once; each part is then read on its own lines, with the rows, anchors and tables that lie in it (a table a split cuts gives each
  part its own rows), its own checks and kind. A part's total closes only that part: where two receipts are printed one above the other on one page and the split
  falls between them, the lower one's rows are its own items, not lines after the upper one's total, and a part left with no row of its own on a page gets that page's
  no-table note. A part decides its own `Shipping`-like lines (the summary charges and order discounts printed between a subtotal and a total) from its own subtotal,
  total and order, never from the whole file's: another receipt's subtotal or total on a neighbouring page makes none of them a charge here; a part with a subtotal
  and no total of its own (the amount due is on the page after it) keeps those printed after its subtotal. The pages are tokenized and their lines classified once
  per file and shared by every part, so the file's table ids are the same in each. A page whose first label-and-amount line is an item row starts a new receipt for the engine.
- **Invoices.** A text-PDF invoice is read by this engine in place of the bill engine: its item table gives the goods and service lines (description, quantity,
  unit price and amount from the cells), and its **tax** (a `tax_fee` line), **summary charges** (`other` lines) and **order discount** (a `credit` line) are lines
  of the invoice too, their amounts from their anchors, in printed order, so its lines still add up to the invoice total. Payments received are the tender anchors
  labelled `amount paid`, `paid`, `payment`, `payments`, `deposit` or `deposits`; several distinct values add up. The invoice keys (invoice number, invoice date)
  and its due date come from the model's summary; invoice amounts come from the anchors. The checks are in [money](money.md#bills-and-their-lines).
- **A file of several invoices is split.** A file that prints an invoice-number key line anywhere (a line starting `invoice number`, `invoice no.`, `invoice no` or
  `invoice #` directly followed by its value) is split by the bill rule ([above](#several-bills-in-one-file)) with two more keys after `account`: **invoice
  number** (the first word of the value, compared without case) and **invoice date** (`invoice date`, read like a statement date). A part's own amount due is
  its invoice **total** or **balance due** anchor. When every part reads as an invoice, each is recorded as its own invoice (segment 0, 1, …) with the split
  note of bills ("Split from a file holding several bills": no review for a certain split; the uncertain-boundary reasons for the rest); a file mixing invoices
  with other bills is read as one document with the note "A part of this file is an invoice, so the file was read as one document." When no part reads as an
  invoice, the invoice keys did not matter and the file is split by the plain bill rule. Two invoices never match as duplicates.
- **What the engine adds and does not add.** No model or network call. No review reason of its own: a receipt or invoice goes to review only when today's checks
  fail after the best choices ([money](money.md#item-categories-and-splits)), when a kept correction is held ([money](money.md#reading-a-statement-or-receipt-again))
  or when an invoice split is uncertain. The anchoring notes ("… has no unambiguous native source column", "N native table row(s) were not accounted for", "A row
  cites several native table rows") are not raised on a page the engine reads. Notes and guesses are kept in the record's `details`, shown with it, and only on a
  receipt or invoice with a text page read by this engine.
- **Evidence.** Every copied amount cites its printed words (a coded tax line cites its own amount, not the taxable amount in its label), and a row with a joined
  side, wrapped, count, weight or reference line cites every line. Find on an item, on a tax line and on the total lights the printed amount.
- **Reading again.** `EXTRACTION_VERSION` is `typed-extraction-v60-investment-engine` (v59 was this engine's): a receipt or invoice read by an older version is read again on **Extract again**;
  one you confirmed or rejected is never rewritten. The same reading gives the same items, amounts, anchors, guesses, notes, evidence and split.
- **Checking it on a real receipt.** `python scripts/statement_diagnose.py "<receipt or invoice PDF>" receipt` prints the engine's shapes and counts only (no model).
  Its first line names the temporary folder it read into, which is deleted at the end. Per page it lists the item tables (each column's edges and zone as a
  percentage of the page width, its kind and role, and how the role was decided), counts of rows, joined lines by kind (wrap, side, count, weight, volume,
  reference), anchors by kind, other tables, after-the-total lines and unplaced lines; the guesses by kind; and, for a file with an invoice-number key line,
  `N invoices: pages …`. It never prints a label, heading word, amount, date, product code or card digit, so its output can be pasted anywhere. It answers how many of
  your receipts are text PDFs, and of which shape.
- **The generator.** `evals/receipt_pdf_layouts.py make(seed, index)` draws one receipt or invoice file's pages and its expected items, summary amounts and split from its
  own inputs, varying kind (POS slip, online order, dining order, fuel, invoice), headings, codes, marks, quantity and unit price columns with and without a line total,
  a was column, count, weight, volume and reference lines, side lines, money off, tax lines, tip and gratuity, summary charges, an order discount, tenders, a
  subtotal printed or not, two pages, one or two receipts a file, whole-number currencies and one to three invoices a file.
  `tests/test_receipt_engine_generator.py` records 120 files of the fixed seed through the real services (`local_model` stubs) and reads each with the engine
  alone; it takes about five minutes ([evals](evals.md#the-two-table-readers) describes the five of them in the eval corpus).
- **Known limits.**
  - Photographed and scanned receipts and invoices, combined images, decimal-comma amounts and a text page with no item table are read as before.
  - A receipt with neither a subtotal nor a tax line, or with money off and no subtotal, has no cross-check, so it waits in To check under today's rules.
  - The words above are a fixed list; a summary line the list does not name is an unplaced line, and a heading it does not know only ties the roles.
  - A quantity-and-price table with no line total column whose printed amounts and products both fail to add up to the subtotal is read with the printed amount as
    the line total, and the item-sum check sends it to review.
  - Accuracy on real receipts is unmeasured: [open work](open-work.md#pdf-table-engine).

### Investment holdings from the printed columns

Code: `documents/holding_tables.py` (rows, columns, sections, joined lines, anchors, other tables, key lines, unplaced lines; every word list below),
`finance/investment_tables.py` (which column of a holding table is the quantity, price, value, cost basis and gain, which candidate is the holdings table, the summary
block's column, cash printed apart, the guesses, the account split and the cells Record reads), `documents/extraction.py` (`anchor_holdings`, `investment_rows`,
`investment_parts`, `holdings_tables_of`), `finance/investments.py` (the store), `finance/provenance.py` (Find). Spec: `specs/pdf-table-engine-investments` (phase 6). Like the
other engines it reads the saved reading's words and their positions, with no model and no network; the same input gives the same tables, roles, guesses, notes and
evidence. What the holdings are for and how they are matched and corrected: [planning](planning.md#reading-statements) and [money](money.md#corrections), "Holdings".

- **Which pages (one path).** Every `embedded_text` page with layout of an `investment_statement` takes its holdings, summary amounts and ending value from the engine. After
  the model classifies the document it is shown the engine's holding tables as cells instead of the reader's printed tables (every `pdf_text` table is dropped, so the
  reader's grid never reaches it), and for each holding names it (description, identifier, instrument class, rate and maturity) citing the row. The quantity, price,
  value and cost basis of every holding are copied from the row's cells in their role columns (a blank cell stays blank; the quantity is kept as printed text), and the model's
  numbers decide nothing there. The ending value is the printed ending-value amount, cited. Activity rows (dated lines, contributions, dividends, fees) stay the model's,
  with today's citation checks; a holding the model names that cites no engine row is kept only when its value is printed in the line it cites. Every other page, a reading
  saved with no layout, a photographed or scanned statement and a file combined from several images are read as before, with the model's values and the citation checks.
  A text page with no holdings table adds the note "Page N: no holdings table was found in the printed columns, so its amounts are the reading's; check them."
- **Rows.** A row starts at a visual line whose first run is text (the label) and that holds an amount token in a later run; no date, symbol or heading is needed. A line whose
  first token is a date is **activity**, never a holding. A percentage (`14.7%`), a date, a ticker, a CUSIP, a rate (`4.25%`) and a maturity date are never money, and
  a number followed by `shares`, `share`, `sh` or `units` is label text inside the label's words, but one quantity (`40 shares`, the unit cited with the number) in a number column: when the run starts with it, it is printed apart from the words before it, or only numbers follow it (FR-178, CR1-2). A footnote mark joined to an amount (`1,423.94*`, `†`, `‡`, or one letter `a` – `e`
  after a digit) is split from the amount and kept as the row's mark. Columns are amounts that line up by right edge, left edge or centre (the statement engine's
  tolerance), with the support of two tokens or of one under a heading, or of an anchor's amount directly under a one-row table in the same column; a whole number
  column is an `integer` column. A text column right of the label whose every cell is one to six capital letters or a nine-character CUSIP is the **symbol column** (its
  heading `Symbol` or `Ticker`, or none); its cells are the row's identifier and are not in the label. Headings (one or two text-only lines directly above the first row, or one
  run over several columns) only label the columns, and their wording is never required. A table continues on the next page when the rows fit the same columns, with or
  without a repeated heading.
- **Lines under a row.** A text-only line directly under a row (within two and a half font sizes) joins that row's label and citations: a wrapped name (`ADMIRAL SHARES`)
  or a line of bond terms (`4.25% 08/15/2030 CUSIP 912828XY1`, a rate, a maturity date and a CUSIP that the model then reads). A cash-word line **inside** the table (between
  its first row and its closing anchor, with an amount in the value column: `Cash & Sweep`, `Money Market Sweep`) is a row, never a cash anchor.
- **Sections.** A text-only line directly above a group of rows inside a table, or directly above its first row, is a **section title** (`Equities`, `Fixed Income`); the next
  `Total <title>` line closes the section (its amount is a section total, checked as C4 below). A table runs from its first row to the
  first holdings-total or ending-value anchor in a value column; a section total does not close it.
- **Summary lines.** A line whose whole label is one of these phrases and that prints an amount is an **anchor**, never a holding, wherever it is printed (`ANCHOR_WORDS` in
  `documents/holding_tables.py`; whole labels, case ignored, `&` as `and`, with `$`, a colon, dot leaders and percentages taken out; the longest phrase wins, so
  `accrued interest` is not `interest` and `total account value` is not `account value`; two or more phrases joined by `and`, `,` or `/` are one label, `Dividends &
  Interest`). A `Total <title>` whose title is the open section's is a section total. A bare `Total` directly under a holding table's last row or section total is the
  holdings total, else an unclassified total. The kinds and words:
  - **ending value:** ending value, ending account value, total account value, account value, total value, ending balance, closing value, net account value, total
    portfolio value;
  - **holdings total:** total holdings, total securities, total investments, total portfolio, total market value (and a bare `Total` as above);
  - **cash** (only outside every table): cash, cash and cash equivalents, cash and sweep, sweep, core position, money market, cash balance;
  - **accrued interest:** accrued interest;
  - **beginning value:** beginning value, beginning balance, beginning account value, opening value, starting value, prior value;
  - **flow:** deposits, contributions, withdrawals, distributions, transfers in, transfers out, dividends, interest, income, fees, charges (out: withdrawals,
    distributions, transfers out, fees, charges; the rest in);
  - **change in value:** change in value, change in market value, market change, investment gain/loss, gain/loss;
  - **information** (kept for the checks, never a value): vested balance, vested value, total cost basis, unrealized gain/loss, estimated annual income, yield, loan balance.
- **Other tables.** A run of rows under a text-only title is a **titled run**: `balance by source`, `by source`, `source` (a balance by source); `asset allocation`, `allocation`,
  `by asset class` (an allocation); `income summary`; `realized gain`, `realized gains`; `activity`, `transactions` (the title matches whole or at the end of a longer title). A run of
  dated rows is always an **activity** table; when the file prints two or more account key lines, the pages before the first (the **preamble**) hold one **household** table of
  their rows. Activity and household tables are never holdings. Every other run of rows, titled or not, is a **candidate**: a titled run still competes for the holdings table, and
  the title only names a candidate that loses.
- **Which column is what** (`finance/investment_tables.py`; the printed numbers decide, the model decides nothing). In order, per candidate table: **(a)** three columns
  q, p, v where, on every row printing all three, `v` is within `q × (p ∓ ½ unit) ∓ ½ minor`, with `unit` one in the price's last printed place and `minor` the currency's
  minor unit (the **rounding range**, exact decimals; a price of `152.347` allows value from `q × 152.3465` up), or the same with the product divided by 100, decided **per
  row** (per share first; per 100 only when per share fails, so a table of shares and bonds is read); at least one row prints all three. Which of the pair is the
  quantity: a heading in `QUANTITY_HEADS` (quantity, qty, shares, units, par, face) or `PRICE_HEADS` (price, unit price, share price, nav) decides; else the column
  whose every value prints two or more decimals is the price when the other has a value with fewer; else the left one is the quantity. When several triples hold, the
  one whose value adds up (b) wins, else the one whose value is the minuend of a cost and gain pair; the other's middle column is a unit cost, `other`. **(b)** the column whose
  amounts add up exactly to a target: the printed holdings total, the ending value less accrued interest, and that less each cash amount printed outside every table.
  **(c)** two other columns where `value − first = second` on every row printing all three are the cost basis and the gain: the one holding a negative amount is the
  gain, else the headings (`COST_HEADS`: cost basis, cost, total cost, basis, adjusted cost; `GAIN_HEADS`: gain/loss, gain, loss, unrealized gain/loss), else the left is the
  cost basis and a `cost_column` guess says so; with no gain column a column is the cost basis only under a cost heading; a column that times the quantity is the cost basis
  is a unit cost, `other`. **(d)** headings break a tie and are the only guide when (a) – (c) decide nothing (`VALUE_HEADS`: market value, value, current value, ending
  value, balance, total value, amount). **(e)** one amount column is the value. Two columns that both add up with no heading to separate them: the right-most is the value,
  and a `value_column` guess says so. Every other column (prior value, `% of account`, yield, estimated income, unit cost) is **other** and never money. A candidate with no
  value column is an other table.
- **Which table is the holdings.** The candidates whose value column adds up to a target (any candidate, when only one exists) compete: the one with a quantity × price
  column wins, else the one the model's holding rows cite, else the first in reading order with a `holdings_table` guess. A balance by source beside a funds table
  that prints units and a price loses to it; two tables that both add up with no units are the model's choice. Losers are other tables, named by their title. A part may hold
  several holding tables (sections over pages count as one).
- **Per 100.** A bond, Treasury or CD priced per 100 (`10,000 × 99.875 ÷ 100`) is read per row from the same range, so it needs no word, and its printed price
  (`99.875`) is kept as printed text: a price with more than two decimals is stored with its `price_text` as printed and its price is that rounded half up, whichever way the
  statement was read ([money](money.md#corrections)).
- **The summary block.** Consecutive anchor lines of the kinds beginning value, flow, change in value and ending value form a block. With two amount columns the
  **this-period** column is the one headed `this period`, `current period`, `this statement`, `month` or `quarter`, else the left-most; the other column is never read. Each
  flow is signed (a printed minus or parentheses; an unsigned withdrawal, distribution, transfer out, fee or charge is money out). A block printing beginning, change and
  ending values adds one check (C3). A whole-number currency's flow under 1,000 prints without a separator and is read as an integer, not an amount, so the block drops it
  ([open work](open-work.md#pdf-table-engine)).
- **Ending value and cash printed apart.** The ending value is the part's ending-value anchors in reading order, the first on its first page (else the first in reading order,
  for a part with none there); another with a different value is kept with the note "The ending value is printed as A and B; A, the first on page N, was used." A cash anchor
  printed outside every table is **cash printed apart** when the table holdings do not make the ending value less accrued interest and they do with that cash: it is recorded as a
  holding of class cash with its printed label and amount (one more holding). Otherwise a cash anchor is information. Accrued interest is no holding.
  The household page never decides an account's ending value: its anchors and summary blocks are left out of every part's ending, holdings total, accrued interest and cash
  (their rows keep their own cross-check, CR1-1).
- **Checks** (`cross_checks`, [planning](planning.md#reading-statements)). C1 per holding printing quantity, price and value (the rounding range, per 100 for a bond,
  Treasury or CD); C2 the holdings (less cash printed apart) to a printed holdings total, and all the holdings, cash printed apart and accrued interest to the ending value;
  C3 the summary block; C4 each section total (a note when it fails, never an issue) and each household row that prints the account's last four and its ending value. A
  failing C1 – C3 is an issue on the value, so the statement waits in Review; nothing else the engine finds is an issue. C1's bounds are rounded outward to the minor unit.
- **Nothing dropped silently.** Every label-and-amount line on a text page is a row, a joined line, an anchor, a row of an other table or an **unplaced line**: a line with an
  amount outside every column of a page that holds a holding table (a lone stray amount) is listed in the note "Page N: a printed line wasn't placed in any column, so it
  wasn't recorded: "…"". A page with a layout and no holding table lists none. A row the model did not name is still recorded with its printed label (the symbol column's cell
  as its identifier, class `other`) and the note "Page N: the printed holding line "X" wasn't classified, so it was recorded with its printed name." (an `unclassified_row`
  guess). A model holding that cites a total or an anchor is left out with a note; two model holdings on one row keep the first; one citing only a joined line is kept with its
  holding. A model holding citing no engine row and no printed value is left out with a note (no holding is made without a value). The guesses are notes, never issues.
- **Failure.** If the engine raises, the whole statement is read like a scanned one with the note "The holdings couldn't be read from the printed columns, so the reading's
  amounts were used; check them." (logged by class and run id, never with document text); the rule never splits the file, though a split you made yourself still holds,
  each part read that way. A failure at any engine step (a part's read, the table choice or the account split) does the same: the statement is read like a scan with the note,
  and a split you made yourself is kept (FR-191, CR1-3). On those pages `unresolved_columns` is not raised (the printed grids are dropped anyway). A page with no holdings table adds its own note (above).
- **The ending value is checked after the question.** The model is asked for the summary first. Its ending value skips the citation check only when the printed ending
  amount is certain to replace it (the part has a holdings table and an ending anchor). Once the holdings are chosen with the model's citations the table choice can move; a
  run whose final ending value is still the model's and not printed fails without a retry ("Extraction failed validation: ending_value: …"). The model's ending value is
  never stored unchecked.
- **Several accounts in one file.** A file that prints two or more account key lines (`account number`, `account no.`, `account no`, `account #`, whole words anywhere on the
  line, followed by an optional `:`, `#` or dot leaders and a value of digits, hyphens and masking characters with at least four digits; a bare `Account XXXX-1111`, or the
  household page's own lines, is none) is split **by the rule**: the pages before the first key line are the preamble, a key line opens a block at its page and a page without
  one continues it; consecutive blocks of one last four merge when at most one has an ending-value anchor or their ending values are equal; two or more blocks left with
  none uncertain make a certain split. **Uncertain** (a page printing two different last fours, non-adjacent blocks of one account, a block with no holding table or no
  ending value) is one statement with the review issue "This statement may hold more than one account (accounts ending A and B on pages P); its holdings were read as one
  account. Check them." Part 0 starts at the file's first line (so it holds the preamble and may cite its household page); a part's account is its first key line's last four,
  not the model's reference. Each account is judged by its own currency (one code printed in its own lines, else the file's home currency; the household page's lines are left
  out, so a cover naming another code is not the account's, FR-182, CR1-4, CR2-1). Each part is classified once for the file (one classification, then a summary and a rows question per part), read on its own lines (its tables,
  anchors, checks and guesses are its own, so one account's total never closes another's table) and recorded as its own statement, with the record note "This file holds N
  accounts, so each was read as its own statement." A split you made or confirmed wins and adds none. A split read again as one file keeps each account's value by account and date.
- **Pages the user sees.** The investment record on the document page lists the statement's holdings (name, value) with Find on each and Find on the ending value, and the notes
  under "Notes from the reading"; Find lights the row's lines and the cited cell's word (account 2222's Find cites its own ending value, never the first account's). Notes,
  guesses and checks are in the run's result (`details.notes`, `details.guesses`, `cross_checks`) and in `GET /api/investments/valuations/{id}`
  (`notes`, `holdings`). The Investments page shows a price printed with more than two decimals as printed (`23.4567`).
- **What the engine adds and does not add.** No model or network call, and one additive column (`investment_valuations.price_text`, migration 085, no data change; rows from
  before have none). No review reason of its own: a statement goes to review only when C1 – C3 fail, an uncertain split, a held correction ([money](money.md#corrections)) or the
  checks of today. Purchase confirmations and tax forms are not read by it ([open work](open-work.md#pdf-table-engine)).
- **Evidence.** Every copied amount cites its printed words; a holding cites its row line and every joined line, and its locator names the cells of its value, quantity,
  price and cost basis. No evidence-link rows are written; Find reads the run's result.
- **Reading again.** `EXTRACTION_VERSION` is `typed-extraction-v60-investment-engine`: a statement read by an older version is read again on **Extract again**; one you
  confirmed or rejected is never rewritten. The same reading gives the same holdings, amounts, guesses, notes, evidence and split; a second reading updates a holding's
  value row in place (same id and creation time) and a held correction waits for the reading that lists the holding again ([money](money.md#corrections)).
- **Checking it on a real statement.** `python scripts/statement_diagnose.py "<statement PDF>" investment` prints the engine's shapes and counts only (no model). Its first
  line names the temporary folder it read into, which is deleted at the end. Per page it lists the holding tables (each column's kind, alignment, edges and zone as whole percents
  of the page width, its role and how it was decided: product, sum, arithmetic, heading, single or guess), counts of rows, joined lines, sections, anchors by kind, other tables by
  kind and unplaced lines; C1, C2 and C3 as `yes`, `no` or `not printed`; the guesses by kind; and `N accounts: pages …`. It never prints a label, heading word, amount, quantity,
  date or account digit, so its output can be pasted anywhere. It answers how many of your statements are text PDFs, and of which shape.
- **The generator.** `evals/investment_pdf_layouts.py make(seed, index)` draws one statement file's pages and its expected holdings, ending values, checks, guesses and split from its
  own inputs, varying the kind (brokerage, retirement plan, HSA), headings (known, unknown or none, one or two lines), column order, a symbol column or the ticker in the label or
  none, quantities with 0 – 4 decimals and prices with 2 – 4 decimals (some only within the range), value-only rows, bonds and CDs per 100, cost and gain, a unit cost, a prior value and
  `% of account`, sections with totals, cash as a row or printed apart, accrued interest, a summary block of one or two columns or none, a balance by source, an activity table, wrapped
  names, two pages, one to three accounts a file and a whole-number currency. `tests/test_investment_engine_generator.py` records 120 files of the fixed seed through the real services
  (`local_model` stubs, half with wrong model numbers) and reads each with the engine alone; it takes about three minutes ([evals](evals.md#the-two-table-readers) describes the
  four of them in the eval corpus).
- **Known limits.**
  - Photographed and scanned statements, combined images, decimal-comma amounts and a text page with no holdings table are read as before.
  - A table with no heading that prints price left of quantity with every quantity at two or more decimals reads quantity and price swapped (both orders hold the range, so the
    value is right): the generator keeps clear of it.
  - The words above are a fixed list; a summary line the list does not name is an unplaced line or a row, and a heading it does not know only ties the roles.
  - A whole-number currency's summary flows or change under 1,000 are dropped from the block, a summary heading pair less than 15 pt apart reads as one, and a block column within
    14 pt of a table cell's edge merges with it: the generator keeps clear of these layouts (`AVOIDED` in `evals/investment_pdf_layouts.py`).
  - Accuracy on real statements is unmeasured: [open work](open-work.md#pdf-table-engine).

### Model runs, queues and cancellation

- **Telemetry** (`model_runs`, migration 010). Every model request records:
  - the task, the run it belongs to, the model id, the server-reported identity and the prompt version;
  - time to first token, prompt and completion tokens, generation rate, total model time and bytes;
  - the finish reason, including for failed and cancelled requests.

  Server `timings`/`usage` are used when reported; otherwise the rate is estimated and labelled `estimated`. The data
  is shown under **Processing → Model runs** and per run on the document page.
- **Model identity.** A fingerprint of the server's `/v1/models` entry. Finished readings are reused only for the same
  identity. If the server can't identify the model, nothing is reused.
- **Queues.** Capture (filesystem) and inference (model, one at a time) run independently. Browsing, moving,
  importing, reviewing and most settings work while a model generates.
- **Cancellation.** The sidebar activity indicator and **Processing → Now running** offer **Cancel**.
  - The worker is released at once. The HTTP exchange runs on a helper thread, because Windows can't interrupt a
    blocked receive.
  - The socket is shut down so the server stops at its next token, and the image-preparation child is killed.
  - Cancelled runs are marked `cancelled` and never publish.
- **Interrupted runs.** Runs interrupted by a restart become retryable ([operations](operations.md#background-work)).

### Reasoning runs (API only)

The original line-by-line "financial reasoning" analysis is no longer shown in the interface. Typed extraction, the
deterministic checks and the decision model do its job. The service remains at
`POST /api/documents/{id}/reasoning-runs` (`documents/reasoning.py`):
- **Input and output.** It reads one saved transcription, never calling the vision model again. Every fact must cite
  a transcription line with an exact quote.
- **Prompt versions.** Version 2 requires one row per printed item and accounts for every non-blank line. Version 3
  separates unreviewed values from ambiguous ones (null).
- **Retries.** At most one correction request follows a validation failure.
- **Limits.** Input is capped at 64 KiB of lines and output at 8,192 tokens. Results are never authoritative.
- **Reviewer.** If **Independent checks** is on, the reviewer runs after it
  ([assistant](assistant.md#the-independent-reviewer)).

## Decision models

A decision model answers typed questions with probabilities instead of text. A yes/no question ("is this claim
supported by its cited line?") returns the probability of yes. A pick-one question ("what kind of document is this?")
returns a probability for every option. They are also called System One models, after TypeSafe's Jev.

The app uses one for its **independent checks**, chosen in **Settings → Independent checks**. Laya, the in-process
checkpoint used before, was removed on 2026-10-03. Code: `models/decisions.py`. Eval task: `evals/tasks/decisions.py`.

**What it checks**
- **Every ledger extraction** (`ExtractionService.assess`):
  - a shadow classification over `DOCUMENT_TYPES`, shown for reference only;
  - a support score for every proposed header value and row, against the lines it cites;
  - a value below `SUPPORT_THRESHOLD` (0.8) sends the record to review with a reason.
- **Reasoning runs**, when Independent checks uses the decision model (the reviewer's provider `decision`,
  `decision_review`).

**Advisory only.** The scores can send a record to review, but they never approve, reject or file one.
- A failed or unreachable decision model never fails an extraction; the error is saved beside the record.
- The result is saved under `"decision"`, with the provider, model id, calibration temperature and a calibrated flag.
- The decision setting is part of the run options, so changing the model starts a new run.
- Extractions saved before 2026-10-03 carry Laya's result under `"laya"`; the document page still shows it.

**Why only a veto.** Scores earn routing or gating authority only after calibration on real documents. The old Laya
checkpoint showed why: on real Target receipts it scored exact totals correctly (0.94 for the printed total, 0.03 for a
wrong one), but gave a correct merchant taken from the footer 0.17, and classified a receipt as a bill with 95%
confidence.

| Provider | Server | How probabilities are read |
|---|---|---|
| LM Studio | Any model in LM Studio 0.3.39 or later | The options get one-letter labels, and the model is asked for one token on `/v1/responses` with `top_logprobs: 20`. (LM Studio's `/v1/chat/completions` accepts `logprobs` but returns none.) |
| System One server | Any server speaking TypeSafe's `POST /v1/systemone` contract | The server returns the probabilities itself (`noul`, or `probabilities` per option). |

**LM Studio provider**
- **Reading the token.** The label's probability is read from the first token's top log-probabilities. Variants of
  one label (`" A"`, `"a"`) are merged, and the result is renormalized over the labels.
- **Coverage** is the share of that token's probability that landed on the labels. Below 0.5, the answer is unknown,
  never guessed. The usual cause is a thinking model whose first token is `<think>`; use a model that answers directly,
  or one fine-tuned for decisions (for example Winnow-12B).
- **Requests.** There is one request per question. The state comes first, so LM Studio's prefix cache reuses it.
- **Residency.** Decision requests go through the same eject-then-load step as every other model task
  ([operations](operations.md#local-models)).
- **Still to check:** the `/v1/responses` log-probability shape against the installed LM Studio
  ([open work](open-work.md)).

**System One server**
- **Kev** (Apache-2.0, Qwen3.5 0.8B–9B and Qwen3.8 27B): run `python -m kev.serve --run jaredpalmer/kev-4b --port 8009`,
  then set the URL to `http://127.0.0.1:8009/v1`. Kev ships fitted temperatures. Kev-0.8B needs about 4 GB of VRAM and
  can sit beside LM Studio; Kev-4B needs about 17 GB and has to take turns with it.
- **Winnow's own llama.cpp-based server** also works. In LM Studio, use Winnow through the LM Studio provider instead.
- The app doesn't manage this server's loading. Each state is one request, with all its questions.

**Rules for both providers**
- **Local only.** Both accept loopback URLs only. Hosted Jev or any other remote endpoint is refused.
- **Size limit.** States over 24 KiB are refused, never truncated.
- **Test connection** (`POST /api/decision-model-tests`) asks one fixed yes/no question about a made-up sentence, never
  document content.
- **Shared GPU.** With the LM Studio provider, the decision model is shared under the role `home-manager/decision`, and
  the relay forwards `/v1/responses` for that role only. A System One server stays on this PC.

**Calibration.** `calibration_temperature` (default 1.0) divides the log-probabilities before they are normalized.
`calibrated` records that the temperature was fitted on this household's documents. Both come from an eval run, never
from a guess. Until a model is calibrated, the review scope and the document page say so. To fit the temperature:
1. Add candidates with a `decision` model to `evals/models.toml`.
2. Run `python -m evals.tasks --tasks decisions`. The cases classify every synthetic document, and check true and
   planted-wrong claims for each synthetic receipt's merchant, date and total.
3. The report gives each candidate's accuracy, expected calibration error, Brier score, and the temperature that
   minimises log loss (with the log loss before and after).
4. Confirm the result on your own documents ([evals](evals.md)), then put the fitted temperature in `decision.json`.
   The Settings form keeps the saved calibration values when you save.

## Searching document text

Search and the assistant can use the words inside documents, not only their names. A local SQLite FTS5 index covers
every saved reading (migration 042, `library/text_index.py`). No model and no GPU are involved.

- **Why not RAG.** Money documents are already read line by line into typed ledger records, each value citing its
  source line, and money questions are answered from those records by exact SQL. Retrieving text chunks for them
  would miss rows and leave the arithmetic to a small model. The index exists for prose documents (insurance, leases,
  loans, employment and tax letters), whose clauses have no ledger rows. Embeddings stay deferred until keyword
  retrieval measurably misses.
- **Passages.** `document_passages` holds eight consecutive non-blank lines of one page, overlapping by two lines so a
  phrase broken across lines still matches. Each passage keeps its line ids.
- **Full-text table.** `document_passages_fts` is an external-content FTS5 table (`unicode61`, diacritics removed,
  prefix indexes), kept in step by triggers.
- **What is indexed.** Only finished readings (`succeeded`/`partial`) are indexed. Queries join through the library's
  `text_run_id`, so only a document's current reading matches.
- **When it is built.**
  - `ReceiptService.publish` indexes a reading as it is saved. A failure is logged and never fails the reading.
  - At library open, readings not yet indexed (or indexed under older rules, `INDEX_VERSION`) are indexed on the
    capture queue.
  - `home-manager index-documents --rebuild` rebuilds the index with the app closed.
- **Removal.** Emptying Trash removes passages through their `parse_runs` foreign key.
- **Query safety.** Typed words become quoted FTS phrases. All words must appear, and the last may be unfinished.
  Operators, quotes and colons are never passed through.
- **Search results.** `LibraryStore.documents(query=…)` also matches passages.
  - Each matched row carries `match: {snippet, line_ids}`. The snippet marks matched words with `\x02…\x03`, which the
    browser turns into `<mark>` from text nodes.
  - The link opens `#/documents/ID?lines=…`, selecting those lines in the text.
- **Global search.** `GET /api/search?q=` searches documents (title, merchant, file name, text), transactions,
  inventory items and accounts. The sidebar search box (<kbd>Ctrl</kbd>+<kbd>K</kbd> or <kbd>/</kbd>) opens
  `#/search?q=`, grouped by kind, each group with "View all".
- **Assistant.** `search_documents` and `get_document_text` answer from passages, with cited lines
  ([assistant](assistant.md)).
- **Limits.**
  - Keyword search doesn't find synonyms: "excess" won't find "deductible".
  - A misread word can only be found as it was misread.
  - CSV and Excel imports have no transcription, so they aren't indexed.
