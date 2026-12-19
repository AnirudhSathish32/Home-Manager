"use strict";
// Donate documents (docs/evals.md): check a record against its original, field by field, then
// save a donation file the person hands over themselves. A check is a label for testing; it never changes records.
const DONATE_TYPES = {receipt: "Receipt", bill: "Bill", bank_statement: "Bank statement", credit_card_statement: "Card statement", paystub: "Pay stub",
                      statement: "Statement", income_record: "Pay stub"};
const DONATE_SOURCES = {phone_photo: "Phone photo", scan: "Scan", screenshot: "Screenshot", native_pdf: "PDF with text", image_pdf: "Scanned PDF"};
const DONATE_FILE_LIMIT = 200;  // What one donation file holds (api.py DonationExport, donations.py MAX_BUNDLE_CASES).
const DONATE_STATES = [["correct", "Correct"], ["fixed", "Fixed"], ["unchecked", "Not checked"]];
const PAY_LINE_GROUPS = [["earnings", "Earnings"], ["pre_tax", "Before tax"], ["tax", "Tax"], ["post_tax", "After tax"], ["employer_paid", "Paid by employer"]];
let donateCheck = null, donateImageURL = null, donateBoxes = [], donatePage = 1, donateRowsTouched = false;

async function openDonate(route) {
  const checking = Boolean(route.id);
  $("donate-list-view").hidden = checking; $("donate-check-view").hidden = !checking;
  $("donate-start").hidden = true;
  if (checking) return openDonationCheck(route.id);
  // Check and donate (document_v2.js) lands on #/donate?record=receipt:12: the list with that document's Start checking on top.
  const landing = /^(receipt|income_record):(\d+)$/.exec(route.params?.get("record") || "");
  return Promise.all([loadDonations(), landing ? showDonateStart(landing[1], Number(landing[2])) : null]);
}

// Start checking: the one place a manual check is made from a document page. Nothing exists until the person clicks it.
async function showDonateStart(recordType, recordId) {
  const shown = await api(`/api/donations/records/${recordType}/${recordId}`);
  if (shown.check) { location.replace(`#/donate/${shown.check.id}`); return; }  // It already has a check: go straight to it.
  const panel = $("donate-start"), button = $("donate-start-button");
  $("donate-start-error").textContent = "";
  $("donate-start-note").textContent = shown.action === "check_and_donate"
    ? `${shown.name}: you haven't confirmed this record, so no field can be called correct. Check each value against the original, then it can be donated.`
    : shown.action ? `${shown.name}: you can also check each value against the original yourself, instead of donating it from its document page.`
    : `${shown.name}: ${shown.reason || "This document can't be donated."}`;
  button.hidden = !shown.action; button.disabled = false;
  button.onclick = async () => {
    button.disabled = true; $("donate-start-error").textContent = "";
    try {
      const check = await api("/api/donations/checks", {method: "POST", body: JSON.stringify({record_type: recordType, record_id: recordId})});
      location.hash = `#/donate/${check.id}`;
    } catch (error) { $("donate-start-error").textContent = error.message; button.disabled = false; }
  };
  panel.hidden = false;
}

// The list: finished checks to donate, and documents to check ------------------------------------------------

function donationBadge(status) {
  return statusBadge(status === "checked" ? "donation_checked" : "donation_draft");
}

async function loadDonations() {
  const [data, bulk] = await Promise.all([api("/api/donations"), api("/api/donations/from-review")]);
  const checks = $("donate-checks"), candidates = $("donate-candidates");
  checks.replaceChildren(); candidates.replaceChildren();
  let ticks = DONATE_FILE_LIMIT, notOpened = 0;  // Only finished checks not yet in a file are pre-ticked, at most what one file holds.
  for (const check of data.checks) {
    const finished = check.status === "checked", fresh = finished && !check.exported_in;
    const row = document.createElement("tr"), pick = document.createElement("td"), box = document.createElement("input");
    box.type = "checkbox"; box.value = check.id; box.disabled = !finished;
    box.checked = fresh && ticks > 0; if (box.checked) ticks -= 1;
    box.setAttribute("aria-label", `Include ${check.name}`); pick.append(box); row.append(pick);
    const name = document.createElement("td"), link = element("a", check.name);
    link.href = `#/donate/${check.id}`; name.append(link); row.append(name);
    cell(row, DONATE_TYPES[check.document_type]); cell(row, DONATE_SOURCES[check.source_kind]);
    cell(row, check.built_from ? "From your review" : "Checked here");
    const state = document.createElement("td"); state.append(donationBadge(check.status));
    if (finished && !check.opened_at) {  // OD-7: a check added from a document page or in bulk is drawn by the person only once they open it.
      row.dataset.notOpened = ""; notOpened += 1;
      state.append(" ", statusBadge("donation_not_opened"));
    }
    if (check.exported_in) state.append(element("small", `In ${check.exported_in}`, "donate-in-file"));
    row.append(state);
    const when = document.createElement("td"); when.append(element("time", dateText(check.updated_at.slice(0, 10)))); row.append(when);
    checks.append(row);
  }
  if (!data.checks.length) tableMessage(checks, 7, "No documents checked yet. Add the ones you've confirmed above, or choose one below to start.");
  showDonateSelection();
  const reminder = $("donate-review-reminder");
  reminder.hidden = !notOpened;
  reminder.textContent = notOpened ? `${notOpened} check${notOpened === 1 ? "" : "s"} not opened yet. Open ${notOpened === 1 ? "it" : "each"} to black out account numbers and other details before you save the donation file.` : "";
  showDonateBulk(bulk);
  for (const item of data.candidates) {
    const row = document.createElement("tr");
    cell(row, item.name); cell(row, DONATE_TYPES[item.record_type]);
    const when = document.createElement("td"); when.append(element("time", item.document_date ? dateText(item.document_date) : "—")); row.append(when);
    const action = document.createElement("td");
    if (item.check_id) {
      const link = element("a", item.check_status === "checked" ? "Checked · view" : "Continue checking"); link.href = `#/donate/${item.check_id}`; action.append(link);
    } else {
      action.append(asyncButton("Check", async () => {
        const check = await api("/api/donations/checks", {method: "POST", body: JSON.stringify({record_type: item.record_type, record_id: item.id})});
        location.hash = `#/donate/${check.id}`;
      }));
    }
    row.append(action); candidates.append(row);
  }
  if (!data.candidates.length) tableMessage(candidates, 4, "No receipts, statements or pay stubs have been read from a document yet.");
}

function donateTicked() { return [...document.querySelectorAll("#donate-checks input:checked")]; }
function showDonateSelection() {
  const count = donateTicked().length, line = $("donate-selection");
  line.textContent = `${count} ticked · a file holds at most ${DONATE_FILE_LIMIT}`;
  line.dataset.over = count > DONATE_FILE_LIMIT ? "true" : "false";
}
$("donate-checks").addEventListener("change", showDonateSelection);

// Bulk: documents accepted into the ledger, added by file type. The server answers in batches (a time budget), so the page asks again from the cursor.
function showDonateBulk(bulk) {
  for (const kind of Object.keys(DONATE_SOURCES)) {
    const count = bulk.kinds[kind] || 0;
    $(`donate-bulk-${kind}`).querySelector(".donate-bulk-count").textContent = `${count} waiting`;
  }
}

async function donateBulkAdd(sourceKind) {
  const buttons = [...document.querySelectorAll("#donate-bulk button")], status = $("donate-bulk-status"), skippedList = $("donate-bulk-skipped");
  for (const button of buttons) button.disabled = true;
  skippedList.replaceChildren();
  let added = 0, after = null;
  const skipped = [];
  try {
    for (;;) {
      status.textContent = added || skipped.length ? `Adding… ${added} added so far.` : "Adding…";
      const batch = await api("/api/donations/from-review", {method: "POST", body: JSON.stringify({source_kind: sourceKind, after})});
      added += batch.added; skipped.push(...batch.skipped);
      if (!batch.next || !batch.remaining || batch.next === after) break;  // Done, or no progress (never loop on one cursor).
      after = batch.next;
    }
    status.textContent = `Added ${added} document${added === 1 ? "" : "s"}.${skipped.length ? ` ${skipped.length} could not be added:` : ""}`;
  } catch (error) {
    status.textContent = `Added ${added} document${added === 1 ? "" : "s"} before it stopped: ${error.message || error}`;
  } finally {
    for (const item of skipped) skippedList.append(element("li", `${item.name}: ${item.reason}`));
    for (const button of buttons) button.disabled = false;
  }
  await loadDonations();
}
for (const kind of Object.keys(DONATE_SOURCES)) $(`donate-bulk-add-${kind}`).addEventListener("click", () => donateBulkAdd(kind));
$("donate-bulk-all").addEventListener("click", () => donateBulkAdd(null));

$("donate-export").addEventListener("click", async () => {
  const button = $("donate-export"), ids = donateTicked().map(box => Number(box.value));
  const donor = $("donate-donor").value.trim();
  if (!ids.length) { notice("Tick at least one checked document to donate.", true); return; }
  if (ids.length > DONATE_FILE_LIMIT) { notice(`A donation file holds at most ${DONATE_FILE_LIMIT} documents. You ticked ${ids.length}; untick ${ids.length - DONATE_FILE_LIMIT} and save again.`, true); return; }
  if (donor && !/^[a-z0-9-]{1,16}$/.test(donor)) { notice("The donor ID uses lowercase letters, digits and dashes, at most 16 characters.", true); $("donate-donor").focus(); return; }
  button.disabled = true;
  try {
    const bundle = await api("/api/donations/bundles", {method: "POST", body: JSON.stringify({check_ids: ids, donor: donor || null})});
    const response = await fetch(`/api/donations/bundles/${bundle.name}`, {headers: {"Authorization": `Bearer ${token}`}});
    if (!response.ok) { const body = await response.json().catch(() => ({})); throw new Error(body.detail || "The donation file could not be saved."); }
    const url = URL.createObjectURL(await response.blob());
    const link = element("a"); link.href = url; link.download = bundle.name;
    document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    notice(`Saved ${bundle.name} with ${bundle.cases} document${bundle.cases === 1 ? "" : "s"}. Hand it to the person collecting donations; nothing was sent.${bundle.with_reading >= 1 ? ` ${bundle.with_reading} of them include the model's reading of the text.` : ""}`);
    await loadDonations();  // Each check now says which file it went into, and the next file starts from the ones that haven't.
  } catch (error) { notice(error, true); } finally { button.disabled = false; }
});

// One check: the original beside the values ---------------------------------------------------------------------

async function openDonationCheck(id) {
  donateCheck = await api(`/api/donations/checks/${id}`);
  donateBoxes = donateCheck.redactions.map(box => ({...box})); donatePage = 1; donateRowsTouched = false;
  $("donate-check-title").textContent = `Check this ${DONATE_TYPES[donateCheck.document_type].toLowerCase()}`;
  $("donate-check-state").replaceChildren(donationBadge(donateCheck.status));
  // The document's own page, at the version this check is of: its record, history and every other action (docs/evals.md "Donating documents").
  $("donate-open-document").href = `#/documents/${donateCheck.document_id}?version=${donateCheck.blob_hash}`;
  $("donate-source-kind").value = donateCheck.source_kind;
  $("donate-error").textContent = "";
  const pages = $("donate-page"); pages.replaceChildren();
  for (let number = 1; number <= donateCheck.pages; number += 1) pages.add(new Option(`${number} of ${donateCheck.pages}`, String(number)));
  pages.parentElement.hidden = donateCheck.pages < 2;
  renderDonationFields(); renderDonationRows(); renderLockedTax(); renderTaxEditor(); setDonateRedacting(false);
  await showDonationPage(1);
  // A finished check is locked until Change answers. A built check follows its record: its answers stay locked, and only the file type and
  // the blacked-out areas can change (Edit answers here makes it a draft to check by hand).
  const locked = donateCheck.status === "checked", built = Boolean(donateCheck.built_from);
  for (const control of $("donate-check-view").querySelectorAll(".record-pane input, .record-pane select, .record-pane .donate-check button, #donate-add-row, #donate-redact, #donate-clear-boxes, .donate-row-remove"))
    control.disabled = locked && !(built && ["donate-source-kind", "donate-redact", "donate-clear-boxes"].includes(control.id));
  const note = $("donate-built-note");
  note.hidden = !built; note.replaceChildren();
  if (built) {
    note.append(`This check follows your ${donateCheck.built_from === "review" ? "review" : "corrections"} of the record: it is rebuilt from the record when you open it and when you save a donation file, so its answers stay locked. You can black out areas and change the file type.`);
    if (donateCheck.stale) note.append(" ", element("strong", `It can't be donated now: ${donateCheck.stale}`, "donate-built-stale"));
  }
  $("donate-edit-answers").hidden = !built;
  $("donate-save").textContent = built ? "Save" : locked ? "Change answers" : "Save for later";
  $("donate-finish").hidden = locked;
  $("donate-check-title").focus({preventScroll: true});
}

function stateButtons(current, onChange, label) {
  const group = element("div", "", "donate-check"); group.setAttribute("role", "group"); group.setAttribute("aria-label", label);
  for (const [state, text] of DONATE_STATES) {
    const button = element("button", text, "small"); button.type = "button"; button.dataset.state = state;
    button.setAttribute("aria-pressed", String(state === current));
    button.addEventListener("click", () => onChange(state));
    group.append(button);
  }
  return group;
}
function pressState(group, state) {
  for (const button of group.querySelectorAll("button")) button.setAttribute("aria-pressed", String(button.dataset.state === state));
}

function fieldInput(field, value) {
  if (field.kind === "choice") {  // A receipt's kind: one of the server's options, or nothing while none was read.
    const select = document.createElement("select");
    if (!value) select.add(new Option("—", ""));
    for (const option of field.options) select.add(new Option(option[0].toUpperCase() + option.slice(1), option));
    select.value = value || ""; return select;
  }
  const input = document.createElement("input");
  input.type = field.kind === "date" ? "date" : "text"; input.value = value;
  if (field.kind === "money") { input.inputMode = "decimal"; input.autocomplete = "off"; }
  if (field.kind === "currency") { input.maxLength = 3; input.autocapitalize = "characters"; }
  input.maxLength = input.maxLength > 0 ? input.maxLength : 200;
  return input;
}

function renderDonationFields() {
  const body = $("donate-fields"); body.replaceChildren();
  for (const field of donateCheck.fields) {
    const row = document.createElement("tr"); row.dataset.name = field.name; row.dataset.state = field.state;
    const label = element("th", field.label); label.scope = "row";
    label.append(element("small", `Read as ${field.proposed || "nothing"}`, "donate-read")); row.append(label);
    const holder = document.createElement("td"), input = fieldInput(field, field.input);
    input.id = `donate-field-${field.name}`; input.setAttribute("aria-label", `${field.label} on the document`);
    if (field.kind === "money") holder.className = "numeric";
    holder.append(input); row.append(holder);
    const states = stateButtons(field.state, state => {
      if (state === "correct") input.value = field.input;  // Correct means the value as shown before any typing.
      row.dataset.state = state; pressState(states, state);
    }, `Check ${field.label}`);
    input.addEventListener("input", () => { row.dataset.state = input.value === field.input ? row.dataset.state : "fixed"; pressState(states, row.dataset.state); });
    const check = document.createElement("td"); check.append(states);
    if (donateCheck.worked_out?.includes(field.name)) {  // OD-8: the app worked this out, so it is never called correct (a built check) or advised on (by hand).
      const worked = element("p", "", "donate-worked-out small muted");
      worked.append(icon("calculator"), donateCheck.built_from ? "Worked out by the app, not read from the document, so it isn't checked."
                                                               : "Worked out by the app: check whether the document prints it");
      check.append(worked);
    }
    row.append(check);
    body.append(row);
  }
}

function rowControl(column, value) {
  if (column.kind === "group") {
    const select = document.createElement("select");
    for (const [key, text] of PAY_LINE_GROUPS) select.add(new Option(text, key));
    select.value = value || "earnings"; return select;
  }
  return fieldInput(column, value);
}

function addDonationRow(values) {
  const row = document.createElement("tr");
  for (const column of donateCheck.columns) {
    const td = document.createElement("td"), control = rowControl(column, values[column.name] ?? "");
    control.dataset.column = column.name; control.setAttribute("aria-label", column.label);
    control.addEventListener(control.tagName === "SELECT" ? "change" : "input", () => { donateRowsTouched = true; taxEditor?.itemChanged(row); });
    if (column.kind === "money") td.className = "numeric";
    td.append(control); row.append(td);
  }
  const remove = document.createElement("td"), button = element("button", "Remove", "small donate-row-remove"); button.type = "button";
  button.addEventListener("click", () => { donateRowsTouched = true; row.remove(); $("donate-rows-complete").checked = false; taxEditor?.removeItem(row); });
  remove.append(button); row.append(remove);
  $("donate-rows").append(row);
  return row;
}

function renderDonationRows() {
  const head = document.createElement("tr");
  for (const column of donateCheck.columns) head.append(Object.assign(element("th", column.label), {scope: "col"}));
  head.append(Object.assign(element("th", ""), {scope: "col"})); head.lastChild.append(element("span", "Remove", "visually-hidden"));
  $("donate-rows-head").replaceChildren(head);
  $("donate-rows").replaceChildren();
  for (const item of donateCheck.rows) addDonationRow(Object.fromEntries(Object.entries(item).map(([name, value]) => [name, value.input])));
  $("donate-rows-complete").checked = donateCheck.rows_complete === true;
  $("donate-rows-note").textContent = `Home Manager listed ${donateCheck.proposed_rows} row${donateCheck.proposed_rows === 1 ? "" : "s"}. Fix any wrong value, remove rows that aren't on the document, and add missing ones. Rows count only once you tick the box below.`;
}
$("donate-add-row").addEventListener("click", () => {
  donateRowsTouched = true;
  $("donate-rows-complete").checked = false;
  const row = addDonationRow({});
  taxEditor?.addItem(row);
  row.querySelector("input, select")?.focus();
});

function donationAnswers(finish) {
  const fields = {};
  for (const row of $("donate-fields").querySelectorAll("tr")) fields[row.dataset.name] = {text: row.querySelector("input, select").value.trim() || null, state: row.dataset.state};
  const rows = [...$("donate-rows").querySelectorAll("tr")].map(row =>
    Object.fromEntries([...row.querySelectorAll("[data-column]")].map(control => [control.dataset.column, control.value.trim() || null])));
  const complete = $("donate-rows-complete").checked;
  const rowsState = donateRowsTouched ? "fixed" : complete ? "correct" : donateCheck.rows_state;
  return {fields, rows, ...(taxEditor ? {tax: taxEditor.answers()} : {}), rows_state: rowsState, rows_complete: rowsState === "unchecked" ? null : complete,
          source_kind: $("donate-source-kind").value, redactions: donateBoxes, finish};
}

async function saveDonationCheck(finish) {
  $("donate-error").textContent = "";
  if (donateCheck.built_from) {  // Only the file type and the blacked-out areas; the server refuses answers for a check that follows its record.
    try {
      donateCheck = await api(`/api/donations/checks/${donateCheck.id}`, {method: "PUT", body: JSON.stringify({source_kind: $("donate-source-kind").value, redactions: donateBoxes})});
    } catch (error) { $("donate-error").textContent = error.message; throw error; }
    notice("Saved. Your blacked-out areas and file type are kept with the check.");
    await openDonationCheck(donateCheck.id);
    return;
  }
  if (donateCheck.status === "checked") {  // Reopen: back to a draft that can be changed and finished again.
    await api(`/api/donations/checks/${donateCheck.id}/reopen`, {method: "POST"});
    await openDonationCheck(donateCheck.id);
    return;
  }
  try {
    donateCheck = await api(`/api/donations/checks/${donateCheck.id}`, {method: "PUT", body: JSON.stringify(donationAnswers(finish))});
  } catch (error) { $("donate-error").textContent = error.message; throw error; }
  if (finish) { notice("Check finished. It's ready to donate."); location.hash = "#/donate"; }
  else { notice("Saved. You can finish this check later."); await openDonationCheck(donateCheck.id); }
}
$("donate-edit-answers").addEventListener("click", async () => {
  if (!await confirmAction({title: "Edit the answers yourself?", message: "This check stops following your review. It becomes a draft you check field by field: values stay, but nothing is called correct until you say so.",
                            confirmLabel: "Edit answers here"})) return;
  const button = $("donate-edit-answers"); button.disabled = true;
  try {
    await api(`/api/donations/checks/${donateCheck.id}/reopen`, {method: "POST"});
    await openDonationCheck(donateCheck.id);
  } catch (error) { $("donate-error").textContent = error.message; } finally { button.disabled = false; }
});
for (const [id, finish] of [["donate-save", false], ["donate-finish", true]]) {
  $(id).addEventListener("click", async () => {
    const button = $(id); button.disabled = true;
    try { await saveDonationCheck(finish); } catch (error) { if (!$("donate-error").textContent) notice(error, true); } finally { button.disabled = false; }
  });
}

// The page image and its blacked-out areas ---------------------------------------------------------------------

async function showDonationPage(number) {
  donatePage = number; $("donate-page").value = String(number);
  const expected = donateCheck.id;
  const response = await fetch(`/api/donations/checks/${expected}/pages/${number}`, {headers: {"Authorization": `Bearer ${token}`}});
  if (!response.ok || donateCheck?.id !== expected) return;
  if (donateImageURL) URL.revokeObjectURL(donateImageURL);
  donateImageURL = URL.createObjectURL(await response.blob());
  $("donate-image").src = donateImageURL;
  drawDonationBoxes();
}
$("donate-page").addEventListener("change", () => showDonationPage(Number($("donate-page").value)).catch(error => notice(error, true)));

function placeBox(node, box) {
  // Positions are fractions of the page; the browser only places them, the server applies them.
  node.style.left = `${box.x * 100}%`; node.style.top = `${box.y * 100}%`; node.style.width = `${box.w * 100}%`; node.style.height = `${box.h * 100}%`;
}
function drawDonationBoxes() {
  const layer = $("donate-boxes"); layer.replaceChildren();
  for (const box of donateBoxes.filter(item => item.page === donatePage)) { const node = element("div", "", "donate-box"); placeBox(node, box); layer.append(node); }
  const count = donateBoxes.length;
  $("donate-clear-boxes").textContent = count ? `Remove blacked-out areas (${count})` : "Remove blacked-out areas";
}
function setDonateRedacting(on) {
  $("donate-redact").setAttribute("aria-pressed", String(on));
  $("donate-redact").textContent = on ? "Done blacking out" : "Black out an area";
  $("donate-frame").classList.toggle("drawing", on);
}
$("donate-redact").addEventListener("click", () => setDonateRedacting($("donate-redact").getAttribute("aria-pressed") !== "true"));
$("donate-clear-boxes").addEventListener("click", async () => {
  if (!donateBoxes.length) return;
  if (!await confirmAction({title: "Remove blacked-out areas?", message: "Every page will be donated without the areas you blacked out, unless you draw them again.",
                            confirmLabel: "Remove them", danger: true})) return;
  donateBoxes = []; drawDonationBoxes();
});

(() => {
  const frame = $("donate-frame");
  let start = null, pending = null;
  const point = event => {
    const rect = frame.getBoundingClientRect();
    return {x: Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width)), y: Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height))};
  };
  const shape = (a, b) => ({page: donatePage, x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), w: Math.abs(a.x - b.x), h: Math.abs(a.y - b.y)});
  frame.addEventListener("pointerdown", event => {
    if (!frame.classList.contains("drawing") || event.button !== 0) return;
    event.preventDefault(); frame.setPointerCapture(event.pointerId);
    start = point(event); pending = element("div", "", "donate-box pending"); $("donate-boxes").append(pending); placeBox(pending, shape(start, start));
  });
  frame.addEventListener("pointermove", event => { if (start) placeBox(pending, shape(start, point(event))); });
  frame.addEventListener("pointerup", event => {
    if (!start) return;
    const box = shape(start, point(event)); start = null; pending.remove(); pending = null;
    if (box.w < 0.005 || box.h < 0.005) return;
    if (donateBoxes.length >= 50) { notice("Use at most 50 blacked-out areas.", true); return; }
    donateBoxes.push({...box, w: Math.min(box.w, 1 - box.x), h: Math.min(box.h, 1 - box.y)}); drawDonationBoxes();
  });
})();

// Read-only text keeps the check's controls and the manual form independent of review evidence.
function renderLockedTax() {
  $("donate-check-view").querySelector(".donate-locked-tax")?.remove();
  if (donateCheck.status !== "checked" || donateCheck.document_type !== "receipt") return;
  const section = element("section", "", "donate-locked-tax");
  $("donate-rows-title").before(section);
  section.append(element("h3", "Tax evidence"));
  const tax = donateCheck.tax_context;
  if (!tax) {
    section.append(element("p", "Item marks, coded tax lines and coverage are not checked."));
    return;
  }
  const states = {correct: "Correct", fixed: "Fixed", unchecked: "Not checked"};
  function answer(component, display) {
    if (!component) return "Not checked";
    return `${component.value === null ? "Blank" : display ?? component.value} · ${states[component.state]}`;
  }
  const marks = new Map(tax.marks.map(mark => [mark.row, mark]));
  donateCheck.rows.forEach((row, i) => {
    section.append(element("p", `Item ${i + 1} · ${row.description.display} · Mark ${answer(marks.get(i))}`, "small"));
  });
  section.append(element("strong", tax.lines_complete ? "Complete list of coded tax lines" : "Tax line completeness not checked"));
  if (tax.lines_complete && !tax.lines.length) section.append(element("p", "No coded tax lines."));
  tax.lines.forEach((line, i) => {
    const money = donateCheck.tax_money[i];
    section.append(element("p", `Line ${i + 1} · ${answer(line.code)} · Rate ${answer(line.rate_text)} · Taxable ${answer(line.taxable_minor, money.taxable_minor)} · Tax ${answer(line.amount_minor, money.amount_minor)}`, "small"));
  });
  section.append(element("strong", "Coverage"));
  section.append(element("p", tax.coverage.length ? "Only listed marks are checked." : "No assignments checked.", "small"));
  for (const entry of tax.coverage) {
    const targets = entry.lines.map(i => `Line ${i + 1} (${tax.lines[i].code.value})`);
    section.append(element("p", `${entry.mark} · ${targets.join(", ") || "None"}`, "small"));
  }
}

// Keep snapshots taken at assignment time. Never rebuild an old choice from today's positions on Save.
let taxEditor = null;
function renderTaxEditor() {
  const root = document.querySelector(".donate-tax-editor");
  root.replaceChildren();
  taxEditor = null;
  root.hidden = !donateCheck.tax_edit || donateCheck.status === "checked";
  if (root.hidden) return;
  const form = donateCheck.tax_edit, original = new Set(form.coverage.map(c => c.mark));
  const choices = new Map(form.coverage.map(c => [c.mark, {
    ...c, lines: c.lines.map(line => typeof line === "number" ? form.bindings[line] : line)
  }])), invalid = new Set();
  const names = {code: "Code", rate_text: "Rate (%)", taxable_minor: "Taxable", amount_minor: "Tax amount"};
  const marks = element("div"), lines = element("div"), links = element("div"), warning = element("p", "", "error-text");
  warning.setAttribute("role", "status");
  const rows = () => [...$("donate-rows").rows];
  const blank = () => ({text: "", state: "unchecked"});
  let next = 0;
  const fresh = () => "new-" + (++next);
  const markOf = item => item.mark.text.replace(/\s/g, "").toUpperCase();
  function button(label, fn) {
    const node = element("button", label, "small");
    node.type = "button"; node.addEventListener("click", fn);
    return node;
  }
  function checkbox(label, checked, fn) {
    const node = element("label", "", "check-field"), box = element("input");
    box.type = "checkbox"; box.checked = checked;
    box.addEventListener("change", () => fn(box.checked));
    node.append(box, " " + label);
    return node;
  }
  function cell(label, component, changed, money = false) {
    const node = element("div", "", "donate-tax-cell"), field = element("label", label), input = element("input");
    input.value = component.text;
    if (money) { input.inputMode = "decimal"; input.className = "numeric"; }
    const group = stateButtons(component.state, state => {
      component.state = state; pressState(group, state);
    }, label);
    input.addEventListener("input", () => {
      component.text = input.value;
      component.state = "unchecked"; pressState(group, "unchecked"); changed();
    });
    field.append(input); node.append(field, group);
    return node;
  }
  function invalidate(predicate) {
    for (const [mark, choice] of choices) {
      if (predicate(choice)) { invalid.add(mark); choices.delete(mark); }
    }
    renderLinks();
  }
  function itemChanged(row) {
    const item = row.taxItem;
    invalidate(c => c.mark === markOf(item) || c.items.some(i => i.handle === item.handle));
    row.markLabel.firstChild.nodeValue = itemLabel(row);
  }
  function itemLabel(row) {
    return "Item " + (rows().indexOf(row) + 1) + " · " + row.querySelector("input").value + " · Mark";
  }
  function renderMarks() {
    marks.replaceChildren();
    for (const row of rows()) {
      const node = cell(itemLabel(row), row.taxItem.mark, () => itemChanged(row));
      row.markLabel = node.querySelector("label");
      marks.append(node);
    }
  }
  function renderLines() {
    lines.replaceChildren();
    form.lines.forEach((line, i) => {
      const group = element("div", "", "donate-tax-line");
      group.append(element("strong", "Line " + (i + 1)));
      const changed = () => invalidate(c => c.lines.some(t => t.handle === line.handle));
      for (const [key, label] of Object.entries(names))
        group.append(cell(label, line[key], changed, key.endsWith("_minor")));
      group.append(button("Remove line " + (i + 1), async () => {
        if (!await confirmAction({title: "Remove this tax line?", message: "Assignments to it will need checking again.", confirmLabel: "Remove line"})) return;
        form.lines.splice(i, 1); complete.querySelector("input").checked = false;
        renderLines(); changed();
      }));
      lines.append(group);
    });
  }
  function assign(mark, selected) {
    const items = rows().filter(row => markOf(row.taxItem) === mark).map(row => ({
      handle: row.taxItem.handle, ...Object.fromEntries([...row.querySelectorAll("[data-column]")].map(c => [c.dataset.column, c.value.trim()]))
    }));
    const targets = form.lines.filter(line => selected.has(line.handle)).map(line => ({
      handle: line.handle, ...Object.fromEntries(Object.keys(names).map(k => [k, line[k].text]))
    }));
    choices.set(mark, {decision: "assign", mark, items, lines: targets});
    invalid.delete(mark); renderLinks();
  }
  function clear(mark) {
    choices.delete(mark); invalid.delete(mark); renderLinks();
  }
  function renderLinks() {
    links.replaceChildren();
    warning.textContent = invalid.size ? "Assignment cleared for " + [...invalid].join(", ") + ". Choose again or leave unchecked." : "";
    if (invalid.size) warning.append(" ", button("Leave unchecked", () => { invalid.clear(); renderLinks(); }));
    for (const mark of new Set(rows().map(row => markOf(row.taxItem)).filter(Boolean))) {
      const group = element("div", "", "donate-actions"), choice = choices.get(mark);
      group.setAttribute("role", "group"); group.setAttribute("aria-label", "Coverage for " + mark);
      const selected = new Set(choice?.lines.map(line => line.handle));
      group.append(element("strong", mark));
      form.lines.forEach((line, i) => group.append(checkbox("Line " + (i + 1) + " · " + line.code.text, selected.has(line.handle), on => {
        if (on) selected.add(line.handle); else selected.delete(line.handle);
        if (selected.size) assign(mark, selected); else clear(mark);
      })));
      for (const [label, active, fn] of [["None", choice && !selected.size, () => assign(mark, new Set())],
                                        ["Not checked", !choice, () => clear(mark)]]) {
        const control = button(label, fn);
        control.setAttribute("aria-pressed", String(Boolean(active))); group.append(control);
      }
      links.append(group);
    }
  }
  const complete = checkbox("Every coded tax line is listed", form.lines_complete, () => {});
  root.append(element("h3", "Tax evidence"), element("p", "Check each value separately. Clear a value and choose Fixed to record a blank.", "muted small"),
              marks, element("h4", "Coded tax lines"), lines, button("Add tax line", () => {
                form.lines.push({handle: fresh(), ...Object.fromEntries(Object.keys(names).map(k => [k, blank()]))});
                complete.querySelector("input").checked = false;
                renderLines(); renderLinks(); lines.lastChild.querySelector("input").focus();
              }), complete, element("h4", "Coverage"), warning, links);
  rows().forEach((row, i) => { row.taxItem = form.items[i]; });
  renderMarks(); renderLines(); renderLinks();
  taxEditor = {
    itemChanged,
    addItem(row) { row.taxItem = {handle: fresh(), mark: blank()}; renderMarks(); },
    removeItem(row) { invalidate(c => c.items.some(i => i.handle === row.taxItem.handle)); renderMarks(); },
    answers() {
      if (invalid.size) {
        warning.querySelector("button").focus();
        throw new Error("Choose coverage again or select Leave unchecked.");
      }
      // Send each captured endpoint once, even when every mark covers every line.
      const bindings = [], indices = new Map();
      const coverage = [...choices.values()].map(choice => ({...choice, lines: choice.lines.map(line => {
        if (!indices.has(line.handle)) indices.set(line.handle, bindings.push(line) - 1);
        return indices.get(line.handle);
      })}));
      return {...form, bindings, items: rows().map(row => row.taxItem), lines_complete: complete.querySelector("input").checked,
              coverage, cleared: [...original].filter(mark => !choices.has(mark))};
    }
  };
}
