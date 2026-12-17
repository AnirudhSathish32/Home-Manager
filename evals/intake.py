"""Taking donations into the corpus. Run by the collector only, in their own terminal.

  python -m evals.intake init CORPUS
  python -m evals.intake add CORPUS BUNDLE.zip [--donor d07] [--test-share 0.5]
  python -m evals.intake list CORPUS [--status pending]
  python -m evals.intake admit CORPUS CASE_ID      after checking the donor's answers against the original yourself
  python -m evals.intake drop CORPUS CASE_ID [--reason TEXT]
  python -m evals.intake tuned CORPUS CASE_ID      you looked at this case to change a prompt: it moves to dev
  python -m evals.intake withdraw CORPUS DONOR     deletes the donor's cases and their rows in every result

Answers are fixed by editing answers.json by hand before admitting; `admit` validates it again.
"""

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path, PurePosixPath
import random
import re
import shutil
import sys
import zipfile

from home_manager.core.answers import Answers

from .corpus import CASE_ID, DONOR_ID, LEFT_OUT_REASONS, REPLY_FILE, CaseInfo, Corpus, DonatedReplyInfo, RawRepliesInfo, write_json
from .stages.paths import check_placement

BUNDLE_FORMAT = "home-manager-donation/1"
SYNTHETIC_DONOR = "synthetic"  # The donor of every case of the synthetic corpus (evals/synthetic.py); never a real donor.
MAX_MEMBER_BYTES = 64 * 1024**2
MAX_BUNDLE_BYTES = 2 * 1024**3
MAX_REPLY_BYTES = 1024**2  # The app keeps no reply over this (reading_stages.RAW_REPLY_LIMIT), so a donated one is never larger.
REPLY_MEMBER = re.compile(r"cases/[0-9a-f]{16}/raw-replies/" + REPLY_FILE.pattern)
PROMPT_VERSION = re.compile(r"[A-Za-z0-9._-]{1,64}")
ROTATIONS = (0, 90, 180, 270)
REPLY_KEYS = {"file", "page", "region", "attempt", "prompt_version", "bytes"}
ORIGINAL_SUFFIXES = {"png", "jpg", "pdf"}
SIGNATURES = {"png": b"\x89PNG\r\n\x1a\n", "jpg": b"\xff\xd8\xff", "pdf": b"%PDF-"}


def stamp():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_member(bundle, name):
    info = bundle.getinfo(name)
    if info.file_size > MAX_MEMBER_BYTES:
        raise ValueError(f"{name} is larger than the limit for one file.")
    return bundle.read(info)


def refuse(case_id, rule):
    """A bundle refusal naming the case and the rule broken; never a reply's text or a file name from the bundle."""
    raise ValueError(f"Case {case_id}: {rule}; the donation file was not taken in.")


def whole(value):
    """An int that is not a bool."""
    return type(value) is int


def reply_folder(case_id):
    return f"cases/{case_id}/raw-replies/"


def under_replies(name, case_id):
    return name.startswith(reply_folder(case_id)) and not name.endswith("/")


def checked_shape(case, case_id, redacted, names):
    """Rules (a) and (b) of a case's `raw_replies`: a redacted case holds none, and the entry has exactly the keys of its status. Returns its parsed entry, or None when the
    bundle predates donated replies (the key is absent)."""
    entry = case.get("raw_replies")
    if redacted and ((isinstance(entry, dict) and entry.get("status") == "included") or any(under_replies(name, case_id) for name in names)):
        refuse(case_id, "redacted case with replies")
    if "raw_replies" not in case:
        return None
    malformed = "malformed reply list"
    if not isinstance(entry, dict):
        refuse(case_id, malformed)
    if entry.get("status") == "left_out":
        if set(entry) != {"status", "reason"} or entry["reason"] not in LEFT_OUT_REASONS:
            refuse(case_id, malformed)
        return entry
    if entry.get("status") != "included" or set(entry) != {"status", "clockwise_rotation", "replies"}:
        refuse(case_id, malformed)
    if not whole(entry["clockwise_rotation"]) or entry["clockwise_rotation"] not in ROTATIONS or not isinstance(entry["replies"], list) or not entry["replies"]:
        refuse(case_id, malformed)
    for reply in entry["replies"]:
        if not isinstance(reply, dict) or set(reply) != REPLY_KEYS:
            refuse(case_id, malformed)
        if (not isinstance(reply["file"], str) or not whole(reply["page"]) or not whole(reply["bytes"]) or reply["attempt"] not in ("main", "rescue")
                or not (reply["region"] is None or (whole(reply["region"]) and reply["region"] >= 1))
                or not isinstance(reply["prompt_version"], str) or not PROMPT_VERSION.fullmatch(reply["prompt_version"])):
            refuse(case_id, malformed)
    return entry


def checked_member_names(names, case_ids):
    """Rule (c): every member that lies in a raw-replies folder has exactly the layout the app writes. Returns the reply members."""
    members = []
    for name in sorted(names):
        parts = PurePosixPath(name).parts
        if "raw-replies" not in parts or name.endswith("/"):
            continue
        if not REPLY_MEMBER.fullmatch(name):
            owner = parts[1] if len(parts) > 1 and parts[0] == "cases" and CASE_ID.fullmatch(parts[1]) else None
            raise ValueError(f"Case {owner}: name; the donation file was not taken in." if owner else "The bundle holds a reply file with a bad name; the donation file was not taken in.")
        members.append(name)
    return members


def checked_replies(bundle, names, case_id, pages, entry, listed):
    """Rule (d), step by step for each listed reply (first failure refuses). Returns the replies to write, [(bare name, bytes)], and adds each listed member to `listed`."""
    found = []
    seen = set()
    for reply in entry["replies"]:
        file, page, region, attempt = reply["file"], reply["page"], reply["region"], reply["attempt"]
        if not file.startswith(reply_folder(case_id)):
            refuse(case_id, "name")
        if not 1 <= page <= pages:
            refuse(case_id, "page out of range")
        if reply["bytes"] > MAX_REPLY_BYTES:
            refuse(case_id, "too large")
        if file != f"{reply_folder(case_id)}page-{page}" + (f"-region-{region}" if region is not None else "") + f"-{attempt}.txt":
            refuse(case_id, "name / entry mismatch")
        if (page, region) in seen:
            refuse(case_id, "duplicate page")
        seen.add((page, region))
        if file not in names:
            refuse(case_id, "listed file absent")
        size = bundle.getinfo(file).file_size
        if size > MAX_REPLY_BYTES:
            refuse(case_id, "too large")
        if size != reply["bytes"]:
            refuse(case_id, "size mismatch")
        data = read_member(bundle, file)
        if len(data) != reply["bytes"]:
            refuse(case_id, "size mismatch")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            refuse(case_id, "not UTF-8")
        listed.add(file)
        found.append((file.rsplit("/", 1)[1], data))
    return found


def raw_replies_info(entry, found):
    """The case.json record of a case's donated replies, without their text (G-3: a case without replies keeps the reason the donor's file gave, null for an older file)."""
    if entry is None or entry["status"] == "left_out":
        return RawRepliesInfo(status="none", reason=None if entry is None else entry["reason"])
    replies = [DonatedReplyInfo(**{**reply, "file": name}) for reply, (name, _) in zip(entry["replies"], found)]
    return RawRepliesInfo(status="included", clockwise_rotation=entry["clockwise_rotation"], replies=replies)


def add(corpus, bundle_path, donor=None, test_share=0.5, rng=None):
    """Unpack one donation bundle as pending cases. Returns the new case IDs."""
    rng = rng or random.SystemRandom()
    if not 0 <= test_share <= 1:
        raise ValueError("The test share is between 0 and 1.")
    manifest = corpus.manifest()
    if corpus.synthetic:
        raise ValueError("This is the synthetic corpus; donations go into their own corpus.")
    with zipfile.ZipFile(bundle_path) as bundle:
        names = set(bundle.namelist())
        if sum(info.file_size for info in bundle.infolist()) > MAX_BUNDLE_BYTES:
            raise ValueError("The bundle is larger than the limit.")
        for name in names:  # Only the bundle's own layout; never a path that leaves the folder.
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or "\\" in name:
                raise ValueError("The bundle holds an unsafe path; it was not taken in.")
        donation = json.loads(read_member(bundle, "manifest.json"))
        if donation.get("format") != BUNDLE_FORMAT:
            raise ValueError("This is not a Home Manager donation file.")
        bundle_id = donation["bundle_id"]
        if bundle_id in manifest["bundles"]:
            raise ValueError("This donation file was already taken in.")
        donor = donor or donation.get("donor")
        if not donor or not DONOR_ID.fullmatch(donor):
            raise ValueError("Give the donor's ID with --donor (lowercase letters, digits and dashes, at most 16 characters).")
        if donor == SYNTHETIC_DONOR:
            raise ValueError("The donor ID synthetic is the synthetic corpus's own; give the donor another ID.")
        if donor in manifest.get("withdrawn", []):
            raise ValueError(f"Donor {donor} withdrew; their documents are not taken in again.")
        if donor in (manifest.get("pending_withdrawals") or {}):
            raise ValueError(f"Donor {donor} has a withdrawal pending; finish it with `python -m evals.intake withdraw` before taking in anything from them.")
        staged = []
        entries = {}
        for case in donation["cases"]:
            case_id = case["case_id"]
            suffix = PurePosixPath(case["original"]).suffix.lstrip(".")
            if not CASE_ID.fullmatch(case_id) or suffix not in ORIGINAL_SUFFIXES or case["original"] != f"cases/{case_id}/original.{suffix}":
                raise ValueError("The bundle lists a case it does not hold.")
            if case_id in entries:  # Two entries of one case would leave one of them unchecked below: refused before anything is indexed or written.
                refuse(case_id, "duplicate case")
            original = read_member(bundle, case["original"])
            if not original.startswith(SIGNATURES[suffix]):
                raise ValueError(f"Case {case_id}'s original is not a {suffix.upper()} file.")
            answers = Answers.model_validate_json(read_member(bundle, f"cases/{case_id}/answers.json"))
            if answers.document_type != case["document_type"]:
                raise ValueError(f"Case {case_id}'s answers are for another document type.")
            proposal = read_member(bundle, f"cases/{case_id}/proposal.json") if f"cases/{case_id}/proposal.json" in names else None
            entries[case_id] = checked_shape(case, case_id, bool(case["redacted"]), names)
            info = CaseInfo(case_id=case_id, donor=donor, bundle_id=bundle_id, document_type=case["document_type"], source_kind=case["source_kind"],
                            answers_from=case.get("answers_from", "check"), pages=int(case["pages"]), redacted=bool(case["redacted"]), home_currency=case.get("home_currency"),
                            extraction_version=case.get("extraction_version"), split="test" if rng.random() < test_share else "dev", added_at=stamp())
            staged.append((info, suffix, original, answers, proposal))
        members = checked_member_names(names, set(entries))
        listed, replies = set(), {}
        for info, *_ in staged:
            entry = entries[info.case_id]
            replies[info.case_id] = checked_replies(bundle, names, info.case_id, info.pages, entry, listed) if entry is not None and entry["status"] == "included" else []
        for name in members:
            if name not in listed:
                refuse(PurePosixPath(name).parts[1], "unlisted reply")
        for info, *_ in staged:
            info.raw_replies = raw_replies_info(entries[info.case_id], replies[info.case_id])
    for info, *_ in staged:  # Every destination is checked before the first write: a refused bundle leaves the corpus as it was.
        if os.path.lexists(corpus.case_folder(donor, info.case_id)):  # lexists: a dangling symlink there is an entry too, and mkdir below would fail on it.
            raise ValueError(f"Case {info.case_id} is already in the corpus.")
    created = []
    for info, suffix, original, answers, proposal in staged:
        folder = corpus.case_folder(donor, info.case_id)
        folder.mkdir(parents=True)
        (folder / f"original.{suffix}").write_bytes(original)
        (folder / "answers.json").write_text(answers.model_dump_json(indent=2) + "\n", encoding="utf-8")
        if proposal is not None:
            (folder / "proposal.json").write_bytes(proposal)
        if info.raw_replies.status == "included":
            (folder / "raw-replies").mkdir()
            for name, data in replies[info.case_id]:
                (folder / "raw-replies" / name).write_bytes(data)
        write_json(folder / "case.json", info.model_dump())
        created.append(info.case_id)
    manifest["bundles"].append(bundle_id)
    corpus.save_manifest(manifest)
    return created


def admit(corpus, case_id):
    case = corpus.case(case_id)
    case.answers()  # Hand edits must still be valid answers.
    case.info.status = "admitted"
    case.save()
    return case


def drop(corpus, case_id, reason=""):
    case = corpus.case(case_id)
    case.info.status, case.info.notes = "dropped", reason[:500]
    case.save()
    return case


def tuned(corpus, case_id):
    """A case someone looked at to change a prompt is a dev case from then on."""
    case = corpus.case(case_id)
    case.info.used_for_tuning, case.info.split = True, "dev"
    case.save()
    return case


def now():
    """The clock the withdrawal guard reads: aware UTC, so a test can set it (docs/evals.md "Stage capture and replay")."""
    return datetime.now(timezone.utc)


RUN_WAIT = timedelta(hours=1)  # An unfinished run younger than this may still be writing; an older one is treated as abandoned (FR-32).


def started(manifest):
    """When a run began, as aware UTC; None when run.json holds nothing readable there."""
    text = manifest.get("started_at")
    if not isinstance(text, str):
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def refuse_recent_runs(corpus):
    """FR-32: withdrawal waits while a run that has not finished began less than an hour ago (one that cannot be dated counts as recent)."""
    for run in corpus.results():
        manifest = json.loads((run / "run.json").read_text(encoding="utf-8"))
        if manifest.get("finished_at") is not None:
            continue
        began = started(manifest)
        if began is None or now() - began < RUN_WAIT:
            raise ValueError("A run in this corpus has not finished and began less than an hour ago. Let it finish, or stop it and wait an hour, then run withdraw again. Nothing was deleted.")


def inside(root, path):
    """True when `path` really lies below `root` (resolved paths)."""
    return os.path.normcase(os.path.realpath(path)).startswith(os.path.normcase(os.path.realpath(root)) + os.sep)


def remove(root, path):
    """Delete a folder below `root`. A link is unlinked and never followed; a path that really lies outside `root` is left alone."""
    if path.is_symlink():
        path.unlink()
    elif inside(root, path):
        shutil.rmtree(path)


LINK_REFUSAL = ("A results folder in this corpus is a link the withdrawal will not follow, so the donor's results could not be fully deleted. The donor stays pending: "
                "replace the link with the folder itself (or remove it), then run withdraw again.")


def results_root(corpus):
    """The folder that holds the runs: `<corpus>/results`, or the one folder it links to when capture placement accepts that link (FR-36; plan P10), else ValueError.

    A link is resolved once here and everything below it is deleted by resolved containment inside the result; nothing is ever followed past it."""
    results = corpus.root / "results"
    if not results.is_symlink():
        return results if results.is_dir() else None
    real = Path(os.path.realpath(results))
    if not real.is_dir():
        return None
    try:
        check_placement(corpus, real)
    except ValueError:
        raise ValueError(LINK_REFUSAL) from None
    return real


def runs_of(root):
    """The run folders of the results folder `root`, capture and replay alike, finished or abandoned. A run, `stages/` or variant folder that is a link is refused
    (ValueError): the withdrawal could not tell what lies behind it. A link at a case's own folder is unlinked later, never followed."""
    if root is None:
        return []
    runs = []
    for path in sorted(root.glob("*")):
        if path.is_symlink():
            if path.is_dir():
                raise ValueError(LINK_REFUSAL)
            continue
        if not path.is_dir():
            continue
        stages = path / "stages"
        if stages.is_symlink():
            raise ValueError(LINK_REFUSAL)
        if stages.is_dir() and any(variant.is_symlink() for variant in stages.iterdir()):
            raise ValueError(LINK_REFUSAL)
        runs.append(path)
    return runs


def drop_lines(path, case_ids):
    """Remove the lines about `case_ids` from a JSON-lines file; the other lines keep their exact text. Nothing is rewritten when no line goes."""
    if not path.is_file():
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    kept = [line for line in lines if not line.strip() or json.loads(line).get("case_id") not in case_ids]
    if len(kept) != len(lines):
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text("".join(line + "\n" for line in kept if line.strip()), encoding="utf-8")
        temporary.replace(path)


def withdraw(corpus, donor):
    """Delete a donor's cases and every artifact and result row about them; reports are rebuilt without them (FR-26, FR-32).
    The donor and their case IDs are recorded as a pending withdrawal first and the donor's folder goes last, so a failure part way leaves the donor pending
    and a second call finishes with the recorded IDs. Only this corpus's own folders are touched."""
    from .report import rebuild
    if not DONOR_ID.fullmatch(donor):
        raise ValueError("Invalid donor ID.")
    manifest = corpus.manifest()
    refuse_recent_runs(corpus)
    pending = manifest.setdefault("pending_withdrawals", {})
    donor_folder = corpus.root / "donors" / donor
    current = {case.id for case in corpus.cases(("pending", "admitted", "dropped")) if case.info.donor == donor}
    cases_folder = donor_folder / "cases"
    current |= {path.name for path in cases_folder.glob("*") if CASE_ID.fullmatch(path.name)} if cases_folder.is_dir() and not cases_folder.is_symlink() else set()
    recorded = set((pending[donor] or {}).get("case_ids", [])) if donor in pending else set()
    if not all(isinstance(case_id, str) and CASE_ID.fullmatch(case_id) for case_id in recorded):
        raise ValueError("The pending withdrawal holds an invalid case ID.")
    cases = recorded | current  # A retry reconciles the recorded IDs with whatever the donor holds now (F4).
    if donor not in pending:
        pending[donor] = {"case_ids": sorted(cases), "started_at": stamp()}
        corpus.save_manifest(manifest)
    elif cases != recorded:
        pending[donor] = {**(pending[donor] or {}), "case_ids": sorted(cases)}
        corpus.save_manifest(manifest)
    root = results_root(corpus)
    runs = runs_of(root)  # Refused before anything is deleted: the donor stays pending.
    for run in runs:
        stages = run / "stages"
        if stages.is_dir():
            for case_id in sorted(cases):
                for path in sorted(stages.glob(f"*/{case_id}")):
                    remove(root, path)
        for name in ("results.jsonl", "outputs.jsonl", "stage-measures.jsonl"):  # outputs.jsonl exists only for runs made with --keep-outputs.
            drop_lines(run / name, cases)
    for run in runs:
        if (run / "run.json").is_file():
            rebuild(corpus, run)
    folder = donor_folder
    if folder.exists() or folder.is_symlink():
        remove(corpus.root, folder)
    manifest = corpus.manifest()
    if donor not in manifest.setdefault("withdrawn", []):
        manifest["withdrawn"].append(donor)
    manifest.get("pending_withdrawals", {}).pop(donor, None)
    if not manifest.get("pending_withdrawals"):
        manifest.pop("pending_withdrawals", None)
    corpus.save_manifest(manifest)
    return len(cases)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m evals.intake", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init").add_argument("corpus")
    command = commands.add_parser("add")
    command.add_argument("corpus")
    command.add_argument("bundle")
    command.add_argument("--donor")
    command.add_argument("--test-share", type=float, default=0.5)
    command = commands.add_parser("list")
    command.add_argument("corpus")
    command.add_argument("--status", choices=("pending", "admitted", "dropped", "all"), default="all")
    for name in ("admit", "tuned"):
        command = commands.add_parser(name)
        command.add_argument("corpus")
        command.add_argument("case_id")
    command = commands.add_parser("drop")
    command.add_argument("corpus")
    command.add_argument("case_id")
    command.add_argument("--reason", default="")
    command = commands.add_parser("withdraw")
    command.add_argument("corpus")
    command.add_argument("donor")
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            Corpus.create(args.corpus)
            print(f"Corpus ready at {Path(args.corpus).resolve()}.")
            return 0
        corpus = Corpus(args.corpus)
        if args.command == "add":
            created = add(corpus, args.bundle, args.donor, args.test_share)
            print(f"Took in {len(created)} case(s), pending your check: " + ", ".join(created))
        elif args.command == "list":
            statuses = ("pending", "admitted", "dropped") if args.status == "all" else (args.status,)
            for case in corpus.cases(statuses):
                info = case.info
                print(f"{info.case_id}  {info.donor:<8} {info.status:<9} {info.split:<5} {info.document_type:<22} {info.source_kind:<12} {info.answers_from:<7}"
                      + ("  tuned" if info.used_for_tuning else "") + ("  reading" if info.raw_replies and info.raw_replies.status == "included" else ""))
        elif args.command == "admit":
            admit(corpus, args.case_id)
            print(f"Admitted {args.case_id}.")
        elif args.command == "drop":
            drop(corpus, args.case_id, args.reason)
            print(f"Dropped {args.case_id}.")
        elif args.command == "tuned":
            tuned(corpus, args.case_id)
            print(f"{args.case_id} is now a dev case.")
        elif args.command == "withdraw":
            count = withdraw(corpus, args.donor)
            print(f"Deleted {count} case(s) of {args.donor} and their result rows.")
    except (ValueError, OSError, zipfile.BadZipFile, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
