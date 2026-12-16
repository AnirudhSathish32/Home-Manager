"""Run the per-task evals: every chosen task's synthetic cases through the app's own task function, for every candidate.

  python -m evals.tasks --config evals\\models.toml [--tasks describe,payees] [--repeat 3] [--out .runtime\\eval-tasks]
                        [--limit N] [--dry-run] [--compare-schema] [--formats v7-lines,spans] [--judge MODEL [--allow-self-judge]]

Inference only on this computer (evals/guard.py). The cases are made up, so results keep each model answer's parsed
output for the opt-in judge (evals/judge.py). Results go to <out>/<run_id>/: run.json, results.jsonl and report.md.
"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import secrets
import sys
import time

from home_manager.core.jobs import Work
from home_manager.documents.reasoning import ReasoningConfig
from home_manager.documents.reviewer import ReviewerConfig
from home_manager.models.decisions import DecisionConfig
from home_manager.models.model_client import check_connection, recording
from home_manager.models.vision import VisionConfig

from ..corpus import write_json
from ..decision import rules as decision_rules
from ..graders import failure_kind
from ..guard import GuardError, check_server, install_network_guard
from ..run import (
    attempt_counts,
    budget_retried,
    candidate_format,
    candidate_prompt_version,
    candidate_run_sampling,
    candidate_sampling,
    check_formats,
    completion_tokens,
    effective_sampling,
    check_names,
    format_variants,
    git_revision,
    identity,
    load_config,
    load_models,
    schema_variants,
    utc,
    VARIANT_FORMATS,
)
from ..servers import ROLES, case_scope, check_servers, lmstudio_servers, netloc, openai_servers, own_format, role_server, role_url, roles_entry, server_lines
from ..servers import identity as server_identity
from . import TASKS

RUN_FORMAT = "home-manager-eval-tasks/1"
DEFAULT_OUT = Path(".runtime") / "eval-tasks"
ANSWER_FAILURES = ("parse_fail", "schema_fail", "validator_fail", "truncated")


def task_config(module, candidate, base_url, sampling):
    """The task's model config: a vision or reasoning model on its own role server (`role_url`, default the run's `[server] base_url`), a decision model on its `decision_url`."""
    if module.ROLE == "decision":  # Reads probabilities, so sampling overrides don't apply.
        return DecisionConfig(provider=candidate["decision_provider"], base_url=candidate["decision_url"], model=candidate["decision"])
    model, sampling, url = candidate[module.ROLE], candidate_sampling(candidate, sampling), role_url(candidate, module.ROLE, base_url)
    if module.ROLE == "vision":
        return VisionConfig(base_url=url, model=model, **sampling)
    if getattr(module, "REVIEWER", False):
        return ReviewerConfig(base_url=url, model=model, provider="chat", **sampling)
    return ReasoningConfig(base_url=url, model=model, **sampling)


def load_fail_fields(error):
    """The result-line fields of a case that was never sent because its models could not be loaded or LM Studio could not be emptied."""
    return {"status": "load_fail", "failure": "load_fail", "error": error, "output": None, "grades": {"passed": False, "score": 0.0, "checks": {}},
            "attempts": attempt_counts([]), "tokens": completion_tokens([]), "budget_retry": False, "first_try_valid": None, "latency_s": 0.0}


def run_one(module, case, config, candidate=None, servers=None):
    """One case once. Returns the result-line fields: status, failure, output, grades, attempts, tokens, budget_retry, first_try_valid, latency.
    The case runs in `servers.case_scope` (docs/evals.md "Model servers"): a candidate that names a reading format reads under it (docs/evals.md "Reading formats"),
    its thinking setting is sent, and before a request to an `openai` server every LM Studio server of the run is emptied. `servers` is `(lmstudio URLs, openai URLs)` of the
    whole run, none when unset. LM Studio that cannot be emptied makes the case `load_fail`, which names that server and no case."""
    attempts, work = [], Work.detached()
    status, failure, error, output = "ok", None, None, None
    started = time.monotonic()
    lmstudio, openai = servers or ((), ())
    with recording(attempts.append), case_scope(candidate or {}, lmstudio, openai) as emptying, work.attribute(module.NAME, case["id"], module.VERSION):
        try:
            output = module.run(case, config, work)
        except GuardError:
            raise
        except (ValueError, OSError) as exc:
            status, error = "failed", str(exc)
            failure = failure_kind(error, attempts)
        except Exception as exc:  # A broken case is reported, never stops the run.
            status, error, failure = "error", type(exc).__name__, "other"
    if emptying.failure:
        return load_fail_fields(emptying.failure[:300])
    latency = round(time.monotonic() - started, 2)
    grades = module.grade(case, output) if status == "ok" else {"passed": False, "score": 0.0, "checks": {}}
    if getattr(module, "MULTI_STEP", False):
        first_try = None  # An agent loop's later steps carry earlier answers by design.
    elif status == "ok":
        first_try = not any(attempt["follow_up"] for attempt in attempts)
    else:
        first_try = False if failure in ANSWER_FAILURES else None
    return {"status": status, "failure": failure, "error": (error or "")[:300] or None, "output": output, "grades": grades,
            "attempts": attempt_counts(attempts), "tokens": completion_tokens(attempts), "budget_retry": budget_retried(attempts),
            "first_try_valid": first_try, "latency_s": latency}


def run_tasks(config, tasks=None, repeat=1, out=DEFAULT_OUT, network_guard=True, probe=True, echo=print, dry_run=False,
              judge=None, allow_self_judge=False, case_limit=None, compare_schema=False, formats=None):
    """Run the chosen tasks (all by default) for every candidate, once per reading format when formats are named. Returns the run folder,
    or None for a dry run. With formats, the default tasks are the vision tasks, and a task that reads no image is refused."""
    formats = check_formats(formats)  # Before the guard and any model call.
    own_formats = {candidate["name"] for candidate in config["candidates"] if "reading_format" in candidate}  # Set in the config, not by --formats.
    config = {**config, "candidates": format_variants(config["candidates"], formats)}
    check_names(config["candidates"])  # Before the guard: an own-format candidate named like another's variant.
    if compare_schema:
        config = {**config, "candidates": schema_variants(config["candidates"])}
    if network_guard:
        install_network_guard()
    if not 1 <= repeat <= 10:
        raise ValueError("Repeat each case 1 to 10 times.")
    candidates = config["candidates"]
    # By default, every task each candidate has models for: the decisions task only when every candidate names a decision model.
    names = list(tasks or [name for name in TASKS if all(candidate.get(TASKS[name].ROLE) for candidate in candidates)
                           and (not formats or TASKS[name].ROLE == "vision")])
    unknown = [name for name in names if name not in TASKS]
    if unknown:
        raise ValueError("Unknown tasks: " + ", ".join(unknown) + ". Choose from: " + ", ".join(TASKS) + ".")
    unread = [name for name in names if formats and TASKS[name].ROLE != "vision"]
    if unread:
        raise ValueError("--formats changes how images are read, so it applies to the vision tasks only (" +
                         ", ".join(name for name in TASKS if TASKS[name].ROLE == "vision") + "). These read no image: " + ", ".join(unread) + ".")
    if not names:
        raise ValueError("No task fits every candidate's models. Name the tasks with --tasks.")
    roles = {TASKS[name].ROLE for name in names}
    missing = [f"{candidate['name']} ({role})" for candidate in candidates for role in sorted(roles) if not candidate.get(role)]
    if missing:
        raise ValueError("These candidates have no model for a chosen task's role: " + ", ".join(missing) + ".")
    # Every role server, `[server] base_url` (with the judge's model) and each called decision URL goes through the guard, and each vision and reasoning model of a chosen task is
    # checked listed on its own role server (FR-02). The roles no chosen task uses are left out, as they always were; a decision model on another server is only checked, as it was.
    if judge:
        own = {candidate[role] for candidate in config["candidates"] for role in ROLES}
        if judge in own and not allow_self_judge:
            raise ValueError(f"The judge {judge} is also a candidate's model, and a model favours its own answers. "
                             "Choose another judge, or pass --allow-self-judge to mark its scores as self-judged.")
    called = [{**candidate, **{role: "" for role in ROLES if role not in roles}} for candidate in candidates]
    decision_urls = [candidate["decision_url"] for candidate in candidates] if "decision" in roles else []
    # What each candidate loads before its cases: as before this feature, both its models of a role on `[server] base_url` (LM Studio), a task that does not use one included. Those
    # models are guarded and checked listed like a chosen role's (FR-02), so they go to `check_servers` too. A role no chosen task uses that is on its own server or provider is
    # left out of both, so a server no chosen task calls is never contacted (docs/evals.md "Model servers").
    def unchecked(candidate, role):
        """True for a role no chosen task uses that is on its own server or provider, which nothing guards and nothing loads."""
        url, provider = role_server(candidate, role, config["base_url"])
        return role not in roles and (provider != "lmstudio" or netloc(url) != netloc(config["base_url"]))

    loadable = [{**candidate, **{role: "" for role in ROLES if unchecked(candidate, role)}} for candidate in candidates]
    base_url = check_servers(config, loadable, judge or "", decision_urls, probe=probe, check=check_server)
    for candidate in candidates:
        if "decision" in roles:
            check_server(candidate["decision_url"], [candidate["decision"]], probe=False)  # A role alias is no model ID, wherever it is asked for.
    for candidate in candidates:  # A decision model on `[server] base_url` is listed there, as every model of `[server] base_url` was.
        if "decision" in roles and candidate["decision_provider"] == "lmstudio" and candidate["decision_url"] == config["base_url"]:
            state = check_connection(VisionConfig(base_url=base_url, model=candidate["decision"]))
            if not state["model_listed"]:
                raise ValueError(f"[server] base_url server {base_url}: {candidate['decision']}: {state['problem']}")
    datasets = {name: TASKS[name].cases()[:case_limit] for name in names}
    sampling = config.get("sampling") or {}
    total = sum(len(cases) for cases in datasets.values()) * len(config["candidates"]) * repeat
    if dry_run:
        echo(f"Dry run: {', '.join(f'{name} ({len(cases)})' for name, cases in datasets.items())} x {len(config['candidates'])} candidates "
             f"x {repeat} repeats = {total} cases. Server {base_url}; every model is listed.")
        for name in formats:
            mine = sum(candidate.get("reading_format") == name and not own_format(candidate, own_formats) for candidate in config["candidates"])
            count = sum(len(cases) for cases in datasets.values()) * mine * repeat
            echo(f"  {name}: " + " + ".join(f"{len(cases)} {task} cases" for task, cases in datasets.items())
                 + f" x {mine} candidate{'s' if mine != 1 else ''} x {repeat} repeat{'s' if repeat != 1 else ''} = {count} cases, at least {count} vision calls")
        # After every existing line (FR-18). A decision model's server counts only when a chosen task calls it.
        for line in server_lines(config, candidates, base_url, own_formats, calls_decisions="decision" in roles, compare_schema=compare_schema):
            echo(line)
        return None
    # Microseconds, so runs started in the same second still sort in order for the regression diff.
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + "-" + secrets.token_hex(3)
    folder = Path(out).resolve() / run_id
    folder.mkdir(parents=True)
    manifest = {"format": RUN_FORMAT, "run_id": run_id, "started_at": utc(), "finished_at": None, "repeat": repeat, "git": git_revision(),
                "base_url": base_url, "sampling": effective_sampling(sampling), "formats": formats, "decision": config.get("decision") or decision_rules(None),
                "tasks": {name: {"version": TASKS[name].VERSION, "role": TASKS[name].ROLE, "cases": len(datasets[name]),
                                 "prompt_version": getattr(TASKS[name], "PROMPT_VERSION", None), "rubric": getattr(TASKS[name], "RUBRIC", None)}
                          for name in names},
                "candidates": [{**candidate, **({"prompt_version": candidate_prompt_version(candidate)} if candidate.get("vision") else {}),
                                "roles": roles_entry(candidate, base_url), "sampling": candidate_run_sampling(candidate, config),
                                "identity": {role: identity(candidate["decision_url"], candidate[role]) if role == "decision"
                                             else server_identity(*role_server(candidate, role, base_url), candidate[role]) for role in sorted(roles)}}
                               for candidate in config["candidates"]]}
    write_json(folder / "run.json", manifest)
    done = 0
    # The LM Studio servers of the run, emptied before a request to an `openai` server: `[server] base_url`, the role servers of the chosen roles and the decision URLs a chosen task calls.
    lmstudio = lmstudio_servers({**config, "base_url": base_url}, called, calls_decisions="decision" in roles)
    openai = openai_servers(called)
    with open(folder / "results.jsonl", "a", encoding="utf-8") as results:
        for candidate, loading in zip(config["candidates"], loadable):
            load_error = load_models(loading, base_url)
            for name in names:
                module = TASKS[name]
                task_settings = task_config(module, candidate, base_url, sampling)
                for index in range(repeat):
                    for case in datasets[name]:
                        done += 1
                        if load_error:
                            fields = load_fail_fields(load_error)
                        else:
                            fields = run_one(module, case, task_settings, candidate, (lmstudio, openai))
                        labels = {"reading_format": candidate_format(candidate), "prompt_version": candidate_prompt_version(candidate)} \
                            if module.ROLE == "vision" else {}
                        line = {"run_id": run_id, "candidate": candidate["name"], "model": candidate[module.ROLE], "task": name,
                                "case_id": case["id"], "run_index": index, "tags": case["tags"], **labels, **fields}
                        results.write(json.dumps(line, default=str) + "\n")
                        results.flush()
                        echo(f"[{done}/{total}] {candidate['name']} {name} {case['id']} {fields['status']}"
                             f"{'' if fields['status'] != 'ok' else ' pass' if fields['grades']['passed'] else ' fail'}")
    manifest["finished_at"] = utc()
    write_json(folder / "run.json", manifest)
    if judge:
        from ..judge import judge_run
        judge_run(folder, judge, base_url, sampling, allow_self_judge=allow_self_judge, echo=echo)
    from .report import rebuild
    rebuild(folder)
    return folder


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m evals.tasks", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default=str(Path(__file__).resolve().parents[1] / "models.toml"))
    parser.add_argument("--tasks", help="Comma-separated task names (default: all): " + ", ".join(TASKS))
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--judge", help="A model ID to score the rubric tasks after the run (opt-in).")
    parser.add_argument("--allow-self-judge", action="store_true")
    parser.add_argument("--limit", type=int, help="Only the first N cases of each task, for a quick check. Too few to choose a model.")
    parser.add_argument("--compare-schema", action="store_true", help="Also run each candidate with the JSON schema only in the prompt.")
    parser.add_argument("--formats", help="Comma-separated reading formats (vision tasks only): each candidate runs once per format, as "
                        "<candidate>@<format>. Known: " + ", ".join(VARIANT_FORMATS) + " (spotting is set per candidate). Compared, never ranked.")
    args = parser.parse_args(argv)
    try:
        folder = run_tasks(load_config(args.config), args.tasks.split(",") if args.tasks else None, args.repeat, args.out,
                           dry_run=args.dry_run, judge=args.judge, allow_self_judge=args.allow_self_judge, case_limit=args.limit,
                           compare_schema=args.compare_schema, formats=args.formats.split(",") if args.formats is not None else None)
    except (ValueError, OSError, GuardError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if folder is not None:
        print(f"Done. Report: {folder / 'report.md'}")
    return 0
