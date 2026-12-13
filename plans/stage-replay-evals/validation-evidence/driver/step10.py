import sys; sys.path.insert(0, "/home/anirudh/Documents/Projects/Home-Manager/.runtime/validation-tools")
from vh import *
import shutil, os, stat
from datetime import datetime, timedelta, timezone
W = Path("/tmp/hm-validation"); D = W/"don"; shutil.rmtree(D, ignore_errors=True)
ids = json.load(open(TOOLS/"ids.json")); src = Corpus(CORPUS)
split = {"donor-a": [ids[0], ids[2]], "donor-b": [ids[5], ids[4]]}
D.mkdir(); (D/"corpus.json").write_text(json.dumps({"format": "home-manager-corpus/1", "bundles": [], "withdrawn": []}, indent=2))
for donor, cs in split.items():
    for cid in cs:
        dst = D/"donors"/donor/"cases"/cid; shutil.copytree(src.case(cid).folder, dst)
        (dst/"truth.json").unlink(missing_ok=True)   # a donated case has no truth file
        info = json.loads((dst/"case.json").read_text()); info["donor"] = donor; info["bundle_id"] = "bundle-" + donor[-1]; (dst/"case.json").write_text(json.dumps(info, indent=2))
cfg = str(TOOLS/"capture.toml"); case_args = [x for c in sum(split.values(), []) for x in ("--case", c)]
st = start()
photos = sorted([c for c in sum(split.values(), []) if c in {x.id for x in fx.photo_cases(src)}])
st["by_schema"] = {"document_transcription": [fx.vision_reply(c) for c in photos]}
rc, out = cli("100-donated-capture-capture-stages", "evals.run", "--corpus", str(D), "--config", cfg, *case_args, "--capture-stages"); print("capture", rc)
cap = sorted((D/"results").glob("*"))[-1]
rc, out = cli("101-donated-replay-parser-private", "evals.replay", "--corpus", str(D), "--run", cap.name, "--stage", "parser", "--private"); print("replay1", rc)
rc, out = cli("102-donated-replay-engine-private", "evals.replay", "--corpus", str(D), "--run", cap.name, "--stage", "engine", "--private"); print("replay2", rc)
stop()
# an unfinished run folder (copy of the capture), 59 minutes old
unf = D/"results"/"20261213T000000000000Z-eeeeee"; shutil.copytree(cap, unf)
def set_started(minutes):
    m = json.loads((unf/"run.json").read_text()); m["run_id"] = unf.name; m["finished_at"] = None
    m["started_at"] = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ"); (unf/"run.json").write_text(json.dumps(m, indent=2))
def all_text(): return "\n".join(p.name + "|" + (p.read_text(errors="ignore") if p.suffix in (".jsonl", ".json", ".md") else "") for p in sorted((D/"results").rglob("*")) if p.is_file())
def has_case(cid): return any(cid in str(p) for p in (D/"results").rglob("*")) or any(cid in p.read_text(errors="ignore") for p in (D/"results").rglob("*") if p.is_file() and p.suffix in (".jsonl", ".md", ".json"))
before_b = {cid: has_case(cid) for cid in sum(split.values(), [])}
print("before: case ids present in results:", before_b)
set_started(59); h = tree_hash(D)
rc, out = cli("103-withdraw-refused-run-59min-old", "evals.intake", "withdraw", str(D), "donor-a"); print("59min rc", rc, "unchanged", tree_hash(D) == h)
(EVID/"103-withdraw-refused.check.json").write_text(json.dumps({"rc": rc, "corpus_tree_unchanged": tree_hash(D) == h, "manifest": json.loads((D/"corpus.json").read_text())}, indent=1))
set_started(61)
# simulate a deletion failure: make one donor-a stage variant dir read-only
victim = sorted((cap/"stages").glob("*"))[0]; os.chmod(victim, stat.S_IRUSR | stat.S_IXUSR)
rc, out = cli("104-withdraw-fails-deletion-error", "evals.intake", "withdraw", str(D), "donor-a"); print("fail rc", rc)
man = json.loads((D/"corpus.json").read_text())
(EVID/"104-after-failed-withdraw.check.json").write_text(json.dumps({"rc": rc, "manifest_has_pending": "pending_withdrawals" in man, "pending_keys": list(man.get("pending_withdrawals", {})), "pending_case_ids_count": len((man.get("pending_withdrawals", {}).get("donor-a") or {}).get("case_ids", [])),
    "withdrawn": man.get("withdrawn"), "donor_folder_still_exists": (D/"donors"/"donor-a").exists()}, indent=1))
print(open(EVID/"104-after-failed-withdraw.check.json").read())
os.chmod(victim, stat.S_IRWXU)
rc, out = cli("105-withdraw-retry-completes", "evals.intake", "withdraw", str(D), "donor-a"); print("retry rc", rc)
man = json.loads((D/"corpus.json").read_text())
after = {cid: has_case(cid) for cid in sum(split.values(), [])}
report_has = {cid: any(cid in p.read_text(errors="ignore") for p in (D/"results").rglob("report.md")) for cid in sum(split.values(), [])}
res = {"manifest_after": man, "case_ids_still_anywhere_under_results": after, "donor_a_folder_exists": (D/"donors"/"donor-a").exists(), "donor_b_folder_exists": (D/"donors"/"donor-b").exists(),
       "unfinished_run_folder_covered": not any(c in str(p) for p in unf.rglob("*") for c in split["donor-a"]),
       "stage_dirs_remaining_per_run": {r.name[-6:]: sorted({q.parent.name for q in (r/"stages").glob("*/*")}) for r in sorted((D/"results").glob("*")) if (r/"stages").exists()}}
(EVID/"105-after-withdraw.check.json").write_text(json.dumps(res, indent=1)); print(json.dumps(res, indent=1))
# summaries rebuilt and still valid
from evals import report as R
for r in sorted((D/"results").glob("*")):
    if (r/"summary.json").exists():
        try: R.check_summary(json.loads((r/"summary.json").read_text())); ok = "PASS"
        except Exception as e: ok = f"FAIL {e}"
        print(r.name[-6:], "check_summary", ok, "results.jsonl lines:", sum(1 for _ in (r/"results.jsonl").open()))
