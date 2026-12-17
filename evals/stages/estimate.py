"""The dry-run estimate of what a capture would write (specs/stage-replay-evals FR-28, FR-33; plan P11).

Count = variants x cases x repeats x pages x stages written, the spec's formula exactly: `handoff`, `reasoning` and `final` are per document, so it is an
estimate and the printed line says "artifact units". Size = the sum over stages of (the mean size of that stage's files in the most recent finished run of
the corpus that has files of that stage) x (that stage's count), in exact fractions, rounded once at the end; a stage with no such run makes the whole
size "unknown". Nothing is read but file sizes under `results/*/stages/*/*/*/<stage>/`, and nothing is written or pruned.
"""

from fractions import Fraction
import json
from pathlib import Path

from .index import STAGES

CAPTURE_STAGES = STAGES  # Every stage a capture writes.
VISION_ONLY_STAGES = STAGES[:5]  # reader … handoff: `reasoning` and `final` are not_run (FR-30).


def stage_mean(corpus, stage):
    """The mean file size (a Fraction) of `stage`'s files in the most recent finished run that has any, or None when no run does."""
    for folder in reversed(corpus.results()):
        try:
            finished = json.loads((folder / "run.json").read_text(encoding="utf-8")).get("finished_at")
        except (OSError, ValueError):
            continue
        if not finished:
            continue
        sizes = [path.stat().st_size for path in Path(folder).glob(f"stages/*/*/*/{stage}/**/*") if path.is_file()]
        if sizes:
            return Fraction(sum(sizes), len(sizes))
    return None


def estimate(corpus, counts):
    """`(artifact units, size in bytes or None)` for `counts` = {stage: units of that stage}. The size is None ("size unknown") when any counted stage has no
    earlier file to take a mean from."""
    units = sum(counts.values())
    total = Fraction(0)
    for stage, count in counts.items():
        mean = stage_mean(corpus, stage)
        if mean is None:
            return units, None
        total += mean * count
    return units, round(total)


def capture_counts(stages, variants, cases, repeat):
    """{stage: variants x cases x repeats x pages} for each stage a capture writes."""
    pages = sum(case.info.pages for case in cases)
    return {stage: variants * repeat * pages for stage in stages}


def capture_lines(corpus, candidates, cases, repeat, *, vision_only, donated_readings=False):
    """The capture dry run's report lines (after every existing line): stages to capture, artifact units with the size estimate, and the model calls it would make.

    Vision calls are the pages of the cases that are not native PDFs (a text page of a PDF is never sent to the vision model), as the `--formats` lines count them;
    reasoning calls are one per variant x case x repeat (a correction turn is not predicted) and none when vision-only. A `--donated-readings` run names, loads and
    calls no vision model (the replies come from the donors), so it counts 0 vision calls (specs/donate-raw-replies FR-14)."""
    stages = VISION_ONLY_STAGES if vision_only else CAPTURE_STAGES
    counts = capture_counts(stages, len(candidates), cases, repeat)
    units, size = estimate(corpus, counts)
    pages = sum(case.info.pages for case in cases if case.info.source_kind != "native_pdf")
    vision = 0 if donated_readings else pages * len(candidates) * repeat
    reasoning = 0 if vision_only else len(cases) * len(candidates) * repeat
    return [f"  capture: {len(cases)} cases x {len(candidates)} variants x {repeat} repeat{'s' if repeat != 1 else ''}; stages to capture: {', '.join(stages)}",
            f"  artifact units: {units} (variants x cases x repeats x pages x {len(stages)} stages), estimated size "
            + ("unknown (no earlier capture to measure)" if size is None else f"{size} bytes"),
            f"  model calls: about {vision} vision calls, {'0' if vision_only else f'about {reasoning}'} reasoning calls"
            + (" (vision only: no reasoning model is called)" if vision_only else "")]
