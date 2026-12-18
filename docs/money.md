# Money

How receipts, statements and imports become counted spending: what counts, reconciliation, categories and how a
payment is divided between them, bills and their lines, money in from pay stubs, rules and budgets, rewards, recurring
bills, currency conversion, and the money pages including Home. Investments, the forecast and What If are in [planning](planning.md). Taxes are in [taxes](taxes.md).

Code: `core/categories.py`, `core/money.py`, `finance/ledger.py`, `finance/reconcile.py`, `finance/splits.py`,
`finance/item_categories.py`, `finance/recurring_scan.py`, `finance/fx.py`, `finance/tools.py`, `finance/dashboard.py`,
`finance/checkin.py`; pages `app/static/finance.js`, `home.js`, `review.js`, `receipt.js`, `library.js`.

## Money rules

The rules every money figure follows. They are tested with fixtures, and the ledger health check (see
[operations](operations.md#ledger-health)) checks them.

- **Money is exact.** Amounts are integer minor units with an explicit currency and exponent (zero, two or three
  fractional digits). Ratios and rates use Python `Decimal` with an explicit rounding mode, and are serialized as exact
  strings. Binary floats are never used. Unknown currencies fail validation. Currency is never inferred from an
  ambiguous symbol.
- **Signs.** Each importer normalizes signs: positive is money in, negative is money out. The original fields are
  kept.
- **A printed amount has one sign rule** (`core/money.to_minor`, which typed and read amounts go through): it is
  negative when ANY negative mark is printed (a minus before the number or after the `$`, parentheses, a trailing minus),
  applied once however many there are, and positive with none. `(-62.91)`, `-62.91-` and `($-62.91-)` are all money out,
  never two marks cancelling; a `+` never undoes a minus (`(+5)` is negative). The size stays strict: an ISO code or symbol
  must be the declared currency, more precision than the currency allows and ambiguous separators (`1.234,56`) are refused.
- **Spending.** Spending counts posted transactions and approved receipts. It leaves out matched internal transfers
  and card payments, and treats refunds as reductions. Pending entries stay visible but are not counted.
- **Dates.** Queries use half-open intervals `[start, end)`. Date-only transaction dates are never given an invented
  time. Results say whether they used the posted date or the transaction date.
- **Currencies are never added together directly.** Totals are per currency, and a separate USD figure is given when
  rates allow (see [Currency conversion](#currency-conversion)).
- **Balances come from statement snapshots,** with `as_of` and a source label. An incomplete import is never
  presented as a current bank balance.
- **Comparisons** return both totals, the exact difference and the coverage. A zero baseline gives no percentage,
  never infinity or a made-up number.
- **Import identity** prefers stable provider or account transaction ids. Heuristic fingerprints flag possible
  duplicates without dropping real transactions that happen to have equal values. Re-importing an identical batch
  changes nothing. CSV, XLSX and PDF rows share one source-independent fingerprint (account, date, amount, currency and
  the ordinal among equal entries), so a PDF row and the same row from a CSV or a Recorded statement are one
  transaction. A PDF's ordinals are counted over its selected tables in document order, so unticking a row never
  changes another row's identity ([documents](documents.md#transaction-imports)).
- **The model proposes, the code decides.** A model reading is a proposal, not proof. It counts only after
  deterministic checks pass and it is verified automatically or approved in Review.

## Two stores, one library

- **Receipts & statements** (the Money section) holds Receipts, with a subfolder per category, Bills, Bank Statements
  and Credit Card Statements: proof of what was spent, counted and reconciled.
- **Documents** holds Housing, Insurance, Investments, Jobs, Loans and Taxes, plus the shared Inbox and Unfiled: papers
  kept because they matter.
- Files arrive in the one Inbox and are filed to whichever store fits. Trash shows each store's trashed files,
  and Empty trash in a store empties only that store's Trash (`scope` on `/api/trash/empty`). On disk the folders are listed in
  `core/folders.py` (`MONEY_FOLDERS`, `DOCUMENT_FOLDERS`). `scope=money|documents` on `/api/documents` and
  `/api/folders` selects the store.
- **Bills are filed to Bills and counted by their lines** (see [Bills and their lines](#bills-and-their-lines)). Record
  files a recognized bill to Bills, even without an issuer or date (migration 066).

What each document type means for money:

| Type | Facts read | Meaning |
|---|---|---|
| Bank statement | account, period, opening and closing balances, each posting | postings and balance evidence; a closing balance is not an expense |
| Credit card statement | account, period, purchases, refunds, fees, payments, statement balance | purchases and fees can be spending; paying the card is a transfer, not another purchase |
| Receipt | merchant, purchase date, currency, items, tax, tip, total, payment lines, rewards | purchase evidence: matched to a posting, or counted on its own until one replaces it |
| Bill | provider, issue and due dates, period, amount due, new charges, account's last four, each line | a receipt with `document_kind='bill'`: its new charges count on its due date, by line, until its payment replaces it |
| Pay stub | employer, pay date, gross and net pay, each line | net pay counts as money in on its pay date until its deposit replaces it ([Money in and paystubs](#money-in-and-paystubs)) |

The dates are kept separate: the folder a file sits in, the document's issue date, statement coverage, transaction and
posted dates, purchase date and due date. A statement spanning two months is found by its coverage, not its folder.

## What counts

- **Receipts count on their own.** An approved receipt (verified automatically or by you) with a purchase date counts
  (`STANDALONE_RECEIPT`): a sale as spending, a return (a negative total, [Returns](#returns)) as a refund. Receipts
  have no account, so they appear only in household-wide totals, never in a single account's.
- **A matched charge replaces its receipt.** Once a card or bank line is linked to the receipt (proposed or
  confirmed, and not rejected), the line counts and the receipt stops counting. Never both. A return receipt is
  replaced the same way by its card or bank credit.
- **Totals show the split.** Spending results carry `from_receipts` and `receipts`, and `refunds_from_receipts` and
  `return_receipts`: the parts that so far only receipts show. A bill is a receipt, so these include bills.
- **Pay stubs count the same way on the money-in side** ([Money in and paystubs](#money-in-and-paystubs)).
- **Interest goes by its sign.** A line typed `interest` is spending when it is charged (negative, a card's interest
  charge) and money in when it is earned (positive, a bank's interest credit): never negative spending
  (`EARNED_INTEREST` in `finance/tools.py`). The tax year counts the same positive lines as bank interest.

## Bills and their lines

A bill is a receipt with `document_kind='bill'` (migration 067). There is no bills table: the old one was copied into
receipts and dropped, and every correction, review, evidence link, family assignment and share that named a bill now
names its receipt. The transaction a person had said paid a bill became that receipt's verified match.

For a purchase invoice, such as furniture, use **Record as → Correct → Purchase** on the document page to remove
the financial Bill label. Invoice details, items, totals and existing payment matches stay available. The change has
a preview, history and Undo, and is kept across readings. Check **Purchase date** after saving: it retains the previous
counting date until corrected. The library folder stays as filed; moving a file uses the separate library action.
Choosing Bill again uses its due date (or issue date) for counting. Changing the label does not mark an invoice paid.

- **What is read** (`documents/extraction.py`, `bill_lines`): provider, the account's last four digits, issue and due
  dates, period, amount due, new charges and every line. Each line has its category, its type (`line_kind`: service,
  usage, subscription, device, tax_fee, credit or other) and who it is for as printed (`line_holder`). A phone bill is
  read per line holder. Add-ons such as Apple TV+ or Apple Music are `subscription` lines. Taxes and fees are lines of
  their own. A holder must be printed where its line is cited (a word of the name, or the number's last four digits);
  otherwise it is left out.
- **The account holder and the Person column.** A bill that prints whose account it is (`Account Name: Jordan A. Rivera`; the labels
  `account name`, `account holder`, `account holder name`, `customer name`, `name on account`) keeps that name as its **account holder**
  in the bill's details (`account_holder`, with its source line), read from the transcribed lines by code on every bill that isn't an
  invoice: a text PDF, a photographed or a scanned one. It is never a line's `line_holder`. The page shows each line's **Person** as the
  server decides (`finance/account_holder.py`, `Manager.record_view`): the member set on the line (by hand or by Who has what), else the
  line's own printed holder (a section title such as `Alex 555-201-1111`), else the bill's account holder, else **Shared**. The name is
  matched when the record is shown, against the profile's name and the spouse named on the latest tax return (in a family, the members'
  names): first and last words equal, a middle name ignored or matched by its initial, `Last, First`, titles (Mr, Dr) and suffixes
  (Jr, III) handled, joint names (`Jordan & Casey`) and a first-name initial matching nobody, a one-word name matching a first name when it
  is the only candidate that does. A match shows the person's name (and `Account holder` reads `… (you)`); no match shows the name as
  printed, so renaming a profile changes what is shown with no re-read, and the profile's name is never stored in the library. A bill
  shared by line in the family leaves lines nobody is named on at **Shared**, because they are shared out with the taxes and fees.
  **Account holder** is correctable like the bill's other details (cleared means none); a correction is re-applied after every reading,
  and a confirmed or rejected bill isn't rewritten, so one read before this existed shows Shared until you set it.
- **The amount due is the total the bill prints** (specs/bill-total-and-account-holder). A bill that prints `Current Charges due 11/01/2026
  $62.91` and `Total Current Charges $1,667.91` has the amount due 1,667.91, not the "due now" 62.91: a due-now line is never a charge
  row, the new charges or an amount due ([documents](documents.md#bill-lines-from-the-printed-columns)); with no amount due printed the
  amount due is previous balance − payments + new charges when all three print, else the new charges, else the due-now amount, and the
  bill notes it. The due-now amount is kept in the details (`due_now`), shown one row below **Amount due** (printed label, date and
  amount, with its Find; no part of the sum above), and a payment of exactly it is proposed as the bill's match like a payment of the
  amount due or the new charges (a payment plan that pays only the part). When the bill's due date is missing or dropped, the due-now
  line's date is the due date. A bill with a plain `Amount Due 62.91` and `Total Current Charges 1,667.91` keeps 62.91: the bill itself says
  what is owed. **A due-now amount is never what the bill counts**, however the model answered: on the Transactions page the bill's Paid
  is the new charges. An amount due you corrected wins over the new total after Extract again; a bill you confirmed or rejected isn't
  rewritten. The Bills page and the forecast follow the new charges, as before, so they can still differ from the amount due on a bill
  with a previous balance.
- **What counts is the new charges** (`total_minor`). The amount due (`amount_due_minor`) can include a past-due
  balance and is kept beside it. The lines must add up to the new charges; that is the bill's arithmetic cross-check. With
  no new charges printed, the lines' sum counts, else the amount due, with a note; a text-PDF bill that prints its previous
  balance and payments instead has its new charges worked out (below).
- **A bill that counts its lines' sum keeps counting it when you add a line.** When the reading read no new charges and counted the
  lines' sum (`receipts.total_from_lines` = 1, set by the reading itself, so never for an invoice, a family's copy, a bill recorded
  before migration 083 and not read since, or a bill whose new charges are printed or worked out), adding a line
  ([Corrections](#corrections), "Lines you add") moves `total_minor` by the line's amount, so the total stays the lines' sum and
  the bill's split gives the line its own share. The amount due and every printed amount stay as printed. It does nothing when
  your correction of the new charges stands, or when the total already differs from the lines.
- **A text-PDF bill takes its amounts from the print** ([documents](documents.md#bill-lines-from-the-printed-columns)). Every line's
  amount, quantity and unit price is copied from the column it is printed in, and the amount due, new charges, previous balance and
  payments from the lines that print them; the model names and classifies the lines and never decides which printed number is a
  line's charge. A page with no charge table, a photographed or scanned bill, and an invoice are read as before.
  - **Guesses are notes.** When the engine or Record has to choose (which of two columns that both add up is the charge, an
    unclassified row, which of several printed amounts due), it takes the best choice and writes it in the bill's notes; a guess never
    sends a bill to review. The checks above still do.
  - **New charges may be worked out.** A bill that prints no new charges but prints its previous balance, payments and amount due
    counts amount due − previous balance + payments as its new charges, with the note "New charges aren't printed; worked out as amount
    due A − previous balance P + payments R = N."; the lines must add up to that value, and the carried check isn't run.
  - **A rate printed with more decimals than the currency allows** (`0.1430` a kWh) is kept as printed in the line's details and its
    cents (14) are stored beside it; quantity × unit price is checked on the printed rate, or on your corrected unit price while that applies.
  - **A line under a holder title** (a phone bill's `Alex 555-201-1111`) takes the title's holder, so family routing finds the member
    by the number's last four digits.
  - **A VOID bill or an exact duplicate doesn't count.** A bill with a line that says only VOID, and a bill with the same provider,
    due date, amount due and currency as another that counts, is recorded with its lines and rejected automatically; a corrected bill
    (same due date, other amount due) counts. A file of several bills is one bill each
    ([documents](documents.md#several-bills-in-one-file)).
- **How often** comes from the period's length (`BILL_PERIODS`); monthly when no period is printed.
- **Counting.** A verified bill counts on its due date (`purchase_date` follows the due date, or the issue date when none
  is printed), by its lines' categories, until its payment replaces it, like any receipt. A line with no category counts
  under the bill's own, which is the category most of its money is in. Taxes and fees with no category of their own
  count that way too.
- **Its payment** (`Reconciler.bill_payment`) is money out of exactly the new charges, the amount due or the due-now amount it prints beside
  them, posted between the
  issue date (a month before the due date when none is printed) and five days after the due date, from a line that names
  the provider or carries the bill's account number. One such line is proposed as its match and replaces the bill; it takes
  the bill's line categories. Several become a question in To check. A line that names neither is never taken for it.
- **Recurring bills.** A verified bill proposes its recurring bill, like a receipt with a recurrence. Subscription lines
  inside a bill aren't recurring payments of their own: the Bills page lists them under the bill as "Includes: …"
  (`includes`, from the payee's latest bill).
- **Bill kinds** (`bill_kind`, migration 071; [documents](documents.md#bill-kinds)): `rent` or `general`. A rent bill
  is read with the rent form; every other bill, and every invoice, with the general form described above.
- **The rent form** (`BillRentSummary`, `RentBillLines`) asks for the bill's fields plus the printed previous balance,
  payments received and monthly rent rate (kept in `details_json`, missing when not printed, never 0). Each line has a
  rent type (`line_type`): rent, parking, pet, utility (water, sewer, trash, gas, electric), fee, credit or other. Its
  `line_kind` follows the type (`core/categories.py` `RENT_LINE_KINDS`), so splits, credits and the Bills page read it
  as before. The type decides the category: utility is `utilities`; rent, parking, pet and fee are `housing`. A line
  naming water, sewer, trash, gas or electric is a utility line whatever else it prints, and stays one of the bill's
  lines. Each line keeps its printed period and, for a utility, its printed usage (such as `3,200 GAL`), in
  `receipt_items.details_json`. Fees printed as warnings ("a late fee applies after …") are never lines. A rent form
  that fails after its correction is read with the general form, with the note "Read as a general bill: …".
- **Rent checks.** The lines must add up to the new charges, or the amount due when none are printed. When the
  previous balance, payments and new charges are all printed, previous balance − payments + new charges = amount due
  is one more check. A mismatch is a review reason naming the values. Both are traceable figures (`bill.lines`,
  `bill.carried`). On a resident ledger, a rent or payment line for a month before the due date's month isn't this
  bill's line: it is left out with a note, and the printed previous balance stands for it (without one, the bill needs
  review). A rent line shorter than its month gets the note "Prorated rent: N days"; its recurring bill is proposed
  from the printed monthly rent plus the utility lines, or else from the next full month.
- **Dates on every bill.** Issued is a printed statement, bill or invoice date only, never a due date or a date on a
  "Due" line; when none is printed it is missing, with no review. A rent bill's period is its rent line's, never a
  utility line's; a rent line printing only its month ("Rent for October 2026") gives the whole month, marked as worked
  out. Every date, on the bill and on its lines, must be printed in the line it cites (10/01/2026, 10/1/2026, Oct 1,
  2026 or 2026-10-01), and in order. A dropped due date or period, or dates out of order, send the bill to review; a
  dropped line date or Issued is a note only. A date printed without its year ("10/1") takes the due date's year when
  its month is within a month of the due date's, with the note "… year taken from the due date"; otherwise it is
  dropped.
- **Corrections.** A bill corrects as a receipt with its own fields (`ledger.fields_for`): provider, issue and due dates,
  period, new charges, amount due and category. Each line's type and person are corrected by printed position
  (`PATCH /api/receipts/{id}/lines/{position}` with `field` `line_kind`, `line_type` (a rent bill's lines) or
  `member`), kept across readings and undoable like a price. A line's rent type applies only while the bill is read as
  rent; a line kind correction applies on any bill and wins over the type's mapping.
- **Budgets.** A confirmed recurring bill proposed from a rent bill projects its expected amount by its latest bill's
  lines: the `utilities` lines into utilities, the rest into the recurring bill's own category (`tools.get_budgets`).
- **Family.** A shared bill's payment counts only the payer's part, and a bill can be shared by its lines
  ([family](family.md#sharing-a-bill-by-line)). A rent bill shares by line the same way.
- **The page.** Records and the document page show a **Bill** tag and the due date; Records adds the period. The
  document page shows the bill's fields at the top (provider, due, issued when printed, period, billed) and the lines
  table: line, price, category, type, person and what each paid. Paid is the line's price with its part of the taxes
  and fees ("with taxes and fees"), or the price again when nothing is spread into it, such as a rent line. The
  person is chosen from the family in the family's inbox; elsewhere it shows who the line is for as printed. A bill with lines for more than one person offers **Ask the
  family to share by line**. A rent line also shows its period and usage, each with Find.
- **The earlier balance row.** Under a kinded bill's lines (`Ledger.bill_summary`) come the printed previous balance and
  payments received, then one **Amount due** row last, under a rule, with Find and Correct; there is no New charges or
  Counts as row. When nothing carried is printed and the lines add up to the printed new charges, the rest of the
  amount due is shown as **Earlier balance**, worked out, with no review. Otherwise any difference is **Not accounted
  for** (the amount due less the rows above, negative when they add up to more), with the check's review reason.
  Invoices keep Invoice total and Remaining balance, and bills read before kinds keep their old rows until read again.

Supplier invoices use the existing bill path, including paid invoices and invoices for goods. **A text-PDF invoice takes its
lines and amounts from the printed columns** (the item engine, `finance/receipt_tables.py`;
[documents](documents.md#receipt-and-invoice-lines-from-the-printed-columns)), not from the model, and a file of several invoices is
split into one invoice each ([documents](documents.md#several-bills-in-one-file)). Its goods and service lines copy their quantity, unit
price and amount from the cells; its **discount** (a `credit` line), its **shipping and other summary charges** (`other` lines) and its
**tax** (a `tax_fee` line) are lines of the invoice too, their amounts from the lines that print them, in printed order, so the lines
add up to the invoice total, which counts. Printed payments are still never lines. The checks, each a review reason when it fails (a
check that holds adds to the bill's cross-checks): the lines add up to the invoice total; the invoice's subtotal less discounts plus
charges and tax equals its total ("Invoice subtotal less discounts plus charges and tax (X) does not equal its total (Y)."); the goods
and service lines (every line but those from a discount, charge or tax line) add up to the invoice's subtotal when it prints one ("Invoice
goods and service lines add up to X, but its subtotal is Y."); the total less the payments equals the remaining balance; and a partly paid
invoice is held ("This invoice is partially paid. Review its deposits and remaining payment together before counting; split-payment matching
is not automatic."). A unit price with more decimals than the currency allows (`0.085`) is kept as printed text and rounded half up for
`unit_price_minor`. A photographed or scanned invoice is read as before. The record retains
the supplier, bill-to customer, invoice number, printed subtotal/tax/full total, payments or deposits, remaining
balance and printed payment status (`receipts.invoice_json`, migration 069). Quantity and unit price remain separate
from each charge's extended amount. The full invoice charge counts, not its remaining balance. Printed payments
are never additional charge lines. Arithmetic disagreements and partial payments need review; a zero balance never
substitutes for a missing purchase total. A due date takes precedence over the issue date for counting. An invoice
does not automatically propose a monthly recurring obligation. Existing single-payment matching uses only the full
invoice charge, never a smaller remaining balance; matching deposits plus multiple payments is not yet automatic.

## Money in and paystubs

**A text-PDF pay stub takes its amounts from the printed columns, not from the model** (`documents/pay_tables.py`,
`finance/paystub_tables.py`; [documents](documents.md#pay-stub-rows-from-the-printed-columns)). The model classifies each
pay line and cites its row; every this-period, year-to-date, hours and rate value is copied from that row's cell in the
column the printed numbers say it is, and gross, net, taxes and deductions come from the stub's totals line, else its summary
box, else the model with the checks below. Where the engine has to choose (which column is this period, which group an
unclassified line is in, which summary value to trust) it guesses, writes the choice down and adds a note to the record; a
guess is never a review reason. A stub needs review from the engine only when its printed numbers still don't add up after the
best guess. A pay stub's summary taxes and deductions are stored as magnitudes however printed (`(501.23)` or `-501.23`), as its
lines are. A VOID stub and an exact duplicate of another stub (same employer, pay date, net pay and currency) are recorded
with a note but don't count; a stub with the same employer and pay date and another net pay does
([documents](documents.md#several-pay-stubs-in-one-file)). A text-PDF stub has this one path: a page with no pay table, a page the
engine does not trust and a stub the engine could not read (the engine raised) are read like flat text, by the path below, with the
reader's printed tables no longer used. Scans and photos keep the vision tables and the path below.

For new readings, a pay stub's reported table cells carry source line and cell IDs. The reasoning model classifies
earning and deduction rows; code maps the copied Current/This period and YTD/Year to date headings, then copies each
amount from its named cell. A blank current cell stays blank even when YTD has a value. Conflicting headings, or a
line printing several amounts outside the validated table, require review. A gross or net pay total on such a line is
kept when the table's own cells add up to it in its column (earnings, less taxes and deductions for net pay), or when
this period and year to date are the same amount printed twice in the cited lines (a first paycheck; either column
gives the right value). The vision model's placement is still
unverified against image pixels, so this contract is being evaluated before relying on it as a default accuracy guarantee.

**A stub with no validated table is read like flat text** (`documents/extraction.py` `read`, `column_checks`). That
covers photos and scans whose vision reading found no table, and a page of a text PDF that has no pay table, whose pay tables the
engine does not trust, or all pages when the engine raised (the notes are in [documents](documents.md#pay-stub-rows-from-the-printed-columns)). Stubs
transcribed with `|` separators rebuild a table and keep the cell path above. On these stubs:
- **Values are kept as the model read them** when each is printed in its cited line, including a line that prints this
  period beside year to date. The guards below then judge them.
- **Column position.** When a line prints no amount and names both columns (Current or This period, and YTD or Year to
  date), its column words left to right (Hours and Rate count too) give the columns. A line printing exactly that many
  amounts must have its this-period value in the this-period position and its year to date in the year-to-date position.
  Otherwise both of its values are left out (null and ambiguous). Each gets a note, such as "This period: Regular
  32,500.00 USD doesn't match the printed columns (pay line 1, line-7): it is printed under YTD; …". Gross and net pay
  are checked as pairs, and taxes and deductions in the this-period position. The check is skipped when the counts
  differ (two rows side by side, say) or the header lines disagree.
- **One amount under both headings.** A pay line printing one amount on such a stub keeps it only as year to date. A
  this-period value there is left out with "… prints one amount; check whether it is this period or year to date".
  Summary amounts are exempt, and with no header the model's choice is kept.
- **Label digits aren't amounts** (`line_amounts`): digits joined to letters or opening a lettered parenthesis
  ("401K", "403(b)") and an amount joined to letters ("50.00CR") aren't counted. A number standing alone ("SECTION 125")
  is, so such a line usually skips the position check. The anchoring rule above counts the same way.
- Each note starts with its value's correction label, so correcting the value with **Edit details** clears it and the
  correction outlives reading again. Correcting one side of a gross or net pair clears both of that pair's notes; the
  other side stays empty until you enter it.
- Readings made before this rule (before extraction version `typed-extraction-v24-paystub-columns`) aren't reused. Their
  records keep the blanked amounts until you use **Extract again**, and reviewed records aren't rewritten.

Paystub summaries receive the same table cells and headings as row classification, within the input budget. Summary
amount citations use the exact cell quote after anchoring. The source viewer's Tables tab shows these cells and links
back to the original lines. Saved readings with explicit separators can be reconstructed without another vision call.

**This period never takes a year-to-date or annual amount** (`documents/extraction.py` `this_period_guards`, on every
path: table cells, native PDF cells and flat text). Gross pay, net pay, taxes, deductions and each line's this-period
amount are left out (null and ambiguous), with a reason naming the field, both amounts and the cited lines, when:
- its printed row label, column heading or cited quote reads as year to date or annual (YTD, year to date, annual,
  yearly, per year). "Salary" alone doesn't: a stub's "Regular Salary" line is this paycheck's pay, and "Annual
  salary" is still caught by "annual";
- it is larger than its own year-to-date amount;
- every this-period amount on the stub equals its year-to-date amount after the year's first pay period: year to date
  copied into this period throughout (worked out from the period start and the pay frequency; a first paycheck of the
  year can equal its year to date). Some equal amounts alone are kept, since a pay line or benefit can start mid-year.
  An amount the stub itself prints twice in its cited lines (in both columns or both sections) is kept: that is a new
  job's first paycheck mid-year, not a copy, which prints the amount once. When every pay line prints its amount
  that way, the equal totals are kept too. With the period or frequency unknown,
  all-equal amounts printed once are kept and go to review.

A stub where any of these fired never counts automatically, even when its arithmetic agrees. Correcting the field (or
the pay line) with **Edit details** clears its reason, and the correction outlives reading again. A guarded amount is
never filled in with a calculated one. The rule errs toward review: a line printing a this-period amount beside "YTD"
goes to review too.

On a stub read from table cells, gross and net pay come from the stub's own totals row (Gross Pay, Total Earnings,
Net Pay, Net Payment, lettered or not, such as "Total Earnings (A)") when it prints exactly one, whichever row the model
cited. Hours and rate come from their own Hours and Rate columns. One printed row is one pay line: a row the model lists
again (each part of the text is asked for its pay lines) is left out, and so is a line citing nothing that prints an
amount, with a note unless a line of the same name has its row. A printed totals row the model didn't cite (Total
Deductions) doesn't count as an unaccounted row. Taxes and deductions this period stay "Not found" when the stub
prints only one combined total (Total Deductions): it covers both, and a total is never split by calculation. Hours × rate and the deposit splits are checked as well
([documents](documents.md#pay-stub-and-statement-fields)).

- **A verified pay stub counts as net pay on its pay date** (`STANDALONE_INCOME`) until the bank deposit that paid it is
  linked in `transaction_income_links` (migration 067). Then the deposit counts and the pay stub doesn't. Never both.
  Precisely, a stub counts its net pay less the deposits linked to it (`STANDALONE_INCOME_MINOR`), which is nothing once its
  one deposit is linked.
- **The match** (`Reconciler.income`): a deposit (or other credit) of exactly the net pay, posted from two days before the
  pay date to five after, that no other pay stub has. One such deposit is linked (proposed). With several, the one that
  names the payer is linked; otherwise To check asks "Which deposit paid this pay stub?". A pair the user rejected is
  never proposed again.
- **A direct deposit split across accounts** (`reconcile.deposit_parts`): a stub that prints two or more deposit splits adding
  up to its net pay is matched part by part. Each split is linked (proposed) to a deposit of exactly its amount in the same
  window, preferring the account ending in the split's last four, then the one naming the payer. A part with several such
  deposits stays unlinked, with no question asked. A part paid into an account that isn't in the library still counts on the
  stub: a $1,603.17 stub with its $1,403.17 deposit linked counts $200. Splits that don't add up to net pay are ignored, and
  the stub is matched as one deposit.- **Cash flow** (`calculate_cashflow`) adds pay stubs no deposit has replaced to money in. Like receipts, they have no
  account, so a single account's cash flow leaves them out. The forecast's income is cash flow's, so a paycheck counts
  once there too.
- **The page.** A pay stub's page shows its deposit under **Deposit** (**Deposits** when split). Its correction preview shows the months whose money
  in moves.
- Not built: linking a deposit to a pay stub by hand, for a split the stub doesn't print ([open work](open-work.md)).

## Gift cards

A gift card is a way of paying, not a discount (`finance/ledger.py` `refresh_paid`). A receipt with gift-card tenders
keeps its printed total (`printed_total_minor`) and counts its **amount paid**, the printed total less the gift cards,
in `total_minor`, so spending, budgets, category splits (each category scaled to keep its proportion) and the card or
bank line it is matched to all use what was actually charged. The page shows "Total 8.55 · Gift card −5.00 · Paid 3.55",
and Paid opens its trace (`receipt.paid`). The item table's footer shows the same under its printed Total: a "Gift card"
row per gift card (its server-formatted deduction, with Find and Correct) and a "Paid" row under a rule
(`receipt.js` `paidRows`). Tenders are read on every receipt kind ([documents](documents.md)).
- Deductions larger than the total count the printed total, with a note, until you correct them. A gift card on a
  return isn't handled: the signed total counts, with a note.
- Correcting the gift card amount, the total or sale or return works the amount paid out again. When it no longer equals
  the linked charge, the receipt goes to review with "Amount paid (…) no longer equals the linked charge (…)"; when they
  match again the note goes. It never verifies a receipt by itself. A link removed by a re-read (see
  [Reading a statement or receipt again](#reading-a-statement-or-receipt-again)) never gets this note; it stays for a
  link that still holds.
- A receipt with no gift card counts its total, exactly as before. A receipt you reviewed before its gift card was read
  keeps counting its total; Apply details doesn't change that, and the page says so.
- Not built: showing the printed total on a family member's copy, which carries the amount paid only.

## Returns

A return receipt gives money back. It is recorded with negative amounts: its total, subtotal, tax and returned lines.
- **Reading.** The model only reports what is printed, with a citation (`documents/extraction.py`):
  - `return_marker`, a summary field: the printed words saying money goes back (REFUND, RETURN, MERCHANDISE CREDIT,
    CREDIT TO VISA), never a return policy;
  - `returned` on each item: an item brought back.
- **Signs are decided in code** (`extraction.sign_return`), so `REFUND TOTAL 27.00` printed without a minus sign
  still reads as money back. They follow the print: a minus sign the model gave a receipt's subtotal, tax, tip, total or
  item line is kept only when it is printed with that number in the cited line (-13.77, 13.77-, (13.77), 13.77 CR;
  `extraction.minus_printed`), and an item's `returned` counts only when its cited lines, or any line of the receipt,
  say return or refund (`ledger.says_return`), so a purchase that prints neither is never read as a return. Then:
  - a returned line is negative;
  - a whole return (a marker, every line returned, or a printed negative total) makes every unsigned amount negative;
  - an exchange (lines bought and returned) takes the sign that makes its arithmetic hold (subtotal, tax and tip make
    the total; the lines make the subtotal), trying the marker's direction first. If neither sign holds, it needs
    review.
- **Checked against the print** (`ledger.says_return`). These need review, with an issue starting "Sale or return":
  - a marker whose cited line has no refund word;
  - a total line that says refund or return when nothing was marked.
- **Fixing a missed return.** The receipt's **Sale or return** correction (`direction`: `sale` or `return`) sets the
  signs of its amounts and, unless it is an exchange, its lines. Like any correction it outlives reading the document
  again, and the family can send it ([family](family.md#family-corrections)).
- **Counting.** A verified return counts as a refund on its own until a card or bank credit replaces it, as a sale
  counts until its charge does. The credit is matched to the return receipt by amount (`reconcile.receipts`), and to
  the purchase it refunds by merchant (`reconcile.refunds`). `get_refunds` lists each return receipt as
  `counted_from_receipt`, `posted_credit_found` or `evidence_only_not_settled` (not approved yet).
- **Categories are net of refunds.** By category, budgets, top merchants, the category drilldown and the forecast count
  refunds against the category they came from. That is the return receipt's item categories, else the category of the
  purchase the credit refunds (`TRANSACTION_CATEGORY`), else uncategorized. A returned line's discount makes the refund
  smaller (`splits.item_amount`).
- **Shared returns.** A return the family shared counts each person's part, like the purchase (docs/family.md "Sharing a
  cost"). The card holder's credit counts their part (`CHARGE_SHARE`, worked on magnitudes so SQLite and
  `ledger.charge_share` round a refund the same way), and everyone else's return receipt counts theirs.
- **The page.** A receipt shows a **Return** or **Exchange** tag (`sale_label`). Returned items are asked about on the
  Inventory page ([household](household.md#returned-items)).

## Manual transactions

A payment entered by hand (`POST /api/finance/transactions`: account, date, description, a positive amount, money out
or in, and an optional category) is stored with origin `manual`. It is verified by the person who entered it, and
counts at once.
- **Its statement line replaces it.** On the next reconciliation pass (`reconcile.replace_manual`, run first), one
  line that matches it replaces it. That line must count, come from an import or statement in the same account and
  currency, have the same amount, and be posted within five days either side. The manual row is rejected and names the
  line in `replaced_by`. A category the person chose moves across when the line has none, and so does a tax tag the
  person made or confirmed (taking the place of a rule's or a suggestion's unconfirmed tag on the line, dated by the
  line). The payment counts once throughout.
- **No guessing.** When two or more lines could be the same payment, nothing is replaced, so nothing is counted twice
  or dropped.
- **Add a payment** on the redesigned Transactions screen is its form (`money_v2.js`, ui.md "Pages"): account, date,
  description, amount with the account's currency beside it, money out or in, and an optional category. The new row
  shows as Entered.

## Corrections

A value the import or the reading got wrong is corrected in place, and kept with the value it replaced, the person
(who's here) and an optional reason (`record_corrections`). Its review state doesn't change. Each correction outlives
reading the document again.
- **Receipts, bills, pay stubs and statements:** `PATCH /api/finance/records/{type}/{id}` with `changes` and `reason`
  (`ledger.CORRECTABLE`). Receipts include subtotal, tax, tip and total, including missing values. Enter magnitudes;
  Sale or return sets their signs. Pay stubs include both pay-period dates, this-period gross/net/taxes/deductions,
  year-to-date gross/net, work state and pay frequency. Receipt amounts refresh category shares. A
  bill is a receipt (type `receipt`) with its own fields ([Bills and their lines](#bills-and-their-lines)).
- **Pay stub lines:** `PATCH /api/paystubs/{id}/lines/{position}` with `changes.current` or `changes.ytd` and an optional
  `reason` corrects the amount in that column. Corrections follow the line's group, description and occurrence across
  later readings and appear in the pay stub's history with Undo. Correcting a line clears its notes; Undo puts them back.
- **A bill's account holder:** `detail:account_holder` (text of at most 80 characters, cleared with an empty value) on a bill read with a
  kind that is not an invoice, including one that printed none ([Bills and their lines](#bills-and-their-lines)).
- **Receipt details:** the same `PATCH` with `detail:<name>` (fuel volume, price per unit, pump, fuel amount, gratuity,
  party size, savings total) or `detail:tenders.<n>.amount` (n from 1) corrects a printed detail of the receipt's
  current kind ([documents](documents.md#receipt-kinds)). A gift card correction works the amount paid out again
  ([Gift cards](#gift-cards)). A detail the reading no longer has (the kind changed since) can't be undone, and a
  later reading skips it. The receipt's kind itself changes with `PATCH /api/receipts/{id}/kind`, which reads it again.
- **Receipt tax lines.** Correct the label, rate, taxable amount or amount under Tax. Each changed field on a
  printed line has its own history entry and Undo. You can remove a line or add a missing one. An added line keeps
  its edits together like an added item. These changes recalculate shares and leave the receipt totals alone.
  [Coverage](#tax-codes-and-tax-lines) has one Undo for the whole choice. See [rereading](#reading-a-statement-or-receipt-again)
  for when a change is held.
- **Receipt items:** `PATCH /api/receipts/{id}/items/{position}` with any of `description`, `product_code`, `tax_code` (up to 10 characters, blank clears it),
  `quantity`, `unit_price` and `price` (the line total), and an optional `reason`; only the fields sent change
  (`ledger.correct_item_fields`, `ITEM_FIELDS`), and `paid`, the item's Paid ([A Paid you set](#item-categories-and-splits); blank
  or null clears it, and clearing one never set writes nothing). Correct beside a receipt item opens its whole row (Item, Code, Tax code, Qty,
  Unit price, Line total, and Paid on a receipt with a total); a bill line's Correct is its price only. A name is required, a quantity is a number above
  zero, and prices are entered positive. Each field is kept by printed position across re-readings, the price refreshes
  category shares and the item-sum warning, and receipt history lists each change with its own Undo through the receipt's corrections endpoint.
- **Lines you add (receipts and bills):** `POST /api/receipts/{id}/items` with `key` (32 lower-case hex characters, one per opened
  form), `description`, `price` (the line total, entered positive) and an optional `reason`, plus `quantity`, `unit_price`, `product_code` (the item code, up to 60 characters)
  `tax_code` (the printed mark) and `paid` (its Paid, optional, [A Paid you set](#item-categories-and-splits)) on a receipt or `line_holder` on a bill (`ledger.add_item`) adds a line the model missed after the read lines, in the order added. It
  answers `{record, correction_ids}`; the same key again adds nothing and answers with no `correction_ids`, so a double click or a
  retry adds one line, while two keys add two identical lines on purpose. Refused with a message, and nothing saved: a missing
  description, a line total that isn't an exact positive amount, a line holder on a receipt, a quantity or unit price on a bill, a
  rejected record, a document in Trash, and anything but the document's latest version. A receipt's line takes the receipt's
  direction (negative on a return); a bill's is a charge, so a credit can't be added yet. Money in the record's printed columns
  (subtotal, tax, tip, total, amount due) is never written. The line is a `receipt_items` row with `added_key` set (migration 083) and
  its history is a chain of corrections on the record, `added_line:<key>` (the line as JSON, with the actor and reason), kept by key
  and not by printed position, so no reading mistakes it for a read line. The History tab lists it as "Added line: <description>"
  (`added: true`, `value_kind: "line"`, labels "Added line", "Line you added" for a change and "Removed line", with Undo while it
  is the line's latest entry). It counts everywhere lines count (the item list, the splits, the checks): adding it re-runs
  what a price correction re-runs, which is the category splits, and every figure drawn from the rows (a bill's Charge lines check and
  Not accounted for row, a dining receipt's Not matched to an item row) follows on the next view. The reading's stored
  "Item line totals … do not equal the subtotal …" warning follows the lines (`ledger.refresh_item_sum`, see
  "The item-sum warning" below); the reading's other stored warnings stay until you Confirm.
  Where the line's amount is a check's input, its trace shows it as entered by you, not read.
  - **Pay stub lines:** `POST /api/paystubs/{id}/lines` with `key`, `description`, `group` (`earnings`, `pre_tax`, `tax`, `post_tax` or
    `employer_paid`), `current` and `ytd` (this period and year to date, exact amounts, at least one) and an optional `reason`
    (`ledger.add_pay_line`) adds a line the stub's reading missed, under the same rules and the same key as above, and answers the
    record with `correction_ids`. Amounts are stored as a reading stores them: an earnings line keeps its sign (a reversal can be
    negative), every other group's amount is a magnitude, so a tax typed as "-12,000.00" still counts as taken from gross pay. The
    line's category is `other`, as the pay table's unnamed line: it counts in its group's subtotal and the gross − taken = net check
    but isn't federal, state or Medicare withholding in the tax figures, and a pre-tax line doesn't lower FICA wages or count toward
    the HSA limit. Gross, net, taxes, deductions and the year-to-date amounts stay as printed. The line is an `income_lines` row with
    `added_key` set; the History tab lists it as "Added line: <description>" with its group and amounts.
  - **Changing, removing and undoing a line you added.** The row routes stay the same (`PATCH /api/receipts/{id}/items/{position}`,
    `PATCH /api/receipts/{id}/lines/{position}`, `DELETE /api/receipts/{id}/items/{position}`, `PATCH /api/paystubs/{id}/lines/{position}`),
    but on a line you added each save writes one new version of its `added_line:<key>` chain (the line before and after, as JSON) instead
    of a correction kept by printed position, so no `price:<n>`, `line_kind:<n>` or `member:<n>` row is made and a reading never applies one
    to it. The save has the read line's rules (the name, code, quantity and unit price, and a positive line total; a bill's Type, rent type
    and Person; a pay line's this period and year to date, by the sign rule above, with at least one amount left). **Delete** (a receipt or
    bill line) writes a version with no line, detaches the household lot from it and remembers nothing in `deleted_receipt_items`, which
    only hides a line a reading read. A pay stub's line you added has **Remove** (`DELETE /api/paystubs/{id}/lines/{position}`); a line the
    reading read can't be removed (correct its amounts instead), and neither is allowed on a rejected record. The History tab lists a
    removal as "Removed line: <description>" and a change as "Line you added: <description>", each with the line before and after.
    **Undo** (`POST /api/finance/records/{type}/{id}/corrections/undo`, the entry's id, while it is the line's latest entry) writes the
    next version of the chain, with the reason "Undid a change": undoing an add removes the line; undoing a removal puts it back after
    every other line as a new row (the receipt's direction signs a receipt line, a bill line is a charge, the category is looked up
    again, and it is allowed only where an add is: not rejected, the latest version, not in Trash); undoing a change sets back only the
    fields that change changed, so a field another path set since (family routing's person, a rent type cleared when a bill's kind was undone) stays.
    After the add has been changed, undoing the add is refused ("It was changed again since; correct it instead."), as for any
    correction. A bill that counts its lines' sum keeps counting it through every change, removal and Undo; what re-runs is the category
    splits and the item-sum warning, as after a price correction.
  - **The item-sum warning.** A receipt's or bill's reading stores "Item line totals (X) do not equal the subtotal (Y)." (or, when the
    reading worked the subtotal out from the total, "… the subtotal worked out from the total less tax (Y).") when its lines don't
    add up to its subtotal. Whenever the lines change (a line added, changed, removed or put back by Undo, a read line's price
    corrected or deleted, and the Undo of a price correction) the ledger works that check out again from the stored lines, with the
    reading's own arithmetic (`document_checks.item_sum_check`: the same discount conditions, a line with no amount or a discount of
    its own is not checked). The warning is removed when the lines now add up, takes the new sum when they still don't, and is added
    when a change breaks a sum that matched (worded as a printed subtotal's, since the record doesn't keep how its subtotal was
    found). Only this warning moves: every other stored warning is left as it is, and a record that was waiting for review stays
    there with one warning fewer, for you to Confirm. The review status moves in one case only: when the warning is added back (it was
    absent and is present after the change) to a record that was verified automatically, the record goes to needs review, as a note
    added by a gift card does (`refresh_paid`); a record you confirmed keeps its status, and removing or updating the warning never
    changes one. The same check runs when a sale-or-return change (and its Undo) signs the lines and the subtotal, and when a document
    is read again: the reading publishes its lines, then re-applies the lines you added and your price corrections, and only then
    stores the warning, worked out from the lines as they stand, so a reading again never brings back a warning your lines already
    cleared (a reading that finds the same lines and no change of yours stores what it read). Changing the subtotal itself is not a
    change to the lines here.
- **Transactions:** the same endpoint (`ledger.correct_transaction`): the date, the amount (entered positive), its
  direction (money out or in), the merchant and the type. A statement read again puts them back on its lines. A
  manual entry its statement line replaced can't be corrected; the line can. Setting a category by hand is kept as a
  correction too.
- **Account values and tax form boxes:** `POST /api/investments/valuations/{id}/correction` and
  `POST /api/investments/tax-forms/{id}/boxes/correction`.
- **Holdings:** `POST /api/investments/holdings/{id}/correction` with `field` (`rate`, `maturity_date` or `value` with
  `as_of`). Statements rewrite a holding's terms and values each time, so the correction is kept by the holding and put
  back after each statement or confirmation. A holding you entered is changed by editing it.
  - **A correction is held, never lost.** When a statement is read again (**Extract again**) and the reading doesn't list a
    holding that has your correction on the value for its date, the statement gets the issue "Your change to NAME (value on
    YYYY-MM-DD) wasn't applied: this reading doesn't list that holding. Check the holdings and make the change again." (NAME is
    the stored name). That includes a holding the reading lists with no value. The correction stays in the holding's history,
    applies again, and the issue goes, when a later reading of that date lists the holding. A correction is applied only by the
    holding's id, never to another holding. A holding you entered is never held (it isn't read from statements). There is no undo
    for a holding's correction ([open work](open-work.md#pdf-table-engine)).
  - **A holding is matched by its ticker or CUSIP, else by its printed name with its numbers kept.** `Target Date 2045 Fund` and
    `Target Date 2050 Fund` with no ticker are two holdings (`holding_name` in `finance/investments.py`; the merchant normalizer that
    strips store numbers is not used for holdings). A percentage in a holding's name is not part of its identity: `Insured Deposit 4.10%`
    and `Insured Deposit 3.95%` are one holding (a number followed by `%` is dropped; every other number, such as a maturity date, is
    kept). A library written before that stores the name without its numbers (`name:TARGET DATE FUND`): that holding moves to the new key on the next reading when exactly one unmatched holding of the
    reading maps to it and has its name, keeping its id, corrections and lots. When two or more do (two funds an earlier reading
    merged), nothing moves: each is its own holding and the merged one is left as it is, with its corrections held as below.
  - **A holding keeps its id when its key moves.** A holding a statement listed under its name, and a later reading of the
    same account that prints its ticker or CUSIP (or the reverse), is that holding when exactly one holding the statements wrote
    (not archived, no hand-entered or confirmation holding) has the same name (numbers kept): its id, corrections, lots and history
    are kept and its key and identifier follow the reading (the key follows every reading, so readings that print the ticker on
    some dates only make it move back and forth). With no candidate or with two or more, the reading's holding is a new one and
    an old correction is held as above, so a correction is never applied to a holding it wasn't made on. A decided statement
    (confirmed or rejected) is never rewritten. A holding's value rows for a date are updated in place by a second reading, so
    their ids and creation times stay.
  - **A confirmation's trade finds a holding stored under the old name key.** A purchase confirmation's trade with no ticker or CUSIP
    that finds no holding under its key takes the one holding of the account stored under the old form `name:` + `normalize_name(name)`
    that is not archived and whose own name is the same (numbers kept), and moves that holding's key to the new form (`find_holding` in
    `finance/investments.py`): same id, lots, values and corrections. With none or two or more such holdings, an archived one, or a
    different name (`Target Date 2050 Fund` against a stored 2045), it makes its own holding. A `manual:` key is never moved. Activity
    entries and exchange import rows always carry an identifier, so only a confirmation's trades reach this.

The redesigned document page corrects receipts, bills, pay stubs, statements and a statement's rows
([ui](ui.md#the-document-page)). Investment values wait for the Wealth screens. Three endpoints support it:
- **Preview:** `POST /api/finance/records/{type}/{id}/correction-preview` takes the same `changes` (the reason is
  ignored) and returns what saving them would change, without saving anything (`finance/correction_preview.py`):
  - the fields, from → to;
  - every total the record feeds that moves, before (a traced figure) → after, with the signed difference, and how many
    stay the same;
  - whether a match is made or lost;
  - whether the record will count automatically, and which issues it resolves.

  The correction and the reconciliation pass a save runs both run inside one write transaction, and that transaction is
  rolled back. A bill previews like a receipt. A pay stub previews the months whose money in moves, with a note that
  taxes are worked out again. Family records (`?member=`)
  have no preview. Like a save, the preview keeps a charge's proposed receipt match when its amount changes, because
  reconciliation doesn't re-check a link.
- **History:** `GET /api/finance/records/{type}/{id}/history` lists, newest first: the record's corrections (for a
  statement, its rows' too), its review decisions, and the corrections received from the family. Each entry has when,
  who, the field, from → to and why. A review that a correction made automatically shows as "Automatic check"
  (`ledger.AUTO_VERIFIED_NOTE`). A correction is undoable while it's the latest for its field.
- **Undo:** `POST /api/finance/records/{type}/{id}/corrections/undo` with `ids` (the `correction_ids` a save returns)
  puts the earlier values back, as new corrections with the reason "Undid a change", and restores the issues they
  resolved. A record the correction verified automatically, and that nobody has decided on since, goes back to needing
  review. Undoing a field corrected again since is refused.

The record view (`GET /api/finance/records/{type}/{id}`) lists `correctable`: each field with its label, kind, current
value and choices. A statement's rows list their own. With `?figures=1` it also returns what a receipt counts as (its
`split.receipt` figure) and counts in (each category's month), and a statement's account balance when it's the
account's latest.

## Restoring an earlier extraction

Extract again rewrites a receipt or bill in place, but every extraction run keeps the result it recorded (`extraction_runs`), so an
earlier one can be recorded again (`ledger.earlier_extractions`, `ledger.restore_extraction`).
- `GET /api/receipts/{id}/extractions` lists the record's document version's succeeded extractions, newest first: `run_id`,
  `created_at`, `extraction_version`, the `total` it read, `recorded` (the one recorded now) and `restorable`, with `why` when not
  (read as the other of receipt and bill, a file read as several receipts or bills, or nothing recorded).
- `POST /api/receipts/{id}/extractions/{run_id}/restore` records that result again through the same publication as Extract again,
  so your corrections, the lines you added and the items you worked on stay on top, and a gift card is counted as it was read
  ([Gift cards](#gift-cards)). The record waits for your Confirm with the review note "Restored the extraction of <date>
  (<version>); check it and Confirm.", and History gets that note as a review entry.
- Then a reconciliation pass runs, as after Extract again (`Manager.restore_extraction`), so a charge whose match a later reading
  removed is matched again when the restored total fits it. The match comes back as reconciliation makes it, so one you had
  confirmed may need confirming again.
- All or nothing. Refused with a message, nothing changed: a record you confirmed (send it back to review first) or rejected, a
  document in Trash or an earlier version, the run recorded now, a run of another document version, one that isn't restorable, and
  a result saved in a shape this version can't record ("This extraction was saved by an older version of the app and can't be
  recorded again.").
- Not built: restoring one segment of a file holding several receipts or bills.

## New statements wait for you

Recording a bank or credit card statement marks it `awaiting` (`statements.reconciliation`). Until you reconcile it,
its lines are neither counted nor matched (`HELD`), so a receipt and its charge are never counted together. Lines that
also came from a CSV/XLSX import keep counting.

The app asks: "Credit card statement recorded … Begin reconciling receipts?"

- **Yes** releases the lines and runs reconciliation. The result says how many charges matched your receipts and how
  many need you to pick the right charge in Review.
- **No** leaves the statement waiting. A reminder with **Reconcile now** stays until you do.

**Which account.** A statement goes to the account with its institution, type and last four: a card statement looks at
cards, and a bank statement at checking, savings and other accounts together. The institution matches whatever its case
and spacing ("FIRST LOCAL BANK" finds "First Local Bank"); an exact match wins. Two accounts it would find whose
institutions differ only by case (one saved before this rule, or a checking and a savings account) clash: none is
chosen, nothing is published, and the message names the accounts. **Rename** on Accounts always changes an account's
name. Its institution is what statements (and family sync) find it by, so it changes only on an account in such a clash,
and never to one a statement would also find another account under, whatever its case. A statement that prints no
currency takes that account's currency; with no matching account and no printed currency, nothing is published.

**A new account waits for Confirm.** When Record has to make the statement's account, the account waits as well: it isn't in
the Accounts list, the Add transaction and Import pickers, the assistant's accounts, Today's cash, Forecast or Net worth,
Spending's coverage or PDF import's last-four preselection. The statement is `proposed` whatever the checks found (only a
family's delivery, which the family confirmed, is not held), and the record shows
`New account: <name> — added to Accounts when you confirm this statement.` An account you add yourself, or one a family
delivery makes, is confirmed from the start. The sort is stored as `accounts.origin` (`user`, `record`, `family`).

An account is confirmed once any of these holds, so there is no flag to drift: you confirm a statement in it, one is
reconciled, or a CSV, XLSX or PDF import reaches it. Undo of a Confirm sets the statement back to `needs_review`, and
the account waits again unless something else confirms it; the rows the Confirm decided wait again with it. Rejecting a
statement doesn't confirm its account. A statement into an account that is already confirmed keeps the automatic check.
Adding by hand an account that waits confirms it, and a manual transaction into one that waits is refused.

An account that waits is listed under "Waiting for confirm" at the bottom of Accounts, with a link to its statement and
Delete…, and its statement's page and To check say so. A statement that was `verified`/`automatic` before accounts waited
(an upgrade leaves it so) offers Confirm and Reject as a proposed one does while its account waits; its stored status isn't
rewritten.

A re-read of a statement you haven't decided that moves it to another account (it printed another last four) takes
the unconfirmed account it leaves, if that holds no statement, transaction or import, in the same transaction. A
confirmed account is never removed this way. A re-read of a statement you confirmed or rejected is kept as you
decided it and makes no account.

## Deleting an account

An account, confirmed or waiting, can be deleted with everything recorded in it, from its row on Accounts, from the
"Waiting for confirm" group, or from its statement's page and To check ([ui](ui.md#pages) describes the dialog). Documents are never touched: originals, preserved
blobs, readings and library files stay as they were, so a statement document offers **Record** again and an imported CSV
or PDF offers **Import** again. Recording the statement again makes a new account that waits for Confirm. There is no undo.

- `GET /api/finance/accounts/{id}/delete-preview` gives the counts the dialog shows, a `family` line (below) and a
  `token`. Counts: statements, transactions, import records, receipts and pay stubs matched (verified or proposed) to its
  transactions (they go back to counting on their own), transfer links, refund links, recurring payments and recurring bills
  tied to it, and category rules for it. A recurring bill is a `recurring_obligations` row of kind `bill`; there is no `bills`
  table. The preview writes nothing.
- `POST /api/finance/accounts/{id}/delete` takes `{"token": …}` and returns `{"deleted", "counts", "reconciliation"}`.
  The token is a hash of the counts, every statement and transaction of the account with its last change, and its import
  records. If a statement was recorded, a reading redone, an import made or a reconcile run since the preview, the token no
  longer fits and nothing is deleted: 409 "This account changed since you opened Delete; check the counts again." A missing
  account is 404. A failure part way (a database error) is a 500 with the app's generic message, and the retry with the same
  token works.

**What goes, in one transaction** (`BEGIN IMMEDIATE`, the token checked inside it), in this order, with the account row last:
1. Rows on the account's transactions: receipt links, pay stub links, transfer and refund links (the other transaction, the
   receipt and the pay stub stay), category splits, tax tags and investment payment rejections. An investment event that
   named one forgets it, as unlinking it in reconcile does.
2. A transaction of another account that one of these replaced loses its `replaced_by` pointer and counts again.
3. Rows that name a statement or transaction by type and id: evidence links, review history, reconciliation issues,
   corrections, family corrections, family assignments and donation checks.
4. Open reconciliation questions whose candidate transactions include one of them. The reconcile that runs after the
   delete asks again where it is still ambiguous.
5. The transactions, statements and import records.
6. The account's category rules and tax rules. Recurring payments and bills keep their row with no account, and an
   investment account linked to it keeps its values with the link cleared.
7. The account.

Nothing else is written. Totals drop by exactly what the account's transactions counted. A receipt or pay stub that was
matched to a deleted transaction counts on its own again, on its own date (`STANDALONE_RECEIPT`, `STANDALONE_INCOME`).
Fingerprints, merchants, other accounts and their rows are unchanged. A re-read that leaves an empty waiting account takes
steps 6 and 7 only, through the same code ([above](#new-statements-wait-for-you)).

**Family.** A delete reaches the family in three ways, and no further:
- The family's copy of your library is the whole database, sealed at each share. The delete changes the database, so the
  next share is due and the copy drops the account's rows then. The preview's `family.copy` counts the statements and
  transactions that copy holds now (those made by the last share, or all of them for a member on the family's own
  computer), and is null when the profile shares with no family.
- Family rows in this library are deleted with the records: who a statement was routed to, family corrections, and
  evidence from a family delivery. `family.rows` counts them.
- Statements already delivered into another person's library are theirs. A delete here doesn't reach them.

## Reading a statement or receipt again

An item's tax mark follows the same printed position and amount checks as its price correction. A printed tax line
is identified by its original label and its order among lines with that label. A correction or removal carries over
when the printed amount still matches. A reading that already has the corrected value also fits. A missing line or
a mismatch holds the change and sends the receipt to **To check** with a reason. Added tax lines survive rereading.
If any line named in your coverage disappears, the whole choice waits and the usual code matching applies.
A later reading that fits releases the hold and clears its reason. Undo while held cancels the change.

Extracting a document again (with a better model, or with **Try again**) never touches a record you approved or
rejected yourself. If the record is waiting in Review or was approved automatically, the new reading replaces the old
one line by line:

- **A line found again** keeps its place in the ledger and everything attached to it, and takes the new reading's text.
  - A statement line is the same line when it has the same posted date, amount and currency (its fingerprint). Its
    category, write-off tags and receipt match stay.
  - A receipt item is the same item when it has the same description (ignoring case and punctuation) and the same line
    total. It keeps its identification, write-off tags, household item and your own category. It moves to its position
    in the new reading, so a line the first reading missed can appear above it.
- **One link per reading of a file.** A record links to the newest reading of each file it comes from; a new reading
  replaces the record's link to the earlier one (`Ledger.add_evidence`, migration 079 for older libraries). Its
  evidence lists the file once, by the name the library gives it now (the organized copy once filed
  in a folder other than Inbox or Unfiled), with an import of the same
  file as its own "Imported line".
- **A line no longer found** is removed, along with the app's own proposals about it (matches, open questions).
- **A line no longer found that you worked on** is kept, and the record waits in Review with a note asking you to
  check it.
  - For a statement line, "worked on" means you categorised, corrected or tagged it, or matched it to a receipt, a
    transfer or a bill, or linked it to an investment.
  - For a receipt item, it means you categorised, identified or tagged it, or it is in your household items. It is
    placed after the new reading's items.

- **A bill line you corrected, after a bill is read again.** Each line's type, person, price, description, code, quantity and unit
  price you correct is kept by its printed position and is applied again after a new reading only when the line now at that position
  prints the same amount as the line you corrected (its amount as read, before any price correction of yours; for a change you make after a later reading
  has caught up with your price correction, the amount that reading prints), or, for a price you
  corrected, prints exactly your corrected price. Otherwise the correction is **held**: not applied, kept in the history, and the bill
  waits in Review with the reason "Your change to line N (what you changed) wasn't applied: that line now prints X, not Y. Check the
  bill's lines and make the change again on the right line." (a position that no longer has a line reads "the bill no longer has a line
  N"). A held correction applies again, and its reason goes, when a later reading prints the remembered amount at that position again;
  making the same kind of change on that position again replaces it, and **Undo** removes it. A unit price you corrected shows and is checked only while it applies;
  held or undone while held, the line shows and checks the rate it prints now. Because the reading may add a line the
  model missed, a line that moves keeps your person and category by what the item is (its description and amount), not by its number.
  This guards every bill, text PDF, photographed, scanned or invoice, and never rewrites a bill you decided.
- **A receipt item you corrected, after a receipt is read again.** The same guard now covers a receipt's items, text PDF or not (a price,
  name, code, quantity, unit price or person you corrected, kept by the item's printed position). It is applied again only when the item
  now at that position prints the amount its line printed when you made the correction (or, for a price, exactly your corrected price).
  Both amounts are the printed ones, as a reading gives them before **Sale or return** signs a whole return's lines, and they are always compared
  with their sign: a bought item's correction is never applied to a returned item of the same size, whatever the readings before or after it held
  (`line_corrections.read` keeps each reading's own amounts, `amounts` the amount each correction was made on, `printed` which corrections have
  it as printed). A correction made before the printed amount was kept, on a receipt that is or was a return, can't tell the sign of its stored
  amount, so it is held, never guessed; making the change again replaces it with one that remembers the printed amount.
  The printed amounts come only from the reading's own items, as they arrive, before any correction of yours, a kept line or a sign is
  applied. A receipt keeps them on every reading (`line_corrections.read`): what each position printed, a line printed with no amount as a
  present position with no amount, and a reading with no items as an empty one. A stored line is never taken as printed. An item a reading
  keeps for your work, or a line you added, printed nothing in it, so a correction made on its position is remembered as such
  (`unprinted`); a price you corrected or a sign you set is never remembered as what a line printed. A kept line carries what a real
  reading last printed for it (`basis`: its description, that amount and its ordinal, from the reading before, never a stored amount),
  and a correction made on it remembers that (`unprinted_basis`). It applies when a later reading prints that amount again at its position
  as the same item (the same description and ordinal), or, for a price, exactly your corrected price; the same amount under another item
  does not take it. Without such a basis (a line no reading is known to have printed), or while nothing prints there, it is held. A line you
  added keeps its corrections in its own chain, so none of this applies to it.
  Otherwise the correction is **held**: not applied, kept in the history, and the receipt waits in Review with the reason "Your change to line
  N (what you changed) wasn't applied: that line now prints X, not Y. Check the receipt's items and make the change again on the right
  line." It applies again, and its reason goes, when a later reading prints the remembered amount at that position; making the same change
  again replaces it and **Undo** removes it. This is how a better reading, one that finds an item the first reading missed and so moves every
  later position, can no longer put your correction on the wrong item. What a reading keeps by description and line total (the item's category,
  your person) is kept as before, and a receipt you approved or rejected is never rewritten. A person you assigned to an item (`member`) is
  part of the guard, but receipts have no endpoint that sets it: those corrections come only from the database or a family copy
  ([open work](open-work.md#pdf-table-engine)).

- **A line you added, after a record is read again** ([Corrections](#corrections), "Lines you add"). A reading never matches, replaces
  or drops a line you added, and nothing re-creates one, so it is there once, with its values, your category, identification, write-off
  tags and household item, and a line you removed stays removed. It follows the reading's lines (and any it kept) in the order you added them,
  so its position changes when a reading finds more or fewer lines; nothing about it is kept by position, so a correction made on a line a
  reading later dropped never lands on it, and undoing that stale correction answers "Receipt item not found." (a pay line's corrections
  are matched by group, description and occurrence among the read lines only). A pay stub's lines you added wait out of the way while its
  read lines are written, then follow them.
  - **A reading that now finds your line.** You typed the line, so its words rarely equal the printed ones; the amount is what says it may
    be the same line. When a line this reading finds that the reading before didn't has the same amount as a line you added (a pay stub's:
    the same group and this period's amount), both stay and the record goes back to Review with one note per added line: "This reading now
    finds STORE BAG FEE (0.50 USD), the same amount as Bag fee, a line you added. If it's the same line, remove yours." A line the reading
    before already found asks nothing.
  - **A bill that counts its lines' sum** (docs/money.md "Bills and their lines") counts the lines you added again after a reading: the
    reading writes its own lines' sum, your `total` correction (which then wins) is applied, and only when no correction of the total
    stands, the bill is still a bill and not an invoice, the reading counted the lines' sum, and its own lines (with any it kept) add up
    to that total, the added lines' amounts are added. A bill that prints its new charges keeps them, and a record you approved or
    rejected is never read again.

- **A charge link the new total no longer supports.** When a reading rewrites a receipt (not one you approved or
  rejected, nor a bill or pay stub) and changes its counted total (the amount paid, after gift cards and your
  corrections), each live link between the receipt and a card or bank charge is tested against the new total
  (`Reconciler.drop_stale_links`, from `publish_receipt`, in the same publication). The rule is the one reconciliation
  uses to make the link:
  - a link the app proposed holds only at the exact amount, in the same currency;
  - a link you confirmed or chose also holds when the charge is larger than a positive total by at most 30% (a tip added
    after signing); a smaller charge never holds;
  - a charge in another currency holds when it is within 97 – 106% of the new total's estimate, at the rate stored on
    the link, else at today's rate; with no rate it doesn't hold;
  - with no total nothing holds. The merchant and the posting window aren't tested again.

  A link that doesn't hold is removed: the link row goes (it is not marked rejected, and a rejected row is never
  touched), the charge's split rows for the receipt go so the charge counts under its own category, a merchant the charge
  took from the receipt goes and its category and tax rules decide again, and the two documents stop showing each other
  as the same purchase unless another live link joins them. The receipt goes to Review with one note per removed link:
  "The match to the $52.76 charge on 2026-11-12 was removed: this reading's total ($61.55) no longer matches it." ("The
  match you confirmed to …" for a confirmed link; "… was removed: this reading has no total." with no total). The note
  stays until you review the receipt or a later reading replaces the issues. The reconciliation after the reading then
  runs as usual and may link a charge of the new total, ask a near-match question, or leave the receipt open. An
  unchanged total tests nothing, whatever the link.

A statement PDF read again takes its rows from the printed columns ([documents](documents.md#statement-rows-from-the-printed-columns))
when it has a text layer, so the same reading gives the same rows. A row is the same line when its posted date, amount and
currency match (as above), so an older statement whose rows came from the model keeps what you did to a row that is still
there. A row the new reading no longer has is removed unless you worked on it, as above; a statement you confirmed is
never rewritten.

When a statement you confirmed or rejected is read again and the new reading differs from it (a card statement where a bank
one was kept, or another number of rows), the document page says so as a warning, naming both, with **Use the new
reading**. That puts the statement back in review and records it again from the new reading. It never happens without you
(`finance/ledger.py` `publish_statement`, `app/static/document_v2.js` `doc2Kept`).

A statement whose rows were already imported from the same file (Add missed transactions) is recorded into the account they
were imported into when no account matches its printed institution and last four, so its rows are those rows, once each,
and no second account is made (`Ledger.imported_into`).

## Near matches and foreign receipts

Exact-amount matching misses a tip added after the receipt printed, or a currency conversion. When no charge has the
receipt's exact total, a charge from the same merchant up to 30% larger, within the posting window
(`RECEIPT_POSTING_DAYS`, 5 days), becomes an "ambiguous receipt match" question in Review instead of a link. Choosing it
links the two (signal `near_amount`). How a receipt in another currency is matched is covered in
[A foreign receipt and its USD card charge](#a-foreign-receipt-and-its-usd-card-charge).

A link removed because a re-read changed the receipt's total ([Reading a statement or receipt
again](#reading-a-statement-or-receipt-again)) is not a rejection: only a link you rejected keeps its pair from being
proposed again. The removed pair is linked again when it matches again, exactly or as a near-match question (the removed
charge included when it fits), unless you answered that question "leave unmatched". A foreign receipt's link removed this
way is tested against the cached rate stored on the link first.

## Categories

Receipts and their items take categories from one fixed, flat list (`RECEIPT_CATEGORIES` in `core/categories.py`):
groceries, dining, furniture & decor, household supplies, home improvement, clothing, electronics, personal care,
transportation, travel, health, entertainment, subscriptions, housing, utilities, phone & internet, insurance, pets,
kids & baby, gifts & donations, other. `CATEGORY_GUIDE`, in the same file, says what each one covers; it is what the
model is shown.

- **Utilities and phone & internet** (migration 067) split out of housing, which is now rent, mortgage and HOA dues.
  Utilities is power, water, gas, sewer and trash. Items the model had put in housing are marked `legacy` once and
  re-sorted by **Categorise their items**; items a person put there stay. Household *product*
categories (for inventory) are a different list; see [household](household.md#items-and-inventory).

- **How a receipt gets its category.** The model suggests one while recording the receipt. You can change it with
  **Edit details**. Your change is kept as a correction, so recording the document again doesn't undo it.
- **Shopping is retired** (migration 034). It covered all general retail, which hid furniture, home goods, clothing and
  electronics.
  - Items still filed under it are marked `legacy`. They keep counting under "shopping" (and the Library lists a
    Shopping folder) until the model re-sorts them with **Categorise their items** in the Items view
    (`finance/item_categories.py`).
  - Items you put under a current category yourself are never touched.
  - A receipt whose own category was shopping takes the model's new category. If shopping was your own correction, the
    replacement is recorded as a correction too.
  - "shopping" can no longer be chosen (`LEGACY_CATEGORIES`).
  - Earlier migrations 027–029 had already moved utilities to housing, transport to travel and home to shopping.
- **Transaction categories are free text.** Budgets and category rules for transactions are free text too, so a budget
  named "shopping" keeps working. You can re-point it on Spending & budgets.
- **Investments are not a category.** Buying shares or contributing moves money into something you still own, so it
  is not spending. Investments have their own document type and section ([planning](planning.md#investments)).
- In Receipts & statements, the **Receipts** folder expands to **All receipts**, one subfolder per category, and
  Uncategorized. A receipt appears in the subfolder of every category its items fall in.

## Item categories and splits

One receipt can hold several kinds of spending. A Costco trip might include a food-court hot dog (dining), a mattress
(furniture & decor) and eggs, bacon and milk (groceries). So categories belong to **receipt items**, not to whole
receipts (migration 032, `finance/splits.py`).

On the document, a receipt's items are a table with these columns, left to right: **Item**, **Code**, **Qty**,
**Unit price**, **Category**, **Line total**, **Paid** and the source button. Everything shown is stored or worked out on
the server. The page calculates nothing. A dining receipt has no Category column once every item counts as the
receipt's category ([A dining receipt](#a-dining-receipt)), and the footer's spans follow the columns that show.

- **Code** is the printed product code. The column is hidden when no item has one, as on a restaurant receipt. An item
  without a code in a table that has the column shows "—".
- **Qty** is the weight when one was printed (2.31 lb), else the printed count (10), else 1. Showing 1 does not store a
  quantity.
- **Unit price** is the printed price per weight, with its unit ($0.59/lb), for a weighed item. For any other item it
  is the printed unit price. An item with no printed unit price whose quantity is exactly 1 or −1 (or has no quantity)
  shows its line total, since that is the price of one. Any other count with no unit price shows "—", as does a weighed
  item with no printed price per weight. It is never calculated by dividing.
- **Line total** is the item's own printed amount, before tax. A returned item's is negative.
- **Paid** is the item's allocated share of what was paid, as stored. The receipt's tax is spread over its taxed items,
  or over every item when the taxed items' amounts add up to zero. When the receipt printed a tax line for each tax
  code, the tax is shared by those lines instead ([Tax codes and tax lines](#tax-codes-and-tax-lines)). Paid reads
  "with tax" when the receipt has tax, the item has a share, and the item's weight in that spread is not zero (an item whose amount is zero never carries tax.
  An untaxed item carries none unless the taxed items' amounts add up to zero, when every item's amount is its
  weight). When tax lines set the shares it reads "with B tax", naming the code of the tax line the item's share holds.
  It reads "—" when the item has no stored share, such as a receipt with no total. The column is hidden when no item
  has a share. A returned item's Paid is negative. The Tax code column shows printed marks when there are marks or tax lines.
  No column is added for it. A Paid you set (see **A Paid you set** below) reads "set by you" instead of a tax note.

Subtotal, Tax, Tip and Total appear below the items, under Line total, with Correct controls, along with any amount
**Not matched to an item**. That amount leaves out the tip, which the Tip row shows (the server sends it: the receipt's
own split rows that carry no item, less the tip's own row), so a printed tip isn't listed twice; the row is hidden at
zero. A tip worked out from two printed lines shows its note under the Tip label ("Worked out: Total $61.55 − Bill
$52.76", [documents](documents.md#receipt-kinds)). Each tax line is listed under Tax even during fallback, in the order the receipt prints them, with its code, rate and taxable
amount ("B · 7.75% on $46.19") and its amount, with Find for cited lines. A difference over one cent between subtotal + tax + tip and total is called out. Under
Printed details a receipt shows its payments and savings but no per-item lines, because the weight and count are in the
table. This display does not change how the ledger allocates shares.

The Transactions **Charges** view labels an itemised charge **Split by items**, linking to Items. Changing the
whole charge's category in its drawer asks before replacing the item split. Read-only category cells explain
**Family view is read-only** or **Change on the receipt**.

**How items get a category**
- While recording a receipt, the model gives a category for each item (`item_categories`), from the same fixed list.
- It also reads each item's printed tax code, when there is one, into `receipt_items.tax_code`, and sets `taxed` from
  what the receipt says that code means ([Tax codes and tax lines](#tax-codes-and-tax-lines)).
- A category you chose for an item earlier takes precedence over the model's answer. Your choices are remembered per
  seller and item text in `item_category_memory`.
- An item with no category takes the receipt's own category.
- A dining receipt is the exception: see [A dining receipt](#a-dining-receipt).
- **A line you add** ([Corrections](#corrections)) gets a category by the rules that need no model: the category you chose before
  for that item from that seller (not read on a dining receipt), else the receipt's own category where the whole receipt counts
  under one category, else none, which counts under the receipt's (or bill's) category until you choose one in its row.
- **Changing one item** (the dropdown in the item table, `PUT /api/receipts/{id}/items/{position}/category`) changes
  only that item, and remembers the choice.
- **Changing the whole receipt's category** (Edit details) sets every item you haven't categorised yourself.

**How the money is shared out.** The amount paid is divided so the categories add up exactly to it. The result is
stored in `category_splits` and rebuilt whenever items, categories or receipt links change. The rules:
1. An item's own amount is its line total less any discount printed on it.
2. An order-wide discount (when the printed subtotal differs from the sum of the items, or a printed Discounts line is
   taken off the subtotal, [Order discounts and order numbers](#order-discounts-and-order-numbers)) is shared out in
   proportion to item amounts.
3. Tax is shared out in proportion to amount across the items the receipt marks as taxed. If no item is marked, it is
   shared across every item. A receipt that prints a tax line for each tax code shares each line's amount across the
   items with that code instead ([Tax codes and tax lines](#tax-codes-and-tax-lines)).
4. A tip counts as dining. On a dining receipt whose items count as its category ([A dining receipt](#a-dining-receipt)),
   it counts under the receipt's category.
5. If the charge differs from the receipt (a tip added after signing, or an accepted near match), the difference counts
   as dining on a dining receipt. Otherwise it is shared out in proportion to amount. On a dining receipt whose items count
   as its category, a positive difference is one amount no item carries, under the receipt's category, never spread over
   the items; a negative difference is shared out as before.
6. Shares stay exact fractions until the end. Largest-remainder rounding keeps the sum exact.
7. An item whose Paid you set takes exactly that amount, and the rest of what was paid is shared by the other items in
   proportion to the shares rules 1 to 6 gave them (`splits.pin`). A tip and any other amount no item carries keep their
   shares. When no other item is left to take the difference, it counts as an amount no item carries under the receipt's
   category ("Not matched to an item").

**A Paid you set.** A receipt item's Paid can be typed in its row's Correct (where it starts as the Paid shown) and in
**Add a line** ([Corrections](#corrections)). It is the item's share of the receipt's amount paid (after gift cards, before
any family share), entered positive: the line's sign signs it, so a returned item's is negative. It is stored as a
magnitude in `receipt_items.paid_minor` (migration 086). Left blank, it is worked out again by the rules above.
- It is offered on a receipt with a total, not on a bill's line (correct its amount instead), and refused with a message
  on a receipt with no total.
- A save is refused, and nothing is saved, when the Paid amounts you set can't be met on the receipt's amount paid:
  every item has one and they don't add up to it ("The Paid amounts you set don't add up to what this receipt paid …"),
  or the rest would turn another item's share the other way round ("… SOAP would be left with less than nothing.").
- A later change elsewhere (the total, a gift card, a line) never undoes a Paid you set. If the amounts no longer fit, the
  difference shows as **Not matched to an item**, or the other items share it, even when one of their shares turns negative.
  Change or clear a Paid to fix it.
- A charge matched to the receipt is shared the same way: a same-currency charge keeps the Paid amounts and shares its
  difference from the receipt by rule 7. A charge in another currency is resized from the receipt's own shares. A family
  member's part is resized from them, each category keeping its proportion. The trace of a split lists the items whose
  Paid you set as "(Paid you set)".

| Item | Price | Taxed | Counts as |
|---|---|---|---|
| Hot dog | $1.50 | yes | Dining $1.62 |
| Mattress | $499.99 | yes | Furniture & decor $539.99 |
| Groceries | $80.00 | no | Groceries $80.00 |
| **Total** (tax $40.12) | | | **$621.61** |

Without tax codes, the tax would be shared across all three items: Dining $1.60, Furniture & decor $534.49, Groceries
$85.52.

**Which category a charge counts under**, in order:
1. A category you set on the charge itself covers all of it.
2. Otherwise, a charge matched to an itemised receipt is divided according to the receipt's items. This takes
   precedence over category rules, so "COSTCO → groceries" no longer files a mattress under groceries.
3. Otherwise, a category rule.
4. Otherwise, the matched receipt's own category, or uncategorized.

**Reconciliation stays per charge.** A statement shows one line per charge, not per item, so the statement line and
the receipt total are the two figures that can be checked against each other. Every item on a matched charge is
**Reconciled**. Items on a receipt that no line has replaced yet are **Receipt only**. A line with no receipt is
**Statement only**.

**Where it shows**
- **Transactions page.** Opens on **Items**: one row per item, with its share of what was paid, a category dropdown and
  its status (`get_spending_items`). A matched charge's items appear once, under the charge. Their Account column shows the card or bank account with a paperclip to the matched
  receipt. Money in has rows too
  (`kind` income): each deposit or other credit, **Reconciled** when its pay stub matched it, and each pay stub no deposit
  has replaced (**Pay stub only**). **Charges** lists each card or bank line, and with `include_documents` the receipts,
  bills and pay stubs that still count on their own, each with its source tag (Receipt, Bill or Pay stub) in the Account
  column.
- **Out, In or All** (`direction`, in the URL as `direction=out|in`) filters both views by each row's sign
  (`signed_minor` on items). Both tools return `totals`: per currency, the money in, money out and net of what counts among
  the matching rows; transfers, card payments and rows waiting for review aren't counted. The page shows them under the
  summary.
- **Transaction drawer.** Shows a charge's split.
- **Receipt page.** Shows each item's price, category and share, then the totals by category.
- **Totals.** Category totals, budgets, the Home donut, the forecast and anomaly checks all count by item category.

- **A summary charge is an item.** A line such as Shipping, Handling, a delivery or service fee, a bag fee or a bottle deposit, printed
  between the subtotal and the total of a text-PDF receipt, is recorded as an item of its own: its name is the printed label, its
  category the model's answer for it (else the receipt's), and it is marked a summary charge in its details. It counts and shares like any
  other item, but it is never part of the check that the item lines add up to the subtotal; the total check adds it instead: subtotal
  minus the order discount plus the summary charges plus tax and tip (plus the gratuity on a dining receipt) must equal the total, and the
  reason reads "Subtotal, charges, tax and tip less discounts (…) do not equal the total (…)." A receipt printing no summary charge is
  checked as before. The words that name one are in [documents](documents.md#receipt-and-invoice-lines-from-the-printed-columns).
- **A line total worked out.** A table that prints a quantity and a unit price but no line total column has each line total worked out as
  quantity times unit price, rounded half up, only when the printed amounts do not add up to the subtotal and these products add up to it
  exactly. Such a line is marked worked out in its details and noted ("Line N: no line total is printed; worked out as Q × P = T, which
  with the other lines makes the subtotal S."). When the products do not add up either, nothing is worked out: the printed amount stays the
  line total and the item-sum check sends the receipt to review. This is the only place an amount is multiplied; an item's unit price is
  never calculated by dividing.

**Receipts recorded before item categories existed** have items with no categories. The Items view offers **Categorise
their items**, a one-time job (`finance/item_categories.py`) that asks the model about the stored item names; nothing is
transcribed again. Tax codes can't be recovered this way, so tax on those receipts is shared across all items. On a
dining receipt it gives every item it would categorise the receipt's category ([A dining receipt](#a-dining-receipt)).

### A dining receipt

Every item on a dining receipt counts as one category, the **receipt's category**: dining when the receipt is recorded,
unless you changed it. Whatever the model, the seller's remembered choice (`item_category_memory`) or an earlier reading
said about an item isn't used for its split. Code: `finance/ledger.py` (`apply_one_category`, `category_column`),
`finance/splits.py` (`allocate`), `finance/item_categories.py`. Spec: `specs/dining-receipt-indent`.

- **When it applies.** Once, on these events, and every later rebuild keeps it until the kind changes away from
  dining (`receipts.one_category`, migration 081):
  - a reading of the receipt is recorded (a new file, Extract again or Try again, a family-sent receipt), when it may
    rewrite the record: a record you approved or rejected is never rewritten;
  - its kind changes to dining, on a receipt you reviewed too (the change is yours, with Undo); the change first makes
    the receipt's category dining, unless a category correction of yours stands (see **Changing the kind**);
  - Edit details changes its Categories to a different value (the same value does nothing).
  The upgrade doesn't rewrite any receipt's splits, and neither does a rebuild that isn't about categories:
  reconciliation runs, linking, unlinking or reviewing a charge, deleting an item, Correct… on an amount or an item,
  other Edit details fields, family shares. They use the items' stored categories, as before.
- **What it does.** Items the model or memory categorised store the receipt's category with source `receipt`; your own
  per-item choices (source `user`) stay stored, and count again if the kind changes away from dining. The tip, and
  a positive difference between the amount divided and what the items and tip carry, count under the receipt's category
  too (rules 4 and 5), so the whole receipt counts under it: Edit details → Categories → Travel makes every split row,
  the tip's included, Travel. With no receipt category the tip counts as dining as before. The split trace says "a tip
  and any difference under the receipt's category" then, and "a tip as dining" otherwise.
- **The Category column** is hidden only when the receipt is dining and every item row of its own split counts under the
  receipt's category (the server decides, `category_column`, so a receipt with no split yet is decided from the
  categories its split would use). A dining receipt this hasn't applied to keeps the column, and any item under another
  category keeps its dropdown, which works as before, memory included, until every item is under the receipt's category.
  Other kinds always show the column.
- **The item dropdown** (`PUT /api/receipts/{id}/items/{position}/category`) is refused with 400 "Every item on a dining
  receipt counts as the receipt's category; change it with Edit details." exactly when the column is hidden. Nothing is
  written to memory, and memory is never read for a dining receipt.
- **Receipts recorded before this** keep their categories, splits and Category column until one of the events above, or
  until you set each item with the dropdown. **Categorise their items** (the backfill, below) gives a dining receipt's
  items the receipt's category instead of memory's or the model's answer, after replacing a retired receipt category;
  it isn't one of the events, so the tip and the difference keep the old rules 4 and 5 there.
- **Changing the kind.** Away from dining, items get categories as on any receipt (memory, the model, an item's own earlier
  choice), and the tip and difference follow rules 4 and 5 as before; **Undo** restores the categories and the flag the
  change replaced (a snapshot kept with the correction, `record_corrections.item_categories_json`), the split is
  rebuilt at once, and a kind correction made before migration 081 is undone from the reading. A change to dining
  applies the rule at once, and first sets the receipt's category to dining, on a reviewed receipt too (the reading a
  kind change starts doesn't rewrite a reviewed record, so the change writes the category itself): a reviewed grocery
  receipt changed to dining counts wholly under dining, not groceries. A category correction of yours stands over it: if
  Edit details → Categories set one that you haven't undone back, the category stays yours and every split row follows
  it. The snapshot holds the receipt's category too, so **Undo** of the change gives groceries (or whatever it was)
  back, unless you corrected the category after the change, when yours stays and only the items and the flag go back.
  A change away from dining leaves the receipt's category as it is.

### Order discounts and order numbers

Code: `documents/extraction.py` (`order_details`, `discount_parts`), `finance/splits.py` (`discount_off`),
`finance/ledger.py` (`Ledger.net_subtotal`), `household/items.py` (`ItemLedger._line`); migration 076.

Online orders often print an order-wide discount with the summary ("Subtotal $89.99 · Taxes $3.04 · Discounts $8.99 ·
Total $84.04") and an order number ("Order #4401304").
- **What is kept** (`receipts.discount_minor`, `receipts.order_number`). The reading's `order_discount` and
  `order_number`, each only when printed in its citation: the discount as a magnitude with the receipt's sign (negative
  on a return), the order number without its # sign. They are new reading fields, so a reading whose new fields fail
  twice keeps neither ("Document details could not be read").
- **The arithmetic.** The discount comes off the subtotal: subtotal − discount + tax + tip = total. A receipt whose
  subtotal already has it taken off (subtotal + tax + tip = total) is checked as items − discount = subtotal instead.
  The "Doesn't add up" warning and the reading's checks use the same rule.
- **Shares.** A discount taken off the subtotal is shared across the items by amount, like any other order-wide
  discount (rule 2). One already inside the subtotal is shared that way already.
- **On the page.** The footer shows **Discounts** under Subtotal as money off (−$8.99) when the receipt has one.
  Discounts and Order number are in Edit details, so either can be added or corrected.
- **The order number as a code.** An item with no printed code shows the order number in its Code column. It never
  identifies a product: matching an item to a household product, a barcode lookup or a lot treats a code equal to its
  receipt's order number as no code.

### Tax codes and tax lines

Code: `documents/extraction.py` (`tax_codes`), `finance/splits.py` (`tax_parts`, `by_tax_line`), `finance/ledger.py`
(`split_inputs`, `tax_plan`, `record`). Specs: `specs/receipt-tax-codes`, `specs/receipt-tax-evidence`. How they are read is in
[documents](documents.md#tax-codes-on-receipts).

Many receipts print a tax code beside each price ("BF", "T") and a tax line for each code, "T = GA TAX 7.75000 on $12.99
$1.01". Sharing all the tax over the items marked taxed goes wrong when the model calls an item untaxed because of the
F in "BF" (a food-stamp mark), so the receipt's own tax lines are used when they can be trusted.

**What is kept** (migration 075; `receipt_items.tax_code`, `receipts.tax_source`, `receipt_tax_lines`):
- An item's tax code, as printed, upper case, when it is printed in a line the item cites. A code the model missed is
  read from beside the item's price ([documents](documents.md#tax-codes-on-receipts)).
- A **tax line**: its code, printed rate, printed taxable amount and amount, each when printed in the line it cites.
  The amount is kept as a magnitude, and the receipt's own tax gives it its sign, so a return's tax lines follow the
  return. A line whose amount can't be read is kept without one. Tax lines are replaced as a set by each new reading.
- A line with no code ("STATE TAX $1.20") is not a per-code tax line. If any line has no code, none are kept and the
  receipt has one tax total, as does a receipt that prints a single TAX line. A tax the model left out is taken from
  the printed TAX line that holds the gap between total and subtotal, else the receipt goes to review
  ([documents](documents.md#tax-codes-on-receipts)).
- `tax_source`, which says what set up the items' taxed flags:

| `tax_source` | Meaning | Taxed flag | How tax is shared |
|---|---|---|---|
| `tax_lines` | per-code tax lines were kept | worked out from the lines; the model's answer is ignored | by code when the lines can be trusted, else the fallback |
| `legend` | no per-code tax lines, and the receipt prints what a code that some item carries means ("T = TAXABLE") | the legend's meaning for the item's code, else empty | across the taxed items, as above |
| `printed` | read with neither | the model's answer, which it gives only when the receipt says what the code means | across the taxed items; across every item when any answer is empty |
| none | recorded before this change, a bill, or a record published without a reading | as stored | as above |

**Tax lines cover…** Choose the whole marks each line covers, or assign a mark to none. For example, TAX1
can cover X and TAX2 can cover R. **Suggest** fills in the form only when exactly one assignment fits the printed
rates, amounts and any taxable amounts. Only **Save** applies it. Correcting an item's Tax code moves it to the
matching lines immediately. A Paid you set still wins.

With coverage, each line shares its own amount even when labels repeat. An item can share in both state and
county tax. Items covered by any line count as taxed for fallback. An explicit choice of none leaves the item
untaxed without an issue. A new mark outside the choice gets no tax line share and an issue names the item.

**Which items belong to a tax line.** Without coverage, an item belongs to a tax line when its tax code contains the line's code and no
other line's code. "BF" belongs to B. The other letters are kept but don't count. An item that belongs to none is
untaxed, and so is one that belongs only to a line of 0.00. A tax line of an amount that couldn't be read still marks its
items taxed, since the line was printed with their code.

**Sharing by code.** When the tax lines can be trusted, each line's amount is shared across the items that belong to it,
in proportion to their amounts, and nothing else. Without coverage, two lines with the same code are added together for that code, and
each stays listed on the page. Every other rule in [How the money is shared out](#item-categories-and-splits) is
unchanged: discounts, tip, the charge difference, exact fractions and largest-remainder rounding. The lines are trusted
when all of these hold, otherwise **the fallback** applies:
- every line's amount could be read;
- the lines add up exactly to the receipt's tax;
- every tax line has at least one item that belongs to it (also a line of 0.00);
- every line with an amount above zero has items whose amounts don't add up to zero.

The fallback shares the tax across the items marked taxed, using the flags worked out from the tax lines, never the
model's answers, and the receipt shows the reason as an issue, for example "The tax lines (2.74 USD) don't add up to
the tax (2.84 USD), so tax was shared across the taxed items.", "The T tax line has no items carrying its code, …", "The
B tax line's amount couldn't be read, …" or "The B tax line's items add up to nothing, …".

**Items named in an issue.** Without coverage, an item whose code contains two tax lines' codes ("BT") gets no share of either: "RUFFLES
carries more than one tax line's code (B, T), so it got no share of either." An item whose code matches no tax line
("N") gets none: "… tax code N matches no tax line, so it got no tax line's share." An item with no printed code is
untaxed on such a receipt and isn't named. If naming an item leaves a tax line with no items, the fallback applies.

**Issues are worked out each time the receipt is read, never stored.** Correcting Tax so that the lines no longer add up
to it makes the receipt fall back at once, and correcting it back clears the issue. Correcting Tax changes only the
tax: the saved subtotal, total and tip stay as they were, and the splits are rebuilt against the unchanged total. These
issues don't send a receipt to review.

**The legend and the model's answer.** A legend sets each item's flag from the one code of the legend that its tax code
contains; several codes that mean the same count, and an item with no code or contradicting meanings has no answer. A
food-stamp, EBT or SNAP mark (F, E) is never a legend entry and never means untaxed on its own. Without tax lines or a
legend, an item is untaxed only when the model says so, and it is told to answer only when the receipt says what the
code means. When any item's answer is empty, the tax is shared across every item, whatever the other items' answers
(a receipt with one TAX line, the filter answered taxed and the BF items empty).

**Earlier receipts.** A receipt read before this change has no tax source, so its flags, tax and shares are exactly as
before, including after the next reconciliation. Only reading it again applies the rule. Extract again replaces its
codes and tax lines with the new reading's, and a category you chose stays. An item you worked on that the new reading
no longer finds is kept with its earlier columns, including its old tax code and flag, and on a receipt with tax lines
that old code still counts when items are matched to lines. A family copy carries corrected marks, live tax lines,
coverage, the tax source and legend, and each Paid you set, including zero. The member's library calculates the
remaining shares locally. Correction history stays with the sender.

**Worked example** (a synthetic copy of a real grocery receipt, `SYNTH MART`). Three items, a tax line per code, and a
total of $61.92:

| Item | Printed code | Price | Tax line | Counts as |
|---|---|---|---|---|
| Ruffles | BF | $4.29 | B | Groceries $4.45 |
| Little Veg (10 @ $4.19) | BF | $41.90 | B | Groceries $43.47 |
| Water filter | T | $12.99 | T | Household supplies $14.00 |
| **Total** (tax $2.74) | | $59.18 | | **$61.92** |

The receipt prints "T = GA TAX 7.75000 on $12.99 $1.01" and "B = GA TAX 7.75000 on $46.19 $1.73". The two lines add up to
the $2.74 tax and each has items, so B's $1.73 is shared across Ruffles and Little Veg in proportion to $4.29 and $41.90
($0.16 and $1.57) and T's $1.01 goes to the filter. The shares come to $4.45, $43.47 and $14.00 (the cent left over from
rounding down goes to Little Veg). Their Paid reads "with B tax", "with B tax" and "with T tax". Had the model answered
that both BF items are untaxed, the old rule would have put all $2.74 on the filter ($4.29, $41.90 and $15.73). If the
receipt's Tax were corrected to $2.84, the lines would no longer add up, and the tax would be shared across all three
items, which the tax lines mark taxed, with the reason shown.

## Category rules and budgets

**Rules** (migration 023). `category_rules(pattern, category, account_id?)`: a transaction whose merchant key contains
every word of the pattern gets that category. The merchant key is `normalize_name` applied to the description plus the
merchant name. The most specific rule wins (the most words, then the newest).

`transactions.category_source` records `user` or `rule`. A rule never touches a category you set by hand. Clearing a
category you set by hand hands the row back to the rules. Rules are applied:
- when rows are inserted (imports and extractions);
- when a rule is added, changed or deleted;
- at the end of `Reconciler.run` and `review_link`, because a matched receipt can give a transaction a merchant name and
  rejecting the link removes it. This re-run touches only rule-managed and uncategorized rows.

**Budgets.** `budgets(category, currency, amount_minor)` holds one monthly amount per category and currency.
`get_budgets(month)` returns, for each budget:
- what was spent (the same counted category spending as By category, net of refunds), what remains and the percent used;
- the pace for the current month: `over` when spending exceeds the budget, `ahead` when the share spent is above the
  share of the month elapsed, otherwise `on_track`;
- what confirmed recurring bills in that category still expect this month (`recurring_due`), and the projected
  month-end total (`projected`).

All figures use exact integer arithmetic with display text; percentages are exact Decimal strings. Home shows a Budgets
card when budgets exist. What If can turn a plan's spending into budgets ([planning](planning.md#what-if)).

## Reading the whole receipt

Every question about a receipt as a whole sees the entire transcription: its type, summary fields, seller, item
categories and rewards. Totals, payment lines and rewards are printed at the bottom, and a long supercenter receipt can
run past 80 lines. Item rows are still read 80 lines per call, which leaves room for the answer; together the calls
cover every line.

Other documents are read whole when they fit in one call (`WHOLE_BYTES`, 48 KB). A longer one, such as a long
statement, is read as its start and end, with a note saying so. The classification prompt defines a receipt, a
statement and a bill, so a clear receipt isn't answered `unknown`. A document of `unknown` type stays in Unfiled. An
automatic Unfiled placement never blocks refiling after **Try again**.

## Rewards and offers

Each receipt is also asked for the rewards, perks and offers printed on it or encoded in its QR codes and barcodes
(`receipt_rewards`, migration 033). Each decoded code is shown to the model as a line it can cite, named by the code's
id.

- **Kinds:**
  - `earned` or `redeemed`: points or cash back, e.g. Walmart Cash earned
  - `balance`: a points or rewards balance
  - `membership`: member or loyalty savings
  - `offer`: a coupon or offer for a future visit
  - `survey`: a survey invitation
- **Checks.** Each reward must be cited. Its amount and link are kept only if they're printed word for word in the
  cited lines; otherwise the reward is left out. Its expiry must be a full date. A failed answer never stops the
  receipt from being recorded.
- **On the receipt page,** rewards are listed under **Rewards & offers**. Links are shown as text, not made
  clickable, because they come from a document.

## Recurring bills

Recurring bills are used for forecasting and budgets (migration 028, `Reconciler.propose_bills` / `track_bills`).
There are three sources:

- **One payment proposes one.** While recording a receipt for an ongoing service, the model also says how often it is
  billed (`recurrence`: weekly, monthly, quarterly, every six months, yearly).
  - Such a receipt proposes a recurring bill in Review. So does any approved receipt in a `BILL_CATEGORIES` category
    (housing, utilities, phone & internet, insurance, subscriptions; defined in `finance/reconcile.py`), and any verified
    bill ([Bills and their lines](#bills-and-their-lines)).
  - So does a card or bank charge with such a category, whether set by you or by a category rule. One charge can't
    show how often it repeats, so it is proposed as monthly and you choose the frequency when confirming.
  - The older rule (the same exact amount three times at a steady cadence) still applies.
- **Statement payees** (migration 030, `finance/recurring_scan.py`). This scan runs after a statement is recorded, and
  from the Bills page's **Look for recurring bills** button (for CSV imports).
  - The local model is shown each payee that hasn't been asked yet and has no bill: its name and up to six recent
    charges.
  - It answers whether this is an ongoing service billed on a schedule (phone, internet, utilities, insurance,
    subscriptions), and how often.
  - Answers are stored in `payee_recurrence`, so each payee is asked once. A recurring answer proposes a bill
    (`statement_model`) in Review.
- **Contract terms** (migration 030). Housing, insurance and loan documents are read in full, chunk by chunk, for
  scheduled payments (rent, a premium, a loan payment, dues).
  - Each term needs a cited payee and amount. A chunk whose citations fail twice is skipped with a note, and never
    fails the document.
  - Each term is proposed (`contract_terms`) with its document and quoted amount line.
  - The next due date is a printed first due date rolled forward; without one, it is set by the first matched payment.

How proposed and confirmed bills behave:

- **Bill or subscription** (migration 048, `recurring_obligations.kind`). Every recurring payment is one or the other,
  and you decide: a bill is one you count as important, a subscription one you count as less so (a game subscription
  could be either).
  - A new proposal starts from its category: subscriptions and entertainment start as subscriptions, everything else
    as a bill, and contract terms are always bills.
  - You confirm or change the kind in Review, and can change it later on the Bills page. Each change is audited in
    `review_events`. Detecting the bill again never overwrites your choice.
  - Both kinds count the same in spending, budgets and the forecast. The Bills page totals subscriptions separately,
    and What If can cancel them from a chosen month on.
- **One bill per payee.** A payee that already has a bill, including one you rejected, gets no new proposal.
- **Deleting the source** (a receipt or document emptied from Trash) keeps the recurring bill and clears the link.
- **Later payments keep it current.** A counted payment to the same payee within 50%–150% of the usual amount is
  treated as a payment of the bill. It sets the last-paid date and the next due date, and the expected amount becomes
  the average of the last three payments, so varying utility bills are tracked. A receipt and its matched charge count
  as one payment.
- **Forecast.** Confirmed bills are placed in the months they fall due (weekly ones spread evenly). Their past payments
  are taken out of the category averages so nothing is counted twice ([planning](planning.md#forecast)).
- **Upcoming bills.** Home and the Bills page list confirmed bills by next due date (`get_upcoming_bills`). Proposed
  bills stay in Review. Each matched payment moves the next due date on, so a due date that has already passed means no
  payment has been found since, and the bill shows as overdue.
- **Emailed bill notices** (the exact amount and due date before paying) are not built; see [open work](open-work.md).

## Currency conversion

Code: `finance/fx.py`, `core/money.py` (`convert_minor`), the cross-currency match in `finance/reconcile.py`, and
`usd_total` in `finance/tools.py`. Tests: `tests/test_fx.py`.

Totals are still kept per currency. When a period includes anything other than USD, `get_spending`, `compare_periods`
and `calculate_cashflow` also return `usd_total`: everything added up in USD, with the rate ids used and a status of
`complete` or `partial`. USD-only data has no `usd_total` and never touches rates. Category totals, budgets and the Home
dashboard are still shown per currency.

### Rates
- **Source.** The ECB's euro reference rates, downloaded as one public file (`eurofxref-hist.zip`). The request carries
  no household data. USD per unit of X = (USD per EUR) / (X per EUR), computed in exact decimals from the same
  publication date.
- **When it downloads.** Only `EcbRates.refresh()` goes to the network. It runs in the background when a profile opens,
  if rates are on, foreign amounts are present and the last download was over 20 hours ago. It also runs from
  **Refresh rates** on the Taxes page.
- **Turning it off.** Settings → "Download ECB exchange rates" turns downloads off; foreign amounts then stay
  unconverted.
- **Downloads are recorded.** Each one goes into `fx_rate_sets` (SHA-256, size, date range).
- **Stored rates never change.** A published (date, currency) rate is stored once, by the first download that brings
  it. Triggers refuse updates and deletes. If a later file disagrees about a stored rate, the disagreement is counted in
  `conflicts` and the first value stands.
- **Rate ids.** A rate id is `ecb:<ECB date>:<currency>` and always resolves to the same values.
- **Unsupported currencies.** Currencies the ECB doesn't publish (BHD, KWD, JOD, OMR, TND) are `unsupported`.

### Which rate a line gets
1. A line is dated by its transaction date when it has one, otherwise by its posted date. A receipt is dated by its
   purchase date.
2. It gets the latest ECB publication on or before that date, at most 7 days earlier (covering weekends and holidays).
3. There is never a rate for a future date. A date after the last download is `rate_missing` until rates are
   refreshed. A gap of more than 7 days is `rate_stale`. Nothing is ever filled in with today's rate, zero or 1:1.
4. Each line is converted and rounded half-even on its own, then the lines are summed.

Lines that can't be converted are left out of the USD figure, listed under `unresolved`, and make the status `partial`.

### A foreign receipt and its USD card charge
A receipt in another currency can be matched to the USD card charge that paid it.
- **Finding candidates.** When no same-currency charge fits, reconciliation looks for USD charges within the posting
  window at 97–106% of the receipt's ECB estimate. Cards add foreign-transaction fees, and their network rate can be a
  little better. Charges naming the merchant are preferred.
- **Always your choice.** A match like this is always a question in Review, never linked automatically.
- **After you pick the charge,** the charge is what counts, once. The receipt's estimate and rate id stay on the link
  (`estimate_rate_id`, `estimate_minor`) as provenance. Its item categories are shared out in the receipt's currency,
  then resized to match the charge.

### "Pesos"
A document that says pesos without a currency code is not given a currency, because pesos can be Mexican (MXN) or
Philippine (PHP). Publishing is blocked until you choose. A printed `MXN` or `PHP`, or a statement account's own
currency, settles it.

### Assistant tools
- `lookup_exchange_rate` (currency, date) returns the cached rate and its `rate_id`, or `unavailable` with the reason.
- `convert_document_amount` (receipt id, rate id) converts using exactly that rate. It refuses an invented id, another
  currency, or a rate that isn't for the receipt's date.
- The model never supplies a rate or a URL, and converting approves nothing.

## Money pages

| Route | Content |
|---|---|
| `#/home` | The dashboard (see [Home](#home)). |
| `#/transactions` | Items and Charges views, with Out / In / All and an In / Out / Net line. Charges also lists receipts, bills and pay stubs that count on their own. The toolbar has search, from/to, account, category, type, status, receipt evidence and sort. The table pages 200 rows at a time (server offset). A row opens a drawer with the amount, the decision (Confirm/Reject through `confirmCorrect`, undoable for 8 seconds) and whether it counts, category with "always use for this merchant", the split, evidence and links, and history. |
| `#/spending` | **Spending & budgets.** The month compared with the previous month and the same month last year. Figures, a by-category table with change and budget, top merchants, refunds and coverage notes. Budgets and category rules are managed here. |
| `#/bills` | Confirmed recurring bills grouped as overdue, next 7 days and later, with subscriptions totalled separately. Recurring payments offer Confirm, Not recurring and Ended. **Look for recurring bills** runs the payee scan. |
| `#/accounts` | Accounts grouped by type, each with its statement balance and "as of" date, coverage, a stale marker (over 35 days) and a link to its transactions. There is no total across accounts. An account's default name is its institution, its type with each word capitalized and any last four digits ("Chase Savings 1234", "Chase Credit Card 1234"), leaving out the type when the institution already ends with it as a word ("Household checking", not "Household checking checking"; `ledger.py` `default_account_name`). Migration 065 renamed older rows still carrying the doubled form, 074 capitalized the type in names still exactly the old generated form, and 078 the second word of "Credit card" in names still exactly 074's form; names the user chose are untouched. |
| `#/receipts` | Receipts & statements: the money store's folders. |
| `#/review` | The Review queue (see [ui](ui.md#review)). Its groups: Questions, Proposed matches, Records to verify, Investment and loan documents to confirm, Warranties to confirm, Tax tables to confirm, Possible write-offs and tax payments, Recurring payments, Receipt items to identify. Statements awaiting reconciliation and documents that couldn't be processed are listed beside the queue. |

The four money routes show their redesigned screens (ui.md "Pages"): **This month**
(spending: tiles, by category beside budgets, merchants, refunds, rules folded), **Transactions** (period chips, Add a
payment and Import), **Bills & subscriptions** (totals, To decide, Coming up, all recurring payments) and **Accounts**
(balances as traced figures, Import). They read the same tools as the pages above.

Old `#/finances?…` links redirect: `section=review|unmatched` goes to Review, `section=bills` to Bills, and anything else
to Transactions with the same filters.

## Home

`#/home` is the default page once a library is set up. It answers three questions: how much have we spent, how is
spending changing, and what needs attention. Every total links to the records behind it.

- **One snapshot.** `GET /api/dashboard` reads every panel from one SQLite snapshot. If the snapshot fails, the whole
  dashboard shows one Retry rather than mixing partly refreshed figures.
- **Money comes from the server.** Totals, differences and shares are computed on the server in integer minor units.
  The browser only positions chart marks.
- **Controls.** The month defaults to the current calendar month. The currency defaults to the home currency if it is
  in the data, otherwise USD, otherwise the first currency available. Currencies are never combined on Home.
- **Totals.** Net spending (counted spending less refunds), Money in, and Net cash flow (counted money in less money
  out; not a balance or savings estimate).
  - For the current month, totals stop at today and are compared with the same number of elapsed days in the previous
    month. Completed months are compared as full months.
  - If the previous figure is zero or missing, both amounts are shown without a percentage.
  - Comparison text is neutral, with a direction marker: more spending is not called bad.
  - Money in is traced on its own (`cashflow.in`: the money-in step and every credit counted, without net spending).
- **Cash and Net worth** (Today v2, [ui](ui.md#pages)). The dashboard also returns `worth`: Cash (each account's latest
  statement balance, a card's counting as owed) and Net worth (cash plus confirmed assets, less loans), added up by
  `wealth_traces.worth_totals` exactly as their `worth.today` trace does, from the same snapshot. `worth.dates` gives
  the balances' first and last dates and the ones more than 35 days old (`forecast.STALE_DAYS`, `balance_dates`); the
  Cash trace labels those steps "over 35 days old". The family's come from `/api/family/net-worth`, whose `dates`
  carry each stale balance's member.
- **Spending over time.** Monthly net-spending bars: six months by default, twelve as an option.
  - The current month is marked partial.
  - A month with no records shows a gap, not a zero bar. A month that nets to zero shows an explicit zero marker.
  - Each bar opens that month's transactions.
- **Spending by category.** A donut of each category's spending after its refunds ([Returns](#returns)). The refunds
  are noted beside it with net spending.
  - A category whose refunds outweigh its spending in the month (a negative slice) can't be drawn, so the table shows
    the amounts instead.
  - It shows the top five categories, Other and Uncategorized, which is never folded into Other. Uncategorized is gray.
  - Every chart has a text summary and a **View data table** control (chart rules: `docs/ui.md` "Conventions").
- **Needs attention.** Separate rows, never added into one total:
  - receipts with no matching charge (these count on their own until a charge replaces them);
  - receipts without a purchase date;
  - records awaiting review;
  - documents to deal with;
  - Taxes, when Tax Zen got worse ([taxes](taxes.md#tax-zen));
  - family documents waiting to be routed.
- **Upcoming bills.** The next three confirmed bills due within 30 days, plus up to three overdue ones.
- **Extra cards,** loaded without holding up the dashboard: Budgets, the weekly check-in, Return windows closing (next
  14 days) and Warranties ending soon (next 60 days); see [household](household.md).
- **Family view.** Shows "Counted once" totals and family net worth ([family](family.md)).
- **Not shown yet:** live balances, customizable panels, a month-end projection, and a daily or weekly view.
