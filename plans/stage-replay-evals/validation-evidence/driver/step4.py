import sys; sys.path.insert(0, "/home/anirudh/Documents/Projects/Home-Manager/.runtime/validation-tools")
from vh import *
import shutil, os
ids = json.load(open(TOOLS / "ids.json"))
cfg = str(TOOLS / "capture.toml"); case_args = [x for i in ids[:2] for x in ("--case", i)]
W = Path("/tmp/hm-validation")
def git_status(): return subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True, cwd=REPO).stdout
def clone(dst, marked):
    shutil.copytree(W/"marked-outside", dst, ignore=shutil.ignore_patterns("results"), symlinks=True)
    if not marked:
        m = json.loads((Path(dst)/"corpus.json").read_text()); m.pop("synthetic"); (Path(dst)/"corpus.json").write_text(json.dumps(m, indent=2))
base_status = git_status()
RT = REPO/".runtime"; TT = REPO/"tests"/".tmp"; TT.mkdir(exist_ok=True)
for p in (RT/"val-unmarked", TT/"val-marked", RT/"val-link", TT/"val-link2", RT/"val-resultslink", TT/"results-target"):
    if p.is_symlink(): p.unlink()
    elif p.exists(): shutil.rmtree(p)
clone(RT/"val-unmarked", False); clone(TT/"val-marked", True)
os.symlink(W/"marked-outside", RT/"val-link"); os.symlink(W/"marked-outside", TT/"val-link2")
clone(RT/"val-resultslink-corpus", True); (TT/"results-target").mkdir(); os.symlink(TT/"results-target", RT/"val-resultslink-corpus"/"results")
st = start(); st["by_schema"] = {"document_transcription": fx.stub_outputs(Corpus(CORPUS), ids[:2]) * 6}
rows = []
def attempt(label, corpus_path, *extra, cmd="run"):
    before = tree_hash(Path(os.path.realpath(corpus_path))) if Path(corpus_path).exists() else None
    gs = git_status()
    if cmd == "run": rc, out = cli(label, "evals.run", "--corpus", str(corpus_path), "--config", cfg, *case_args, *extra)
    rows.append((label, rc, tree_hash(Path(os.path.realpath(corpus_path))) == before, git_status() == gs, "error" in out))
    print(label, rc, "tree unchanged:", rows[-1][2], "git status unchanged:", rows[-1][3], flush=True)
attempt("40-placement-unmarked-in-runtime", RT/"val-unmarked", "--capture-stages")
attempt("41-placement-marked-tracked-path", TT/"val-marked")
attempt("42-placement-symlink-in-runtime-to-outside", RT/"val-link")
attempt("43-placement-symlink-in-tests-to-outside", TT/"val-link2")
attempt("44-placement-results-symlinked-into-checkout", RT/"val-resultslink-corpus")
print("results-target listing:", list((TT/"results-target").iterdir()))
# positive: marked outside the repo, and marked under .runtime (done earlier)
rc, out = cli("45-placement-marked-outside-repo-allowed", "evals.run", "--corpus", str(W/"marked-outside"), "--config", cfg, *case_args); print("outside allowed rc", rc)
print("git status after all:", git_status() == base_status)
(EVID/"46-git-status-porcelain-after-placement-tests.txt").write_text("before:\n" + base_status + "\nafter:\n" + git_status())
print("requests to stub during refusals+allowed:", len(st["requests"]))
stop()
for p in (RT/"val-unmarked", TT/"val-marked", RT/"val-resultslink-corpus", TT/"results-target"): shutil.rmtree(p)
for p in (RT/"val-link", TT/"val-link2"): p.unlink()
