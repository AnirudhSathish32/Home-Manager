"""The per-case stage index, `stages.json` (specs/stage-replay-evals FR-02; plan P4).

One index per `stages/<enc(variant)>/<case_id>/<run_index>/`, written last. It holds names, enums, numbers and relative file names only, never document
text. `statuses(path)` is the only way the report reads it: stage statuses, reasons and version labels, never units, sampling, identity or transforms.
"""

import json
from pathlib import Path
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from evals.corpus import CaseInfo
from evals.stages.paths import artifact_json

SCHEMA = "home-manager-stage-index/1"
STAGES = ("reader", "parser", "shared_page", "engine", "handoff", "reasoning", "final")  # Chain order.
STATUSES = ("ran", "not_run", "missing")
NOT_RUN_REASONS = ("no_positions", "untrusted_positions", "model_tables_preferred", "engine_unsupported", "vision_only", "no_reasoning_candidates",
                   "not_applicable")
# A case with no donated replies under --donated-readings (specs/donate-raw-replies FR-14, HD-3). Kept apart from NOT_RUN_REASONS, which tests/test_stage_replay_capture.py pins exactly.
DONATED_NOT_RUN_REASONS = ("no_donated_reading",)
MISSING_REASONS = ("write_failed", "too_large", "not_produced", "not_in_chain", "original_absent", "index_write_failed", "incompatible")
MODES = ("capture", "vision_only", "known_good", "donated_reading", "replay")
# The version a stage's label comes from in `versions` (the reasoning and final stages both carry the extraction version).
VERSION_OF = {"reader": "reader", "parser": "parser", "shared_page": "shared_page", "engine": "engine", "handoff": "handoff", "reasoning": "extraction",
              "final": "extraction"}



def version_value(found):
    """The version(s) a run header holds for one stage: the one version as it is, several (a replay over photos and text PDFs whose stages run different code) as a sorted
    list, so a bump in one kind of case is never hidden by another's version."""
    versions = sorted({version for version in found if version is not None}, key=str)
    return versions[0] if len(versions) == 1 else versions


def version_list(value):
    """A header's version value (one version or a list of them) as a list."""
    return [value] if isinstance(value, str) else [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


# A unit's `file` is a plain relative name in the planned layout (`<stage>/<name>`, at most three parts): letters, digits, `_`, `-`, `.` and never `.` or `..` as a
# whole part, so no index can name a path outside its own case folder (FR-09, FR-36).
FILE_NAME = re.compile(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+){0,2}")

Status = Literal[*STATUSES]
Reason = Literal[*NOT_RUN_REASONS, *DONATED_NOT_RUN_REASONS, *MISSING_REASONS]
SourceKind = CaseInfo.model_fields["source_kind"].annotation
DocumentType = CaseInfo.model_fields["document_type"].annotation
Split = CaseInfo.model_fields["split"].annotation


def check_reason(status, reason):
    """`ran` has no reason; `not_run` and `missing` have one from their own enum."""
    allowed = {"ran": (), "not_run": NOT_RUN_REASONS + DONATED_NOT_RUN_REASONS, "missing": MISSING_REASONS}[status]
    if status == "ran" and reason is not None or status != "ran" and reason not in allowed:
        raise ValueError(f"A {status} entry needs {'no reason' if status == 'ran' else 'a reason from its own list'}.")


def combine(units):
    """A stage's own status and reason from its units: `missing` if any unit is missing, else `ran` if any ran, else `not_run`; the reason is the first
    unit's reason of that status. No unit at all reads as `not_run` with no reason, which a stage entry does not accept: say why it did not run."""
    for wanted in ("missing", "ran", "not_run"):
        for unit in units:
            if unit.status == wanted:
                return wanted, unit.reason
    return "not_run", None


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Preprocessing(Model):
    clockwise_rotation: int
    scale: float
    image_size: tuple[int, int]


class Unit(Model):
    """One thing the reader read: a page, or a region of a page."""
    page: int = Field(ge=1)
    region: int | None = Field(default=None, ge=1)
    path: Literal["photo", "pdf"]
    attempt: Literal["main", "rescue"] | None = None
    preprocessing: Preprocessing | None = None
    transform: tuple[float, float, float, float, float, float] | None = None


class StageUnit(Model):
    unit: int | None = Field(default=None, ge=0)  # An index into `units`; null for a stage that is per document.
    status: Status
    reason: Reason | None = None
    file: str | None = None  # Relative to this index's folder.
    bytes: int | None = Field(default=None, ge=0)
    from_run: str | None = Field(default=None, alias="from")  # Replay indexes only: the run along the chain that holds a stage the replay did not recompute.

    @model_validator(mode="after")
    def reason_fits_status(self):
        check_reason(self.status, self.reason)
        if self.file is not None and (not FILE_NAME.fullmatch(self.file) or any(part.strip(".") == "" for part in self.file.split("/"))):
            raise ValueError("A unit's file is a plain relative name.")
        return self


class StageEntry(Model):
    status: Status
    reason: Reason | None = None
    units: list[StageUnit] = []

    @model_validator(mode="after")
    def agrees_with_units(self):
        check_reason(self.status, self.reason)
        if self.units and (self.status, self.reason) != combine(self.units):
            raise ValueError("A stage's status and reason are those its units give.")
        return self


class Identity(Model):
    vision: dict
    reasoning: dict | None = None


class Sampling(Model):
    """What every request of the variant sends. `thinking` (docs/evals.md "Model servers") is each role's `chat_template_kwargs.enable_thinking` request, `{"vision": None,
    "reasoning": False}`, and is set only when a role of the candidate sets it: it is left out of the dump when unset, so an index of a config without it is byte-identical to today's."""
    temperature: float | None = None
    seed: int | None = None
    schema_enforced: bool | None = None
    thinking: dict[str, bool | None] | None = None

    @model_serializer(mode="wrap")
    def omit_unset_thinking(self, handler):
        data = handler(self)
        if data.get("thinking") is None:
            data.pop("thinking", None)
        return data


class Versions(Model):
    reader: str
    parser: str
    shared_page: str
    engine: str
    handoff: str
    extraction: str


class StageIndex(Model):
    schema_: Literal["home-manager-stage-index/1"] = Field(default=SCHEMA, alias="schema")
    variant: str  # The unencoded variant name.
    case_id: str = Field(pattern=r"^[0-9a-f]{16}$")
    run_index: int = Field(ge=0)
    split: Split
    used_for_tuning: bool
    source_kind: SourceKind
    document_type: DocumentType
    identity: Identity
    sampling: Sampling
    mode: Literal[*MODES]
    versions: Versions
    units: list[Unit]
    stages: dict[Literal[*STAGES], StageEntry]

    @model_validator(mode="after")
    def every_stage_once(self):
        if set(self.stages) != set(STAGES):
            raise ValueError("Every stage is listed once.")
        self.stages = {stage: self.stages[stage] for stage in STAGES}  # Chain order, whatever order a key-sorted file listed them in.
        for stage in self.stages.values():
            for unit in stage.units:
                if unit.unit is not None and unit.unit >= len(self.units):
                    raise ValueError("A stage names a unit that does not exist.")
        return self


def dumps(index):
    """The index's deterministic bytes (the key `from` and `schema` as the file names them)."""
    return artifact_json(index.model_dump(by_alias=True, mode="json"))


def load(path):
    """The validated index at `path` (ValueError when it is not one)."""
    return StageIndex.model_validate_json(Path(path).read_bytes())


def statuses(path):
    """`{stage: {"status", "reason", "version"}}` from a `stages.json` for the report, or None when the file is absent.

    It reads the stage statuses, their reasons and the version label each stage carries, and nothing else: a bad value in the units, sampling, identity or
    transforms never changes a count (FR-35). A file that is not an index, or whose statuses or reasons are not the enums, is a ValueError. The `version`
    is the raw string the file holds (or None); making it a safe label is the report's rule."""
    path = Path(path)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_bytes())
    except (OSError, ValueError) as exc:
        raise ValueError("Not a stage index.") from exc
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("stages"), dict):
        raise ValueError("Not a stage index.")
    versions = data.get("versions") if isinstance(data.get("versions"), dict) else {}
    found = {}
    for stage in STAGES:
        entry = data["stages"].get(stage)
        if not isinstance(entry, dict) or entry.get("status") not in STATUSES:
            raise ValueError("Not a stage index.")
        status, reason = entry["status"], entry.get("reason")
        try:
            check_reason(status, reason)
        except ValueError as exc:
            raise ValueError("Not a stage index.") from exc
        version = versions.get(VERSION_OF[stage])
        found[stage] = {"status": status, "reason": reason, "version": version if isinstance(version, str) else None}
    return found
