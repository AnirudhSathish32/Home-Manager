"""Item 1: load_config of today's evals/models.toml and the CH-1 configs equals CH-1 (and the pre-feature code's result)."""
import json, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import harness as h
snippet = '''
import json, sys
from evals.run import load_config
print(json.dumps(load_config(sys.argv[1]), sort_keys=True))
'''
import os
ch1 = json.load(open(h.REPO / "tests/eval_model_servers_data/ch/ch1.json"))
out = {}
for pre in (False, True):
    env = dict(os.environ)
    cwd = h.REPO
    if pre:
        cwd = h.PRE; env["PYTHONPATH"] = f"{h.PRE}/src:{h.PRE}"
    p = subprocess.run([h.PY, "-c", snippet, str(h.REPO / "evals/models.toml")], cwd=cwd, env=env, capture_output=True, text=True)
    out["pre_feature" if pre else "now"] = json.loads(p.stdout) if p.returncode == 0 else p.stderr
out["now_equals_CH1_models_toml"] = out["now"] == ch1["models_toml"]
out["now_equals_pre_feature"] = out["now"] == out["pre_feature"]
out["candidate_keys_now"] = sorted({k for c in out["now"]["candidates"] for k in c})
h.write_json("01b", "load-config-today", {k: v for k, v in out.items() if k not in ("now", "pre_feature")})
print(json.dumps({k: v for k, v in out.items() if k not in ("now", "pre_feature")}, indent=1))
