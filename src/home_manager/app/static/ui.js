"use strict";
// Shared interface primitives (docs/ui.md "Design system"). Each returns a DOM node; no framework, no build step.

// Icon paths adapted from Lucide (ISC License, https://lucide.dev). Drawn inline so the CSP needs no extra sources.
const ICONS = {
  home: ["m3 10 9-7 9 7", "M5 9v12h14V9", "M9 21v-8h6v8"],
  trend: ["m3 17 6-6 4 4 8-8", "M15 7h6v6"],
  "chart-line": ["M3 3v16a2 2 0 0 0 2 2h16", "m19 9-5 5-4-4-3 3"],
  "receipt-tax": ["M4 2v20l2-1 2 1 2-1 2 1 2-1 2 1 2-1 2 1V2l-2 1-2-1-2 1-2-1-2 1-2-1-2 1Z", "m9 15 6-6", "M9 9h.01", "M15 15h.01"],
  sliders: ["M4 21v-7", "M4 10V3", "M12 21v-9", "M12 8V3", "M20 21v-5", "M20 12V3", "M2 14h4", "M10 8h4", "M18 16h4"],
  check: ["M20 6 9 17l-5-5"],
  "check-circle": ["circle", "m9 12 2 2 4-4"],
  alert: ["m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3", "M12 9v4", "M12 17h.01"],
  "x-circle": ["circle", "m15 9-6 6", "m9 9 6 6"],
  clock: ["circle", "M12 6v6l4 2"],
  loader: ["M21 12a9 9 0 1 1-6.219-8.56"],
  octagon: ["M12 16h.01", "M12 8v4", "M15.312 2a2 2 0 0 1 1.414.586l4.688 4.688A2 2 0 0 1 22 8.688v6.624a2 2 0 0 1-.586 1.414l-4.688 4.688a2 2 0 0 1-1.414.586H8.688a2 2 0 0 1-1.414-.586l-4.688-4.688A2 2 0 0 1 2 15.312V8.688a2 2 0 0 1 .586-1.414l4.688-4.688A2 2 0 0 1 8.688 2z"],
  slash: ["circle", "m4.9 4.9 14.2 14.2"],
  dashed: ["dashed-circle"],
  pause: ["circle", "M10 15V9", "M14 15V9"],
  half: ["circle", "M12 2a10 10 0 0 1 0 20z"],
  info: ["circle", "M12 16v-4", "M12 8h.01"],
  x: ["M18 6 6 18", "m6 6 12 12"],
  more: ["M5 12h.01", "M12 12h.01", "M19 12h.01"],
  wallet: ["M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2a1 1 0 0 0-1-1", "M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4"],
  file: ["M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z", "M14 2v4a2 2 0 0 0 2 2h4", "M16 13H8", "M16 17H8", "M10 9H8"],
  activity: ["M22 12h-4l-3 9L9 3l-3 9H2"],
  settings: ["m9 3-.6 2.2-2 .9-2.1-.6-2 3.5 1.5 1.6v2.8L2.3 15l2 3.5 2.1-.6 2 .9L9 21h4l.6-2.2 2-.9 2.1.6 2-3.5-1.5-1.6v-2.8L19.7 9l-2-3.5-2.1.6-2-.9L13 3Z", "M11 12m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0"],
  inbox: ["M22 12h-6l-2 3h-4l-2-3H2", "M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"],
  folder: ["M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"],
  transfer: ["M8 3 4 7l4 4", "M4 7h16", "m16 21 4-4-4-4", "M20 17H4"],
  "arrow-left": ["m12 19-7-7 7-7", "M19 12H5"],
  "chevron-right": ["m9 18 6-6-6-6"],
  "chevron-left": ["m15 18-6-6 6-6"],
  plus: ["M5 12h14", "M12 5v14"],
  "arrow-up": ["m5 12 7-7 7 7", "M12 19V5"],
  "arrow-down": ["M12 5v14", "m19 12-7 7-7-7"],
  "trending-down": ["M22 17 13.5 8.5 8.5 13.5 2 7", "M16 17h6v-6"],
  gift: ["M3 8h18v4H3z", "M12 8v13", "M19 12v7a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-7", "M7.5 8a2.5 2.5 0 0 1 0-5C11 3 12 8 12 8s1-5 4.5-5a2.5 2.5 0 0 1 0 5"],
  message: ["M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"],
  search: ["M11 11m-8 0a8 8 0 1 0 16 0a8 8 0 1 0-16 0", "m21 21-4.3-4.3"],
  "list-checks": ["m3 17 2 2 4-4", "m3 7 2 2 4-4", "M13 6h8", "M13 12h8", "M13 18h8"],
  pie: ["M21 12c.552 0 1.005-.449.95-.998a10 10 0 0 0-8.953-8.951c-.55-.055-.998.398-.998.95v8a1 1 0 0 0 1 1z", "M21.21 15.89A10 10 0 1 1 8 2.83"],
  calendar: ["M8 2v4", "M16 2v4", "M3 10h18", "M5 4h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z"],
  bank: ["M3 22h18", "M6 18v-7", "M10 18v-7", "M14 18v-7", "M18 18v-7", "m12 2 8 5H4z"],
  package: ["M11 21.73a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73z", "M12 22V12", "m3.3 7 8.7 5 8.7-5"],
  // Inventory v2: a warranty, and a return.
  "shield-check": ["M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z", "m9 12 2 2 4-4"],
  "undo-2": ["M9 14 4 9l5-5", "M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5a5.5 5.5 0 0 1-5.5 5.5H11"],
  // Processing v2: Data health.
  "heart-pulse": ["M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z", "M3.22 12H9.5l.5-1 2 4.5 2-7 1.5 3.5h5.27"],
  users: ["M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2", "M9 7m-4 0a4 4 0 1 0 8 0a4 4 0 1 0-8 0", "M22 21v-2a4 4 0 0 0-3-3.87", "M16 3.13a4 4 0 0 1 0 7.75"],
  menu: ["M4 6h16", "M4 12h16", "M4 18h16"],
  paperclip: ["m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48"],
  // Provenance and trace marks (trace.js, docs/ui.md "Observability components").
  refresh: ["M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8", "M21 3v5h-5", "M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16", "M8 16H3v5"],
  user: ["M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2", "M12 7m-4 0a4 4 0 1 0 8 0a4 4 0 1 0-8 0"],
  "scan-text": ["M3 7V5a2 2 0 0 1 2-2h2", "M17 3h2a2 2 0 0 1 2 2v2", "M21 17v2a2 2 0 0 1-2 2h-2", "M7 21H5a2 2 0 0 1-2-2v-2", "M7 8h8", "M7 12h10", "M7 16h6"],
  upload: ["M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4", "m17 8-5-5-5 5", "M12 3v12"],
  calculator: ["M6 2h12a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2z", "M8 6h8", "M16 14v4", "M16 10h.01", "M12 10h.01", "M8 10h.01", "M12 14h.01", "M8 14h.01", "M12 18h.01", "M8 18h.01"],
  pencil: ["M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z", "m15 5 4 4"],
  // Records v2: Trash in the folder tree and Empty trash.
  "trash-2": ["M3 6h18", "M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6", "M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2", "M10 11v6", "M14 11v6"],
  "book-open": ["M12 7v14", "M3 18a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3z"],
};
const SVG = "http://www.w3.org/2000/svg";
function icon(name, className = "icon") {
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true"); svg.setAttribute("focusable", "false");
  svg.setAttribute("class", className);
  for (const path of ICONS[name] || []) {
    const shape = document.createElementNS(SVG, path.endsWith("circle") ? "circle" : "path");
    if (path.endsWith("circle")) {
      shape.setAttribute("cx", "12"); shape.setAttribute("cy", "12"); shape.setAttribute("r", "10");
      if (path === "dashed-circle") shape.setAttribute("stroke-dasharray", "3.2 3.2");
    } else shape.setAttribute("d", path);
    if (name === "half" && path.startsWith("M12 2")) shape.setAttribute("fill", "currentColor");
    svg.appendChild(shape);
  }
  return svg;
}

// How a CD's or Treasury's date reads (Investments and Home).
const MATURITY_STATES = {matures: "matures", redeemable: "can be cashed from", matured: "matured"};

// One status vocabulary for the whole application: internal value -> [label, tone, icon].
const STATUS = {
  proposed: ["Proposed", "info", "dashed"], needs_review: ["Needs review", "warning", "alert"],
  verified: ["Verified", "positive", "check-circle"], rejected: ["Rejected", "neutral", "x-circle"],
  checked: ["Checked automatically", "positive", "check-circle"],
  queued: ["Queued", "neutral", "clock"], running: ["Processing", "info", "loader"],
  succeeded: ["Done", "positive", "check"], completed: ["Completed", "positive", "check"],
  partial: ["Partly done", "warning", "half"], failed: ["Failed", "danger", "octagon"],
  interrupted: ["Interrupted", "warning", "pause"], cancelled: ["Cancelled", "neutral", "slash"],
  cancel_requested: ["Cancelling", "neutral", "loader"], imported: ["Imported", "positive", "check"],
  not_imported: ["Not imported", "neutral", null], not_extracted: ["Not extracted", "neutral", null],
  payment_found: ["Payment found", "positive", "check"], due: ["Due", "neutral", "clock"], overdue: ["Overdue · no payment found", "danger", "alert"],
  past_due_no_payment_found: ["Past due · no payment found", "danger", "alert"],
  posted_credit_found: ["Credit posted", "positive", "check"], evidence_only_not_settled: ["Refund not yet posted", "warning", "clock"],
  counted_from_receipt: ["Counted from the receipt", "info", "file"],
  // A receipt that gives money back, or that both buys and returns (docs/money.md "Returns"); the server sends sale_label.
  return: ["Return", "info", null], exchange: ["Exchange", "info", null],
  // Document summary states (docs/documents.md "Browsing the library").
  not_read: ["Not read yet", "neutral", null], read: ["Read, not recorded", "neutral", "file"], recorded: ["Recorded", "positive", "check-circle"],
  not_tracked: ["Filed — not tracked", "neutral", "file"],
  // Budgets, bills and inventory.
  on_track: ["On track", "info", "check"], ahead_of_pace: ["Ahead of pace", "warning", "alert"], over: ["Over budget", "danger", "octagon"],
  within: ["Within budget", "positive", "check"], not_started: ["Not started", "neutral", "clock"],
  over_plan: ["Over plan", "danger", "octagon"], within_plan: ["Within plan", "positive", "check"],
  past_due_unpaid: ["Past due · marked unpaid", "danger", "alert"], paid: ["Paid", "positive", "check"],
  in_stock: ["In stock", "neutral", null], finished: ["Finished", "neutral", "check"], thrown_out: ["Thrown out", "neutral", "x-circle"], returned: ["Returned", "neutral", "slash"], ended: ["Ended", "neutral", "slash"],
  // A warranty (Inventory v2): in force, or ending within 30 days.
  warranty_active: ["In force", "positive", "check-circle"], warranty_ending: ["Ends within 30 days", "warning", "clock"],
  // Spending items: a charge confirmed by a statement line and a receipt, or known from only one of them.
  reconciled: ["Reconciled", "positive", "check-circle"], receipt: ["Receipt only", "info", "file"], statement: ["Statement only", "neutral", null],
  bill: ["Bill only", "info", "file"], paystub: ["Pay stub only", "info", "wallet"],
  // Where a ledger row comes from (Transactions › Charges; docs/money.md "Bills and their lines", "Money in and paystubs").
  src_receipt: ["Receipt", "neutral", "receipt-tax"], src_bill: ["Bill", "neutral", "file"], src_paystub: ["Pay stub", "neutral", "wallet"],
  // A bill's tag on Records and the document page.
  bill_doc: ["Bill", "info", "file"],
  // Investment accounts: a statement value waiting for the user, or an account left out of totals.
  value_to_confirm: ["New value to confirm", "info", "dashed"], removed: ["Removed", "neutral", "slash"],
  // A value worked out from a CD's or Treasury's terms, and one that has matured and waits for an answer.
  estimated: ["Estimated", "neutral", "clock"], matured: ["Matured", "warning", "alert"], coming_due: ["Coming due", "info", "clock"],
  // A value from a crypto market price (Settings turns prices on); a pension, which pays an income instead of holding a balance.
  quote: ["Market price", "neutral", "clock"], pension_income: ["Pays an income", "neutral", null],
  // A 529 withdrawal not yet marked qualified or not.
  unmarked: ["Not marked", "warning", "alert"],
  // A tax form's box compared with what is recorded for its account.
  rmd_taken: ["Taken", "positive", "check-circle"], tax_match: ["Matches", "positive", "check-circle"], tax_differs: ["Differs", "warning", "alert"], tax_unlinked: ["No account", "neutral", null],
  // Family members' copies (Settings → Profiles & family).
  current: ["Up to date", "positive", "check"], waiting: ["Waiting for their data", "neutral", "clock"],
  ready_to_import: ["Ready to import", "neutral", null], in_trash: ["In Trash", "neutral", null], process_failed: ["Couldn't process", "danger", "octagon"],
  // Donation checks (Donate documents): being checked, or finished and ready to donate.
  donation_draft: ["Being checked", "neutral", "clock"], donation_checked: ["Ready to donate", "positive", "check-circle"],
  donation_not_opened: ["Not opened", "warning", "alert"],
  // Tax Zen (finance/tax_zen.py status_of): where the year ends against the household's aim.
  tax_zen: ["Tax Zen", "positive", "check-circle"], tax_watch: ["Close · watch it", "info", "clock"], tax_at_risk: ["On track · could turn", "warning", "clock"],
  tax_action: ["Change recommended", "warning", "alert"], tax_review: ["Check the return first", "warning", "alert"],
  tax_insufficient: ["Not enough to go on", "neutral", "clock"], tax_unsupported: ["Not covered", "neutral", "slash"],
  // A traced figure (trace.js): not yet confirmed, or its inputs changed since it was last shown.
  unconfirmed: ["Unconfirmed", "warning", "alert"], stale: ["Changed", "warning", "refresh"],
  // Where an input came from (docs/ui.md "Trace contract"); provenanceBadge() replaces the label with the server's details.
  prov_manual: ["Entered", "neutral", "user"], prov_extracted: ["Read by model", "info", "scan-text"], prov_imported: ["Imported", "neutral", "upload"],
  prov_computed: ["Worked out", "neutral", "calculator"], prov_override: ["Changed by hand", "info", "pencil"], prov_rule: ["Rule", "neutral", "book-open"],
  prov_rate: ["Exchange rate", "neutral", "trend"],
  // A ledger rule broken (Processing › Data health; finance/health.py severities), or none.
  health_error: ["Error", "danger", "octagon"], health_warning: ["Warning", "warning", "alert"], health_info: ["Note", "neutral", "info"],
  health_ok: ["No problems found", "positive", "check-circle"],
  // A pipeline stage with nothing queued or running (Processing v2).
  idle: ["Idle", "neutral", null],
};
// How often a recurring bill is paid, as shown to people.
const FREQUENCY_LABELS = {weekly: "Weekly", monthly: "Monthly", quarterly: "Quarterly", semiannual: "Every 6 months", annual: "Yearly"};
// A recurring payment is a bill (important to the user) or a subscription (less so); the user decides.
const RECURRING_KIND_LABELS = {bill: "Bill", subscription: "Subscription"};
function kindSelect(kind, onChange) {
  const select = document.createElement("select");
  for (const [key, label] of Object.entries(RECURRING_KIND_LABELS)) select.add(new Option(label, key));
  select.value = kind || "bill";
  select.addEventListener("change", () => onChange(select.value));
  return select;
}
// Receipt categories are stored in lower case ("dining"); shown capitalized.
function categoryLabel(category) {
  return category ? category.replace(/^./, character => character.toUpperCase()) : "Uncategorized";
}
function statusLabel(status) {
  return STATUS[status]?.[0] || String(status || "").replaceAll("_", " ").replace(/^./, character => character.toUpperCase());
}
// label replaces the status's own words and keeps its tone and icon (provenance badges carry the server's details).
function setStatusBadge(target, status, prefix = "", label = null) {
  const [, tone = "neutral", glyph = null] = STATUS[status] || [];
  target.className = "status-badge"; target.dataset.status = status || ""; target.dataset.tone = tone;
  target.replaceChildren(...(glyph ? [icon(glyph, status === "running" ? "icon spin" : "icon")] : []), document.createTextNode(prefix + (label ?? statusLabel(status))));
  return target;
}
function statusBadge(status, prefix = "", label = null) { return setStatusBadge(document.createElement("span"), status, prefix, label); }
// A receipt's Return or Exchange tag from the server's sale_label, or nothing for a sale. Wrapped so the tag keeps its
// own width in a stretching column; block puts it on its own line (under an amount in a table cell).
// A bill (a receipt with document_kind 'bill', or a document whose record is one: ledger_kind) gets its Bill tag the same way.
function saleBadges(record, {block = false} = {}) {
  const tags = [];
  if (record?.document_kind === "bill" || record?.ledger_kind === "bill") tags.push(statusBadge("bill_doc"));
  if (record?.sale_label) tags.push(statusBadge(record.sale_label.toLowerCase()));
  return tags.map(tag => { const wrap = element(block ? "div" : "span", "", "sale-tag"); wrap.append(tag); return wrap; });
}

// Money: the server supplies exact display text such as "-1,234.56 USD". This only rearranges that text
// (sign, symbol); it never parses a number or does arithmetic.
const CURRENCY_SYMBOLS = {USD: "$", CAD: "$", AUD: "$", NZD: "$", MXN: "$", EUR: "€", GBP: "£", INR: "₹", JPY: "¥"};
let homeCurrency = "";
// magnitude: no sign glyph at all (not even "−") and no direction; the label beside it says which way (a tax figure).
function amount(value, {signed = true, magnitude: unsigned = false} = {}) {
  const text = typeof value === "string" ? value : value?.display;
  const span = element("span", "", "amount");
  const match = /^(-)?([\d,]+(?:\.\d+)?) ([A-Z]{3})$/.exec(text || "");
  if (!match) { span.textContent = text ?? "—"; return span; }
  const [, minus, magnitude, currency] = match, zero = /^[0,.]+$/.test(magnitude);
  const direction = minus ? "out" : zero ? "zero" : "in";
  if (unsigned) signed = false;
  const sign = unsigned ? "" : minus ? "−" : signed && !zero ? "+" : "";
  if (signed) { span.dataset.direction = direction; span.appendChild(element("span", direction === "out" ? "money out " : direction === "in" ? "money in " : "", "visually-hidden")); }
  const symbol = currency === homeCurrency ? CURRENCY_SYMBOLS[currency] : "";
  // A fixed-width sign slot keeps magnitudes aligned in a column (MASTER.md "Components": table).
  if (signed) span.appendChild(element("span", sign, "sign"));
  else if (sign) span.appendChild(document.createTextNode(sign));
  span.appendChild(document.createTextNode(symbol ? `${symbol}${magnitude}` : `${magnitude} ${currency}`));
  span.title = text;
  return span;
}

// Dates: ISO in, "Sep 24, 2026" out, always with the year; the ISO value stays available as a tooltip.
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function dateText(iso) {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
  if (!match) return iso || "—";
  const [, year, month, day] = match;
  return `${MONTHS[Number(month) - 1]} ${Number(day)}, ${year}`;
}
// A period: "Aug 15 – Sep 14, 2026" within one year, "Dec 15, 2026 – Jan 14, 2027" across two.
function dateRangeText(start, end) {
  const from = /^(\d{4})-\d{2}-\d{2}/.exec(start || ""), to = /^(\d{4})-\d{2}-\d{2}/.exec(end || "");
  if (!from || !to) return `${dateText(start)} – ${dateText(end)}`;
  return from[1] === to[1] ? `${dateText(start).replace(/, \d{4}$/, "")} – ${dateText(end)}` : `${dateText(start)} – ${dateText(end)}`;
}
const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
function monthText(iso) {
  // A YYYY-MM month (or a date's month): "September 2026".
  const match = /^(\d{4})-(\d{2})/.exec(iso || "");
  return match ? `${MONTH_NAMES[Number(match[2]) - 1]} ${match[1]}` : iso || "—";
}
function dateDisplay(iso) {
  const time = document.createElement("time"); time.textContent = dateText(iso);
  if (iso) { time.dateTime = iso; time.title = iso; }
  return time;
}

// A statement's dates, its fields and its transaction table's rows, as MM/DD/YYYY (docs/ui.md "Money and dates on screen").
function dateNumericText(iso) {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
  return match ? `${match[2]}/${match[3]}/${match[1]}` : (iso || "—");
}
// The same as a <time>, the ISO date its datetime.
function dateNumeric(iso) {
  const time = document.createElement("time"); time.textContent = dateNumericText(iso);
  if (/^\d{4}-\d{2}-\d{2}/.test(iso || "")) time.dateTime = iso;
  return time;
}

// A button that runs onClick once at a time: disabled while it runs, and any error becomes a toast.
function asyncButton(label, onClick, className = "small") {
  const button = element("button", label, className); button.type = "button";
  button.addEventListener("click", async () => {
    button.disabled = true;
    try { await onClick(); } catch (error) { notice(error, true); } finally { button.disabled = false; }
  });
  return button;
}
// A data table in its scrolling wrapper. columns: [title, className] pairs, where title is text or a node (an empty
// title leaves the header cell empty) and className applies to the column's header and cells. rows: <tr> elements, or
// arrays of cell values (text or nodes). caption: a name for screen readers.
function dataTable(columns, rows, {caption = "", className = ""} = {}) {
  const table = element("table", "", `data-table ${className}`.trim()), head = table.createTHead().insertRow();
  if (caption) table.createCaption().append(element("span", caption, "visually-hidden"));
  for (const [title, cls = ""] of columns) {
    const th = element("th", "", cls); th.scope = "col";
    th.append(title instanceof Node ? title : document.createTextNode(title || ""));
    head.append(th);
  }
  const body = table.createTBody();
  for (const row of rows) {
    if (row instanceof Node) { body.append(row); continue; }
    const tr = body.insertRow();
    row.forEach((value, index) => tr.appendChild(element("td", "", columns[index]?.[1] || "")).append(value instanceof Node ? value : document.createTextNode(value)));
  }
  const wrap = element("div", "", "table-wrap"); wrap.append(table);
  return wrap;
}

function emptyState(message, action = null) {
  const box = element("div", "", "empty-state"); box.appendChild(element("p", message));
  if (action) box.appendChild(action);
  return box;
}
function alertBox(message, {tone = "info", action = null, detail = ""} = {}) {
  const box = element("div", "", "alert"); box.dataset.tone = tone;
  if (tone === "error") box.setAttribute("role", "alert");
  box.append(icon(tone === "error" ? "octagon" : tone === "warning" ? "alert" : "info"));
  const body = element("div", "", "alert-body"); body.appendChild(element("p", message));
  if (detail) body.appendChild(technicalDetail(detail));
  if (action) body.appendChild(action);
  box.appendChild(body);
  return box;
}
// A page's loading, error and no-library states in its state host (docs/ui.md "Design system"). load is async; content
// lists the page's own regions, hidden on an error or without a library. Returns load()'s value, or undefined when it
// failed or a newer call took over. Empty data stays each page's own emptyState().
async function pageState(host, load, {loading = "Loading …", what = "this page", content = [], needsLibrary = false} = {}) {
  const generation = String(Number(host.dataset.generation || 0) + 1);
  host.dataset.generation = generation; host.tabIndex = -1;
  const current = () => host.dataset.generation === generation;
  const region = host.closest("[data-page]") || host.parentElement;
  const showContent = shown => { for (const node of content) if (node) node.hidden = !shown; };
  if (needsLibrary && !configured) {
    host.replaceChildren(emptyState(`Set up your library to see ${what}.`, homeLink("Open Settings", "#/settings")));
    showContent(false); region?.removeAttribute("aria-busy");
    return undefined;
  }
  region?.setAttribute("aria-busy", "true");
  const timer = setTimeout(() => {
    if (!current()) return;
    const line = element("p", "", "page-loading"); line.setAttribute("role", "status");
    line.append(icon("loader", "icon spin"), document.createTextNode(loading));
    host.replaceChildren(line);
  }, 300);
  try {
    const value = await load();
    clearTimeout(timer);
    if (!current()) return undefined;
    host.replaceChildren(); showContent(true); region?.removeAttribute("aria-busy");
    return value;
  } catch (error) {
    clearTimeout(timer);
    if (!current()) return undefined;
    region?.removeAttribute("aria-busy"); showContent(false);
    const retry = element("button", "Retry", "secondary"); retry.type = "button";
    retry.addEventListener("click", async () => {
      host.focus();
      await pageState(host, load, {loading, what, content, needsLibrary});
      // Loaded: the emptied host is hidden, so focus moves on to the region's heading instead of dropping to the page.
      if (!host.hasChildNodes() && [host, document.body].includes(document.activeElement)) region?.querySelector('h1[tabindex="-1"], h2[tabindex="-1"]')?.focus();
    });
    // Shown here, not re-thrown, so the shell's toast doesn't repeat it.
    host.replaceChildren(alertBox(`Couldn't load ${what}. ${error?.message || error}`, {tone: "error", detail: error?.detail || "", action: retry}));
    return undefined;
  }
}
function technicalDetail(detail) {
  const box = element("details", "", "technical-detail");
  box.append(element("summary", "Technical details"), element("pre", detail));
  return box;
}

// Toasts replace the old single notice line. Successes fade; errors stay until dismissed.
// A modal dialog makes the page behind it inert, so while one is open the region moves into it (its Undo stays
// clickable, as in the transaction drawer) and goes back after the shell when that dialog closes.
document.addEventListener("close", event => {
  if ($("toasts").parentElement === event.target) document.querySelector(".app-shell").after($("toasts"));
}, true);
function toast(message, {tone = "success", detail = "", timeout = tone === "error" ? 0 : 6000} = {}) {
  const region = $("toasts"), item = element("div", "", "toast"); item.dataset.tone = tone;
  const modal = [...document.querySelectorAll("dialog[open]")].findLast(dialog => dialog.matches(":modal"));
  if (modal && region.parentElement !== modal) modal.append(region);
  else if (!modal && region.parentElement !== document.body) document.querySelector(".app-shell").after(region);
  item.append(icon(tone === "error" ? "octagon" : tone === "info" ? "info" : "check"));
  const body = element("div", "", "toast-body");
  if (tone === "error") body.appendChild(element("span", "Error: ", "visually-hidden"));
  body.appendChild(element("p", message));
  if (detail) body.appendChild(technicalDetail(detail));
  const close = element("button", "", "icon-button quiet"); close.type = "button"; close.setAttribute("aria-label", "Dismiss");
  close.appendChild(icon("x")); close.addEventListener("click", () => item.remove());
  item.append(body, close);
  region.appendChild(item);
  while (region.children.length > 4) region.firstElementChild.remove();
  if (timeout) {
    let timer = setTimeout(() => item.remove(), timeout);
    item.addEventListener("mouseenter", () => clearTimeout(timer));
    item.addEventListener("focusin", () => clearTimeout(timer));
    item.addEventListener("mouseleave", () => { timer = setTimeout(() => item.remove(), timeout); });
  }
  return item;
}

// Overflow menu: a button that opens a list of menu items. Items are ordinary buttons made by the caller.
function menu(label, items) {
  const wrap = element("div", "", "menu");
  const trigger = element("button", "", "icon-button menu-trigger"); trigger.type = "button";
  trigger.setAttribute("aria-label", label); trigger.setAttribute("aria-haspopup", "menu"); trigger.setAttribute("aria-expanded", "false");
  trigger.appendChild(icon("more"));
  const list = element("div", "", "menu-list"); list.setAttribute("role", "menu"); list.hidden = true;
  const entries = () => [...list.querySelectorAll('[role="menuitem"]:not(:disabled)')];
  for (const item of items) {
    if (item.tagName === "BUTTON") { item.setAttribute("role", "menuitem"); item.tabIndex = -1; item.addEventListener("click", () => close(false)); }
    else item.setAttribute("role", "none");
    list.appendChild(item);
  }
  function outside(event) { if (!wrap.contains(event.target)) close(false); }
  function place() {
    // Fixed positioning escapes scrolling table containers; opens upward when there is no room below.
    const box = trigger.getBoundingClientRect(), below = window.innerHeight - box.bottom;
    list.style.right = `${window.innerWidth - box.right}px`;
    const upward = below < list.offsetHeight + 8 && box.top > below;
    list.style.top = upward ? "" : `${box.bottom + 4}px`;
    list.style.bottom = upward ? `${window.innerHeight - box.top + 4}px` : "";
  }
  function dismiss() {
    // Follow the trigger while it stays visible; close once it scrolls away.
    const box = trigger.getBoundingClientRect();
    if (box.bottom < 0 || box.top > window.innerHeight || box.right < 0 || box.left > window.innerWidth) close(false); else place();
  }
  function close(focus = true) {
    if (list.hidden) return;
    list.hidden = true; trigger.setAttribute("aria-expanded", "false");
    document.removeEventListener("pointerdown", outside);
    window.removeEventListener("scroll", dismiss, true); window.removeEventListener("resize", dismiss);
    if (focus) trigger.focus();
    wrap.dispatchEvent(new CustomEvent("menuclose", {bubbles: true}));
  }
  function open() {
    list.hidden = false; trigger.setAttribute("aria-expanded", "true");
    place();
    document.addEventListener("pointerdown", outside);
    window.addEventListener("scroll", dismiss, true); window.addEventListener("resize", dismiss);
    entries()[0]?.focus();
  }
  trigger.addEventListener("click", () => list.hidden ? open() : close());
  list.addEventListener("keydown", event => {
    const all = entries(), index = all.indexOf(document.activeElement);
    const moves = {ArrowDown: index + 1, ArrowUp: index - 1, Home: 0, End: all.length - 1};
    if (event.key in moves) { event.preventDefault(); all[(moves[event.key] + all.length) % all.length]?.focus(); }
    else if (event.key === "Escape") { event.preventDefault(); close(); }
    else if (event.key === "Tab") close(false);
  });
  wrap.append(trigger, list);
  return wrap;
}

// Confirmation for consequential actions. Resolves true only when the user confirms.
function confirmAction({title, message, confirmLabel, danger = false}) {
  const dialog = $("confirm-dialog");
  $("confirm-title").textContent = title; $("confirm-message").textContent = message;
  $("confirm-accept").textContent = confirmLabel; $("confirm-accept").className = danger ? "danger" : "primary";
  return new Promise(resolve => {
    const finish = result => { dialog.close(); resolve(result); };
    $("confirm-accept").onclick = () => finish(true);
    $("confirm-cancel").onclick = () => finish(false);
    dialog.oncancel = () => resolve(false);
    dialog.showModal(); $("confirm-cancel").focus();
  });
}
