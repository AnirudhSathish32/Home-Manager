"""Independent inspection of one run folder: stages.json schema, privacy, summary allowlist, report sections. Prints a text report."""
import sys; sys.path.insert(0, "/home/anirudh/Documents/Projects/Home-Manager/.runtime/validation-tools")
from vh import *
import re, collections
from evals import report as R
from evals.stages import index as SI, paths as SP
folder = Path(sys.argv[1]); corpus = Corpus(folder.parent.parent)
out = []
def p(*a): out.append(" ".join(str(x) for x in a))
run = json.loads((folder/"run.json").read_text())
p("run.json: format", run["format"], "| replay_of", run.get("replay_of"), "| stage", run.get("replay", run.get("capture")), "| finished_at set", bool(run["finished_at"]))
stages_root = folder/"stages"
truth_texts = {}
def truth_of(cid):
    if cid not in truth_texts:
        t = corpus.root.glob(f"donors/*/cases/{cid}/truth.json")
        t = next(iter(t), None)
        lines = []
        if t:
            for pg in json.loads(t.read_text())["pages"]:
                lines += [l["text"] for l in pg["lines"] if len(l["text"]) >= 6]
        truth_texts[cid] = lines
    return truth_texts[cid]
variants = collections.Counter(); status = collections.defaultdict(collections.Counter); leaks = 0; bad = 0; n = 0
files = 0
for sj in sorted(stages_root.glob("*/*/*/stages.json")):
    n += 1
    variant_dir, case, ridx = sj.parent.parent.parent.name, sj.parent.parent.name, sj.parent.name
    raw = sj.read_text(encoding="utf-8")
    try:
        idx = SI.load(sj)
    except Exception as e:
        bad += 1; p("INVALID", variant_dir, case, ridx, type(e).__name__); continue
    d = json.loads(raw)
    assert d["schema"] == "home-manager-stage-index/1", d["schema"]
    assert SP.dec(variant_dir) == d["variant"], (variant_dir, d["variant"])
    variants[d["variant"]] += 1
    for name, ent in d["stages"].items():
        status[name][ent["status"] + (":" + ent["reason"] if ent["reason"] else "")] += 1
    for t in truth_of(case):
        if t in raw: leaks += 1
    files += sum(1 for _ in sj.parent.rglob("*") if _.is_file())
p(f"stages.json files: {n} valid-by-schema: {n-bad} invalid: {bad}; artifact files: {files}")
p("variants:", dict(variants))
for name in ("reader","parser","shared_page","engine","handoff","reasoning","final"):
    p(f"  stage {name}:", dict(status[name]))
p("truth-line texts found inside any stages.json:", leaks)
# summary
s = (folder/"summary.json").read_text(); sd = json.loads(s)
try: R.check_summary(sd); p("check_summary: PASS")
except Exception as e: p("check_summary: FAIL", e)
alltruth = [t for c in {x.name for x in stages_root.glob("*/*")} for t in truth_of(c)]
p("truth-line texts in summary.json:", sum(1 for t in alltruth if t in s), "| absolute paths in summary.json:", len(re.findall(r'"/[a-z]', s)), "| 'home/anirudh' in summary:", s.count("anirudh"))
# small-cell: ints 1 or 2 under counting keys
def small(v, path=""):
    hits = []
    if isinstance(v, dict):
        for k, x in v.items():
            if k in ("n","of") and isinstance(x, int) and 0 < x < 3: hits.append(path+"."+k+"="+str(x))
            hits += small(x, path+"."+k)
    return hits
p("stage/scorecard count cells in 1..2 (should be suppressed):", [h for c in sd["candidates"].values() for h in small(c.get("scorecard", {}))][:10])
for c in sd["candidates"].values():
    for k in ("stages",):
        for stn, sv in c.get(k, {}).items():
            for st, cnt in sv.items():
                if isinstance(cnt, int) and 0 < cnt < 3: p("   small stage count", stn, st, cnt)
# report
rep = (folder/"report.md").read_text()
heads = [l for l in rep.splitlines() if l.startswith("## ") or l.startswith("### ")]
p("report.md headings:", heads)
sect = lambda a, b: rep.split(a,1)[1].split(b,1)[0] if a in rep else ""
scoreboard = sect("## Per-stage scorecard", "## Where to look") if "## Per-stage scorecard" in rep else ""
where = rep.split("## Where to look",1)[1].split("\n## ",1)[0] if "## Where to look" in rep else ""
CAUSAL = re.compile(r"\b(caus\w*|because|due to|culprit|responsible|root cause|blame\w*|fault\w*|result of|resulted)\b", re.I)
p("causal wording hits in scorecard:", CAUSAL.findall(scoreboard), "| in where-to-look:", CAUSAL.findall(where))
p("'no model is ranked' note present:", "no model is ranked" in rep.lower())
p("test-cases sentence present:", "count as tuning if you change code" in rep)
p("measures lines:", sum(1 for _ in (folder/"stage-measures.jsonl").open()) if (folder/"stage-measures.jsonl").exists() else "no stage-measures.jsonl")
print("\n".join(out))
