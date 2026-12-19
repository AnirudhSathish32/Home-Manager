"""Local edit protocol. Resolve identities and displayed endpoint snapshots before emitting wire indices."""

from decimal import localcontext
import hashlib
import json
import re
from typing import Literal

from pydantic import Field

from ..core.answers import MAX_ROWS, Index, Mark, TaxAnswers, TaxLine, TaxModel
from ..core.money import MoneyError, to_minor


class Cell(TaxModel):
    text: str
    state: Literal["unchecked", "correct", "fixed"]


class ItemEdit(TaxModel):
    handle: str
    mark: Cell


class LineEdit(TaxModel):
    handle: str
    code: Cell
    rate_text: Cell
    taxable_minor: Cell
    amount_minor: Cell


class ItemBinding(TaxModel):
    handle: str
    description: str
    line_total_minor: str


class LineBinding(TaxModel):
    handle: str
    code: str
    rate_text: str
    taxable_minor: str
    amount_minor: str


class Assignment(TaxModel):
    decision: Literal["keep", "assign"]
    mark: Mark
    items: list[ItemBinding] = Field(min_length=1, max_length=MAX_ROWS)
    lines: list[Index | LineBinding] = Field(max_length=MAX_ROWS)


class Edit(TaxModel):
    bindings: list[LineBinding] = Field(default_factory=list, max_length=MAX_ROWS)
    revision: str
    items: list[ItemEdit] = Field(max_length=MAX_ROWS)
    lines: list[LineEdit] = Field(max_length=MAX_ROWS)
    lines_complete: bool
    coverage: list[Assignment] = Field(max_length=MAX_ROWS)
    cleared: list[Mark] = Field(max_length=MAX_ROWS)


def context(count, tax=None, items=(), lines=()):
    """Fill gaps for display or conversion only. A saved blank always wins."""
    def unchecked(value):
        return {"value": value, "state": "unchecked"}

    marks = {m.row: m.model_dump() for m in tax.marks} if tax else {}
    for i in range(count):
        if i not in marks:
            code = items[i].get("tax_code") if items else None
            marks[i] = {"row": i, **unchecked(code or None)}
    return TaxAnswers.model_validate({
        "marks": [marks[i] for i in range(count)],
        "lines": tax.lines if tax and tax.lines else [
            {name: unchecked(line.get(name)) for name in TaxLine.model_fields} for line in lines],
        "coverage": tax.coverage if tax else [], "lines_complete": bool(tax and tax.lines_complete)})


def revision(row):
    data = [row[k] for k in ("id", "answers_json", "status", "built_from", "source_kind", "redactions_json", "updated_at")]
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()


def handle(version, kind, i):
    return hashlib.sha256(f"{version}/{kind}/{i}".encode()).hexdigest()


def form(row, answers, tax, text, *, compact=False):
    version = revision(row)

    def cell(name, component):
        return {"text": text(name, component.value), "state": component.state}

    items = [{"handle": handle(version, "item", i), "mark": cell("mark", m)} for i, m in enumerate(tax.marks)]
    lines = [{"handle": handle(version, "line", i), **{k: cell(k, v) for k, v in line}} for i, line in enumerate(tax.lines)]
    # Share immutable displayed snapshots across marks. Keep the original small-form response.
    bindings = [{"handle": line["handle"], **{k: line[k]["text"] for k in TaxLine.model_fields}} for line in lines]
    compact = compact or sum(len(entry.lines) for entry in tax.coverage) > MAX_ROWS
    coverage = []
    for entry in tax.coverage:
        sources = [{"handle": items[m.row]["handle"], **{k: text(k, v) for k, v in answers.rows[m.row].items()}}
                   for m in tax.marks if m.value == entry.mark]
        targets = entry.lines if compact else [bindings[i] for i in entry.lines]
        coverage.append({"decision": "keep", "mark": entry.mark, "items": sources, "lines": targets})
    result = dict(revision=version, items=items, lines=lines, coverage=coverage, cleared=[], lines_complete=tax.lines_complete)
    if compact:
        result["bindings"] = bindings
    return result


def resolve(edit, row, answers, rows, currency, prior_text):
    edit = Edit.model_validate(edit)
    version = revision(row)
    if edit.revision != version:
        raise ValueError("This check changed. Reopen it before editing tax evidence.")
    prior = answers.tax
    seen = set()
    for kind, entries, count in [("item", edit.items, len(answers.rows or [])), ("line", edit.lines, len(prior.lines) if prior else 0)]:
        known = {handle(version, kind, i) for i in range(count)}
        for entry in entries:
            key = entry.handle
            if key in seen or (key not in known and not re.fullmatch(r"new-[0-9]+", key)):
                raise ValueError("Invalid tax item or line identity.")
            seen.add(key)
    if len(edit.items) != len(rows):
        raise ValueError("Check the tax marks for every row.")

    def value(name, cell):
        raw = cell.text or None
        if raw and name.endswith("_minor"):
            try:
                # Preserve even a far trailing fractional digit until the currency precision check.
                with localcontext() as ctx:
                    ctx.prec = max(ctx.prec, len(raw) + 4)
                    raw = to_minor(raw, currency)
            except MoneyError:
                raise ValueError(f"Invalid tax.lines.{name}. Check the amount and currency.") from None
        return {"value": raw, "state": cell.state}

    tax = TaxAnswers.model_validate({
        "marks": [{"row": i, **value("mark", item.mark)} for i, item in enumerate(edit.items)],
        "lines": [{k: value(k, getattr(line, k)) for k in TaxLine.model_fields} for line in edit.lines],
        "lines_complete": edit.lines_complete, "coverage": []})
    # Each previous edge needs a disposition, even when its mark disappeared.
    saved = form(row, answers, context(len(answers.rows or []), prior), prior_text, compact=True) if prior and prior.coverage else {}
    previous = {entry["mark"]: entry for entry in saved.get("coverage", [])}
    choices = [c.mark for c in edit.coverage] + edit.cleared
    if len(set(choices)) != len(choices) or not set(edit.cleared) <= previous.keys() <= set(choices):
        raise ValueError("Check tax coverage. Explicitly clear or replace each prior assignment.")
    indices = {line.handle: i for i, line in enumerate(edit.lines)}

    def resolve_target(target):
        i = indices.get(target.handle)
        if i is None or any(getattr(edit.lines[i], k).text != getattr(target, k) for k in TaxLine.model_fields):
            raise ValueError("Tax coverage changed. Choose the tax lines again.")
        return i

    # Validate each shared snapshot once, without expanding the matrix into copies.
    shared = [resolve_target(binding) for binding in edit.bindings]
    unchanged = {line["handle"]: i for i, line in enumerate(saved.get("bindings", []))
                 if line["handle"] in indices and all(
                     getattr(edit.lines[indices[line["handle"]]], k).text == line[k] for k in TaxLine.model_fields)}
    coverage = []
    for choice in edit.coverage:
        targets = []
        for target in choice.lines:
            if isinstance(target, int):
                if target >= len(shared):
                    raise ValueError("Invalid tax coverage reference.")
                targets.append(shared[target])
            else:
                targets.append(resolve_target(target))
        if choice.decision == "keep":
            old = previous.get(choice.mark)
            if not old or old["items"] != [item.model_dump() for item in choice.items]:
                raise ValueError("Tax coverage changed. Clear or reassign the saved assignment.")
            if old["lines"] != [unchanged.get(edit.lines[i].handle) for i in targets]:
                raise ValueError("Tax coverage changed. Clear or reassign the saved assignment.")
        sources = {item.handle: {k: v or "" for k, v in source.items()}
                   for item, mark, source in zip(edit.items, tax.marks, rows) if mark.value == choice.mark}
        if len(sources) != len(choice.items) or sources != {s.handle: s.model_dump(exclude={"handle"}) for s in choice.items}:
            raise ValueError("Tax coverage changed. Choose the assignment again for these items.")
        coverage.append({"mark": choice.mark, "lines": sorted(targets)})
    return {**tax.model_dump(), "coverage": coverage}


def location(error):
    """Keep only schema names and bounded ordinals, never arbitrary input keys."""
    allowed = set("body path check_id fields rows rows_complete rows_state source_kind redactions finish tax format "
                  "document_type revision items lines marks mark row lines_complete coverage decision cleared handle code "
                  "rate_text taxable_minor amount_minor description line_total_minor text state value donor check_ids".split())
    result = []
    loc = ("tax",) if error["type"] == "tax_format" else error["loc"]
    if error["type"] == "extra_forbidden":
        loc = loc[:-1]
    for part in loc:
        if part not in allowed and not (type(part) is int and 0 <= part < MAX_ROWS):
            break
        result.append(part)
    return result or ["answers.json"]
