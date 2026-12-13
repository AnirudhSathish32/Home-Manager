import sys; sys.path.insert(0, "/home/anirudh/Documents/Projects/Home-Manager/.runtime/validation-tools")
from vh import *
import shutil
ids = json.load(open(TOOLS / "ids.json")); corpus = Corpus(CORPUS)
cfg = str(TOOLS / "capture.toml"); case_args = [x for i in ids for x in ("--case", i)]
W = Path("/tmp/hm-validation"); shutil.rmtree(W, ignore_errors=True); W.mkdir()
def clone(dst, marked):
    shutil.copytree(CORPUS, dst, ignore=shutil.ignore_patterns("results"), symlinks=True)
    if not marked:
        m = json.loads((Path(dst)/"corpus.json").read_text()); m.pop("synthetic"); (Path(dst)/"corpus.json").write_text(json.dumps(m, indent=2))
clone(W/"unmarked", False); clone(W/"marked-outside", True)
st = start()
def reset(**by):
    st["by_schema"] = by; st["requests"].clear()
def run(label, corpus_path, *extra, replies=True):
    reset(document_transcription=fx.stub_outputs(corpus, ids)) if replies else reset()
    return cli(label, "evals.run", "--corpus", str(corpus_path), "--config", cfg, *case_args, *extra)
def results_of(c): return sorted((Path(c)/"results").glob("*"))
# (a) marked (always captures) vs (b) unmarked, no flag
rc, _ = run("30-run-marked-plain", CORPUS); marked_run = results_of(CORPUS)[-1]; print("marked", rc)
rc, o = run("31-run-unmarked-noflag", W/"unmarked"); un_run = results_of(W/"unmarked")[-1]; print("unmarked noflag", rc)
(EVID/"31-unmarked-noflag.listing.txt").write_text("\n".join(sorted(str(p.relative_to(un_run)) for p in un_run.rglob("*"))) + "\n")
rc, o = run("32-run-unmarked-capture-stages", W/"unmarked", "--capture-stages"); print("unmarked capture", rc)
cap_run = results_of(W/"unmarked")[-1]
# compare results.jsonl: marked run vs unmarked noflag (stripped) and the stripped summary
seen = {}
a = fx.strip_lines((marked_run/"results.jsonl").read_text(), seen); b = fx.strip_lines((un_run/"results.jsonl").read_text(), seen); c = fx.strip_lines((cap_run/"results.jsonl").read_text(), seen)
res = {"marked_vs_unmarked_noflag_equal_lines": a == b, "unmarked_noflag_vs_unmarked_capture_equal_lines": b == c, "n_lines": [len(a), len(b), len(c)],
       "unmarked_noflag_has_stages_folder": (un_run/"stages").exists(), "unmarked_noflag_files": sorted(p.name for p in un_run.iterdir()),
       "unmarked_capture_has_stages_folder": (cap_run/"stages").exists(), "unmarked_capture_files": sorted(p.name for p in cap_run.iterdir()),
       "summary_equal_after_strip (noflag vs marked, minus new stage keys)": None}
sa = fx.strip_summary((marked_run/"summary.json").read_text()); sb = fx.strip_summary((un_run/"summary.json").read_text())
def drop_new(d):
    if isinstance(d, dict): return {k: drop_new(v) for k, v in d.items() if k not in ("stages", "scorecard", "capture")}
    return d
res["summary_equal_after_strip (noflag vs marked, minus new stage keys)"] = drop_new(sa) == drop_new(sb)
res["summary_noflag_has_stage_keys"] = [k for c_ in sb["candidates"].values() for k in c_ if k in ("stages", "scorecard")]
(EVID/"33-byte-compare-plain-vs-nocapture.json").write_text(json.dumps(res, indent=1) + "\n")
# raw byte compare of results.jsonl with the nondeterministic fields masked textually
import re
def raw_mask(t): return re.sub(r'"(wall_seconds|model_seconds|[a-z_]*_ms|[a-z_]*_seconds)": [0-9.]+', r'"\1": T', t)
print("raw equal after masking latency:", raw_mask(fx.mask_ids((marked_run/"results.jsonl").read_text())) == raw_mask(fx.mask_ids((un_run/"results.jsonl").read_text())))
# unmarked run dry runs
rc, o = run("34-unmarked-dryrun-capture-stages", W/"unmarked", "--dry-run", "--capture-stages", replies=False)
rc, o = run("35-unmarked-dryrun-noflag", W/"unmarked", "--dry-run", replies=False)
# refusals
rc, o = run("36-unmarked-known-good-refused", W/"unmarked", "--known-good", replies=False); print("kg unmarked rc", rc)
rc, o = run("37-unmarked-vision-only-noflag", W/"unmarked", "--vision-only", replies=False); print("vo unmarked noflag rc", rc, len(results_of(W/"unmarked")))
st_requests = len(st["requests"]); print("requests during refusals", st_requests)
stop()
print("n results unmarked:", len(results_of(W/"unmarked")))
