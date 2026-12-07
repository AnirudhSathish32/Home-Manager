"""The per-stage scorecard and the vision-candidate tables of a capture run's `report.md`, and the scorecard counts of its `summary.json` (specs/stage-replay-evals
FR-22, FR-24, FR-25; plan P8). Built only from `stage-measures.jsonl` (counts and words, never text) and the stage status counts.

The wording counts and compares; it never says one stage's result produced another's (FR-23). A measure that could not be checked reads `not checked`, one the format
does not report `unsupported`, one the stage does not have `not applicable`: each is shown apart from wrong, never as 0 (FR-22). Docs: docs/evals.md "Stage capture and replay".
"""

from collections import Counter
import json
import statistics

from . import measures as stage_measures

SCORECARD = "Per-stage scorecard"
VISION_CANDIDATES = "Vision candidates at the reading boundary"
NO_RANKING = "No model is ranked."
GROUPS = (("reader", "photo"), ("reader", "text_pdf"), ("parser", None), ("final", None))
LABELS = {
    "lines_missing": "Lines missing", "lines_extra": "Lines extra", "out_of_order": "Lines out of order", "rows_split": "Rows split", "rows_merged": "Rows merged",
    "money_off_row": "Money off its row", "money_wrong": "Money wrong", "money_missing": "Money missing", "text_characters_wrong": "Characters wrong",
    "key_lines_wrong": "Key lines wrong", "indent_wrong": "Indent wrong", "cells_wrong": "Cells wrong", "boxes_unusable": "Boxes unusable",
    "box_overlap": "Box overlap (median)",
    "text_missing": "Words missing from the parse", "text_added": "Words added by the parse", "order": "Order changed", "boxes_transformed": "Boxes transformed wrongly",
    "fields_wrong": "Checked fields wrong", "rows_missing": "Rows missing", "rows_extra": "Rows extra", "wrong_money_values": "Wrong money values",
    "wrong_column_values": "Money values from another field", "citation_failures": "Documents with a citation failure", "review_flags": "Sent to review",
    "processing_failures": "Processing failures", "latency": "Time per document"}
STAGE_TABLES = (("Reader (photo)", "reader", "photo", stage_measures.READER_MEASURES),
                ("Reader (text-PDF extraction)", "reader", "text_pdf", stage_measures.TEXT_PDF_MEASURES),
                ("Parser fidelity", "parser", None, stage_measures.FIDELITY_MEASURES))
STATUS_STAGES = (("Shared page", "shared_page"), ("Engine", "engine"), ("Handoff", "handoff"))


def read_measures(folder):
    """The lines of `stage-measures.jsonl` as {"candidate", "measures"} with every value kept only where it is a measure (a count pair, a latency, a word).
    A line that is not one is skipped, so a file edited by hand can add no text to a report or a summary."""
    path = folder / "stage-measures.jsonl"
    found = []
    if not path.exists():
        return found
    for text in path.read_text(encoding="utf-8").splitlines():
        try:
            line = json.loads(text)
        except ValueError:
            continue
        if not isinstance(line, dict) or not isinstance(line.get("candidate"), str) or not isinstance(line.get("measures"), dict):
            continue
        clean = {}
        for stage, group in GROUPS:
            source = line["measures"].get(stage)
            source = source.get(group) if group and isinstance(source, dict) else source
            if not isinstance(source, dict):
                continue
            kept = {name: stage_measures.tidy(value) for name, value in source.items() if name in stage_measures.MEASURE_NAMES}
            clean[(stage, group)] = {name: value for name, value in kept.items() if value is not None}
        found.append({"candidate": line["candidate"], "measures": clean})
    return found


def aggregate(lines):
    """Per candidate, {(stage, group): {measure: cell}} over its measure lines. A cell: n and of (counts added), `cases` that gave counts, the case counts of each
    word, and for `latency` the seconds and for `box_overlap` the percents."""
    out = {}
    for line in lines:
        groups = out.setdefault(line["candidate"], {})
        for key, found in line["measures"].items():
            cells = groups.setdefault(key, {})
            for name, value in found.items():
                cell = cells.setdefault(name, {"n": 0, "of": 0, "cases": 0, "words": Counter(), "values": []})
                if isinstance(value, str):
                    cell["words"][value] += 1
                elif "seconds" in value:
                    cell["values"].append(value["seconds"])
                else:
                    cell["n"] += value["n"]
                    cell["of"] += value["of"]
                    cell["cases"] += 1
                    cell["values"].append(value["n"])
    return out


def cell_text(name, cell):
    """One table cell: `n of m`, then the cases that could not be counted, each apart."""
    if cell is None:
        return "—"
    parts = []
    if name == "latency":
        if cell["values"]:
            from ..report import percentile
            parts.append(f"median {percentile(cell['values'], .5)} s, 95th percentile {percentile(cell['values'], .95)} s")
    elif name == "box_overlap":
        if cell["values"]:
            parts.append(f"{statistics.median(cell['values']):g}% of the drawn box")
    elif cell["cases"]:
        parts.append(f"{cell['n']} of {cell['of']}")
    for word, label in ((stage_measures.NOT_CHECKED, "not checked"), (stage_measures.UNSUPPORTED, "unsupported"), (stage_measures.NOT_APPLICABLE, "not applicable")):
        if cell["words"][word]:
            parts.append(f"{label} {cell['words'][word]} {'case' if cell['words'][word] == 1 else 'cases'}")
    return "; ".join(parts) or "—"


def status_cells(counts):
    """A stage's status counts for one candidate as table text: ran, then each reason apart."""
    parts = [f"ran {counts['ran']}"] if counts["ran"] else []
    for status in ("not_run", "missing"):
        parts += [f"{status.replace('_', ' ')} ({reason}) {count}" for reason, count in sorted(counts[status].items())]
    return "; ".join(parts) or "—"


def table(columns, rows):
    """A markdown table: a first column of measure labels, one column per candidate; `rows` is [(label, [cell text per candidate])]."""
    out = ["| Measure | " + " | ".join(columns) + " |", "|---|" + "---|" * len(columns)]
    return out + [f"| {label} | " + " | ".join(cells) + " |" for label, cells in rows]


def scorecard_markdown(manifest, lines, stages=None):
    """The `## Per-stage scorecard` section (private: exact counts), or [] when the run holds no measures."""
    found = aggregate(lines)
    names = [candidate["name"] for candidate in manifest["candidates"] if candidate["name"] in found]
    if not names:
        return []
    out = ["## " + SCORECARD, "",
           "One table per stage, a column per candidate. Each cell is the stage's own errors over the things it handled (`n of m`); the stage is measured "
           "against the synthetic truth where there is one, and the parser against the reply it was given. `not checked`, `unsupported` and `not applicable` "
           "count cases and are never wrong answers. Each stage is counted on its own; a count says nothing about why another stage differs.", ""]
    for title, stage, group, measure_names in STAGE_TABLES:
        if not any((stage, group) in found[name] for name in names):
            continue
        rows = [(LABELS[measure], [cell_text(measure, found[name].get((stage, group), {}).get(measure)) for name in names]) for measure in measure_names]
        out += [f"### {title}", ""] + table(names, rows) + [""]
    for title, stage in STATUS_STAGES:
        out += [f"### {title}", ""] + table(names, [("Documents by status", [status_cells(stages[name][stage]) if stages and name in stages else "—" for name in names])]) + [""]
    final_rows = [(LABELS[measure], [cell_text(measure, found[name].get(("final", None), {}).get(measure)) for name in names]) for measure in stage_measures.FINAL_MEASURES]
    status = [(f"{label} documents by status", [status_cells(stages[name][stage]) if stages and name in stages else "—" for name in names])
              for label, stage in (("Reasoning", "reasoning"), ("Final result", "final"))]
    out += ["### Reasoning and final result", ""] + table(names, status + final_rows) + [""]
    return out


def vision_candidates_markdown(manifest, lines):
    """The `## Vision candidates at the reading boundary` section when the run has several variants: the reader and parser measures of each on the same cases,
    before any reasoning. Names no winner."""
    found = aggregate(lines)
    names = [candidate["name"] for candidate in manifest["candidates"] if candidate["name"] in found]
    if len(names) < 2:
        return []
    cases = {name: len({1 for line in lines if line["candidate"] == name}) for name in names}
    out = ["## " + VISION_CANDIDATES, "",
           f"Each variant read the same documents ({', '.join(f'{name}: {count} reads' for name, count in cases.items())}); the tables hold the reader and the parser only, "
           f"before any reasoning. {NO_RANKING}", ""]
    for title, stage, group, measure_names in STAGE_TABLES:
        if not any((stage, group) in found[name] for name in names):
            continue
        out += [f"### {title}", "", "| Variant | " + " | ".join(LABELS[measure] for measure in measure_names) + " |", "|---|" + "---|" * len(measure_names)]
        for name in names:
            cells = found[name].get((stage, group), {})
            out.append(f"| {name} | " + " | ".join(cell_text(measure, cells.get(measure)) for measure in measure_names) + " |")
        out.append("")
    return out


def scorecard_summary(lines, count_cell):
    """The `scorecard` of each candidate for `summary.json`: {candidate: {stage: {group: {measure: {n, of, not_checked, unsupported, not_applicable}}}}}.
    Only counts: a zero is left out, a count of 1 or 2 is `{"suppressed": true}` (`count_cell`, FR-25). Latency stays in the report (the summary's `timing` has it)."""
    out = {}
    for name, groups in aggregate(lines).items():
        stages = {}
        for (stage, group), cells in groups.items():
            kept = {}
            for measure, cell in cells.items():
                if measure == "latency":
                    continue
                entry = {}
                if cell["cases"] and measure != "box_overlap":
                    entry["n"], entry["of"] = (count_cell(cell["n"]) if cell["n"] else None), count_cell(cell["of"])
                    entry = {key: value for key, value in entry.items() if value is not None}
                for word in stage_measures.WORDS:
                    if cell["words"][word]:
                        entry[word] = count_cell(cell["words"][word])
                if entry:
                    kept[measure] = entry
            if kept:
                (stages.setdefault(stage, {}).setdefault(group, {}) if group else stages.setdefault(stage, {})).update(kept)
        if stages:
            out[name] = stages
    return out


def scorecard_keys():
    """The summary keys the scorecard adds (for `allowed_keys`)."""
    return {"scorecard", "photo", "text_pdf", "n", *stage_measures.WORDS} | (set(stage_measures.MEASURE_NAMES) - {"latency"})
