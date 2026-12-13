"""The one-stage A/B of a replay: the baseline's captured measures against the same measures of the current checkout's code (specs/stage-replay-evals FR-21; plan P9.5).

For each variant, case, repeat and measure of the replayed stage and every later stage, the verdict is `better` (fewer errors), `worse`, `same`, or `not comparable`
with a reason (`missing`, `incompatible`, `not_applicable`, `error`, or `not_checked` where one side could not be checked and the other could). Measures that count
how much and not how wrong (sizes, the shadow engine's rows by who was right) have no better side and are left out; so is a measure no side checked, because it says
nothing. Counts are always shown with their denominators, in cases and in measure checks.

The baseline's side is its own `stage-measures.jsonl` line; a group a baseline did not measure (a replay as baseline holds only what it recomputed) is computed from the
artifacts found along its chain, with the same function capture used. Nothing here writes into a run.
"""

from collections import Counter
import json
from pathlib import Path
import tempfile

from . import index as stage_index
from . import measures as stage_measures
from . import report as stage_report
from .chain import Chain
from .recompute import RECOMPUTED

# The measure groups a replay of each stage compares: the groups of the stages it recomputes, and the boundary counts once text-PDF stages are involved.
STAGE_GROUPS = {"reader": (("reader", "text_pdf"),), "parser": (("parser", None),), "shared_page": (("shared_page", None),), "engine": (("engine", None),),
                "handoff": (("handoff", None),)}
GROUP_MEASURES = {("reader", "text_pdf"): stage_measures.TEXT_PDF_MEASURES, ("parser", None): stage_measures.FIDELITY_MEASURES,
                  ("shared_page", None): stage_measures.SHARED_PAGE_MEASURES, ("engine", None): stage_measures.ENGINE_MEASURES,
                  ("handoff", None): stage_measures.HANDOFF_MEASURES, ("boundary", None): stage_measures.BOUNDARY_MEASURES}
NO_SIDE = set(stage_measures.SIZE_MEASURES) | set(stage_measures.DESCRIPTIVE_MEASURES)
REASONS = ("missing", "incompatible", "not_applicable", "error", "not_checked", "unsupported")  # What a measure's verdict can be not comparable for.
NOT_SCORED = {*stage_index.MISSING_REASONS, "not_applicable", "error"}  # What a case that was not scored names (the stage index's own reasons).
FEW = 3  # A group of fewer cases is marked "few".


def groups_for(stage):
    """The measure groups a replay of `stage` writes and compares: [(group stage, group)]."""
    found = []
    for name in RECOMPUTED[stage]:
        found += STAGE_GROUPS.get(name, ())
    if stage != "parser":
        found.append(("boundary", None))
    return found


def names_of(group):
    """The measures of a group a verdict is given on (never a size or a descriptive count)."""
    return [name for name in GROUP_MEASURES[group] if name not in NO_SIDE]


def read_unscored(folder):
    """{(candidate, case id, repeat): (reason, stage or None)} of the cases a replay did not score, from its `stage-measures.jsonl`."""
    out = {}
    path = Path(folder) / "stage-measures.jsonl"
    if not path.exists():
        return out
    for text in path.read_text(encoding="utf-8").splitlines():
        try:
            line = json.loads(text)
        except ValueError:
            continue
        measures = line.get("measures") if isinstance(line, dict) else None
        if isinstance(measures, dict) and measures.get("not_comparable") in NOT_SCORED:
            out[(line.get("candidate"), line.get("case_id"), line.get("run_index"))] = (measures["not_comparable"], measures.get("at"))
    return out


def by_case(lines):
    return {(line["candidate"], line.get("case_id"), line.get("run_index")): line["measures"] for line in lines}


def computed(corpus, chain, variant, case_id, run_index):
    """The measures of a case of the baseline computed from the artifacts along its chain (the function capture used), as `read_measures` keeps them."""
    with tempfile.TemporaryDirectory(prefix="hm-ab-") as temporary:
        view = chain.resolve(variant, case_id, run_index, Path(temporary) / "case")
        if view is None:
            return {}
        raw = stage_measures.case_measures(corpus.case(case_id), view, {"status": "replayed", "grades": None, "details": {}})
    return stage_report.clean_measures(raw)


def verdict(before, after, name):
    """`(verdict, reason)` of one measure, or None when there is nothing to say (a side without it, or neither side checked it)."""
    if before is None or after is None:
        return None
    counts = [isinstance(value, dict) and "n" in value for value in (before, after)]
    if all(counts):
        better = before["n"] < after["n"] if name in stage_measures.RIGHT_MEASURES else after["n"] < before["n"]
        worse = before["n"] > after["n"] if name in stage_measures.RIGHT_MEASURES else after["n"] > before["n"]
        return ("better" if better else "worse" if worse else "same"), None
    if before == after:
        return None  # The same word on both sides: neither was checked, so there is no comparison to count.
    words = [value for value in (before, after) if isinstance(value, str)]
    return "not_comparable", ("not_applicable" if stage_measures.NOT_APPLICABLE in words else words[0])


def compare(corpus, folder, manifest, lines):
    """The A/B rows of the replay in `folder` against its direct baseline: a list of dicts

        {candidate, case_id, run_index, split, document_type, source_kind, tags, stage, measure, verdict, reason}

    one for each variant x case x repeat x measure of the replayed stage and every later stage that has a verdict. `lines` are the replay's `results.jsonl` lines."""
    stage = manifest["stage"]
    baseline = Path(folder).parent / manifest["replay_of"]
    chain = Chain(baseline)
    groups = groups_for(stage)
    replayed = by_case(stage_report.read_measures(folder))
    before = by_case(stage_report.read_measures(baseline))
    unscored = read_unscored(folder)
    rows = []
    for line in lines:
        key = (line["candidate"], line["case_id"], line["run_index"])
        base = {"candidate": line["candidate"], "case_id": line["case_id"], "run_index": line["run_index"], "split": line["split"],
                "document_type": line["document_type"], "source_kind": line["source_kind"], "tags": list(line.get("tags") or [])}
        if line["status"] in ("not_scored", "error"):
            reason = "error" if line["status"] == "error" else unscored.get(key, ("missing", None))[0]
            reason = reason if reason in ("error", "incompatible", "not_applicable") else "missing"  # every other reason an artifact can be missing for
            for group in groups:
                for name in names_of(group):
                    rows.append({**base, "stage": group[0], "measure": name, "verdict": "not_comparable", "reason": reason})
            continue
        after = replayed.get(key, {})
        original = before.get(key, {})
        if any(group not in original for group in groups if group in after):
            try:
                original = computed(corpus, chain, line["candidate"], line["case_id"], line["run_index"])
            except (OSError, ValueError, KeyError):
                original = {}
        for group in groups:
            if group not in after or group not in original:
                continue
            for name in names_of(group):
                found = verdict(original[group].get(name), after[group].get(name), name)
                if found:
                    rows.append({**base, "stage": group[0], "measure": name, "verdict": found[0], "reason": found[1]})
    return rows


def tally(rows):
    """{(stage, measure): Counter} of verdicts (`better`, `worse`, `same`, and each `not_comparable` reason as `not_comparable:<reason>`) over `rows`."""
    out = {}
    for row in rows:
        cell = out.setdefault((row["stage"], row["measure"]), Counter())
        cell[row["verdict"] if row["verdict"] != "not_comparable" else f"not_comparable:{row['reason']}"] += 1
    return out


def regressions(rows):
    """{candidate: {case id: [(stage, measure)]}} of the measures that got worse, by case id (a report only: no case id reaches `summary.json`)."""
    out = {}
    for row in rows:
        if row["verdict"] == "worse":
            out.setdefault(row["candidate"], {}).setdefault(row["case_id"], []).append((row["stage"], row["measure"]))
    return out


def cases_in(rows):
    return len({(row["case_id"], row["run_index"]) for row in rows})


def breakdowns(rows):
    """[(dimension, value, rows)] over the document type, source kind and tags of the cases, in a fixed order."""
    out = []
    for dimension in ("document_type", "source_kind"):
        for value in sorted({row[dimension] for row in rows}):
            out.append((dimension, value, [row for row in rows if row[dimension] == value]))
    for tag in sorted({tag for row in rows for tag in row["tags"]}):
        out.append(("tag", tag, [row for row in rows if tag in row["tags"]]))
    return out


def unscored_counts(folder, lines):
    """{candidate: {"incompatible": Counter(stage), "not_applicable": n, "missing": Counter(reason)}} over a replay's cases that were not scored: counts of variant x
    case x repeat, by the reason the replay gave (an `error` is a status of its own and is not counted here)."""
    found = read_unscored(folder)
    out = {}
    for line in lines:
        if line["status"] != "not_scored":
            continue
        reason, at = found.get((line["candidate"], line["case_id"], line["run_index"]), ("missing", None))
        counts = out.setdefault(line["candidate"], {"incompatible": Counter(), "not_applicable": 0, "missing": Counter()})
        if reason == "incompatible":
            counts["incompatible"][at or "unknown"] += 1
        elif reason == "not_applicable":
            counts["not_applicable"] += 1
        else:
            counts["missing"][reason] += 1
    return out
