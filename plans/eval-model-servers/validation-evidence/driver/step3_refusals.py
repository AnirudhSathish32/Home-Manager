"""Item 3: refusals before any contact. Each case: real CLI, exit code, message, no run folder, and what the fake servers saw."""
import json, shutil, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
esf = h.esf

ids = h.sub_ids()
RELAY = 8766
results = {}
n = [0]

def attempt(label, mask, s, module, cfg_candidates, *, extra_args=(), base_url=None, sampling="", expect_contact=None, tasks=False, config_text=None):
    n[0] += 1
    num = f"03-{n[0]:02d}"
    cfg = h.write_config(h.WORK / f"refuse-{n[0]}.toml", base_url or s.A.url, *cfg_candidates, sampling=sampling)
    out = h.WORK / "refuse-tasks-out"
    if tasks and out.exists(): shutil.rmtree(out)
    before_runs = h.run_dirs(h.CORPUS / "results"), h.run_dirs(out)
    before_tree = h.tree(h.CORPUS)
    mark = s.order.mark()
    if tasks:
        args = ["--config", cfg, "--tasks", "transcription,receipt_layout", "--limit", "1", "--out", out, *extra_args]
    else:
        args = ["--corpus", h.CORPUS, "--config", cfg, *h.case_args(ids), *extra_args]
    res = h.cli(module, *args)
    h.record(num, label, mask, [module, *args], res)
    seen = s.order.since(mark)
    after_runs = h.run_dirs(h.CORPUS / "results"), h.run_dirs(out)
    msg = (res[2] + res[1]).strip().splitlines()
    results[f"{num} {label}"] = {
        "exit": res[0], "message_last_lines": [mask(m) for m in msg[-3:]],
        "run_folder_created": after_runs != before_runs, "corpus_tree_unchanged": h.tree(h.CORPUS) == before_tree,
        "requests_seen": [(e[1], e[2], e[3]) for e in seen], "POSTs": [(e[1], e[3]) for e in seen if e[2] == "POST"],
        "contact": bool(seen)}
    return res

with esf.servers(("A", "B", "A2"), owned_by={"B": "llamacpp"}) as s:
    mask = h.Mask(s)
    ok = {"name": "ok", "vision": "synthetic-vision", "reasoning": "synthetic-reasoner"}
    M = lambda **kw: {"name": "M", "vision": "paddle-ocr-vl", "vision_url": s.B.url, "vision_provider": "openai", "reasoning": "synthetic-reasoner", **kw}

    # --- 3a. --formats naming spotting: refused before the guard / any server contact
    attempt("formats-spotting-documents", mask, s, "evals.run", [ok], extra_args=["--formats", "v7-lines,spotting"])
    attempt("formats-spotting-documents-dry", mask, s, "evals.run", [ok], extra_args=["--formats", "v7-lines,spotting", "--dry-run"])
    attempt("formats-spotting-tasks", mask, s, "evals.tasks", [ok], extra_args=["--formats", "v7-lines,spotting"], tasks=True)
    attempt("formats-unknown-lists-four", mask, s, "evals.run", [ok], extra_args=["--formats", "nope"])
    # --- 3b. config errors (load_config): provider / URL / thinking / temperature / format / one-URL-one-provider
    attempt("provider-vllm", mask, s, "evals.run", [M(vision_provider="vllm")])
    attempt("reasoning-provider-llama-server", mask, s, "evals.run", [M(reasoning_provider="llama-server")])
    attempt("url-nonloopback", mask, s, "evals.run", [M(vision_url="http://10.0.0.2:8080/v1")])
    attempt("url-no-v1", mask, s, "evals.run", [M(vision_url="http://127.0.0.1:8080")])
    attempt("url-https", mask, s, "evals.run", [M(vision_url="https://127.0.0.1:8080/v1")])
    attempt("url-localhost-name", mask, s, "evals.run", [M(reasoning_url="http://localhost:8080/v1")])
    attempt("thinking-string", mask, s, "evals.run", [M(vision_thinking="false")])
    attempt("temperature-out-of-range", mask, s, "evals.run", [M(temperature=2.1)])
    attempt("reading-format-unknown", mask, s, "evals.run", [M(reading_format="nope")])
    attempt("openai-role-on-base-url", mask, s, "evals.run", [M(vision_url=s.A.url)])
    attempt("openai-role-on-base-url-tasks", mask, s, "evals.tasks", [M(vision_url=s.A.url)], tasks=True)
    # --- 3c. role URL on the relay's port; [server] base_url on the relay's port with no role on it
    attempt("role-url-on-relay-port-documents", mask, s, "evals.run", [M(vision_url=f"http://127.0.0.1:{RELAY}/v1")])
    attempt("role-url-on-relay-port-tasks", mask, s, "evals.tasks", [M(vision_url=f"http://127.0.0.1:{RELAY}/v1")], tasks=True)
    attempt("reasoning-url-on-relay-port-documents", mask, s, "evals.run", [M(reasoning_url=f"http://127.0.0.1:{RELAY}/v1")])
    attempt("base-url-on-relay-port-no-role-uses-it", mask, s, "evals.run", [M(reasoning_url=s.A2.url)], base_url=f"http://127.0.0.1:{RELAY}/v1")
    # --- 3d. model missing from its own server's listing (A lists synthetic-vision, B does not)
    attempt("model-missing-on-own-server-documents", mask, s, "evals.run", [M(vision="synthetic-vision")])
    attempt("model-missing-on-own-server-tasks", mask, s, "evals.tasks", [M(vision="synthetic-vision")], tasks=True)
    attempt("model-missing-on-A", mask, s, "evals.run", [M(reasoning="no-such-reasoner")])
    # --- 3e. loopback port where nothing listens (not a LM Studio server): refused before the run folder
    attempt("reasoning-url-nothing-listens", mask, s, "evals.run", [M(reasoning_url=f"http://127.0.0.1:{esf.closed_port()}/v1")])
    results["_A_B_A2_chat_posts_overall"] = len(s.order.posts(0))
h.write_json("03", "refusals-summary", results, mask)
for k, v in results.items():
    if isinstance(v, dict):
        print(k, "| exit", v["exit"], "| folder", v["run_folder_created"], "| tree-same", v["corpus_tree_unchanged"], "| contact", v["contact"], "| POSTs", v["POSTs"])
        print("    ", v["message_last_lines"][-1][:260] if v["message_last_lines"] else "")
    else:
        print(k, v)
