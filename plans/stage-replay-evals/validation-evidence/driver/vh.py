"""Validation helper (stage-replay-evals): a loopback stub model server + a CLI runner that logs every command's output. Synthetic data only."""
import json, os, re, subprocess, sys, time, hashlib
from pathlib import Path
REPO = Path("/home/anirudh/Documents/Projects/Home-Manager")
sys.path.insert(0, str(REPO)); sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))
os.chdir(REPO)
import stage_replay_fixtures as fx
import model_server
from evals.corpus import Corpus
PORT = 18765
TOOLS = REPO / ".runtime" / "validation-tools"
EVID = REPO / "plans" / "stage-replay-evals" / "validation-evidence"
PY = str(REPO / ".venv" / "bin" / "python")
CORPUS = REPO / ".runtime" / "validation-corpus"

def write_config(path, candidates):
    lines = ['[server]', f'base_url = "http://127.0.0.1:{PORT}/v1"', '', '[run]', 'case_timeout_seconds = 120', '']
    for name, vision, reasoning in candidates:
        lines += ['[[candidate]]', f'name = "{name}"'] + ([f'vision = "{vision}"'] if vision else []) + [f'reasoning = "{reasoning}"', '']
    Path(path).write_text("\n".join(lines))

def picked(corpus):
    sub = fx.sub_ids(corpus)
    photos = [c.id for c in fx.photo_cases(corpus)]
    extra = [p for p in photos if p not in sub][:3]
    return sub + extra

_server = {}
def start():
    state, stop = model_server.start_model_server(PORT)
    _server["state"], _server["stop"] = state, stop
    return state

def stop():
    _server["stop"]()

def mask(text):
    seen = {}
    return fx.mask_ids(text, seen)

def cli(label, *args, module=None, check_rc=None, env=None, save=True):
    """Run `.venv/bin/python -m <module> <args>` and log to evidence/<label>.txt with ids masked. Returns (rc, stdout+stderr)."""
    cmd = [PY, "-m", *args]
    e = dict(os.environ, PYTHONHASHSEED="0")
    if env: e.update(env)
    start_t = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True, cwd=REPO, env=e)
    out = p.stdout + (("\n--- stderr ---\n" + p.stderr) if p.stderr else "")
    if save:
        (EVID / f"{label}.txt").write_text("$ python -m " + " ".join(str(a) for a in args) + f"\nexit={p.returncode}\n" + mask(out) + "\n")
    return p.returncode, out

def newest_run(corpus_root):
    runs = sorted(p for p in (Path(corpus_root) / "results").glob("*") if p.is_dir())
    return runs[-1] if runs else None

def tree_hash(folder):
    return hashlib.sha256(json.dumps(fx.tree(folder)).encode()).hexdigest()
