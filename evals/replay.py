"""Replay one stage of a captured run with the code as it is now, and compare it with the capture (specs/stage-replay-evals FR-06 – FR-11, FR-21, FR-27, FR-28,
FR-31, FR-33, FR-34, FR-36; docs/evals.md "Stage capture and replay").

  python -m evals.replay --corpus C --run <run folder or run id> --stage {parser,pdf,shared_page,engine,handoff,reasoning}
                         [--config models.toml] [--split test|dev|all] [--case ID ...] [--private] [--dry-run]

A replay reads the artifacts a capture run saved under `<corpus>/results/<run_id>/stages/` and recomputes the named stage and every later code stage from them: no
model is called and the capture's run folder is never changed. `parser` parses the saved raw replies again; `pdf` reads the case's original text PDF again; `shared_page`,
`engine` and `handoff` start from the saved artifact of the stage before. The result is a new run folder with `replay_of`, its own `stages/` (only what it recomputed)
and a report that sets each measure of the replayed stage and the later stages against the baseline's: better, worse, the same, or not comparable.

A replay of a replay looks each artifact up in its baseline first and then along `replay_of` back to the original capture. A corpus that is not the synthetic one needs
`--private`, and then prints counts, stage names, reasons and run ids only.

`reasoning` seeds a throwaway library with each saved reading and runs the app's own extraction on it with each reasoning candidate of `--config` (a vision model is never
configured or called): only after the handoff recomputed from the reading equals the handoff in use (FR-08). Each baseline variant is replayed apart, as
`<baseline variant>+<candidate>`; no model is ranked.
"""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile

from home_manager.documents.extraction import EXTRACTION_VERSION
from home_manager.models.vision import VISION_VERSION

from .corpus import CASE_ID, Corpus, write_json
from .guard import GuardError, check_server, install_network_guard
from .run import (
    CASE_TIMEOUT,
    LABEL,
    RUN_FORMAT,
    candidate_format,
    candidate_run_sampling,
    candidate_sampling,
    candidate_sampling_of,
    effective_sampling,
    git_revision,
    grade_case,
    load_config,
    marked,
    run_case,
    utc,
)
from .servers import check_servers, lmstudio_servers, openai_servers, role_server, roles_entry, tidy
from .servers import identity as server_identity
from .stages import index as stage_index
from .stages import seed as stage_seed
from .stages.chain import Chain, leaf_contained
from .stages.estimate import capture_counts, estimate
from .stages.measures import case_measures
from .stages.paths import Refusal, check_placement, check_variants, dec, private_message
from .stages.recompute import RECOMPUTED, Replayed

REPLAY_KEYS = ("reasoning_url", "reasoning_provider", "reasoning_thinking", "temperature")  # The candidate's keys a reasoning replay sends (FR-19).
REASONING_STAGES = ("reasoning", "final")  # What a reasoning replay recomputes: the stages before them are the baseline's.

STAGES = ("parser", "pdf", "shared_page", "engine", "handoff", "reasoning")
CODE_STAGES = tuple(RECOMPUTED)
TUNED = "Test cases were used to tune prompts, so they no longer measure anything"
WITHDRAWN = ("This run holds stage folders of a case that is no longer in the corpus or whose donor's withdrawal is pending. "
             "Run `python -m evals.intake withdraw` again for that donor before replaying.")


def corpus_root_results(corpus):
    return os.path.realpath(corpus.root / "results")


def resolve_baseline(corpus, run):
    """The baseline run's folder, refused (ValueError, nothing written, no document text in the message) unless it is a finished capture or replay run of this corpus."""
    given = str(run)
    path = corpus.root / "results" / given if given and not any(sep in given for sep in ("/", "\\")) and not os.path.isabs(given) and given not in (".", "..") \
        else Path(given)
    real = os.path.realpath(path)
    if os.path.normcase(os.path.dirname(real)) != os.path.normcase(corpus_root_results(corpus)):
        raise Refusal("Replay reads only a run folder under this corpus's results folder (<corpus>/results/<run id>).")
    if not leaf_contained(Path(real) / "run.json", real):  # A run.json that is a link (out of the run, or not) is never opened.
        raise Refusal("That folder is not an evals run: it has no readable run.json.")
    try:
        manifest = json.loads((Path(real) / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Refusal("That folder is not an evals run: it has no readable run.json.") from None
    if not isinstance(manifest, dict) or manifest.get("format") != RUN_FORMAT:
        raise Refusal("That folder is not an evals run: its run.json has another format.")
    if not manifest.get("finished_at"):
        raise Refusal("That run did not finish, so it is not a baseline. Run it again, or replay another run.")
    if not (Path(real) / "stages").is_dir():
        raise Refusal("That run saved no stages (it was not captured). Capture one with --capture-stages, or use a synthetic corpus.")
    return Path(real), manifest


def captured(folder, manifest):
    """The `(variant, case id, repeat)` of every case of the baseline: its result lines, and the stage folders it holds (so a stage folder without a line still counts)."""
    found = set()
    try:
        for text in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines():
            line = json.loads(text) if text.strip() else None
            if line:
                found.add((line["candidate"], line["case_id"], line["run_index"]))
    except (OSError, ValueError, KeyError):
        pass
    for path in sorted((folder / "stages").glob("*/*/*")):
        try:
            variant, case_id, run_index = dec(path.parent.parent.name), path.parent.name, int(path.name)
        except ValueError:
            continue
        if CASE_ID.fullmatch(case_id) and path.is_dir():
            found.add((variant, case_id, run_index))
    return found


def refuse_withdrawn(corpus, found):
    """Refuse the whole replay when a captured case is gone from the corpus or its donor's withdrawal is pending (FR-09)."""
    manifest = corpus.manifest()
    pending = manifest.get("pending_withdrawals") or {}
    held = {case_id for entry in pending.values() for case_id in (entry or {}).get("case_ids", [])}
    for case_id in sorted({case_id for _, case_id, _ in found}):
        if not CASE_ID.fullmatch(case_id) or case_id in held:
            raise Refusal(WITHDRAWN)
        try:
            case = corpus.case(case_id)
        except ValueError:
            raise Refusal(WITHDRAWN) from None
        if case.info.donor in pending:
            raise Refusal(WITHDRAWN)


def refuse_tuned(corpus, cases, chain, private):
    """FR-27: a test case that was used to tune prompts, and a case that was a test case at capture and is tuned now, are refused with `evals.run`'s message
    (on a corpus that is not synthetic, the count instead of the ids)."""
    tuned = []
    for case in cases:
        was_test = case.info.split == "test"
        if not was_test:
            for run in chain.runs:
                for variant in {name for name in (entry.get("name") for entry in run.manifest.get("candidates", [])) if name}:
                    index = run.index(variant, case.id, 0)
                    if index is not None:
                        was_test = was_test or index.split == "test"
        if case.info.used_for_tuning and was_test:
            tuned.append(case.id)
    if tuned:
        raise (Refusal if private else ValueError)(f"{TUNED}: " + (f"{len(tuned)} of them" if private else ", ".join(tuned))
                                                   + ". Move them to dev with `python -m evals.intake tuned`.")


def new_run_id():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + "-" + secrets.token_hex(3)


def kept_groups(stage, raw):
    """The measure groups of a replayed case that are its own: those of the stages it recomputed (the text-PDF reader only for a `pdf` replay, the shadow engine with
    the engine, the boundary counts once a text-PDF stage is involved). Nothing of an earlier or a later stage's capture is repeated as if the replay had made it."""
    names = {name for name in RECOMPUTED[stage]}
    out = {name: raw[name] for name in ("parser", "shared_page", "engine", "handoff") if name in names and name in raw}
    if "reader" in names and isinstance(raw.get("reader"), dict) and "text_pdf" in raw["reader"]:
        out["reader"] = {"text_pdf": raw["reader"]["text_pdf"]}
    if "engine" in names and "shadow" in raw:
        out["shadow"] = raw["shadow"]
    if stage != "parser" and "boundary" in raw:
        out["boundary"] = raw["boundary"]
    return out


def result_line(run_id, variant, entry, case, run_index, status, reason, fmt):
    details = {"error": reason} if status == "error" else {}
    return {"run_id": run_id, "candidate": variant, "reading_format": fmt, "prompt_version": entry.get("prompt_version"), "run_index": run_index, "case_id": case.id,
            "donor": case.info.donor, "split": case.info.split, "document_type": case.info.document_type, "source_kind": case.info.source_kind, "pages": case.info.pages,
            "tags": list(case.info.tags), "status": status, "type_correct": None, "grades": None, "details": details}


def replay(corpus, run_folder, stage, config=None, *, split="all", case_ids=None, private=False, dry_run=False, network_guard=True, probe=True, echo=print,
           repo_root=None):
    """Replay `stage` of the baseline run `run_folder` (a path under `<corpus>/results/`, or a bare run id) over its cases, once per captured variant and repeat.

    Returns the new run folder, or None for a dry run. Every refusal (not a run of this corpus, no stages, not finished, a case withdrawn or pending withdrawal, a
    tuned test case, a corpus that is not synthetic without `private`, a corpus or results folder placed inside the checkout) is a ValueError before anything is written.
    `config`, `probe` and `private`: the reasoning stage's options (docs/open-work.md) and the acknowledgement a donated corpus needs. `repo_root` is the checkout the
    placement rule judges (default: this one)."""
    if stage not in STAGES:
        raise Refusal(f"Replay one of these stages: {', '.join(STAGES)}.")
    if stage == "reasoning":
        if config is None or not config.get("candidates"):
            raise Refusal("A reasoning replay needs a config naming the reasoning candidates to run (--config).")
        if any(not candidate.get("reasoning") for candidate in config["candidates"]):
            raise Refusal("Every candidate of a reasoning replay names a reasoning model.")
    elif config is not None:
        raise Refusal("A code-stage replay takes no config: it calls no model.")
    if split not in ("test", "dev", "all"):
        raise Refusal("Replay the test split, the dev split or all.")
    baseline, base_manifest = resolve_baseline(corpus, run_folder)
    check_placement(corpus, baseline, repo_root)  # FR-36: refused before anything is written.
    donated = not corpus.synthetic
    if donated and not private:
        raise Refusal("This corpus holds donated documents. A replay writes their contents under results/; acknowledge that with --private.")
    chain = Chain(baseline)
    found = captured(baseline, base_manifest)
    refuse_withdrawn(corpus, found)
    wanted = set(case_ids or ())
    cases = [case for case in corpus.cases(("admitted",), split) if case.id in {case_id for _, case_id, _ in found} and (not wanted or case.id in wanted)]
    if wanted and len(cases) != len(wanted):
        raise Refusal("Some cases are not admitted cases of this run and split.")
    if not cases:
        raise Refusal(f"No admitted {split} cases to replay.")
    refuse_tuned(corpus, cases, chain, donated)
    base_url = None
    if stage == "reasoning":  # The same guard as `evals.run` (FR-02, FR-19): every role server and `[server] base_url`, a remote server, the relay or a role alias is refused before any request.
        base_url = check_servers(config, config["candidates"], probe=probe, check=check_server)
    if network_guard:
        install_network_guard()
    entries = {entry["name"]: entry for entry in base_manifest.get("candidates", []) if entry.get("name")}
    variants = [name for name in entries if any(variant == name for variant, _, _ in found)]
    repeat = base_manifest.get("repeat") or 1
    tests = sum(case.info.split == "test" for case in cases)
    if stage == "reasoning":
        return reasoning_replay(corpus, baseline, base_manifest, chain, found, cases, variants, entries, repeat, tests, config, base_url, dry_run=dry_run, echo=echo,
                                private=donated, repo_root=repo_root)
    recomputed = RECOMPUTED[stage]
    if dry_run:
        return dry(corpus, baseline, stage, cases, variants, entries, found, chain, repeat, recomputed, tests, echo)
    run_id = new_run_id()
    folder = corpus.root / "results" / run_id
    check_placement(corpus, folder, repo_root)
    folder.mkdir(parents=True)
    manifest = {"format": RUN_FORMAT, "run_id": run_id, "started_at": utc(), "finished_at": None, "split": split if split != "all" else base_manifest.get("split", "all"),
                "repeat": repeat, "cases": len(cases), "git": git_revision(), "extraction_version": base_manifest.get("extraction_version", EXTRACTION_VERSION),
                "vision_version": base_manifest.get("vision_version", VISION_VERSION), "sampling": base_manifest.get("sampling") or effective_sampling({}),
                "formats": base_manifest.get("formats", []), "decision": base_manifest.get("decision"), "capture": {"stages": True, "mode": "replay"},
                "replay_of": baseline.name, "stage": stage, "stage_versions": {}, "baseline_stage_versions": {},
                "candidates": [{key: value for key, value in entries[name].items()} for name in variants]}
    write_json(folder / "run.json", manifest)
    if tests:
        echo(f"{tests} test cases included.")
    total = len(cases) * len(variants) * repeat
    done = 0
    private_output = donated
    versions, baseline_versions = {}, {}  # {stage: {every version a case of this run holds}}
    with open(folder / "results.jsonl", "a", encoding="utf-8") as results, open(folder / "stage-measures.jsonl", "a", encoding="utf-8") as measures_file:
        for variant in variants:
            entry, fmt = entries[variant], candidate_format(entries[variant])
            for run_index in range(repeat):
                for case in cases:
                    done += 1
                    if (variant, case.id, run_index) not in found:
                        continue
                    one = replay_case(folder, chain, variant, entry, fmt, case, run_index, stage, base_manifest)
                    status, reason = one.execute()
                    outcome = one.finish()
                    for name in recomputed:
                        if outcome.get(name) == ("not_run", "not_applicable"):
                            continue  # A stage this case's kind has none of (a text PDF's parser) says nothing of the code that was replayed.
                        versions.setdefault(name, set()).add(one.versions[stage_index.VERSION_OF[name]])
                        if one.base is not None:
                            baseline_versions.setdefault(name, set()).add(getattr(one.base.versions, stage_index.VERSION_OF[name]))
                    results.write(json.dumps(result_line(run_id, variant, entry, case, run_index, status, reason, fmt)) + "\n")
                    results.flush()
                    measures_file.write(json.dumps({"run_id": run_id, "candidate": variant, "run_index": run_index, "case_id": case.id,
                                                    "measures": measured(corpus, folder, variant, case, run_index, status, reason, one, stage)}) + "\n")
                    measures_file.flush()
                    echo(f"[{done}/{total}] {status}" if private_output else f"[{done}/{total}] {variant} {case.id} {status}")
    manifest["stage_versions"] = {name: stage_index.version_value(found) for name, found in versions.items()}
    manifest["baseline_stage_versions"] = {name: stage_index.version_value(found) for name, found in baseline_versions.items()}
    manifest["finished_at"] = utc()
    write_json(folder / "run.json", manifest)
    from .report import rebuild
    rebuild(corpus, folder)
    echo(f"Replay run {run_id} of run {baseline.name} (stage {stage}) finished.")
    return folder


def replay_case(folder, chain, variant, entry, fmt, case, run_index, stage, base_manifest):
    """The `Replayed` of one variant x case x repeat: the baseline's nearest index of the case stands in for what the capture knew."""
    found = chain.first_index(variant, case.id, run_index)
    base = found[1] if found else None
    identity = entry.get("identity") or {}
    sampling = base_manifest.get("sampling") or effective_sampling({})
    return Replayed(folder, variant, case, run_index, chain=chain, base=base, stage=stage, fmt=fmt,
                    identity={"vision": identity.get("vision") or {}, "reasoning": identity.get("reasoning") or None},
                    sampling={key: sampling.get(key) for key in ("temperature", "seed", "schema_enforced")})


def measured(corpus, folder, variant, case, run_index, status, reason, one, stage):
    """The measure line of a replayed case: the groups of what it recomputed, measured over its artifacts and the ones it refers to (the same function capture used);
    a case that was not scored names the reason it was not (and the stage that could not be made); nothing is a guess."""
    if status != "replayed":
        return {"not_comparable": "error" if status == "error" else reason, **({"at": one.failed_stage} if one.failed_stage else {})}
    try:
        with tempfile.TemporaryDirectory(prefix="hm-replay-view-") as temporary:
            view = Chain(folder).resolve(variant, case.id, run_index, Path(temporary) / "case")
            raw = case_measures(case, view, {"status": status, "grades": None, "details": {}}) if view else {}
    except Exception:  # noqa: BLE001 - measuring never changes a result
        raw = {}
    return kept_groups(stage, raw)


def dry(corpus, baseline, stage, cases, variants, entries, found, chain, repeat, recomputed, tests, echo):
    """The dry run (FR-28, FR-33): every refusal has run; the code stages are recomputed in memory (nothing is written) to count what is missing, incompatible and not
    applicable; no model is called. Counts, stage names and run ids only."""
    counts = {"missing": 0, "incompatible": 0, "not_applicable": 0, "other": 0}
    with tempfile.TemporaryDirectory(prefix="hm-replay-dry-") as temporary:
        for variant in variants:
            entry, fmt = entries[variant], candidate_format(entries[variant])
            for run_index in range(repeat):
                for case in cases:
                    if (variant, case.id, run_index) not in found:
                        continue
                    one = replay_case(Path(temporary), chain, variant, entry, fmt, case, run_index, stage, {})
                    status, reason = one.execute()
                    counts["not_applicable"] += sum(unit["reason"] == "not_applicable" for unit in one.stages[recomputed[0]])
                    if status == "not_scored" and reason == "incompatible":
                        counts["incompatible"] += 1
                    elif status == "not_scored" and reason != "not_applicable":
                        counts["missing"] += 1
                    elif status == "error":
                        counts["other"] += 1
    units, size = estimate(corpus, capture_counts(recomputed, len(variants), cases, repeat))
    echo(f"Dry run of a {stage} replay of run {baseline.name}: {len(cases)} cases x {len(variants)} variants x {repeat} repeats.")
    if tests:
        echo(f"{tests} test cases included.")
    echo(f"  stages to recompute: {', '.join(recomputed)}")
    echo(f"  artifacts missing: {counts['missing']}, incompatible: {counts['incompatible']}, not applicable: {counts['not_applicable']}"
         + (f", errors: {counts['other']}" if counts["other"] else ""))
    echo(f"  artifact units: {units} (variants x cases x repeats x pages x {len(recomputed)} stages), estimated size "
         + ("unknown (no earlier run to measure)" if size is None else f"{size} bytes"))
    echo("  model calls: 0 vision calls, 0 reasoning calls (a code stage replay calls no model)")
    return None


# --- The reasoning stage (plan P9.4) --------------------------------------------------------------------------------------------------------------------------

def pair_name(variant, candidate):
    return f"{variant}+{candidate['name']}"


def reasoning_pairs(variants, config):
    """[(baseline variant, reasoning candidate, pair name)]: each captured variant replayed apart with each candidate. A pair name that is not a plain label is refused
    (before anything is written)."""
    pairs = [(variant, candidate, pair_name(variant, candidate)) for variant in variants for candidate in config["candidates"]]
    for _, _, name in pairs:
        if not LABEL.fullmatch(name):
            raise Refusal("A replay variant name (the captured variant, a +, and the candidate's name) must be a plain label of at most 80 characters.")
    check_variants([name for _, _, name in pairs])
    return pairs


def reasoning_check(chain, variant, case, run_index, entry):
    """The seed of one baseline variant x case x repeat, or the `Unscored` that says why it cannot be sent (FR-08, FR-10)."""
    label = ((entry.get("identity") or {}).get("vision") or {}).get("model") or entry.get("vision") or "saved-reading"
    return stage_seed.seed_of(chain, variant, case, run_index, label)


def reasoning_replay(corpus, baseline, base_manifest, chain, found, cases, variants, entries, repeat, tests, config, base_url, *, dry_run, echo, private, repo_root):
    """The reasoning stage of a replay (FR-06 - FR-08, FR-24): per baseline variant x case x repeat x reasoning candidate, the saved reading seeds the app's own
    extraction with that candidate's model, once the recomputed handoff equals the handoff in use; otherwise the case is `incompatible` (or `missing`) and nothing is sent."""
    pairs = reasoning_pairs(variants, config)
    timeout = config.get("timeout_seconds", CASE_TIMEOUT)
    if dry_run:
        return reasoning_dry(corpus, baseline, chain, found, cases, entries, repeat, tests, pairs, config, echo)
    run_id = new_run_id()
    folder = corpus.root / "results" / run_id
    check_placement(corpus, folder, repo_root)
    described = [described_pair(base_manifest, entries[variant], variant, candidate, name, config, base_url) for variant, candidate, name in pairs]
    servers = lmstudio_servers({**config, "base_url": base_url}, config["candidates"]), openai_servers(config["candidates"])  # Every LM Studio server of the replay is emptied before an `openai` request.
    folder.mkdir(parents=True)
    manifest = {"format": RUN_FORMAT, "run_id": run_id, "started_at": utc(), "finished_at": None, "split": base_manifest.get("split", "all"), "repeat": repeat,
                "cases": len(cases), "git": git_revision(), "extraction_version": EXTRACTION_VERSION, "vision_version": base_manifest.get("vision_version", VISION_VERSION),
                "base_url": base_url, "sampling": effective_sampling(config.get("sampling", {})), "formats": base_manifest.get("formats", []),
                "decision": base_manifest.get("decision"), "capture": {"stages": True, "mode": "replay"}, "replay_of": baseline.name, "stage": "reasoning",
                "stage_versions": {}, "baseline_stage_versions": {}, "test_cases": tests, "candidates": described}
    write_json(folder / "run.json", manifest)
    if tests:
        echo(f"{tests} test cases included.")
    total = len(cases) * len(pairs) * repeat
    done = 0
    baseline_versions = {}
    with open(folder / "results.jsonl", "a", encoding="utf-8") as results, open(folder / "stage-measures.jsonl", "a", encoding="utf-8") as measures_file:
        for (variant, candidate, name), entry in zip(pairs, described):
            fmt = candidate_format(entries[variant])
            for run_index in range(repeat):
                for case in cases:
                    done += 1
                    if (variant, case.id, run_index) not in found:
                        continue
                    line, measures, version = reasoning_case(corpus, folder, chain, run_id, variant, candidate, name, entry, fmt, case, run_index, base_url,
                                                             candidate_sampling(candidate, config.get("sampling")), timeout, candidate_sampling_of(candidate, config), servers)
                    if version:
                        baseline_versions.setdefault("reasoning", version)
                        baseline_versions.setdefault("final", version)
                    results.write(json.dumps(line) + "\n")
                    results.flush()
                    measures_file.write(json.dumps({"run_id": run_id, "candidate": name, "run_index": run_index, "case_id": case.id, "measures": measures}) + "\n")
                    measures_file.flush()
                    echo(f"[{done}/{total}] {line['status']}" if private else f"[{done}/{total}] {name} {case.id} {line['status']}")
    manifest["stage_versions"] = {stage: EXTRACTION_VERSION for stage in REASONING_STAGES}
    manifest["baseline_stage_versions"] = baseline_versions
    manifest["finished_at"] = utc()
    write_json(folder / "run.json", manifest)
    from .report import rebuild
    rebuild(corpus, folder)
    echo(f"Replay run {run_id} of run {baseline.name} (stage reasoning) finished.")
    return folder


def reasoning_case(corpus, folder, chain, run_id, variant, candidate, name, entry, fmt, case, run_index, base_url, sampling, timeout, sampled, servers=None):
    """One pair x case x repeat: (result line, measures, the baseline's extraction version). A case that cannot be sent is `not_scored` with the reason (a stage that
    could not be made, never a guess); an exception is one `error` line with the class name only. `sampling` is what the candidate's requests send and `sampled` what its
    stage index records (its temperature and thinking setting included, FR-07, FR-08); `servers` is the replay's `(lmstudio URLs, openai URLs)`, so that LM Studio that cannot
    be emptied before a request to an `openai` server makes the case `load_fail` (FR-05, FR-19)."""
    found = chain.first_index(variant, case.id, run_index)
    base = found[1] if found else None
    held = {"vision": (base.identity.model_dump(mode="json")["vision"] if base else None) or (entry["identity"] or {}).get("vision") or {}, "reasoning": entry["identity"]["reasoning"]}
    one = stage_seed.ReasonedCase(folder, name, variant, case, run_index, chain=chain, base=base, identity=held, sampling=sampled, fmt=fmt)
    status, record, details, unscored = "not_scored", None, {}, None
    try:
        seed = reasoning_check(chain, variant, case, run_index, entry)
        stage_seed.check_original(case)  # FR-09, E3: the original is copied into a temporary workspace; one that is gone is `missing: original_absent`, with no request.
        status, record, details, _ = run_case(case, {"name": name, "vision": "", "reasoning": candidate["reasoning"],
                                                     **{key: candidate[key] for key in REPLAY_KEYS if key in candidate}}, base_url, timeout, sampling, one, False, seed, servers)
    except stage_seed.Unscored as exc:
        unscored = exc
    except stage_seed.SeedRefused:  # The app no longer accepts the saved reading.
        unscored = stage_seed.Incompatible()
    except GuardError:
        raise
    except Exception as exc:  # noqa: BLE001 - one broken case never stops a replay; the class alone is reported
        status, record, details = "error", None, {"error": type(exc).__name__}
    if unscored is not None:
        one.not_made(unscored.reason)
    elif status == "error":
        one.not_made("not_produced")
    one.finish("not_scored" if unscored is not None else status, record)
    grades = grade_case(case, case.answers(), record, details) if unscored is None and status in ("ok", "split") else None
    line = {"run_id": run_id, "candidate": name, "reading_format": fmt, "prompt_version": entry.get("prompt_version"), "run_index": run_index, "case_id": case.id,
            "donor": case.info.donor, "split": case.info.split, "document_type": case.info.document_type, "source_kind": case.info.source_kind, "pages": case.info.pages,
            "tags": list(case.info.tags), "status": "not_scored" if unscored is not None else status,
            "type_correct": details.get("predicted_type") == case.info.document_type if "predicted_type" in details else None, "grades": grades, "details": details}
    if unscored is not None:
        measures = {"not_comparable": unscored.reason, "at": unscored.at}
    elif status == "error":
        measures = {"not_comparable": "error", "at": "reasoning"}
    else:
        measures = reasoning_measures(case, folder, name, run_index, line)
    return line, measures, (base.versions.extraction if base else None)


def reasoning_measures(case, folder, name, run_index, line):
    """The measure groups of the stages this replay recomputed: the final result's and the outcome's, over the case's own artifacts. Nothing is a guess."""
    try:
        with tempfile.TemporaryDirectory(prefix="hm-replay-view-") as temporary:
            view = Chain(folder).resolve(name, case.id, run_index, Path(temporary) / "case")
            raw = case_measures(case, view, line) if view else {}
    except Exception:  # noqa: BLE001 - measuring never changes a result
        raw = {}
    return {key: raw[key] for key in ("final", "outcome") if key in raw}


def described_pair(base_manifest, entry, variant, candidate, name, config, base_url):
    """The replay's `run.json` entry of one (baseline variant, candidate) pair (FR-19): the baseline entry's keys that still hold, and what the replay sent: the candidate's own
    keys under their names, `roles` (the vision role the baseline recorded, the reasoning role the candidate's server), `sampling` (the candidate's effective one) and the
    reasoning model's identity on its own server. A baseline written before this feature has no `roles`: its vision ran on its `base_url` with `lmstudio`."""
    held = {key: value for key, value in entry.items() if key not in ("identity", "name", "reasoning", "baseline_variant", "roles", "sampling", *REPLAY_KEYS)}
    roles = {}
    if entry.get("vision"):
        roles["vision"] = (entry.get("roles") or {}).get("vision") or {"url": tidy(base_manifest.get("base_url") or ""), "provider": "lmstudio", "thinking": None}
    roles["reasoning"] = roles_entry(candidate, base_url)["reasoning"]
    return {**held, "name": name, "reasoning": candidate["reasoning"], "baseline_variant": variant, **{key: candidate[key] for key in REPLAY_KEYS if key in candidate},
            "roles": roles, "sampling": candidate_run_sampling(candidate, config),
            "identity": {"vision": (entry.get("identity") or {}).get("vision") or {},
                         "reasoning": server_identity(*role_server(candidate, "reasoning", base_url), candidate["reasoning"])}}


def reasoning_dry(corpus, baseline, chain, found, cases, entries, repeat, tests, pairs, config, echo):
    """The reasoning dry run (FR-28, FR-33): the handoff of every case is recomputed in memory (nothing is written, nothing is sent) to count what is missing and
    incompatible; the calls it would make are one reasoning call for each case that would be sent (a correction turn or a rescue is not predicted)."""
    counts = {"missing": 0, "incompatible": 0, "sent": 0}
    variants = list(dict.fromkeys(variant for variant, _, _ in pairs))
    for variant in variants:  # The handoff is the case's, not the candidate's: each variant x case x repeat is checked once.
        for run_index in range(repeat):
            for case in cases:
                if (variant, case.id, run_index) not in found:
                    continue
                try:
                    reasoning_check(chain, variant, case, run_index, entries[variant])
                    stage_seed.check_original(case)
                    counts["sent"] += len(config["candidates"])
                except stage_seed.Incompatible:
                    counts["incompatible"] += 1
                except stage_seed.Unscored:
                    counts["missing"] += 1
    units, size = estimate(corpus, capture_counts(REASONING_STAGES, len(pairs), cases, repeat))
    echo(f"Dry run of a reasoning replay of run {baseline.name}: {len(cases)} cases x {len(variants)} variants x {repeat} repeats x {len(config['candidates'])} candidates.")
    if tests:
        echo(f"{tests} test cases included.")
    echo(f"  stages to recompute: {', '.join(REASONING_STAGES)}")
    echo(f"  artifacts missing: {counts['missing']}, incompatible: {counts['incompatible']}, not applicable: 0")
    echo(f"  artifact units: {units} (variants x cases x repeats x pages x {len(REASONING_STAGES)} stages), estimated size "
         + ("unknown (no earlier run to measure)" if size is None else f"{size} bytes"))
    echo(f"  model calls: 0 vision calls, {counts['sent']} reasoning calls (cases sent x repeats x candidates x variants; one attempt each, a correction turn or a rescue is not predicted)")
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m evals.replay", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--run", required=True, help="The baseline run: its folder under <corpus>/results, or its run id.")
    parser.add_argument("--stage", required=True, choices=STAGES)
    parser.add_argument("--config", help="A reasoning replay's models.toml: its candidates name the reasoning models to run (a vision model is never called).")
    parser.add_argument("--split", choices=("test", "dev", "all"), default="all")
    parser.add_argument("--case", action="append", dest="cases")
    parser.add_argument("--private", action="store_true", help="Acknowledge that this corpus holds donated documents and that the replay writes their contents under results/.")
    parser.add_argument("--dry-run", action="store_true", help="Run every check, recompute in memory, print what would happen, and write nothing.")
    args = parser.parse_args(argv)
    try:
        corpus = Corpus(args.corpus)
        config = load_config(args.config, reasoning_only=True) if args.config else None
        folder = replay(corpus, args.run, args.stage, config, split=args.split, case_ids=args.cases, private=args.private, dry_run=args.dry_run)
    except (ValueError, OSError, GuardError) as exc:
        print(f"error: {exc if marked(args.corpus) else private_message(exc)}", file=sys.stderr)  # A donated corpus: a fixed message, never a path or case id (FR-31).
        return 1
    if folder is None:
        return 0
    if not corpus.synthetic:  # Counts, stage names, reasons and run ids only on a donated corpus (FR-31).
        print(f"Done. Replay run {folder.name}.")
        return 0
    print(f"Done. Report: {folder / 'report.md'}\nShareable summary (counts only): {folder / 'summary.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
