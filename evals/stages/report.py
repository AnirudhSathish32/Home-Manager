"""The per-stage scorecard and the vision-candidate tables of a capture run's `report.md`, and the scorecard counts of its `summary.json` (specs/stage-replay-evals
FR-22, FR-24, FR-25; plan P8). Built only from `stage-measures.jsonl` (counts and words, never text) and the stage status counts.

The wording counts and compares; it never says one stage's result produced another's (FR-23). A measure that could not be checked reads `not checked`, one the format
does not report `unsupported`, one the stage does not have `not applicable`: each is shown apart from wrong, never as 0 (FR-22). Docs: docs/evals.md "Stage capture and replay".
"""

from collections import Counter
import json
import re
import statistics

from . import abtest
from . import index as stage_index
from . import measures as stage_measures

SENTENCE = "Test cases inspected here count as tuning if you change code from them."
SCORECARD = "Per-stage scorecard"
VISION_CANDIDATES = "Vision candidates at the reading boundary"
NO_RANKING = "No model is ranked."
GROUPS = (("reader", "photo"), ("reader", "text_pdf"), ("parser", None), ("shared_page", None), ("engine", None), ("handoff", None), ("shadow", None),
          ("boundary", None), ("final", None), ("outcome", None))
WHERE_TO_LOOK = "Where to look"
CASE_ID = re.compile(r"[0-9a-f]{16}")
LABELS = {
    "lines_missing": "Lines missing", "lines_extra": "Lines extra", "out_of_order": "Lines out of order", "rows_split": "Rows split", "rows_merged": "Rows merged",
    "money_off_row": "Money off its row", "money_wrong": "Money wrong", "money_missing": "Money missing", "text_characters_wrong": "Characters wrong",
    "key_lines_wrong": "Key lines wrong", "indent_wrong": "Indent wrong", "cells_wrong": "Cells wrong", "boxes_unusable": "Boxes unusable",
    "box_overlap": "Box overlap (median)",
    "text_missing": "Words missing from the parse", "text_added": "Words added by the parse", "order": "Order changed", "boxes_transformed": "Boxes transformed wrongly",
    "fields_wrong": "Checked fields wrong", "rows_missing": "Rows missing", "rows_extra": "Rows extra", "wrong_money_values": "Wrong money values",
    "wrong_column_values": "Money values from another field", "citation_failures": "Documents with a citation failure", "review_flags": "Sent to review",
    "processing_failures": "Processing failures", "latency": "Time per document",
    "lines_omitted": "Lines omitted", "lines_changed": "Lines changed", "lines_added": "Lines added", "indent_changed": "Indent changed", "cells_changed": "Cells changed", "cells_omitted": "Cells omitted",
    "characters": "Size in characters", "tokens": "Size in prompt tokens", "citations_unresolved": "Citations that resolve to no shared-page line",
    "lines_unplaced": "Amount lines with no engine row", "amounts_misplaced": "Amount lines placed with other amounts", "answer_amounts_unplaced": "Answers' amounts no engine row holds",
    "rows_found": "Engine rows found", "shadow_right": "Shadow engine right", "shadow_wrong": "Shadow engine wrong", "not_placed": "Answer rows the shadow engine did not place",
    "engine_only_right": "Right in the engine only", "model_only_right": "Right in the model only", "both_right": "Right in both", "both_wrong": "Wrong in both",
    "at_pdf_extraction": "Counted at the PDF extraction", "at_converter": "Counted at the converter and shared page", "at_engine": "Counted at the engine",
    "at_handoff_reasoning": "Counted at the handoff and reasoning", "not_passed": "Documents that did not pass"}
LABELS.update({name: name.replace("_", " ").capitalize() for name in stage_measures.TAX_MEASURES})
LABELS.update(tax_code="Tax labels right", tax_rate_text="Tax rates right", tax_amount_minor="Tax amounts right",
              tax_taxable_minor="Taxable amounts right", tax_marks="Tax marks right")
STAGE_TABLES = (("Reader (photo)", "reader", "photo", stage_measures.READER_MEASURES),
                ("Reader (text-PDF extraction)", "reader", "text_pdf", stage_measures.TEXT_PDF_MEASURES),
                ("Parser fidelity", "parser", None, stage_measures.FIDELITY_MEASURES))
STATUS_STAGES = (("Shared page", "shared_page"), ("Engine", "engine"), ("Handoff", "handoff"))
STAGE_MEASURES = {"shared_page": stage_measures.SHARED_PAGE_MEASURES, "engine": stage_measures.ENGINE_MEASURES, "handoff": stage_measures.HANDOFF_MEASURES}
EXTRA_TABLES = (("Shadow engine on positioned photo pages (the app does not use it)", "shadow", stage_measures.SHADOW_MEASURES),
                ("Amount lines of text PDFs, counted at each boundary", "boundary", stage_measures.BOUNDARY_MEASURES))
SIZES = stage_measures.SIZE_MEASURES
# What a case lists under "Where to look": a count of the stage's own errors above zero. Sizes, the shadow engine (which feeds no record), the rows' sides and the
# review and time measures are not differences of a stage from its input or from the answers.
DIFFERENCE_STAGES = (("reader", "photo", "Reader (photo)"), ("reader", "text_pdf", "Reader (text-PDF extraction)"), ("parser", None, "Parser"),
                     ("shared_page", None, "Shared page"), ("engine", None, "Engine"), ("handoff", None, "Handoff"), ("final", None, "Final result"))
NOT_DIFFERENCES = set(SIZES) | set(stage_measures.RIGHT_MEASURES) | {"review_flags", "latency"}


def clean_measures(measures):
    """{(stage, group): {measure: value}} of a case's measures, each value kept only where it is a measure (a count pair, a size, a latency, a word)."""
    clean = {}
    for stage, group in GROUPS:
        source = measures.get(stage)
        source = source.get(group) if group and isinstance(source, dict) else source
        if not isinstance(source, dict):
            continue
        kept = {name: stage_measures.tidy(value) for name, value in source.items() if name in stage_measures.MEASURE_NAMES
                and (stage == "final" or name not in stage_measures.TAX_MEASURES)}
        clean[(stage, group)] = {name: value for name, value in kept.items() if value is not None}
    return clean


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
        clean = clean_measures(line["measures"])
        case_id, run_index = line.get("case_id"), line.get("run_index")
        found.append({"candidate": line["candidate"], "measures": clean,
                      "case_id": case_id if isinstance(case_id, str) and CASE_ID.fullmatch(case_id) else None,
                      "run_index": run_index if isinstance(run_index, int) and not isinstance(run_index, bool) else 0})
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
                elif "size" in value:
                    cell["values"].append(value["size"])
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
    elif name in SIZES:
        if cell["values"]:
            parts.append(f"median {statistics.median(cell['values']):g}, largest {max(cell['values']):g} ({len(cell['values'])} documents)")
    elif cell["cases"]:
        parts.append(f"{cell['n']} of {cell['of']}")
    for word, label in ((stage_measures.NOT_CHECKED, "not checked"), (stage_measures.UNSUPPORTED, "unsupported"), (stage_measures.NOT_APPLICABLE, "not applicable")):
        if cell["words"][word]:
            parts.append(f"{label} {cell['words'][word]} {'case' if cell['words'][word] == 1 else 'cases'}")
    return "; ".join(parts) or "—"


def tax_cell(name, cells):
    cell = cells.get(name)
    if name == "tax_coverage_accuracy" and not cell:
        missing = cells.get("tax_coverage_missing")
        if missing:
            return "unavailable" if missing["of"] else "not checked"
    if cell and name in stage_measures.TAX_TOTALS:
        return str(sum(cell["values"]))
    return cell_text(name, cell)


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
        rows = [("Documents by status", [status_cells(stages[name][stage]) if stages and name in stages and stage in stages[name] else "—" for name in names])]
        rows += [(LABELS[measure], [cell_text(measure, found[name].get((stage, None), {}).get(measure)) for name in names]) for measure in STAGE_MEASURES[stage]
                 if any((stage, None) in found[name] for name in names)]
        out += [f"### {title}", ""] + table(names, rows) + [""]
    for title, stage, measure_names in EXTRA_TABLES:
        if any((stage, None) in found[name] for name in names):
            out += [f"### {title}", ""] + table(names, [(LABELS[measure], [cell_text(measure, found[name].get((stage, None), {}).get(measure)) for name in names])
                                                          for measure in measure_names]) + [""]
    final_rows = [(LABELS[measure], [cell_text(measure, found[name].get(("final", None), {}).get(measure)) for name in names]) for measure in stage_measures.FINAL_MEASURES]
    finals = [found[name].get(("final", None), {}) for name in names]
    for measure in stage_measures.TAX_MEASURES:
        if any(measure in cells or (measure == "tax_coverage_accuracy" and "tax_coverage_missing" in cells) for cells in finals):
            final_rows.append((LABELS[measure], [tax_cell(measure, cells) for cells in finals]))
    final_rows.append((LABELS["not_passed"], [cell_text("not_passed", found[name].get(("outcome", None), {}).get("not_passed")) for name in names]))
    status = [(f"{label} documents by status", [status_cells(stages[name][stage]) if stages and name in stages and stage in stages[name] else "—" for name in names])
              for label, stage in (("Reasoning", "reasoning"), ("Final result", "final"))]
    out += ["### Reasoning and final result", ""] + table(names, status + final_rows) + [""]
    return out + where_to_look_markdown(manifest, lines)


def differences(measures):
    """The stages of one case whose own measure shows a difference: [(stage title, [(measure label, n, of)])], in chain order."""
    found = []
    for stage, group, title in DIFFERENCE_STAGES:
        cells = measures.get((stage, group), {})
        shown = [(LABELS[name], value["n"], value["of"]) for name, value in cells.items()
                 if isinstance(value, dict) and "n" in value and value["n"] > 0 and name not in NOT_DIFFERENCES]
        if shown:
            found.append((title, shown))
    return found


def where_to_look_markdown(manifest, lines):
    """The `## Where to look` section (private: case ids): for each case that did not pass, or that was not graded and shows a difference, every stage whose own measure
    differs, with its counts. It lists what differs and counts it; it never names one stage as the reason (FR-23): several can differ at once."""
    wanted = [candidate["name"] for candidate in manifest["candidates"]]
    out = []
    for name in wanted:
        entries = []
        for line in lines:
            if line["candidate"] != name or line.get("case_id") is None:
                continue
            outcome = line["measures"].get(("outcome", None), {}).get("not_passed")
            if isinstance(outcome, dict) and outcome["n"] == 0:
                continue  # A document that passed is not listed.
            found = differences(line["measures"])
            if not found and not (isinstance(outcome, dict) and outcome["n"]):
                continue
            shown = "; ".join(f"{title}: " + ", ".join(f"{label} {n} of {of}" for label, n, of in cells) for title, cells in found) or "none of the stages' own measures differ"
            entries.append(f"- `{line['case_id']}` (repeat {line['run_index'] + 1}). Stages where this case differs: {shown}.")
        if entries:
            out += ([f"### {name}", ""] if len(wanted) > 1 else []) + sorted(entries) + [""]
    if not out:
        return []
    return ["## " + WHERE_TO_LOOK, "",
            "Private: this list holds case ids. Each document that did not pass, or was not graded and differs, is listed with every stage whose own measure differs from its "
            "input or from the truth or the answers, and the counts. Several stages can differ at once; the list counts each and does not rank them.", ""] + out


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


def holds_suppressed(value):
    """Whether a summary object holds a suppressed count cell, nested ones included (FR-25)."""
    if isinstance(value, dict):
        return value.get("suppressed") is True or any(holds_suppressed(item) for item in value.values())
    return False


def whole_group(group):
    """FR-25, complementary suppression (E3): a group of the new summary counts with any suppressed cell is written `{"suppressed": true}` whole, its total included, so no
    suppressed count can be derived from its own group; a group of only shown cells is unchanged. Each caller passes the group it made (one stage's cells, one
    measure's), never a whole summary."""
    return {"suppressed": True} if holds_suppressed(group) else group


def scorecard_summary(lines, count_cell):
    """The `scorecard` of each candidate for `summary.json`: {candidate: {stage: {group: {measure: {n, of, not_checked, unsupported, not_applicable}}}}}.
    Only counts: a zero is left out, a count of 1 or 2 is `{"suppressed": true}` (`count_cell`, FR-25). Latency stays in the report (the summary's `timing` has it)."""
    out = {}
    for name, groups in aggregate(lines).items():
        stages = {}
        for (stage, group), cells in groups.items():
            kept = {}
            for measure, cell in cells.items():
                if measure == "latency" or measure in stage_measures.TAX_MEASURES:
                    continue
                entry = {}
                if cell["cases"] and measure != "box_overlap":
                    entry["n"], entry["of"] = (count_cell(cell["n"]) if cell["n"] else None), count_cell(cell["of"])
                    entry = {key: value for key, value in entry.items() if value is not None}
                for word in stage_measures.WORDS:
                    if cell["words"][word]:
                        entry[word] = count_cell(cell["words"][word])
                if entry:
                    kept[measure] = whole_group(entry)
            if kept:
                (stages.setdefault(stage, {}).setdefault(group, {}) if group else stages.setdefault(stage, {})).update(kept)
        if "shadow" in stages:  # The shadow measures split one denominator: the whole object is one group.
            stages["shadow"] = whole_group(stages["shadow"])
        if stages:
            out[name] = stages
    return out


def stage_decision(manifest):
    """A replay's decision section: it compares one stage's code with its baseline's captured artifacts and ranks no model (FR-21, FR-24)."""
    return ["## Decision", "", "**One-stage replay: no model is ranked.**", "",
            f"This run recomputed the {manifest['stage']} stage with the current code from run {manifest['replay_of']}, calling no model. The A/B below sets each measure of "
            "the replayed stage and the later stages against the baseline's; it measures a code change, never a model.", ""]


AB_VERDICTS = ("better", "worse", "same")


def ab_cells(counter):
    """`(better, worse, same, {reason: n}, total)` of one tally."""
    reasons = {key.split(":", 1)[1]: count for key, count in counter.items() if key.startswith("not_comparable:")}
    return counter["better"], counter["worse"], counter["same"], reasons, sum(counter.values())


def ab_table(rows):
    """The A/B table of one group of rows, one line per stage and measure, every count with its denominator."""
    out = ["| Stage | Measure | Better | Worse | Same | Not comparable |", "|---|---|---|---|---|---|"]
    for (stage, measure), counter in sorted(abtest.tally(rows).items(), key=lambda item: (stage_index.STAGES.index(item[0][0]) if item[0][0] in stage_index.STAGES else 99,
                                                                                    list(LABELS).index(item[0][1]) if item[0][1] in LABELS else 99)):
        better, worse, same, reasons, total = ab_cells(counter)
        other = ", ".join(f"{reason.replace('_', ' ')} {count}" for reason, count in sorted(reasons.items())) or "0"
        out.append(f"| {stage} | {LABELS.get(measure, measure)} | {better} of {total} | {worse} of {total} | {same} of {total} | {sum(reasons.values())} of {total} ({other}) |")
    return out


def versions_text(value):
    """A header's version value as text: the version, or every version of a mixed replay joined; `unknown` when the baseline has none."""
    found = stage_index.version_list(value)
    return " and ".join(found) if found else "unknown"


def ab_markdown(manifest, rows, unscored, results):
    """The `## One-stage A/B against <baseline>` section (private: it lists case ids): for each variant and each split apart (the case's current split), the verdict of
    every measure of the replayed stage and the later stages, the regressions by case id, and the breakdowns by document type, source kind and tags."""
    out = ["## " + f"One-stage A/B against {manifest['replay_of']}", ""]
    before, after = manifest.get("baseline_stage_versions") or {}, manifest.get("stage_versions") or {}
    if after:
        out += ["Stage versions, baseline then replay: " + "; ".join(f"{stage} {versions_text(before.get(stage))} then {versions_text(version)}" for stage, version in after.items()) + ".", ""]
    if any(row["split"] == "test" for row in rows):
        out += [SENTENCE, ""]
    out += ["`better` means fewer errors in that measure than the baseline. Every count is out of the measure checks made (a variant, case, repeat and measure each). "
            "`not comparable` gives its reason and is never counted as better, worse or the same. Measures that only describe size, and measures neither side could check, "
            "are left out.", ""]
    for candidate in manifest["candidates"]:
        mine = [row for row in rows if row["candidate"] == candidate["name"]]
        if not mine:
            continue
        for split in ("test", "dev"):
            part = [row for row in mine if row["split"] == split]
            if not part:
                continue
            out += [f"### {candidate['name']}: {split} cases ({abtest.cases_in(part)} case runs)", ""] + ab_table(part) + [""]
            found = abtest.regressions(part).get(candidate["name"], {})
            out += ["Regressions (a measure got worse), by case id: " + ("; ".join(f"`{case}`: " + ", ".join(f"{stage} {LABELS.get(measure, measure)}" for stage, measure in items)
                                                                                      for case, items in sorted(found.items())) if found else "none") + ".", ""]
            out += ["Breakdowns by document type, source kind and tag (a group of fewer than 3 cases is marked few):", "",
                    "| Group | Cases | Better | Worse | Same | Not comparable |", "|---|---|---|---|---|---|"]
            for dimension, value, group in abtest.breakdowns(part):
                cases = len({row["case_id"] for row in group})
                counts = Counter(row["verdict"] for row in group)
                out.append(f"| {dimension} {value}{' (few)' if cases < abtest.FEW else ''} | {cases} | {counts['better']} | {counts['worse']} | {counts['same']} | "
                           f"{counts['not_comparable']} |")
            out.append("")
        counts = unscored.get(candidate["name"])
        if counts:
            out += [f"Not scored in {candidate['name']}: " + replay_text(counts) + ".", ""]
    return out


def replay_text(counts):
    parts = [f"incompatible {sum(counts['incompatible'].values())}" + (f" ({', '.join(f'{stage} {count}' for stage, count in sorted(counts['incompatible'].items()))})"
                                                                         if counts["incompatible"] else "")] if counts["incompatible"] else []
    parts += [f"missing {count} ({reason.replace('_', ' ')})" for reason, count in sorted(counts["missing"].items())]
    if counts["not_applicable"]:
        parts.append(f"not applicable {counts['not_applicable']}")
    return ", ".join(parts)


def ab_summary(rows, count_cell):
    """The `ab` of a replay's candidate for `summary.json`: {stage: {measure: {better, worse, same, not_comparable: {reason: n}, of}}}. Counts only: a zero is left out and
    a count of 1 or 2 is `{"suppressed": true}` (FR-25). No case id and no stage pairing."""
    out = {}
    for (stage, measure), counter in abtest.tally(rows).items():
        if measure in stage_measures.TAX_MEASURES:
            continue
        better, worse, same, reasons, total = ab_cells(counter)
        cell = {name: count_cell(count) for name, count in (("better", better), ("worse", worse), ("same", same)) if count}
        if reasons:
            cell["not_comparable"] = {reason: count_cell(count) for reason, count in sorted(reasons.items())}
        cell["of"] = count_cell(total)
        out.setdefault(stage, {})[measure] = whole_group(cell)
    return out


def replay_summary(counts, count_cell):
    """The `replay` of a candidate: the cases it did not score, by reason: {incompatible: {stage: n}, not_applicable: n, missing: {reason: n}} (counts only, suppressed small;
    one group: any suppressed cell suppresses the whole, FR-25)."""
    out = {}
    if not counts:
        return out
    if counts["incompatible"]:
        out["incompatible"] = {stage: count_cell(count) for stage, count in sorted(counts["incompatible"].items()) if stage in stage_index.STAGES}
    if counts["not_applicable"]:
        out["not_applicable"] = count_cell(counts["not_applicable"])
    if counts["missing"]:
        out["missing"] = {reason: count_cell(count) for reason, count in sorted(counts["missing"].items()) if reason in stage_index.MISSING_REASONS}
    return whole_group(out)


def scorecard_keys():
    """The summary keys the scorecard adds (for `allowed_keys`)."""
    public = set(stage_measures.MEASURE_NAMES) - {"latency", *stage_measures.TAX_MEASURES}
    return {"scorecard", "photo", "text_pdf", "n", "shadow", "boundary", "outcome", *stage_measures.WORDS} | public
