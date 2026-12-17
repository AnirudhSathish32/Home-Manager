"""Validation harness for eval-model-servers (test tooling, not part of the repo's code).

Starts the repo's own loopback fakes (tests/eval_server_fixtures.py) on dynamic ports in THIS process, runs the REAL eval CLIs in a subprocess each
(the process-wide network guard is permanent once installed), and masks ports, run ids and times in what it writes under validation-evidence/.
Synthetic data only: corpora live under /tmp/hm-validation-ems. Nothing under P:\\Finances, P:\\EvalCorpus or %LOCALAPPDATA%\\HomeManager is touched.
Run from the repo root: .venv/bin/python plans/eval-model-servers/validation-evidence/driver/<step>.py
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path("/home/anirudh/Documents/Projects/Home-Manager")
PY = str(REPO / ".venv/bin/python")
EVID = REPO / "plans/eval-model-servers/validation-evidence"
WORK = Path("/tmp/hm-validation-ems")
CORPUS = WORK / "corpus"
sys.path[:0] = [str(REPO / "tests"), str(REPO / "src"), str(REPO)]

import eval_server_fixtures as esf  # noqa: E402
import stage_replay_fixtures as fx  # noqa: E402
from model_server import vision_answer  # noqa: E402

RUN_ID = re.compile(r"\d{8}T\d{12}Z-[0-9a-f]{6}")
TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)?")
SECS = re.compile(r"(?<![\w.])\d+(?:\.\d+)? ?(?:s|ms)\b")
FP = re.compile(r"\b[0-9a-f]{64}\b")


class Mask:
    """Masks each started server's port by its label, run ids, timestamps and fingerprints."""
    def __init__(self, servers=None):
        self.ports = {}
        if servers:
            for s in servers:
                self.ports[str(s.port)] = s.label
        self.extra = {}

    def add(self, port, label):
        self.ports[str(port)] = label

    def __call__(self, text):
        text = str(text)
        for port, label in self.ports.items():
            text = text.replace(f"127.0.0.1:{port}", f"<{label}>")
        text = re.sub(r"127\.0\.0\.1:\d{4,5}", "127.0.0.1:<PORT>", text)
        text = RUN_ID.sub("<run>", text)
        text = TIME.sub("<time>", text)
        text = FP.sub("<fp>", text)
        return text


PRE = WORK / "pre"  # `git archive b13610d evals src`: the code before the feature, for "as today" comparisons


def cli(module, *args, timeout=1800, pre=False):
    """Run `python -m <module> args` from the repo root (or, with pre=True, from the pre-feature copy). Returns (exit code, stdout, stderr)."""
    env = dict(os.environ)
    cwd = REPO
    if pre:
        cwd = PRE
        env["PYTHONPATH"] = f"{PRE}/src:{PRE}"
    p = subprocess.run([PY, "-m", module, *map(str, args)], cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def record(number, name, mask, command, result):
    """Write evidence/NN-name.txt: the masked command, exit code, stdout and stderr."""
    code, out, err = result
    EVID.mkdir(parents=True, exist_ok=True)
    text = f"$ python -m {mask(' '.join(map(str, command)))}\n[exit {code}]\n--- stdout ---\n{mask(out)}\n--- stderr ---\n{mask(err)}\n"
    (EVID / f"{number}-{name}.txt").write_text(text, encoding="utf-8")
    return text


def write_json(number, name, data, mask=lambda t: t):
    EVID.mkdir(parents=True, exist_ok=True)
    (EVID / f"{number}-{name}.json").write_text(mask(json.dumps(data, indent=2, sort_keys=True, default=str)) + "\n", encoding="utf-8")


def quoted(value):
    return "true" if value is True else "false" if value is False else json.dumps(value)


def write_config(path, base_url, *candidates, sampling="", extra=""):
    parts = [f'[server]\nbase_url = "{base_url}"\n']
    if sampling:
        parts.append(f"[sampling]\n{sampling}\n")
    if extra:
        parts.append(extra)
    for c in candidates:
        parts.append("[[candidate]]\n" + "".join(f"{k} = {quoted(v)}\n" for k, v in c.items()))
    Path(path).write_text("\n".join(parts), encoding="utf-8", newline="\n")
    return Path(path)


def script(server, **keys):
    server.state["requests"].clear()
    for key in ("raw_outputs", "outputs", "by_schema", "finish_reasons", "status", "error_body"):
        server.state.pop(key, None)
    server.state["status"] = 200
    server.state.update(keys)


def photo_cases():
    from evals.corpus import Corpus
    return [c for c in Corpus(CORPUS).cases(("admitted",), "all") if c.info.source_kind != "native_pdf"]


def sub_ids(with_pdf=False):
    from evals.corpus import Corpus
    c1, c2, c3 = esf.sub_cases(Corpus(CORPUS))
    return [c1, c2] + ([c3] if with_pdf else [])


def case_args(ids):
    out = []
    for i in ids:
        out += ["--case", i]
    return out


def chats(order, label=None, after=0):
    return [(e[0], e[1], json.loads(e[4])) for e in order.posts(after, label)]


def has_image(body):
    return any(p.get("type") == "image_url" for m in body["messages"] for p in (m["content"] if isinstance(m["content"], list) else []))


def newest_run(root):
    runs = sorted(p for p in Path(root).iterdir() if p.is_dir() and RUN_ID.fullmatch(p.name))
    return runs[-1] if runs else None


def run_dirs(root):
    root = Path(root)
    return sorted(p.name for p in root.iterdir() if p.is_dir() and RUN_ID.fullmatch(p.name)) if root.exists() else []


def tree(root):
    import hashlib
    out = []
    for p in sorted(Path(root).rglob("*")):
        if p.is_file() and not p.is_symlink():
            out.append((str(p.relative_to(root)), hashlib.sha256(p.read_bytes()).hexdigest()))
    return out
