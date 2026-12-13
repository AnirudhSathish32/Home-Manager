import sys; sys.path.insert(0, "/home/anirudh/Documents/Projects/Home-Manager/.runtime/validation-tools")
from vh import *
import shutil, os
W = Path("/tmp/hm-validation"); RP = W/"rp"; shutil.rmtree(RP, ignore_errors=True)
shutil.copytree(CORPUS, RP, symlinks=True)
runs = sorted((RP/"results").glob("*")); base = runs[0]
ids = json.load(open(TOOLS/"ids.json"))
rows = []
st = start(); st["by_schema"] = {}
def replay(label, corpus, run, stage, *extra):
    before = tree_hash(corpus); st["requests"].clear()
    rc, out = cli(label, "evals.replay", "--corpus", str(corpus), "--run", str(run), "--stage", stage, *extra)
    after = tree_hash(corpus)
    rows.append({"label": label, "rc": rc, "corpus_unchanged": before == after, "requests": len(st["requests"]), "message": next((l for l in out.splitlines() if l.startswith("error")), None)})
    print(label, rc, "unchanged:", before == after, "requests", len(st["requests"]), flush=True)
    return rc, out
# a. outside results
replay("80-refuse-run-path-outside-results", RP, "/tmp", "parser")
# e. app-library-like folder
lib = W/"applib"; (lib/"library").mkdir(parents=True, exist_ok=True); (lib/"inventory.sqlite3").write_bytes(b""); (lib/"run.json").write_text("{}")
replay("81-refuse-app-library-like-folder", RP, lib, "parser")
# c. unfinished baseline
unfin = RP/"results"/"20261213T000000000000Z-aaaaaa"; shutil.copytree(base, unfin)
m = json.loads((unfin/"run.json").read_text()); m["finished_at"] = None; m["run_id"] = unfin.name; (unfin/"run.json").write_text(json.dumps(m, indent=2))
replay("82-refuse-unfinished-baseline", RP, unfin.name, "parser")
# interrupted replay folder as a baseline (SC-20) is the same shape; report previous_run skip below
# b. run captured without stages: use the unmarked corpus no-flag run
UN = W/"unmarked"; nostage = sorted((UN/"results").glob("*"))[1]  # 31-run-unmarked-noflag (first=?)
cands = [r for r in sorted((UN/"results").glob("*")) if not (r/"stages").exists()]
replay("83-refuse-run-without-stages", UN, cands[0].name, "parser", "--private")
# h. unmarked replay without --private, then with
caps = [r for r in sorted((UN/"results").glob("*")) if (r/"stages").exists() and not json.loads((r/"run.json").read_text()).get("replay_of")]
replay("84-unmarked-replay-without-private-refused", UN, caps[0].name, "parser")
replay("85-unmarked-replay-with-private", UN, caps[0].name, "parser", "--private")
# f. tuned test case: used_for_tuning on a test case
case_dir = next((RP/"donors"/"synthetic"/"cases").glob(ids[0])); cj = case_dir/"case.json"; orig = cj.read_text()
d = json.loads(orig); d["used_for_tuning"] = True; cj.write_text(json.dumps(d, indent=2))
replay("86-refuse-test-case-used-for-tuning", RP, base.name, "parser")
cj.write_text(orig)
# intake tuned after capture (moves the case to dev, used_for_tuning)
rc, out = cli("87-intake-tuned", "evals.intake", "tuned", str(RP), ids[0])
replay("88-refuse-case-tuned-after-capture-via-intake-tuned", RP, base.name, "parser")
cj.write_text(orig)
# d. a case in stages that is no longer in the corpus
gone = RP/"donors"/"synthetic"/"cases"/ids[1]; gone_bak = W/"gone-case"; shutil.rmtree(gone_bak, ignore_errors=True); shutil.move(gone, gone_bak)
replay("89-refuse-baseline-holds-case-no-longer-in-corpus", RP, base.name, "parser")
shutil.move(gone_bak, gone)
# j. pdf replay with an absent original
pdfcase = ids[2]; orig_pdf = RP/"donors"/"synthetic"/"cases"/pdfcase/"original.pdf"; bak = W/"orig.pdf.bak"; shutil.move(orig_pdf, bak)
replay("90-pdf-replay-original-absent", RP, base.name, "pdf", "--dry-run")
rc, out = replay("91-pdf-replay-original-absent-real", RP, base.name, "pdf")
shutil.move(bak, orig_pdf)
newrun = sorted((RP/"results").glob("*"))[-1]
(EVID/"91-pdf-original-absent.report-excerpt.txt").write_text("\n".join(l for l in (newrun/"report.md").read_text().splitlines() if "original_absent" in l or "missing" in l.lower())[:3000] + "\n")
# g. missing + unknown-version artifacts then engine replay (copy the baseline)
mod = RP/"results"/"20261213T000100000000Z-bbbbbb"; shutil.copytree(base, mod)
m = json.loads((mod/"run.json").read_text()); m["run_id"] = mod.name; (mod/"run.json").write_text(json.dumps(m, indent=2))
sp = sorted(mod.glob("stages/v-synthetic/*/0/shared_page/page-1.json"))
sp[0].unlink()                                  # one artifact deleted
d = json.loads(sp[1].read_text()); d["version"] = 99; sp[1].write_text(json.dumps(d))   # one shared page of an unknown version
print("planted:", sp[0].parent.parent.parent.name, "deleted;", sp[1].parent.parent.parent.name, "version 99")
replay("92-engine-replay-missing-and-incompatible", RP, mod.name, "engine")
newrun = sorted((RP/"results").glob("*"))[-1]
(EVID/"92-engine-replay-missing-incompatible.excerpt.txt").write_text("\n".join(l for l in (newrun/"report.md").read_text().splitlines() if "incompatible" in l.lower() or "missing" in l.lower())[:4000] + "\n")
# k. interrupted replay: make a replay run unfinished; it must be refused as a baseline and skipped as the previous run
rep = [r for r in sorted((RP/"results").glob("*")) if json.loads((r/"run.json").read_text()).get("replay_of")][0]
intr = RP/"results"/"20261213T000200000000Z-cccccc"; shutil.copytree(rep, intr)
m = json.loads((intr/"run.json").read_text()); m["run_id"] = intr.name; m["finished_at"] = None; (intr/"run.json").write_text(json.dumps(m, indent=2))
replay("93-refuse-interrupted-replay-as-baseline", RP, intr.name, "engine")
# i. network guard: remote server / relay in the reasoning config
for name, url in (("remote", "http://example.com:1234/v1"), ("relay", "http://127.0.0.1:8766/v1")):
    (TOOLS/f"reasoning-{name}.toml").write_text(f'[server]\nbase_url = "{url}"\n[[candidate]]\nname = "x"\nreasoning = "test-reasoning"\n')
    replay(f"94-refuse-reasoning-config-{name}", RP, base.name, "reasoning", "--config", str(TOOLS/f"reasoning-{name}.toml"))
# n. case.json byte-identical after a replay
before = {p: p.read_bytes() for p in (RP/"donors").glob("*/cases/*/case.json")}
replay("95-replay-engine-casejson-check", RP, base.name, "engine")
after = {p: p.read_bytes() for p in before}
(EVID/"95-case-json-identical-after-replay.txt").write_text(f"case.json files: {len(before)}; all byte-identical after replay: {before == after}\n")
json.dump(rows, open(EVID/"96-replay-refusals-table.json", "w"), indent=1)
stop()
