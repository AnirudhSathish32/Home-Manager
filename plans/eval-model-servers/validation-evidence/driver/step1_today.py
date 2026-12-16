"""Item 1: today's evals/models.toml (URL pointed at fake A) and dry runs: lines equal CH-3 and the pre-feature code's; nothing written; no POST."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
esf = h.esf

ch3 = json.load(open(h.REPO / "tests/eval_model_servers_data/ch/ch3.json"))
ids = h.sub_ids()
results = {}
with esf.servers(("A",)) as s:
    mask = h.Mask(s)
    cfg = esf.config_today(h.WORK / "today.toml", s.A.url)
    h.script(s.A)
    before_tree = (h.tree(h.CORPUS), h.run_dirs(h.CORPUS / "results"))
    cases = [
        ("documents", "plain", "evals.run", ["--corpus", h.CORPUS, "--config", cfg, "--dry-run"]),
        ("documents", "formats", "evals.run", ["--corpus", h.CORPUS, "--config", cfg, "--dry-run", "--formats", "v7-lines,spans"]),
        ("documents", "compare_schema", "evals.run", ["--corpus", h.CORPUS, "--config", cfg, "--dry-run", "--compare-schema"]),
        ("tasks", "plain", "evals.tasks", ["--config", cfg, "--dry-run", "--out", h.WORK / "tasks-out"]),
        ("tasks", "formats", "evals.tasks", ["--config", cfg, "--dry-run", "--tasks", "transcription,receipt_layout", "--formats", "v7-lines,spans", "--out", h.WORK / "tasks-out"]),
        ("tasks", "compare_schema", "evals.tasks", ["--config", cfg, "--dry-run", "--compare-schema", "--out", h.WORK / "tasks-out"]),
    ]
    n = 1
    for suite, kind, module, args in cases:
        new = h.cli(module, *args)
        # the same command on the code before the feature (git archive 112cbbf)
        old = h.cli(module, *args, pre=True)
        h.record(f"01-{n}", f"dry-{suite}-{kind}", mask, [module, *args], new)
        n += 1
        norm = lambda r: [l for l in mask(r[1]).replace("127.0.0.1:<PORT>", "").splitlines()]
        new_lines = [l.replace(f"http://<A>/v1", "http://127.0.0.1:PORT/v1") for l in mask(new[1]).splitlines()]
        old_lines = [l.replace(f"http://<A>/v1", "http://127.0.0.1:PORT/v1") for l in mask(old[1]).splitlines()]
        want = ch3[suite][kind]
        results[f"{suite}/{kind}"] = {
            "exit_new": new[0], "exit_pre_feature": old[0],
            "equals_CH3": new_lines == want, "equals_pre_feature_code": new_lines == old_lines, "lines": len(new_lines),
            "stderr_new_empty": new[2] == "", }
        if new_lines != want:
            results[f"{suite}/{kind}"]["diff"] = {"new": new_lines, "ch3": want}
    after_tree = (h.tree(h.CORPUS), h.run_dirs(h.CORPUS / "results"))
    results["corpus_unchanged"] = before_tree == after_tree
    results["task_out_exists"] = (h.WORK / "tasks-out").exists() and any((h.WORK / "tasks-out").iterdir())
    results["posts_on_A"] = [(e[2], e[3]) for e in s.order.since(0) if e[2] == "POST"]
    results["A_paths"] = sorted({(e[2], e[3]) for e in s.order.since(0)})
h.write_json("01", "summary-today-dry-runs", results)
print(json.dumps(results, indent=1))
