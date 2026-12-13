"""Where stage artifacts go and the write boundary around them (specs/stage-replay-evals FR-01, FR-05, FR-36; plan P3, P10).

Three things live here: the reversible folder name of a variant (`enc`/`dec`), the placement rule that keeps a corpus holding documents out of the git
checkout (`check_placement`), and the writer that puts one artifact at a time under a run folder without ever leaving it (`ArtifactWriter`).
"""

from dataclasses import dataclass
import json
import os
from pathlib import Path, PurePosixPath
import secrets
import shutil

SAFE = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_-")
PREFIX = "v-"
MAX_ENCODED = 120  # A variant whose folder name is longer is refused before the run folder is made.
MAX_ARTIFACT_BYTES = 16 * 1024**2
RUNTIME = ".runtime"
PLACEMENT_MESSAGE = ("This corpus is inside the repository checkout. Only a corpus made by `python -m evals.synthetic` may live there, under "
                     f"`{RUNTIME}/` (for example `{RUNTIME}/synthetic-corpus`); keep any other corpus outside the checkout.")


# --- Variant folder names -----------------------------------------------------------------------------------------------------------------------------------

def enc(variant):
    """The folder name of a variant: `v-` and the name with every byte outside [a-z0-9_-] written as %XX (upper-case hex of the UTF-8 byte).

    Upper-case letters and `.` are encoded, so names that differ only in case never share a folder on a case-insensitive disk, and no folder is `.`, `..`
    or a reserved device name (the prefix)."""
    return PREFIX + "".join(char if char in SAFE else "".join(f"%{byte:02X}" for byte in char.encode("utf-8")) for char in variant)


def dec(name):
    """The variant a folder name `enc` made. A name `enc` could not have made is a ValueError."""
    if not name.startswith(PREFIX):
        raise ValueError("Not a stage variant folder name.")
    body, raw, at = name[len(PREFIX):], bytearray(), 0
    while at < len(body):
        char = body[at]
        if char == "%":
            digits = body[at + 1:at + 3]
            if len(digits) != 2 or any(digit not in "0123456789ABCDEF" for digit in digits):
                raise ValueError("Not a stage variant folder name.")
            raw.append(int(digits, 16))
            at += 3
        elif char in SAFE:
            raw.append(ord(char))
            at += 1
        else:
            raise ValueError("Not a stage variant folder name.")
    try:
        variant = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("Not a stage variant folder name.") from None
    if enc(variant) != name:
        raise ValueError("Not a stage variant folder name.")
    return variant


def check_variants(variants):
    """Refuse (ValueError, before anything is written) a variant whose folder name is longer than MAX_ENCODED. The message names no variant."""
    if any(len(enc(variant)) > MAX_ENCODED for variant in variants):
        raise ValueError(f"A model or format name is too long to name a stage folder (over {MAX_ENCODED} characters once encoded). Shorten the candidate name.")


def artifact_json(value):
    """The deterministic bytes of every JSON artifact, so a code stage replayed on the same input gives the same bytes (plan P3)."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


# --- Placement ----------------------------------------------------------------------------------------------------------------------------------------------

def under(path, root):
    """True when `path` is `root` or below it, compared by os.path.normcase on both sides (no filesystem access)."""
    path, root = os.path.normcase(os.fspath(path)), os.path.normcase(os.fspath(root))
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:  # another drive, or one relative and one absolute
        return False


def remove_inside(target, root):
    """Delete `target` only when it lies inside `root` (judged on resolved paths); a link is unlinked and never followed.

    The folder that holds `target` must itself resolve inside `root`, so a case folder that is a link out of the run never lets a cleanup reach what it points at.
    Returns True when something was removed. Never raises for a path that is gone."""
    target = Path(target)
    try:
        if not under(os.path.realpath(target.parent), os.path.realpath(root)):
            return False
        if os.path.islink(target):
            os.unlink(target)
            return True
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
            return True
    except OSError:
        pass
    return False


class Refusal(ValueError):
    """A refusal whose text holds only fixed words, counts, stage names and run ids: safe to print on a corpus of donated documents (FR-31)."""


CATEGORY_MESSAGES = {
    "refused": "The command was refused. The reason is withheld because this corpus holds donated documents; repeat it on a synthetic corpus to read it.",
    "io": "A file operation failed. The detail is withheld because this corpus holds donated documents.",
    "guard": "The network guard stopped the command. The detail is withheld because this corpus holds donated documents.",
}


def private_message(exc):
    """What a command prints for `exc` on a corpus of donated documents: a `Refusal`'s own text, else a fixed category message (never a path, case id or exception text)."""
    if isinstance(exc, Refusal):
        return str(exc)
    if isinstance(exc, OSError):
        return CATEGORY_MESSAGES["io"]
    if isinstance(exc, ValueError):
        return CATEGORY_MESSAGES["refused"]
    return CATEGORY_MESSAGES["guard"]


def repository_root():
    """The checkout as the user reaches it: unresolved, so a mapped or `subst` drive stays as given."""
    import evals

    return os.path.abspath(Path(evals.__file__).parent.parent)


def check_placement(corpus, run_folder, repo_root=None):
    """Refuse (ValueError, before anything is written) a corpus or run folder placed inside the repository checkout, except a synthetic corpus under
    `.runtime/` (the git-ignored folder). FR-36; plan P10.

    `corpus.given` is the path the user gave, made absolute and not resolved; `realpath` of it is where it really is. A corpus is inside the checkout when
    either lies under it; then it is allowed only when it is marked synthetic, really lives under `<checkout>/.runtime`, and (when given under the checkout)
    was also given under `<checkout>/.runtime`. The resolved run folder gets the same rule: outside the checkout is fine, inside only for a marked corpus
    under `.runtime`. A `.runtime` that is itself a symlink resolves under nothing, so every in-checkout corpus is refused (the safe side)."""
    abs_repo = os.path.abspath(repo_root if repo_root is not None else repository_root())
    real_repo = os.path.realpath(abs_repo)
    abs_runtime, real_runtime = os.path.join(abs_repo, RUNTIME), os.path.join(real_repo, RUNTIME)
    given = os.path.abspath(corpus.given)
    real = os.path.realpath(given)
    marked = None

    def synthetic():
        nonlocal marked
        if marked is None:
            marked = corpus.synthetic
        return marked

    if under(given, abs_repo) or under(real, real_repo):
        if not (under(real, real_runtime) and (not under(given, abs_repo) or under(given, abs_runtime)) and synthetic()):
            raise Refusal(PLACEMENT_MESSAGE)
    real_run = os.path.realpath(run_folder)
    if under(real_run, real_repo) and not (under(real_run, real_runtime) and synthetic()):
        raise Refusal(PLACEMENT_MESSAGE)


# --- The artifact writer ------------------------------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Written:
    """One write's outcome: `ran` with the byte count, or `missing` with `write_failed` / `too_large` and no file. `file` is relative to the writer's prefix."""
    status: str
    reason: str | None
    bytes: int | None
    file: str


class ArtifactWriter:
    """Writes artifacts under one run folder and nowhere else; never raises.

    Each file is written to `<name>.tmp-<token>` beside its target and moved with `os.replace`, so no partial artifact is ever left; the temporary file is
    removed on any failure. A path that would leave the run folder (an absolute path, `..`, or a folder that is a symlink to somewhere else) is refused and
    nothing is written. `scoped(prefix)` gives a writer for a sub-folder whose results name files relative to it, with the same boundary."""

    def __init__(self, run_folder, prefix=""):
        self.run_folder = Path(run_folder)
        self.prefix = prefix

    def scoped(self, prefix):
        return ArtifactWriter(self.run_folder, self.relative(prefix))

    def relative(self, rel):
        return str(PurePosixPath(self.prefix) / rel) if self.prefix else str(PurePosixPath(rel))

    def write_json(self, rel, value):
        try:
            data = artifact_json(value)
        except Exception:
            return Written("missing", "write_failed", None, rel)
        return self.write(rel, data)

    def write(self, rel, data):
        if len(data) > MAX_ARTIFACT_BYTES:
            return Written("missing", "too_large", None, rel)
        temporary = None
        try:
            target = self.target(self.relative(rel))
            temporary = target.with_name(f"{target.name}.tmp-{secrets.token_hex(6)}")
            with open(temporary, "wb") as handle:
                handle.write(data)
            os.replace(temporary, target)
            temporary = None
            return Written("ran", None, len(data), rel)
        except Exception:
            return Written("missing", "write_failed", None, rel)
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass

    def target(self, rel):
        """The file path for `rel` under the run folder, with its folders made; ValueError when any of it would lie outside the run folder."""
        parts = PurePosixPath(rel).parts
        if not parts or PurePosixPath(rel).is_absolute() or any(part in ("", ".", "..") or "\\" in part or ":" in part for part in parts):
            raise ValueError("Outside the run folder.")
        root = os.path.realpath(self.run_folder)
        if not self.run_folder.is_dir():
            raise ValueError("No run folder.")
        folder = self.run_folder
        for part in parts[:-1]:
            folder = folder / part
            if os.path.lexists(folder):
                if not under(os.path.realpath(folder), root):
                    raise ValueError("Outside the run folder.")
            else:
                folder.mkdir()
        if not folder.is_dir() or not under(os.path.realpath(folder), root):
            raise ValueError("Outside the run folder.")
        return folder / parts[-1]
