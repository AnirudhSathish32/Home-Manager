"""The corpus on disk: donors, their cases, and run results.

<corpus>/
  corpus.json                       format, the bundles already taken in, donors withdrawn; "synthetic": true only in the corpus python -m evals.synthetic made
  donors/<donor>/cases/<case_id>/   original.<png|jpg|pdf>, answers.json, proposal.json, case.json; raw-replies/page-N[-region-R]-main|rescue.txt when the donor
                                    redacted nothing and the donation carried the model's reading of the text (case.json "raw_replies"; docs/evals.md "Donating documents")
  results/<run_id>/                 run.json, results.jsonl, report.md, summary.json; outputs.jsonl with --keep-outputs

A file of several pay stubs also has stubs.json, one answer file per stub in file order (Case.stubs); it is written by the collector or the
synthetic corpus, never by intake.

case.json holds what intake decided: status (pending until the collector has checked the answers a second time,
admitted, or dropped), split (dev cases may be used to tune prompts; test cases are frozen) and used_for_tuning.
"""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator, model_validator

from home_manager.core.answers import TAX_FORMAT, Answers

CORPUS_FORMAT = "home-manager-corpus/1"
CASE_FORMAT = "home-manager-case/1"
CASE_ID = re.compile(r"[0-9a-f]{16}")
# The edges a case tests (docs/evals.md). Synthetic cases carry them; the collector may add them to donated ones.
TAGS = ("long", "multi_page", "non_usd", "injection", "ambiguous_kind", "no_items", "duplicates", "date_format", "faded", "ytd", "return", "aligned")
DONOR_ID = re.compile(r"[a-z0-9-]{1,16}")
ORIGINALS = ("original.png", "original.jpg", "original.pdf")


REPLY_FILE = re.compile(r"page-[1-9]\d*(-region-[1-9]\d*)?-(main|rescue)\.txt")  # A donated reply's bare file name; the one pattern intake and the case.json check share.
LEFT_OUT_REASONS = ("redacted", "text_only", "no_record", "incomplete", "unreadable")


class DonatedReplyInfo(BaseModel):
    """One donated raw reply of a case: where it is read from and what it was; never its text."""
    model_config = ConfigDict(extra="forbid")
    file: str  # The bare name below raw-replies/, so a hand-edited case.json cannot make a reader join another path.
    page: int
    region: int | None
    attempt: Literal["main", "rescue"]
    prompt_version: str
    bytes: int

    @field_validator("file")
    @classmethod
    def bare_name(cls, value):
        if not REPLY_FILE.fullmatch(value):
            raise ValueError("A donated reply file is page-N[-region-R]-main|rescue.txt.")
        return value


class RawRepliesInfo(BaseModel):
    """What the donation carried of the model's reading of the text: `included` with the rotation and the replies, or `none` with the reason the donor's file left them out
    (null for a file made before the feature; docs/evals.md "Donating documents")."""
    model_config = ConfigDict(extra="forbid")
    status: Literal["included", "none"]
    clockwise_rotation: Literal[0, 90, 180, 270] | None = None  # included only
    replies: list[DonatedReplyInfo] = []  # included only
    reason: Literal[*LEFT_OUT_REASONS] | None = None  # none only

    @model_validator(mode="after")
    def split(self):
        if self.status == "included":
            if not self.replies or self.clockwise_rotation is None or self.reason is not None:
                raise ValueError("Included replies need a rotation and at least one reply, and no reason.")
            if len({(reply.page, reply.region) for reply in self.replies}) != len(self.replies):
                raise ValueError("Two donated replies for one page or region.")
        elif self.replies or self.clockwise_rotation is not None:
            raise ValueError("A case without donated replies has no rotation and no replies.")
        return self


class CaseInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["home-manager-case/1"] = CASE_FORMAT
    case_id: str
    donor: str
    bundle_id: str
    document_type: Literal["receipt", "bank_statement", "credit_card_statement", "paystub", "bill", "investment_statement"]
    source_kind: Literal["phone_photo", "scan", "screenshot", "native_pdf", "image_pdf"]
    answers_from: Literal["review", "check"] = "check"
    pages: int
    redacted: bool
    home_currency: str | None = None
    extraction_version: str | None = None
    status: Literal["pending", "admitted", "dropped"] = "pending"
    split: Literal["dev", "test"]
    used_for_tuning: bool = False
    added_at: str
    notes: str = ""
    tags: list[Literal[*TAGS]] = []
    raw_replies: RawRepliesInfo | None = None  # Optional: a case.json made before donated replies still loads, and reads as none.


def read_answers(raw, case_id, document_type, *, manifest_case=None):
    """Check the original wire version before upgrading, without exposing donated data in errors."""
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise ValueError(f"Case {case_id}: invalid answers.json") from None
    if not isinstance(data, dict):
        raise ValueError(f"Case {case_id}: invalid answers.json")
    if manifest_case is not None:
        version = data.get("format")
        if version == TAX_FORMAT or "answers_format" in manifest_case:
            if not version or manifest_case.get("answers_format") != version:
                raise ValueError(f"Case {case_id}: invalid answers_format")
    try:
        answers = Answers.model_validate(data)
    except ValidationError as exc:
        error = exc.errors(include_input=False, include_context=False, include_url=False)[0]
        # Only tax has a fixed nested schema. Other paths may contain arbitrary dictionary keys.
        loc = ("tax",) if error["type"] == "tax_format" else error["loc"]
        if error["type"] == "extra_forbidden":
            loc = loc[:-1]
        if loc[:1] != ("tax",):
            loc = loc[:1]
        field = ".".join(map(str, loc)) or "answers.json"
        raise ValueError(f"Case {case_id}: invalid {field}") from None
    if answers.document_type != document_type:
        raise ValueError(f"Case {case_id}: invalid document_type")
    return answers


@dataclass
class Case:
    folder: Path
    info: CaseInfo

    @property
    def id(self):
        return self.info.case_id

    @property
    def original(self):
        for name in ORIGINALS:
            if (self.folder / name).is_file():
                return self.folder / name
        raise ValueError(f"Case {self.id} has no original.")

    def answers(self):
        return read_answers((self.folder / "answers.json").read_bytes(), self.id, self.info.document_type)

    def stubs(self):
        """The answers of each pay stub of the file, in file order. A file of several stubs keeps them in stubs.json beside answers.json (the
        first being answers.json's own); every other case, one-stub pay stubs included, is its own single stub."""
        path = self.folder / "stubs.json"
        if not path.is_file():
            return [self.answers()]
        return [Answers.model_validate(stub) for stub in json.loads(path.read_text(encoding="utf-8"))]

    def reply_file(self, name):
        """The path of one donated reply file, after the check that it really is the case's own: neither `raw-replies` nor the file is a link (symlink, or a junction
        on Windows), both resolve to a place inside the case folder, and the file is a regular file. Anything else raises ValueError, with no path or text in it."""
        folder = self.folder / "raw-replies"
        path = folder / name
        for part in (folder, path):
            if part.is_symlink() or os.path.isjunction(part):
                raise ValueError("A donated reply is a link, not a file of the case.")
        root = Path(os.path.realpath(self.folder))
        if not Path(os.path.realpath(path)).is_relative_to(root) or not path.is_file():
            raise ValueError("A donated reply is not a regular file of the case.")
        return path

    def donated_replies(self):
        """The donated raw replies of the case as {(page, region): (attempt, text)} (region None for a page read whole); None when the case has none.
        Read from raw-replies/ as UTF-8; a listed file that is gone or not UTF-8 raises (OSError, UnicodeDecodeError), and one that is a link or lies outside the case
        folder raises ValueError (`reply_file`): intake checked the files when it wrote them, and nothing outside the case is ever read in their place."""
        replies = self.info.raw_replies
        if replies is None or replies.status != "included":
            return None
        return {(reply.page, reply.region): (reply.attempt, self.reply_file(reply.file).read_bytes().decode("utf-8")) for reply in replies.replies}

    def save(self):
        write_json(self.folder / "case.json", self.info.model_dump())


def write_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


class Corpus:
    def __init__(self, root):
        self.given = Path(os.path.abspath(root))  # The path as the user gave it, made absolute and not resolved: the write boundary judges it too.
        self.root = Path(root).resolve()

    @classmethod
    def create(cls, root):
        corpus = cls(root)
        corpus.root.mkdir(parents=True, exist_ok=True)
        if not corpus.manifest_path.exists():
            write_json(corpus.manifest_path, {"format": CORPUS_FORMAT, "bundles": [], "withdrawn": []})
        return corpus

    @property
    def manifest_path(self):
        return self.root / "corpus.json"

    @property
    def synthetic(self):
        """True only for a corpus whose corpus.json carries the synthetic marker, which only evals/synthetic.py writes (FR-04)."""
        return self.manifest().get("synthetic") is True

    def manifest(self):
        if not self.manifest_path.is_file():
            raise ValueError(f"{self.root} is not a corpus: corpus.json is missing. Create one with: python -m evals.intake init {self.root}")
        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        if manifest.get("format") != CORPUS_FORMAT:
            raise ValueError("Unknown corpus format.")
        return manifest

    def save_manifest(self, manifest):
        write_json(self.manifest_path, manifest)

    def case_folder(self, donor, case_id):
        if not DONOR_ID.fullmatch(donor) or not CASE_ID.fullmatch(case_id):
            raise ValueError("Invalid donor or case ID.")
        return self.root / "donors" / donor / "cases" / case_id

    def cases(self, statuses=("admitted",), split=None):
        """Every case in a stable order (donor, then case ID)."""
        self.manifest()
        found = []
        for path in sorted((self.root / "donors").glob("*/cases/*/case.json")):
            info = CaseInfo.model_validate_json(path.read_bytes())
            if info.status in statuses and (split in (None, "all") or info.split == split):
                found.append(Case(path.parent, info))
        return found

    def case(self, case_id):
        for path in (self.root / "donors").glob(f"*/cases/{case_id}/case.json"):
            return Case(path.parent, CaseInfo.model_validate_json(path.read_bytes()))
        raise ValueError(f"No case {case_id} in this corpus.")

    def results(self):
        return sorted(path for path in (self.root / "results").glob("*") if (path / "run.json").is_file())
