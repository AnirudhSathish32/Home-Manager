"""The `replay_of` chain: where a replay finds an artifact it did not recompute (specs/stage-replay-evals FR-11; plan P9.2).

A replay of a replay finds each artifact it needs in its direct baseline first, then in that run's own `replay_of`, and so on back to the original capture. An artifact
found nowhere on the chain is `missing: not_in_chain` (the caller says so). A run's index lists a stage the run did not recompute as `ran` with no file and a `from`
run id; a unit that is `missing` there is looked for further back. Nothing here writes, and nothing leaves the chain's own run folders.
"""

import json
import os
from pathlib import Path
import shutil

from . import index as stage_index
from .paths import Refusal, enc, under

DEPTH = 32  # A longer chain (or a cycle) is refused: a replay of a replay of a replay ... is never that deep.


class Run:
    """One run folder of the chain with its `run.json`."""

    def __init__(self, folder, manifest):
        self.folder, self.manifest = Path(folder), manifest
        self.real = os.path.realpath(folder)
        self.indexes = {}

    @property
    def name(self):
        return self.folder.name

    def candidate(self, variant):
        """This run's `candidates` entry for `variant` (a dict), or {}."""
        return next((entry for entry in self.manifest.get("candidates", []) if entry.get("name") == variant), {})

    def index_path(self, variant, case_id, run_index):
        return self.folder / "stages" / enc(variant) / case_id / str(run_index) / "stages.json"

    def contained(self, variant, case_id, run_index, rel):
        """The path of `rel` in this run's folder of the variant x case x repeat when it is a regular file reached through no link, else None.

        The resolved path must be exactly where the plain path says: a link anywhere on it (a leaf, a stage folder, a variant or case folder, `stages/` itself) means
        the file is not read, whether it points out of the run or not (FR-09, FR-36). The caller treats such a file as missing."""
        parts = rel.split("/")
        if not parts or any(part in ("", ".", "..") or "\\" in part or ":" in part for part in parts) or os.path.isabs(rel):
            return None
        path = os.path.join(self.real, "stages", enc(variant), case_id, str(run_index), *parts)
        try:
            if os.path.islink(path) or os.path.normcase(os.path.realpath(path)) != os.path.normcase(os.path.normpath(path)) or not os.path.isfile(path):
                return None
        except OSError:
            return None
        return Path(path)

    def index(self, variant, case_id, run_index):
        """The validated `stages.json` of the variant x case x repeat in this run, or None when it is absent, a link or not an index."""
        key = (variant, case_id, run_index)
        if key not in self.indexes:
            path = self.contained(variant, case_id, run_index, "stages.json")
            try:
                self.indexes[key] = stage_index.load(path) if path else None
            except (OSError, ValueError):
                self.indexes[key] = None
        return self.indexes[key]


def contained_run(folder, results):
    """True when `folder` is a run folder `<results>/<run id>` reached through no link, and its `run.json` is a regular file that resolves inside it (FR-09).
    Nothing in the folder is opened here."""
    folder = Path(folder)
    plain = folder.name not in ("", ".", "..") and "/" not in folder.name and "\\" not in folder.name
    try:
        return (plain and not os.path.islink(folder)
                and os.path.normcase(os.path.realpath(folder)) == os.path.normcase(os.path.join(results, folder.name)) and under(folder, results)
                and leaf_contained(folder / "run.json", folder))
    except OSError:
        return False


def leaf_contained(path, folder):
    """True when `path` is a regular file inside `folder` that is not a link and resolves to where its plain path says (no filesystem content is read)."""
    real = os.path.realpath(path)
    return (not os.path.islink(path) and os.path.normcase(real) == os.path.normcase(os.path.join(os.path.realpath(folder), os.path.basename(path)))
            and under(real, os.path.realpath(folder)) and os.path.isfile(real))


class Chain:
    """The direct baseline `folder` and every run its `replay_of` names, in order (`runs[0]` is the direct baseline)."""

    def __init__(self, folder):
        """`folder` is the run the chain starts from (the direct baseline of a replay, or a replay's own run while it is measured). Every run behind it must be checked
        like the baseline is (FR-09): a plain run id whose resolved path is `<results>/<run id>`, a finished run of the run format that holds `stages/`."""
        from evals.run import RUN_FORMAT
        runs, seen, current = [], set(), Path(folder)
        results = os.path.realpath(current.parent)
        while True:
            if len(runs) >= DEPTH or current.name in seen:
                raise Refusal("The replay chain is too long or loops back on itself.")
            seen.add(current.name)
            if runs and not contained_run(current, results):  # An ancestor is checked before anything in it is opened: its folder, then its run.json.
                raise Refusal("A run on the replay chain is not a finished capture or replay run of this corpus.")
            try:
                manifest = json.loads((current / "run.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise Refusal("A run on the replay chain has no readable run.json.") from None
            if not isinstance(manifest, dict):
                raise Refusal("A run on the replay chain has no readable run.json.")
            if runs and not (manifest.get("format") == RUN_FORMAT and manifest.get("finished_at") and (current / "stages").is_dir()):
                raise Refusal("A run on the replay chain is not a finished capture or replay run of this corpus.")
            runs.append(Run(current, manifest))
            parent = manifest.get("replay_of")
            if not parent:
                break
            if not isinstance(parent, str) or "/" in parent or "\\" in parent or parent in (".", ".."):
                raise Refusal("A run on the replay chain names a baseline that is not a run id.")
            current = Path(results) / parent
        self.runs = runs

    @property
    def baseline(self):
        return self.runs[0]

    def names(self, variant):
        """`variant` as each run of the chain names it: a reasoning pair maps back to its baseline variant only through `candidates[i]["baseline_variant"]`."""
        names, name = [], variant
        for run in self.runs:
            names.append(name)
            name = run.candidate(name).get("baseline_variant") or name
        return names

    def first_index(self, variant, case_id, run_index):
        """`(run, index)` of the nearest run holding a valid index for the case, or None (the direct baseline's own when it has one)."""
        for run, name in zip(self.runs, self.names(variant)):
            found = run.index(name, case_id, run_index)
            if found is not None:
                return run, found
        return None

    def find(self, variant, case_id, run_index, stage, key):
        """The nearest file of `stage` for the unit `key` ((page, region) of a page or region, None for a per-document file), or None.

        `(run, path)`: the run that holds it and the file. A run whose index lists the unit as `missing`, as not run, or as a stage it did not recompute (no file),
        or whose file is gone from disk, is passed over, so an artifact removed from the baseline is looked for further back and, found nowhere, is not in the chain."""
        found = self.locate(variant, case_id, run_index, stage, key)
        return (found[0], found[1]) if found else None

    def locate(self, variant, case_id, run_index, stage, key):
        """`(run, path, relative file name)` of what `find` locates, or None."""
        for run, name in zip(self.runs, self.names(variant)):
            found = run.index(name, case_id, run_index)
            if found is None:
                continue
            for unit in found.stages[stage].units:
                if unit.status != "ran" or not unit.file or unit_key(found, unit) != key:
                    continue
                path = run.contained(name, case_id, run_index, unit.file)
                if path is not None:
                    return run, path, unit.file
        return None

    def read(self, variant, case_id, run_index, stage, key):
        """The bytes `find` locates, or None."""
        found = self.find(variant, case_id, run_index, stage, key)
        return found[1].read_bytes() if found else None

    def resolve(self, variant, case_id, run_index, destination):
        """The case as the nearest run's index lists it, every artifact taken from the nearest run of the chain that holds it, copied into `destination` (an empty
        folder) with a `stages.json` that names each file: the one folder `measures.case_measures` reads, whether the run recomputed a stage or only referred to it.
        A unit whose file is gone from every run reads `missing: not_in_chain`. Returns the destination, or None when no run on the chain has an index for the case."""
        found = self.first_index(variant, case_id, run_index)
        if found is None:
            return None
        _, index = found
        data = index.model_dump(by_alias=True, mode="json")
        destination = Path(destination)
        real_destination = os.path.realpath(destination)
        for stage, entry in data["stages"].items():
            for unit in entry["units"]:
                if unit["status"] != "ran" and not (unit["status"] == "not_run" and unit["reason"] == "not_applicable" and unit["unit"] is not None):
                    continue  # (A unit the replay did not recompute because the stage does not apply to it is still there, in the capture.)
                key = None if unit["unit"] is None else (index.units[unit["unit"]].page, index.units[unit["unit"]].region)
                held = self.locate(variant, case_id, run_index, stage, key)
                unit.pop("from", None)
                target = destination / held[2] if held else None
                if held is not None and (os.path.islink(target) or not under(os.path.realpath(target), real_destination) or os.path.realpath(target) == real_destination):
                    held = None  # A destination that would leave the folder is never written.
                if held is None:
                    if unit["status"] == "ran":
                        unit.update(status="missing", reason="not_in_chain", file=None, bytes=None)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(held[1], target)
                unit.update(status="ran", reason=None, file=held[2], bytes=target.stat().st_size)
            if entry["units"]:
                entry["status"], entry["reason"] = stage_index.combine([stage_index.StageUnit.model_validate(unit) for unit in entry["units"]])
        destination.mkdir(parents=True, exist_ok=True)
        (destination / "stages.json").write_bytes(json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        return destination


def unit_key(found, unit):
    """The key of an index's stage unit: (page, region) of the unit it names, None for a per-document unit."""
    if unit.unit is None:
        return None
    entry = found.units[unit.unit]
    return (entry.page, entry.region)
